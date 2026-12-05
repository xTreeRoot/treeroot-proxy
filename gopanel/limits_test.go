package main

import (
	"context"
	"database/sql"
	"errors"
	"io"
	"net"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestSharedQuotaCommitsBeforeGrant(t *testing.T) {
	db, err := sql.Open("sqlite", filepath.Join(t.TempDir(), "quota.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	if _, err := db.Exec(`CREATE TABLE limit_usage(user_id INTEGER PRIMARY KEY,total_bytes INTEGER);
		CREATE TABLE limit_daily(user_id INTEGER,day TEXT,bytes INTEGER,PRIMARY KEY(user_id,day));`); err != nil {
		t.Fatal(err)
	}
	app := &panel{queue: make(chan writeJob, 64)}
	done := make(chan struct{})
	go app.runWriter(db, done)
	defer func() { close(app.queue); <-done }()
	gate := &gateway{app: app, ready: time.Now()}
	entry := &account{current: row{"enabled": int64(1), "total_bytes": int64(100)}, usage: usage{id: 1, day: shanghaiDay()}}
	ctx := context.Background()
	var granted atomic.Int64
	var writers sync.WaitGroup
	for range 8 {
		writers.Go(func() {
			for {
				bytes, err := gate.take(ctx, entry, 17, false)
				if errors.Is(err, quotaExceeded) {
					return
				}
				if err != nil {
					t.Error(err)
					return
				}
				granted.Add(int64(bytes))
			}
		})
	}
	writers.Wait()
	var persisted int64
	if err := db.QueryRow("SELECT total_bytes FROM limit_usage WHERE user_id=1").Scan(&persisted); err != nil {
		t.Fatal(err)
	}
	if persisted != 100 || granted.Load() != 100 {
		t.Fatalf("persisted=%d granted=%d", persisted, granted.Load())
	}
	if _, err := db.Exec("DROP TABLE limit_usage"); err != nil {
		t.Fatal(err)
	}
	entry.current["total_bytes"] = int64(200)
	if bytes, err := gate.take(ctx, entry, 10, false); err == nil || bytes != 0 || entry.usage.total != 100 {
		t.Fatalf("failed persistence granted traffic: bytes=%d usage=%d err=%v", bytes, entry.usage.total, err)
	}
}

func TestDailyQuotaRolloverKeepsTotalAndRejectsPartialDatagrams(t *testing.T) {
	db, err := sql.Open("sqlite", filepath.Join(t.TempDir(), "quota.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	db.Exec(`CREATE TABLE limit_usage(user_id INTEGER PRIMARY KEY,total_bytes INTEGER);CREATE TABLE limit_daily(user_id INTEGER,day TEXT,bytes INTEGER,PRIMARY KEY(user_id,day));`)
	app := &panel{queue: make(chan writeJob, 64)}
	done := make(chan struct{})
	go app.runWriter(db, done)
	defer func() { close(app.queue); <-done }()
	gate := &gateway{app: app, ready: time.Now()}
	entry := &account{current: row{"enabled": int64(1), "daily_bytes": int64(100)}, usage: usage{id: 1, day: "2000-01-01", total: 42, daily: 20}}
	if count, err := gate.take(context.Background(), entry, 80, false); err != nil || count != 80 {
		t.Fatal(count, err)
	}
	if entry.usage.total != 122 || entry.usage.daily != 80 {
		t.Fatal(entry.usage)
	}
	if count, err := gate.take(context.Background(), entry, 30, true); !errors.Is(err, quotaExceeded) || count != 0 {
		t.Fatal("part of a datagram was granted", count, err)
	}
	var previous, current int64
	db.QueryRow("SELECT bytes FROM limit_daily WHERE day='2000-01-01'").Scan(&previous)
	db.QueryRow("SELECT bytes FROM limit_daily WHERE day=?", shanghaiDay()).Scan(&current)
	if previous != 20 || current != 80 {
		t.Fatal(previous, current)
	}
}

func TestSharedBandwidthAndStaleAuthorization(t *testing.T) {
	gate := &gateway{ready: time.Now()}
	entry := &account{current: row{"enabled": int64(1), "speed_bps": int64(128000)}, usage: usage{id: 1, day: shanghaiDay()}}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	var workers sync.WaitGroup
	started := time.Now()
	for range 2 {
		workers.Go(func() {
			for remaining := 8000; remaining > 0; {
				count, err := gate.take(ctx, entry, remaining, false)
				if err != nil {
					t.Error(err)
					return
				}
				remaining -= count
			}
		})
	}
	workers.Wait()
	if time.Since(started) < 850*time.Millisecond {
		t.Fatal("connections bypassed shared bandwidth")
	}
	entry.current["speed_bps"] = int64(0)
	if count, err := gate.take(ctx, entry, 100000, false); err != nil || count != 100000 {
		t.Fatal(count, err)
	}
	gate.ready = time.Now().Add(-6 * time.Second)
	if count, err := gate.take(ctx, entry, 1, false); !errors.Is(err, quotaExceeded) || count != 0 {
		t.Fatal("stale state granted traffic", count, err)
	}
}

func TestSOCKSAuthenticationAndPrivateTargetsFailClosed(t *testing.T) {
	for _, password := range []string{"invalid", "fixture-key"} {
		t.Run(password, func(t *testing.T) {
			client, server := net.Pipe()
			defer client.Close()
			client.SetDeadline(time.Now().Add(2 * time.Second))
			entry := &account{current: row{"enabled": int64(1), "client_uuid": "fixture-key"}, usage: usage{id: 1, day: shanghaiDay()}, connections: map[net.Conn]context.CancelFunc{}}
			gate := &gateway{ctx: context.Background(), ready: time.Now(), accounts: map[string]*account{"fixture": entry}}
			go gate.handle(server)
			client.Write([]byte{5, 1, 2})
			response := make([]byte, 2)
			if _, err := io.ReadFull(client, response); err != nil {
				t.Fatal(err)
			}
			if response[1] != 2 {
				t.Fatal(response)
			}
			client.Write(append(append([]byte{1, 7}, []byte("fixture")...), append([]byte{byte(len(password))}, []byte(password)...)...))
			if _, err := io.ReadFull(client, response); err != nil {
				t.Fatal(err)
			}
			if password == "invalid" {
				if response[1] != 1 {
					t.Fatal("invalid credential accepted")
				}
				return
			}
			if response[1] != 0 {
				t.Fatal(response)
			}
			client.Write([]byte{5, 1, 0, 1, 127, 0, 0, 1, 1, 187})
			response = make([]byte, 10)
			if _, err := io.ReadFull(client, response); err != nil {
				t.Fatal(err)
			}
			if response[1] != 4 || entry.usage.total != 0 {
				t.Fatal("private target accepted or charged", response, entry.usage)
			}
		})
	}
}
