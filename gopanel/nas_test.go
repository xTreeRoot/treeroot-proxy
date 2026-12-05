package main

import (
	"bytes"
	"context"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func nasFixture(t *testing.T) (*panel, func(string, string, any, bool) (int, map[string]any)) {
	app, request := homeFixture(t)
	if _, err := app.database.Exec("CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT)"); err != nil {
		t.Fatal(err)
	}
	app.config.NASDomain = "nas.example.test"
	app.config.NASGateKey = strings.Repeat("private-fixture-", 3)
	app.config.NASEnabled = true
	app.config.NASSMBEnabled = true
	app.config.NASUpstream = "127.0.0.1:1"
	app.routesNAS()
	return app, request
}

func TestNASGateAndPersistentSwitches(t *testing.T) {
	app, request := nasFixture(t)
	if status, _ := request("GET", "/api/nas", nil, false); status != 401 {
		t.Fatal(status)
	}
	if status, _ := request("PUT", "/api/nas", map[string]bool{"web_enabled": false}, false); status != 401 {
		t.Fatal(status)
	}
	gate := func(key, host string) int {
		r := httptest.NewRequest("GET", "/api/nas/gate", nil)
		r.Host = host
		r.Header.Set("X-TreeRoot-NAS-Gate", key)
		w := httptest.NewRecorder()
		app.mux.ServeHTTP(w, r)
		return w.Code
	}
	if gate("", app.config.NASDomain) != 403 || gate(app.config.NASGateKey, "proxy.example.test") != 403 {
		t.Fatal("gate accepted untrusted request")
	}
	if gate(app.config.NASGateKey, app.config.NASDomain) != 204 {
		t.Fatal("initial authorized gate")
	}
	if status, _ := request("PUT", "/api/nas", map[string]bool{"web_enabled": false}, true); status != 200 {
		t.Fatal(status)
	}
	if gate(app.config.NASGateKey, app.config.NASDomain) != 503 {
		t.Fatal("disabled public access passed")
	}
	var stored string
	if err := app.database.QueryRow("SELECT value FROM state WHERE key=?", nasWebState).Scan(&stored); err != nil || stored != "0" {
		t.Fatal(stored, err)
	}
	r := httptest.NewRequest("PUT", "/api/nas", bytes.NewBufferString(`{"web_enabled":true}`))
	r.AddCookie(&http.Cookie{Name: "__Host-treeroot", Value: "session"})
	w := httptest.NewRecorder()
	app.mux.ServeHTTP(w, r)
	if w.Code != 403 {
		t.Fatal("missing CSRF accepted", w.Code)
	}
}

func TestNASStatusAndProtectedMountDownload(t *testing.T) {
	app, request := nasFixture(t)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "pong") }))
	defer server.Close()
	app.config.NASUpstream = strings.TrimPrefix(server.URL, "http://")
	status, data := request("GET", "/api/nas", nil, true)
	if status != 200 || data["web_online"] != true {
		t.Fatal(status, data)
	}
	if _, ok := data["nas_gate_key"]; ok {
		t.Fatal("secret exposed")
	}
	p := filepath.Join(t.TempDir(), "client.zip")
	os.WriteFile(p, []byte("private-test-bundle"), 0600)
	app.config.NASMountArchive = p
	for _, authorized := range []bool{false, true} {
		r := httptest.NewRequest("POST", "/api/nas/mount-setup", strings.NewReader("{}"))
		if authorized {
			r.AddCookie(&http.Cookie{Name: "__Host-treeroot", Value: "session"})
			r.Header.Set("X-CSRF-Token", "csrf")
		}
		w := httptest.NewRecorder()
		app.mux.ServeHTTP(w, r)
		if !authorized && w.Code != 401 {
			t.Fatal(w.Code)
		}
		if authorized && (w.Code != 200 || w.Header().Get("Cache-Control") != "no-store" || w.Body.String() != "private-test-bundle") {
			t.Fatal(w.Code, w.Body.String())
		}
	}
	if status, _ := request("PUT", "/api/nas", map[string]bool{"smb_enabled": false}, true); status != 200 {
		t.Fatal(status)
	}
	if status, _ := request("POST", "/api/nas/mount-setup", nil, true); status != 409 {
		t.Fatal(status)
	}
}

func TestNASMountBridgeClosesExistingAndRefusesNewConnections(t *testing.T) {
	app, request := nasFixture(t)
	upstream, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer upstream.Close()
	go func() {
		for {
			c, e := upstream.Accept()
			if e != nil {
				return
			}
			go func() { defer c.Close(); io.Copy(c, c) }()
		}
	}()
	app.config.NASSMBListen = "127.0.0.1:0"
	app.config.NASSMBUpstream = upstream.Addr().String()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	bridge, err := app.startNASMount(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer bridge.Close()
	c, err := net.Dial("tcp", bridge.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	c.SetDeadline(time.Now().Add(2 * time.Second))
	c.Write([]byte("SMB-test"))
	b := make([]byte, 8)
	if _, err = io.ReadFull(c, b); err != nil || string(b) != "SMB-test" {
		t.Fatal(err, string(b))
	}
	if code, _ := request("PUT", "/api/nas", map[string]bool{"smb_enabled": false}, true); code != 200 {
		t.Fatal(code)
	}
	if _, err = c.Read(b); err == nil {
		t.Fatal("established SMB channel remained open")
	}
	other, err := net.Dial("tcp", bridge.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer other.Close()
	other.SetDeadline(time.Now().Add(time.Second))
	if n, err := other.Read(b); err == nil || n != 0 {
		t.Fatal("new disabled channel accepted")
	}
}

func TestNASRejectsNonLoopbackUpstreams(t *testing.T) {
	cfg := config{NASDomain: "nas.example.test", NASGateKey: strings.Repeat("x", 40), NASUpstream: "203.0.113.1:5244"}
	if validateNASConfig(cfg) == nil {
		t.Fatal("public upstream accepted")
	}
	cfg.NASUpstream = "127.0.0.1:19944"
	if err := validateNASConfig(cfg); err != nil {
		t.Fatal(err)
	}
}
