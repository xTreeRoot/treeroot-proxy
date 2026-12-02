-- Current production table definitions only; no production records.
CREATE TABLE admin(id INTEGER PRIMARY KEY CHECK(id=1), username TEXT NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE audit(id INTEGER PRIMARY KEY,ts INTEGER NOT NULL,action TEXT NOT NULL,user_id INTEGER);
CREATE TABLE counters(name TEXT PRIMARY KEY, run TEXT NOT NULL, value INTEGER NOT NULL);
CREATE TABLE domains(user_id INTEGER NOT NULL REFERENCES users(id), domain TEXT NOT NULL,
          connections INTEGER NOT NULL, last_seen INTEGER NOT NULL, PRIMARY KEY(user_id,domain));
CREATE TABLE egress_blacklist(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                host TEXT NOT NULL UNIQUE,
                enabled INTEGER NOT NULL DEFAULT 1,
                created INTEGER NOT NULL,
                updated INTEGER NOT NULL);
CREATE TABLE egress_devices(
              id TEXT PRIMARY KEY,name TEXT NOT NULL,port INTEGER NOT NULL UNIQUE,
              enabled INTEGER NOT NULL DEFAULT 1,created INTEGER NOT NULL,
              browser TEXT NOT NULL,access_code TEXT NOT NULL,proxy_password TEXT NOT NULL,
              pair_hash TEXT,pair_expires INTEGER,public_key TEXT,agent_hash TEXT,
              last_seen INTEGER,last_ip TEXT,last_test INTEGER, deleted INTEGER NOT NULL DEFAULT 0, driver_version TEXT);
CREATE TABLE egress_events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,event_key TEXT NOT NULL,
              device_id TEXT NOT NULL REFERENCES egress_devices(id),ts INTEGER NOT NULL,
              kind TEXT NOT NULL,action TEXT NOT NULL,outcome TEXT NOT NULL,
              domain TEXT NOT NULL DEFAULT '',port INTEGER,method TEXT NOT NULL DEFAULT '',
              upload INTEGER NOT NULL DEFAULT 0,download INTEGER NOT NULL DEFAULT 0,
              duration_ms INTEGER NOT NULL DEFAULT 0,exit_ip TEXT NOT NULL DEFAULT '',
              detail TEXT NOT NULL DEFAULT '',UNIQUE(device_id,event_key));
CREATE TABLE egress_totals(
                device_id TEXT PRIMARY KEY REFERENCES egress_devices(id),
                upload INTEGER NOT NULL,download INTEGER NOT NULL,connections INTEGER NOT NULL,
                last_event_id INTEGER NOT NULL,since INTEGER NOT NULL);
CREATE TABLE events(id INTEGER PRIMARY KEY, ts INTEGER NOT NULL,
          user_id INTEGER NOT NULL REFERENCES users(id), domain TEXT NOT NULL, port INTEGER NOT NULL, network TEXT NOT NULL);
CREATE TABLE home_audit(id INTEGER PRIMARY KEY,gateway_id TEXT NOT NULL,ts INTEGER NOT NULL,action TEXT NOT NULL,detail TEXT NOT NULL);
CREATE TABLE home_boots(gateway_id TEXT NOT NULL REFERENCES home_gateways(id),boot TEXT NOT NULL,sequence INTEGER NOT NULL,PRIMARY KEY(gateway_id,boot));
CREATE TABLE home_configs(gateway_id TEXT NOT NULL REFERENCES home_gateways(id),revision INTEGER NOT NULL,body TEXT NOT NULL,created INTEGER NOT NULL,PRIMARY KEY(gateway_id,revision));
CREATE TABLE home_devices(gateway_id TEXT NOT NULL REFERENCES home_gateways(id),mac TEXT NOT NULL,body TEXT NOT NULL,last_seen INTEGER NOT NULL,upload INTEGER NOT NULL,download INTEGER NOT NULL,PRIMARY KEY(gateway_id,mac));
CREATE TABLE home_events(gateway_id TEXT NOT NULL REFERENCES home_gateways(id),event_id TEXT NOT NULL,ts INTEGER NOT NULL,mac TEXT NOT NULL,target TEXT NOT NULL,rule_id TEXT NOT NULL,action TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(gateway_id,event_id));
CREATE TABLE home_gateways(
 id TEXT PRIMARY KEY,name TEXT NOT NULL,created INTEGER NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,
 agent_hash TEXT NOT NULL DEFAULT '',pair_hash TEXT NOT NULL DEFAULT '',pair_expires INTEGER NOT NULL DEFAULT 0,
 last_seen INTEGER NOT NULL DEFAULT 0,version TEXT NOT NULL DEFAULT '',applied INTEGER NOT NULL DEFAULT 0,
 error TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT '{}',capabilities TEXT NOT NULL DEFAULT '{}',revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE home_proxy_users(gateway_id TEXT PRIMARY KEY REFERENCES home_gateways(id),user_id INTEGER NOT NULL UNIQUE REFERENCES users(id));
CREATE TABLE home_tasks(id TEXT PRIMARY KEY,gateway_id TEXT NOT NULL REFERENCES home_gateways(id),kind TEXT NOT NULL,created INTEGER NOT NULL,expires INTEGER NOT NULL,state TEXT NOT NULL,payload TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',finished INTEGER NOT NULL DEFAULT 0);
CREATE TABLE home_traffic_checkpoints(gateway_id TEXT NOT NULL,generation TEXT NOT NULL,route TEXT NOT NULL,upload INTEGER NOT NULL,download INTEGER NOT NULL,boot TEXT NOT NULL,monotonic INTEGER NOT NULL,sampled INTEGER NOT NULL,PRIMARY KEY(gateway_id,generation,route));
CREATE TABLE home_traffic_minutes(gateway_id TEXT NOT NULL,route TEXT NOT NULL,bucket INTEGER NOT NULL,upload INTEGER NOT NULL,download INTEGER NOT NULL,PRIMARY KEY(gateway_id,route,bucket));
CREATE TABLE home_traffic_totals(gateway_id TEXT NOT NULL,route TEXT NOT NULL,upload INTEGER NOT NULL,download INTEGER NOT NULL,started INTEGER NOT NULL,last_seen INTEGER NOT NULL,speed_upload REAL,speed_download REAL,PRIMARY KEY(gateway_id,route));
CREATE TABLE limit_daily(
          user_id INTEGER NOT NULL REFERENCES users(id),day TEXT NOT NULL,bytes INTEGER NOT NULL,
          PRIMARY KEY(user_id,day));
CREATE TABLE limit_usage(
          user_id INTEGER PRIMARY KEY REFERENCES users(id),total_bytes INTEGER NOT NULL);
CREATE TABLE login_attempts(ip TEXT NOT NULL, ts INTEGER NOT NULL);
CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE traffic(ts INTEGER NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
          upload INTEGER NOT NULL, download INTEGER NOT NULL, PRIMARY KEY(ts,user_id));
CREATE TABLE user_archives(
            user_id INTEGER PRIMARY KEY REFERENCES users(id),deleted_at INTEGER NOT NULL);
CREATE TABLE user_limits(
          user_id INTEGER PRIMARY KEY REFERENCES users(id),total_bytes INTEGER NOT NULL DEFAULT 0,
          daily_bytes INTEGER NOT NULL DEFAULT 0,speed_bps INTEGER NOT NULL DEFAULT 0,updated INTEGER NOT NULL);
CREATE TABLE users(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, client_uuid TEXT NOT NULL UNIQUE,
          email TEXT NOT NULL UNIQUE, token TEXT NOT NULL UNIQUE, enabled INTEGER NOT NULL DEFAULT 1,
          created INTEGER NOT NULL, upload INTEGER NOT NULL DEFAULT 0, download INTEGER NOT NULL DEFAULT 0);
CREATE INDEX egress_events_device_id ON egress_events(device_id,id DESC);
CREATE INDEX egress_events_device_time ON egress_events(device_id,ts);
CREATE INDEX egress_events_time ON egress_events(ts);
CREATE INDEX egress_request_cursor ON egress_events(device_id,id) WHERE kind='request';
CREATE INDEX events_time ON events(ts DESC);
CREATE INDEX events_user_time ON events(user_id,ts DESC);
CREATE INDEX home_events_time ON home_events(gateway_id,ts DESC);
CREATE INDEX home_tasks_pending ON home_tasks(gateway_id,state,expires);
CREATE INDEX login_attempts_ip_time ON login_attempts(ip,ts);
CREATE INDEX traffic_user_time ON traffic(user_id,ts);
