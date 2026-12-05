package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const nasWebState = "nas_public_web_enabled"
const nasSMBState = "nas_remote_smb_enabled"

func validateNASConfig(cfg config) error {
	if cfg.NASDomain == "" {
		return nil
	}
	if strings.ContainsAny(cfg.NASDomain, "/:\\ \r\n") || !strings.Contains(cfg.NASDomain, ".") || len(cfg.NASGateKey) < 32 {
		return errors.New("invalid NAS domain or gate key")
	}
	for _, address := range []string{cfg.NASUpstream, cfg.NASSMBUpstream, cfg.NASSMBListen} {
		if address != "" && !loopback(address) {
			return errors.New("NAS upstreams and listeners must use loopback IPs")
		}
	}
	if cfg.NASUpstream == "" {
		return errors.New("NAS upstream is required")
	}
	if cfg.NASMountArchive != "" && !filepath.IsAbs(cfg.NASMountArchive) {
		return errors.New("NAS mount archive path must be absolute")
	}
	return nil
}

func (app *panel) nasEnabled(ctx context.Context, key string, fallback bool) (bool, error) {
	item, err := one(ctx, app.database, "SELECT value FROM state WHERE key=?", key)
	if errors.Is(err, sql.ErrNoRows) {
		return fallback, nil
	}
	if err != nil {
		return false, err
	}
	return item.text("value") == "1", nil
}

func (app *panel) routesNAS() {
	app.route("GET /api/nas", true, app.nasStatus)
	app.route("PUT /api/nas", true, app.nasChange)
	// Only Caddy possesses the gate key. OpenList still performs its own login.
	app.route("GET /api/nas/gate", false, app.nasGate)
	app.route("POST /api/nas/mount-setup", true, app.nasMountSetup)
}

func (app *panel) nasGate(w http.ResponseWriter, r *http.Request) (any, error) {
	if app.config.NASDomain == "" || len(app.config.NASGateKey) < 32 || !same(r.Header.Get("X-TreeRoot-NAS-Gate"), app.config.NASGateKey) || !strings.EqualFold(r.Host, app.config.NASDomain) {
		return nil, failure(403, "访问被拒绝")
	}
	ctx, cancel := context.WithTimeout(r.Context(), time.Second)
	defer cancel()
	enabled, err := app.nasEnabled(ctx, nasWebState, app.config.NASEnabled)
	if err != nil {
		return nil, err
	}
	if !enabled {
		return nil, failure(503, "NAS 公网访问已关闭")
	}
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusNoContent)
	return nil, nil
}

func (app *panel) nasStatus(_ http.ResponseWriter, r *http.Request) (any, error) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()
	enabled, err := app.nasEnabled(ctx, nasWebState, app.config.NASEnabled)
	if err != nil {
		return nil, err
	}
	smb, err := app.nasEnabled(ctx, nasSMBState, app.config.NASSMBEnabled)
	if err != nil {
		return nil, err
	}
	result := row{"configured": app.config.NASDomain != "", "domain": app.config.NASDomain, "web_enabled": enabled, "smb_enabled": smb, "web_online": false, "smb_online": false, "checked_at": unixNow(), "mount_url": "smb://127.0.0.1:1445/NAS", "mount_bundle": false}
	if app.config.NASDomain == "" {
		return result, nil
	}
	result["url"] = "https://" + app.config.NASDomain
	started := time.Now()
	client := http.Client{Timeout: 900 * time.Millisecond, Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	req, _ := http.NewRequestWithContext(ctx, "GET", "http://"+app.config.NASUpstream+"/ping", nil)
	if response, e := client.Do(req); e == nil {
		body, _ := io.ReadAll(io.LimitReader(response.Body, 16))
		response.Body.Close()
		result["web_online"] = response.StatusCode == 200 && string(body) == "pong"
		result["latency_ms"] = time.Since(started).Milliseconds()
	}
	if app.config.NASSMBUpstream != "" {
		if c, e := net.DialTimeout("tcp", app.config.NASSMBUpstream, 700*time.Millisecond); e == nil {
			result["smb_online"] = true
			c.Close()
		}
	}
	if f, e := os.Stat(app.config.NASMountArchive); e == nil && !f.IsDir() {
		result["mount_bundle"] = true
	}
	return result, nil
}

func (app *panel) nasChange(w http.ResponseWriter, r *http.Request) (any, error) {
	if app.config.NASDomain == "" {
		return nil, failure(503, "NAS 尚未部署")
	}
	var body struct {
		Web *bool `json:"web_enabled"`
		SMB *bool `json:"smb_enabled"`
	}
	r.Body = http.MaxBytesReader(w, r.Body, 2048)
	if err := decode(r, &body); err != nil {
		return nil, err
	}
	if body.Web == nil && body.SMB == nil {
		return nil, failure(422, "请选择开关状态")
	}
	err := app.write(r.Context(), func(tx *sql.Tx) error {
		for _, change := range []struct {
			key   string
			value *bool
		}{{nasWebState, body.Web}, {nasSMBState, body.SMB}} {
			if change.value != nil {
				value := "0"
				if *change.value {
					value = "1"
				}
				if err := state(tx, change.key, value); err != nil {
					return err
				}
			}
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	if body.SMB != nil && !*body.SMB {
		app.closeNASMountConnections()
	}
	return row{"ok": true}, nil
}

func (app *panel) nasMountSetup(w http.ResponseWriter, r *http.Request) (any, error) {
	enabled, err := app.nasEnabled(r.Context(), nasSMBState, app.config.NASSMBEnabled)
	if err != nil {
		return nil, err
	}
	if !enabled {
		return nil, failure(409, "远程 SMB 已关闭")
	}
	if app.config.NASMountArchive == "" {
		return nil, failure(503, "Mac 连接包尚未部署")
	}
	file, err := os.Open(app.config.NASMountArchive)
	if err != nil {
		return nil, failure(503, "Mac 连接包不可用")
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || info.IsDir() || info.Size() > 1<<20 {
		return nil, failure(503, "Mac 连接包无效")
	}
	w.Header().Set("Content-Type", "application/zip")
	w.Header().Set("Content-Disposition", `attachment; filename="TreeRoot-NAS-Mac.zip"`)
	w.Header().Set("Cache-Control", "no-store")
	_, err = io.Copy(w, file)
	return nil, err
}

func (app *panel) closeNASMountConnections() {
	app.nasMountMu.Lock()
	defer app.nasMountMu.Unlock()
	for c := range app.nasMountConnections {
		c.Close()
	}
}

// SSH clients may forward only to this loopback bridge, never directly to SMB.
// Disabling the switch closes established channels as well as refusing new ones.
func (app *panel) startNASMount(ctx context.Context) (net.Listener, error) {
	if !loopback(app.config.NASSMBListen) || !loopback(app.config.NASSMBUpstream) {
		return nil, fmt.Errorf("invalid NAS SMB bridge")
	}
	listener, err := net.Listen("tcp", app.config.NASSMBListen)
	if err != nil {
		return nil, err
	}
	go func() { <-ctx.Done(); listener.Close(); app.closeNASMountConnections() }()
	go func() {
		for {
			client, e := listener.Accept()
			if e != nil {
				return
			}
			go func() {
				defer client.Close()
				check, cancel := context.WithTimeout(ctx, time.Second)
				enabled, e := app.nasEnabled(check, nasSMBState, app.config.NASSMBEnabled)
				cancel()
				if e != nil || !enabled {
					return
				}
				upstream, e := net.DialTimeout("tcp", app.config.NASSMBUpstream, 3*time.Second)
				if e != nil {
					return
				}
				defer upstream.Close()
				app.nasMountMu.Lock()
				// Serialize admission against closing active connections on disable.
				check, cancel = context.WithTimeout(ctx, time.Second)
				enabled, e = app.nasEnabled(check, nasSMBState, app.config.NASSMBEnabled)
				cancel()
				if e != nil || !enabled {
					app.nasMountMu.Unlock()
					return
				}
				if app.nasMountConnections == nil {
					app.nasMountConnections = map[net.Conn]struct{}{}
				}
				app.nasMountConnections[client] = struct{}{}
				app.nasMountConnections[upstream] = struct{}{}
				app.nasMountMu.Unlock()
				defer func() {
					app.nasMountMu.Lock()
					delete(app.nasMountConnections, client)
					delete(app.nasMountConnections, upstream)
					app.nasMountMu.Unlock()
				}()
				done := make(chan struct{})
				go func() { io.Copy(upstream, client); upstream.Close(); close(done) }()
				io.Copy(client, upstream)
				client.Close()
				<-done
			}()
		}
	}()
	return listener, nil
}
