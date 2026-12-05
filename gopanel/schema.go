package main

import (
	"database/sql"
	"fmt"
)

// Startup requires the current database; deployment restores a verified backup.
// It never upgrades an earlier schema or creates production identities.
func requireCurrentSchema(db *sql.DB) error {
	for _, table := range []struct{ name, columns string }{
		{"admin", "id,username,password_hash"},
		{"audit", "id,ts,action,user_id"},
		{"counters", "name,run,value"},
		{"domains", "user_id,domain,connections,last_seen"},
		{"egress_blacklist", "id,host,enabled,created,updated"},
		{"egress_devices", "id,name,port,enabled,created,browser,access_code,proxy_password,pair_hash,pair_expires,public_key,agent_hash,last_seen,last_ip,last_test,deleted,driver_version"},
		{"egress_events", "id,event_key,device_id,ts,kind,action,outcome,domain,port,method,upload,download,duration_ms,exit_ip,detail"},
		{"egress_totals", "device_id,upload,download,connections,last_event_id,since"},
		{"events", "id,ts,user_id,domain,port,network"},
		{"home_audit", "id,gateway_id,ts,action,detail"},
		{"home_boots", "gateway_id,boot,sequence"},
		{"home_configs", "gateway_id,revision,body,created"},
		{"home_devices", "gateway_id,mac,body,last_seen,upload,download"},
		{"home_events", "gateway_id,event_id,ts,mac,target,rule_id,action,body"},
		{"home_gateways", "id,name,created,enabled,agent_hash,pair_hash,pair_expires,last_seen,version,applied,error,status,capabilities,revision"},
		{"home_proxy_users", "gateway_id,user_id"},
		{"home_tasks", "id,gateway_id,kind,created,expires,state,payload,detail,finished"},
		{"home_traffic_checkpoints", "gateway_id,generation,route,upload,download,boot,monotonic,sampled"},
		{"home_traffic_minutes", "gateway_id,route,bucket,upload,download"},
		{"home_traffic_totals", "gateway_id,route,upload,download,started,last_seen,speed_upload,speed_download"},
		{"limit_daily", "user_id,day,bytes"},
		{"limit_usage", "user_id,total_bytes"},
		{"login_attempts", "ip,ts"},
		{"sessions", "token_hash,csrf,expires"},
		{"state", "key,value"},
		{"traffic", "ts,user_id,upload,download"},
		{"user_archives", "user_id,deleted_at"},
		{"user_limits", "user_id,total_bytes,daily_bytes,speed_bps,updated"},
		{"users", "id,name,client_uuid,email,token,enabled,created,upload,download"},
	} {
		rows, err := db.Query("SELECT " + table.columns + " FROM " + table.name + " LIMIT 0")
		if err != nil {
			return fmt.Errorf("current database schema required for %s: %w", table.name, err)
		}
		rows.Close()
	}
	return nil
}
