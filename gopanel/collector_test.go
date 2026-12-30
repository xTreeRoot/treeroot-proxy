package main

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestAccessLocalTimeAndCursor(t *testing.T) {
	app, _ := homeFixture(t)
	app.config.AccessLog = filepath.Join(app.config.DataDir, "access.log")
	line := "2026/12/30 09:56:33.123456 from 127.0.0.1:8080 accepted tcp:example.test:443 [websocket-in -> direct] email: test@example.test\n"
	if err := os.WriteFile(app.config.AccessLog, []byte(line), 0600); err != nil {
		t.Fatal(err)
	}
	for range 2 {
		if err := app.collectAccess(context.Background()); err != nil {
			t.Fatal(err)
		}
	}
	var ts, last, connections, count int64
	if err := app.database.QueryRow("SELECT COUNT(*),MAX(ts) FROM events").Scan(&count, &ts); err != nil {
		t.Fatal(err)
	}
	if err := app.database.QueryRow("SELECT connections,last_seen FROM domains WHERE user_id=1 AND domain='example.test'").Scan(&connections, &last); err != nil {
		t.Fatal(err)
	}
	want := time.Date(2026, 12, 30, 9, 56, 33, 0, time.Local).Unix()
	if count != 1 || connections != 1 || last != want || ts != want {
		t.Fatalf("events=%d connections=%d last=%d ts=%d want=%d", count, connections, last, ts, want)
	}
}
