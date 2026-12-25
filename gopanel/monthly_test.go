package main

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestNetworkSampleIgnoresLoopbackAndNonDefaultInterfaces(t *testing.T) {
	routes := "lo 00000000 0 0 0 0 0 00000000\nens17 00000000 01000000 0003 0 0 0 00000000"
	devs := "lo: 999 0 0 0 0 0 0 0 999\neth1: 888 0 0 0 0 0 0 0 888\n  ens17: 123 0 0 0 0 0 0 0 456 0"
	cp, err := networkSample(routes, devs, "run")
	if err != nil || cp.Device != "ens17" || cp.RX != 123 || cp.TX != 456 {
		t.Fatal(cp, err)
	}
	for _, invalid := range []string{"", "ens17: 100", "ens17: -2 0 0 0 0 0 0 0 34", "ens17: abc 0 0 0 0 0 0 0 0"} {
		if _, err := networkSample(routes, invalid, "run"); err == nil {
			t.Fatal("accepted invalid counters")
		}
	}
}

func TestMonthlyCalendarAndResets(t *testing.T) {
	for _, boundary := range []string{"2026-12-31T16:00:00Z", "2028-02-29T16:00:00Z", "2027-02-28T16:00:00Z", "2027-04-30T16:00:00Z"} {
		at, err := time.Parse(time.RFC3339, boundary)
		if err != nil {
			t.Fatal(err)
		}
		before := trafficCheckpoint{At: at.Unix() - 6, Boot: "a", Device: "ens17", RX: 120, TX: 100, Used: 501_000_000_000}
		last := before.advance(trafficCheckpoint{At: at.Unix() - 1, Boot: "a", Device: "ens17", RX: 150, TX: 130})
		if last.Used != before.Used+60 {
			t.Fatal(last)
		}
		first := last.advance(trafficCheckpoint{At: at.Unix(), Boot: "a", Device: "ens17", RX: 200, TX: 150})
		if first.Used != 0 || monthStart(first.At) != first.At {
			t.Fatal(boundary, first)
		}
		normal := first.advance(trafficCheckpoint{At: at.Unix() + 5, Boot: "a", Device: "ens17", RX: 205, TX: 170})
		if normal.Used != 25 {
			t.Fatal(normal)
		}
		reset := normal.advance(trafficCheckpoint{At: at.Unix() + 10, Boot: "a", Device: "ens17", RX: 3, TX: 175})
		if reset.Used != 33 {
			t.Fatal(reset)
		}
		reboot := reset.advance(trafficCheckpoint{At: at.Unix() + 15, Boot: "b", Device: "ens17", RX: 12, TX: 220})
		if reboot.Used != 265 {
			t.Fatal(reboot)
		}
	}
}

func TestMonthlyCheckpointAndResources(t *testing.T) {
	app, request := homeFixture(t)
	app.route("GET /api/resources", true, app.resourceInfo)
	if code, _ := request("GET", "/api/resources", nil, false); code != 401 {
		t.Fatal(code)
	}
	ctx := context.Background()
	now := unixNow()
	if app.monthlyTraffic(ctx, now) != nil {
		t.Fatal("missing sample must not imply 500 GB remaining")
	}
	cp := trafficCheckpoint{At: now - 1, Boot: "a", Device: "ens17", RX: 10, TX: 20, Used: 500_000_000_000}
	raw, _ := json.Marshal(cp)
	p := filepath.Join(app.config.DataDir, "monthly-start.json")
	if err := os.WriteFile(p, raw, 0600); err != nil {
		t.Fatal(err)
	}
	sample := trafficCheckpoint{At: now, Boot: "a", Device: "ens17", RX: 20, TX: 40}
	if err := app.recordTraffic(ctx, sample); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(p); err != nil {
		t.Fatal(err)
	}
	if err := app.recordTraffic(ctx, sample); err != nil {
		t.Fatal(err)
	}
	if err := app.recordTraffic(ctx, cp); err != nil {
		t.Fatal(err)
	}
	if app.monthlyTraffic(ctx, now+31) != nil {
		t.Fatal("stale reading")
	}
	code, data := request("GET", "/api/resources", nil, true)
	value, ok := data["monthly_traffic"].(map[string]any)
	if code != 200 || !ok || len(value) != 3 || value["total_bytes"] != 500e9 || value["used_bytes"] != 500e9+30 || value["remaining_bytes"] != -30.0 {
		t.Fatal(code, value)
	}
	sample.At += 5
	sample.RX += 100
	if err := app.recordTraffic(ctx, sample); err != nil {
		t.Fatal(err)
	}
	if got := app.monthlyTraffic(ctx, sample.At); got.number("remaining_bytes") != -130 {
		t.Fatal(got)
	}
}

func TestMonthlyColdStartExcludesOldCounter(t *testing.T) {
	app, _ := homeFixture(t)
	ctx := context.Background()
	s := trafficCheckpoint{At: unixNow(), Boot: "run", Device: "ens17", RX: 800_000_000_000, TX: 100_000_000_000}
	if err := app.recordTraffic(ctx, s); err != nil {
		t.Fatal(err)
	}
	if got := app.monthlyTraffic(ctx, s.At); got.number("remaining_bytes") != 500_000_000_000 {
		t.Fatal(got)
	}
}
