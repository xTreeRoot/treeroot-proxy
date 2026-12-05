package main

import (
	"database/sql"
	"os"
	"path/filepath"
	"testing"
)

func TestCurrentDatabaseRequiredWithoutSchemaOrIdentityCreation(t *testing.T) {
	raw, err := os.ReadFile("../tests/fixtures/current-schema.sql")
	if err != nil {
		t.Fatal(err)
	}
	for _, obsolete := range []string{"DROP TABLE home_proxy_users", "ALTER TABLE egress_devices DROP COLUMN driver_version"} {
		t.Run(obsolete, func(t *testing.T) {
			db, err := sql.Open("sqlite", filepath.Join(t.TempDir(), "panel.sqlite3"))
			if err != nil {
				t.Fatal(err)
			}
			defer db.Close()
			if _, err = db.Exec(string(raw)); err != nil {
				t.Fatal(err)
			}
			for range 2 {
				if err = prepareDatabase(db); err != nil {
					t.Fatal(err)
				}
			}
			var users, admins int
			db.QueryRow("SELECT COUNT(*) FROM users").Scan(&users)
			db.QueryRow("SELECT COUNT(*) FROM admin").Scan(&admins)
			if users != 0 || admins != 0 {
				t.Fatal("startup created identities", users, admins)
			}
			if _, err = db.Exec(obsolete); err != nil {
				t.Fatal(err)
			}
			if err = prepareDatabase(db); err == nil {
				t.Fatal("outdated database accepted or automatically upgraded")
			}
		})
	}
}
