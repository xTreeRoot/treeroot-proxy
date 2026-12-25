package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const (
	monthlyTrafficKey       = "server_monthly_traffic"
	monthlyAllowance  int64 = 500_000_000_000
)

var billingZone = time.FixedZone("UTC+8", 8*60*60)

// The checkpoint and the total are committed together. NIC counters are
// cumulative since boot, independent of the panel and Xray processes.
type trafficCheckpoint struct {
	At     int64  `json:"at"`
	Boot   string `json:"boot"`
	Device string `json:"device"`
	RX     int64  `json:"rx"`
	TX     int64  `json:"tx"`
	Used   int64  `json:"used"`
}

func monthStart(at int64) int64 {
	t := time.Unix(at, 0).In(billingZone)
	return time.Date(t.Year(), t.Month(), 1, 0, 0, 0, 0, billingZone).Unix()
}

func networkSample(routes, devices, boot string) (trafficCheckpoint, error) {
	var name string
	for _, line := range strings.Split(routes, "\n") {
		f := strings.Fields(line)
		if len(f) > 7 && f[0] != "lo" && f[1] == "00000000" && f[7] == "00000000" {
			name = f[0]
			break
		}
	}
	for _, line := range strings.Split(devices, "\n") {
		device, values, ok := strings.Cut(line, ":")
		if !ok || boot == "" || name == "" || strings.TrimSpace(device) != name {
			continue
		}
		f := strings.Fields(values)
		if len(f) >= 9 {
			rx, errRX := strconv.ParseInt(f[0], 10, 64)
			tx, errTX := strconv.ParseInt(f[8], 10, 64)
			if errRX == nil && errTX == nil && rx >= 0 && tx >= 0 {
				return trafficCheckpoint{At: unixNow(), Boot: boot, Device: name, RX: rx, TX: tx}, nil
			}
		}
	}
	return trafficCheckpoint{}, errors.New("default network interface counters unavailable")
}

func (prev trafficCheckpoint) advance(next trafficCheckpoint) trafficCheckpoint {
	if prev.At == 0 || monthStart(next.At) != monthStart(prev.At) {
		// Never charge an interval spanning two calendar months in full.
		return next
	}
	next.Used = prev.Used
	if prev.Boot != next.Boot {
		next.Used += next.RX + next.TX
	} else if prev.Device == next.Device {
		next.Used += counterDelta(prev.RX, next.RX) + counterDelta(prev.TX, next.TX)
	}
	return next
}

func counterDelta(old, current int64) int64 {
	if current < old {
		return current
	}
	return current - old
}

func readTrafficCheckpoint(ctx context.Context, db querier) (trafficCheckpoint, error) {
	var cp trafficCheckpoint
	r, err := one(ctx, db, "SELECT value FROM state WHERE key=?", monthlyTrafficKey)
	if err != nil {
		return cp, err
	}
	err = json.Unmarshal([]byte(r.text("value")), &cp)
	return cp, err
}

func (app *panel) recordTraffic(ctx context.Context, sample trafficCheckpoint) error {
	return app.write(ctx, func(tx *sql.Tx) error {
		prev, err := readTrafficCheckpoint(ctx, tx)
		if errors.Is(err, sql.ErrNoRows) {
			// Optional first reading taken during a server cutover.
			data, readErr := os.ReadFile(filepath.Join(app.config.DataDir, "monthly-start.json"))
			if readErr == nil {
				if err := json.Unmarshal(data, &prev); err != nil {
					return err
				}
			} else if !errors.Is(readErr, os.ErrNotExist) {
				return readErr
			}
		} else if err != nil {
			return err
		}
		if sample.At <= prev.At {
			return nil
		}
		encoded, err := json.Marshal(prev.advance(sample))
		if err != nil {
			return err
		}
		return state(tx, monthlyTrafficKey, string(encoded))
	})
}

func (app *panel) collectTraffic(ctx context.Context) {
	for ctx.Err() == nil {
		sample, err := networkSample(readText("/proc/net/route"), readText("/proc/net/dev"), readText("/proc/sys/kernel/random/boot_id"))
		if err == nil {
			err = app.recordTraffic(ctx, sample)
		}
		if ctx.Err() != nil {
			return
		}
		logError("server monthly traffic", err)
		// Align samples to the wall clock, including midnight on the first.
		const step = 5 * time.Second
		select {
		case <-ctx.Done():
			return
		case <-time.After(time.Until(time.Now().Truncate(step).Add(step))):
		}
	}
}

func (app *panel) monthlyTraffic(ctx context.Context, now int64) row {
	cp, err := readTrafficCheckpoint(ctx, app.database)
	if err != nil || cp.At < monthStart(now) || cp.At > now || now-cp.At > 30 {
		return nil
	}
	return row{"total_bytes": monthlyAllowance, "used_bytes": cp.Used, "remaining_bytes": monthlyAllowance - cp.Used}
}
