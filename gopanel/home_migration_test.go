package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func TestProductionCopyStartupPreservesCurrentDatabase(t *testing.T) {
	source := os.Getenv("TREEROOT_CURRENT_DATABASE_SOURCE")
	if source == "" {
		t.Skip("opt-in current production-copy startup")
	}
	cfg, e := readConfig(source)
	if e != nil {
		t.Fatal("source config unavailable")
	}
	live, e := openDB(cfg, "ro", 1)
	if e != nil {
		t.Fatal("read-only source unavailable")
	}
	defer live.Close()
	dir := t.TempDir()
	if e = os.Chmod(dir, 0700); e != nil {
		t.Fatal(e)
	}
	path := filepath.Join(dir, "panel.sqlite3")
	if _, e = live.Exec("VACUUM INTO ?", path); e != nil {
		t.Fatal("consistent copy failed")
	}
	if e = os.Chmod(path, 0600); e != nil {
		t.Fatal(e)
	}
	cfg.DataDir = dir
	db, e := openDB(cfg, "rw", 1)
	if e != nil {
		t.Fatal(e)
	}
	defer db.Close()
	snapshot := func() map[string][32]byte {
		result := map[string][32]byte{}
		for _, table := range []string{"users", "admin", "sessions", "user_archives", "domains", "traffic", "egress_devices", "egress_totals", "limit_usage", "limit_daily", "user_limits", "counters", "state", "home_gateways", "home_proxy_users", "home_configs", "home_traffic_totals"} {
			rows, e := query(context.Background(), db, "SELECT * FROM "+table+" ORDER BY rowid")
			if e != nil {
				t.Fatalf("cannot fingerprint %s", table)
			}
			raw, _ := json.Marshal(rows)
			result[table] = sha256.Sum256(raw)
		}
		return result
	}
	before := snapshot()
	for range 2 {
		if e = prepareDatabase(db); e != nil {
			t.Fatal("current database validation failed")
		}
		for table, hash := range snapshot() {
			if hash != before[table] {
				t.Fatalf("existing %s changed", table)
			}
		}
		var check string
		if e = db.QueryRow("PRAGMA integrity_check").Scan(&check); e != nil || check != "ok" {
			t.Fatal("copy integrity failed")
		}

	}
	t.Log(fmt.Sprintf("Current database validation repeated; %d existing table fingerprints unchanged; SQLite integrity ok", len(before)))
}
