"""Current Go API contracts; no Python backend or cross-version reference server."""
import os
import tempfile
import time
import unittest
from fixture_db import database
from http_fixture import Client, GoServer


@unittest.skipUnless(os.environ.get('TREEROOT_GO_PANEL_BIN'), 'set TREEROOT_GO_PANEL_BIN')
class PanelTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = GoServer(folder.name, password='initial')
        self.addCleanup(self.server.close)
        self.client = Client(self.server.address)
        login = self.client.post('/api/login', json={'username': 'admin', 'password': 'initial'})
        self.assertEqual(login.status_code, 200)
        self.headers = {'x-csrf-token': login.json()['csrf']}

    def test_renaming_preserves_identity_and_does_not_call_xray(self):
        with database(self.server.database) as db:
            before = dict(db.execute('SELECT * FROM users WHERE id=1').fetchone())
        self.server.failure.touch()
        response = self.client.patch('/api/users/1', headers=self.headers, json={'name': "User'; --"})
        self.assertEqual(response.status_code, 200)
        with database(self.server.database) as db:
            self.assertEqual(dict(db.execute('SELECT * FROM users WHERE id=1').fetchone()), before | {'name': "User'; --"})

    def test_create_toggle_reset_and_failed_change_preserve_statistics(self):
        created = self.client.post('/api/users', headers=self.headers, json={'name': 'Fixture 2'})
        self.assertEqual(created.status_code, 200)
        user = created.json()
        uid = user['id']
        with database(self.server.database) as db:
            db.execute('UPDATE users SET upload=123,download=456 WHERE id=?', (uid,))
        self.assertEqual(self.client.patch(f'/api/users/{uid}', headers=self.headers, json={'enabled': False}).status_code, 200)
        public = '/sub/' + user['clash_url'].split('/sub/')[1]
        self.assertEqual(self.client.get(public).status_code, 404)
        self.assertEqual(self.client.patch(f'/api/users/{uid}', headers=self.headers, json={'enabled': True}).status_code, 200)
        reset = self.client.post(f'/api/users/{uid}/reset', headers=self.headers, json={})
        self.assertEqual(reset.status_code, 200)
        self.assertNotEqual(reset.json()['clash_url'], user['clash_url'])
        self.assertEqual((reset.json()['upload'], reset.json()['download']), (123, 456))
        self.server.failure.touch()
        self.assertEqual(self.client.patch(f'/api/users/{uid}', headers=self.headers, json={'enabled': False}).status_code, 503)
        current = self.client.get('/api/users').json()[-1]
        self.assertEqual(current['enabled'], 1)
        self.assertEqual(current['clash_url'], reset.json()['clash_url'])

    def test_only_current_subscription_and_assets_routes_are_served(self):
        clash = self.client.get('/sub/fixture-token/clash.yaml')
        self.assertEqual(clash.status_code, 200)
        self.assertEqual(clash.json()['proxies'][0]['server'], 'testserver')
        self.assertEqual(self.client.get('/sub/fixture-token/shadowrocket').status_code, 200)
        for path in ['/fixture-token/clash.yaml', '/fixture-token/shadowrocket',
                     '/assets/egress.js', '/assets/egress.css', '/sub/fixture-token/invalid']:
            self.assertEqual(self.client.get(path).status_code, 404)

    def seed_events(self):
        now = int(time.time())
        with database(self.server.database) as db:
            db.execute("INSERT INTO users(name,client_uuid,email,token,created) VALUES('Second','fixture-2','second@example.test','fixture-2',?)", (now,))
            db.executemany('INSERT INTO events(ts,user_id,domain,port,network) VALUES(?,?,?,?,?)',
                           [(now, 1 if i % 2 else 2, 'google.com' if i % 3 else 'example.org', 443, 'tcp') for i in range(137)])
            db.execute("INSERT INTO events(ts,user_id,domain,port,network) VALUES(?,1,'expired.test',443,'tcp')", (now - 8 * 86400,))


    def test_activity_paginates_all_records_with_stable_anchor(self):
        self.seed_events()
        first = self.client.get('/api/activity').json()
        self.assertEqual((first['total'], len(first['items']), first['pages']), (137, 25, 6))
        anchor = first['before_id']
        with database(self.server.database) as db:
            db.execute("INSERT INTO events(ts,user_id,domain,port,network) VALUES(?,1,'new.test',443,'tcp')", (int(time.time()),))
        seen = [r['id'] for r in first['items']]
        for page in range(2, 7):
            result = self.client.get('/api/activity', params={'page': page, 'before_id': anchor}).json()
            self.assertEqual(result['total'], 137)
            seen.extend(r['id'] for r in result['items'])
        self.assertEqual(len(seen), 137)
        self.assertEqual(len(set(seen)), 137)
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.assertEqual(self.client.get('/api/activity').json()['total'], 138)


    def test_activity_filters_empty_last_page_and_invalid_sizes(self):
        self.seed_events()
        filtered = self.client.get('/api/activity', params={'user_id': 1, 'search': 'google', 'page_size': 100}).json()
        self.assertGreater(filtered['total'], 0)
        self.assertTrue(all(r['user_id'] == 1 and r['domain'] == 'google.com' for r in filtered['items']))
        empty = self.client.get('/api/activity', params={'search': 'missing', 'page': 99}).json()
        self.assertEqual((empty['items'], empty['page'], empty['pages']), ([], 1, 1))
        last = self.client.get('/api/activity', params={'page': 99}).json()
        self.assertEqual((last['page'], len(last['items'])), (6, 12))
        for params in [{'page': 0}, {'page_size': 0}, {'page_size': 101}]:
            self.assertEqual(self.client.get('/api/activity', params=params).status_code, 422)


    def test_password_accepts_short_simple_unicode_and_long_values(self):
        current = 'initial'
        for password in ['a', '123', '密码! 空格', 'x' * 600]:
            response = self.client.post('/api/password', headers=self.headers, json={'current': current, 'password': password})
            self.assertEqual(response.status_code, 200)
            other = Client(self.server.address)
            try:
                self.assertEqual(other.post('/api/login', json={'username': 'admin', 'password': password}).status_code, 200)
            finally:
                other.close()
            current = password
        self.assertEqual(self.client.post('/api/password', headers=self.headers, json={'current': 'wrong', 'password': 'b'}).status_code, 400)


    def test_password_change_revokes_other_sessions_only(self):
        other = Client(self.server.address)
        self.addCleanup(other.close)
        other.post('/api/login', json={'username': 'admin', 'password': 'initial'})
        self.client.post('/api/password', headers=self.headers, json={'current': 'initial', 'password': 'a'})
        self.assertTrue(self.client.get('/api/me').json()['authenticated'])
        self.assertFalse(other.get('/api/me').json()['authenticated'])


    def test_authentication_and_local_chart_resource(self):
        anonymous = Client(self.server.address)
        self.addCleanup(anonymous.close)
        self.assertEqual(anonymous.get('/api/me').json(), {'authenticated': False})
        self.assertEqual(anonymous.get('/api/activity').status_code, 401)
        response = anonymous.get('/assets/echarts.min.js')
        self.assertEqual(response.status_code, 200)
        self.assertIn('javascript', response.headers['content-type'])
        self.assertEqual(anonymous.get('/assets/unknown').status_code, 404)


    def test_user_aggregate_and_daily_totals_are_accurate(self):
        self.seed_events()
        now = int(time.time())
        with database(self.server.database) as db:
            db.executemany('INSERT INTO domains VALUES(?,?,?,?)', [(1, 'a.test', 3, now), (1, 'b.test', 7, now), (2, 'c.test', 11, now)])
            db.executemany('INSERT INTO traffic VALUES(?,?,?,?)', [(now//60*60, 1, 100, 200), (now//60*60, 2, 300, 400)])
        users = self.client.get('/api/users').json()
        self.assertEqual([(u['domains'], u['connections']) for u in users], [(2, 10), (1, 11)])
        overview = self.client.get('/api/overview').json()
        self.assertEqual((overview['day_upload'], overview['day_download']), (400, 600))
        filtered = self.client.get('/api/overview?user_id=1').json()
        self.assertEqual((filtered['day_upload'], filtered['day_download']), (100, 200))


    def test_user_last_used_keeps_history_and_unused_users_are_null(self):
        self.seed_events()
        old = int(time.time()) - 40 * 86400
        with database(self.server.database) as db:
            db.executemany('INSERT INTO domains VALUES(?,?,?,?)',
                           [(1, 'older.test', 2, old - 60), (1, 'latest.test', 1, old)])
            identity = tuple(db.execute('SELECT client_uuid,token,upload,download FROM users WHERE id=1').fetchone())
        users = self.client.get('/api/users').json()
        self.assertEqual([u['last_used'] for u in users], [old, None])
        # Detail retention and renaming must not erase the last connection timestamp.
        with database(self.server.database) as db:
            db.execute('DELETE FROM events')
            db.execute("UPDATE users SET name='Renamed',enabled=0 WHERE id=1")
        self.assertEqual(self.client.get('/api/users').json()[0]['last_used'], old)
        with database(self.server.database) as db:
            self.assertEqual(tuple(db.execute('SELECT client_uuid,token,upload,download FROM users WHERE id=1').fetchone()), identity)


    def test_account_limits_save_validate_and_preserve_identity_statistics(self):
        with database(self.server.database) as db:
            db.execute('UPDATE users SET upload=123,download=456 WHERE id=1')
            identity = tuple(db.execute('SELECT * FROM users WHERE id=1').fetchone())
        settings = {'total_bytes': 500, 'daily_bytes': 1000, 'speed_bps': 8000000}
        self.assertEqual(self.client.patch('/api/users/1/limits', json=settings).status_code, 403)
        response = self.client.patch('/api/users/1/limits', headers=self.headers, json=settings)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual({key: data[key] for key in settings}, settings)
        self.assertEqual((data['total_used'], data['blocked'], data['ready']), (579, 'total', False))
        with database(self.server.database) as db:
            self.assertEqual(tuple(db.execute('SELECT * FROM users WHERE id=1').fetchone()), identity)
            db.execute("INSERT INTO state VALUES('limits_heartbeat',?)", (str(time.time() - 0.1),))
        self.assertTrue(self.client.get('/api/users/1/limits').json()['ready'])
        self.assertEqual(self.client.get('/api/users').json()[0]['limits']['blocked'], 'total')
        for body in [{'total_bytes': -1}, {'daily_bytes': 1.5}, {'speed_bps': '8'},
                     {'speed_bps': True}, {'total_bytes': 9007199254740992}]:
            self.assertEqual(self.client.patch('/api/users/1/limits', headers=self.headers, json=body).status_code, 422)
        self.assertEqual(self.client.patch('/api/users/999/limits', headers=self.headers, json={}).status_code, 404)
        self.assertEqual(self.client.get('/api/users/999/limits').status_code, 404)
        cleared = self.client.patch('/api/users/1/limits', headers=self.headers, json={}).json()
        self.assertIsNone(cleared['blocked'])
        self.assertEqual(cleared['total_bytes'] + cleared['daily_bytes'] + cleared['speed_bps'], 0)


    def test_trend_rejects_invalid_calendar_and_supports_leap_and_dst_days(self):
        for query in ['month=11', 'day=1', 'year=2026&day=1', 'year=2026&month=2&day=29',
                      'year=2026&month=13', 'year=2026&month=11&day=31', 'time_zone=Missing/Zone']:
            self.assertEqual(self.client.get('/api/overview?' + query).status_code, 422, query)
        leap = self.client.get('/api/overview?year=2024&month=2').json()
        self.assertEqual(len(leap['series']), 29)
        empty = self.client.get('/api/overview?year=2024&month=2&day=29').json()
        self.assertTrue(all(p['upload'] == p['download'] == 0 for p in empty['series']))
        for day, hours in [('2026&month=3&day=8', 23), ('2026&month=11&day=1', 25)]:
            result = self.client.get('/api/overview?year=' + day + '&time_zone=America/New_York').json()
            self.assertEqual(len(result['series']), hours)


    def test_write_csrf_protection_and_resource_cache_headers(self):
        for method, path, body in [('post', '/api/users', {'name': 'test'}),
                                   ('patch', '/api/users/1', {'name': 'test'}),
                                   ('post', '/api/users/1/reset', {}),
                                   ('post', '/api/password', {'current': 'initial', 'password': 'a'}),
                                   ('post', '/api/logout', {})]:
            self.assertEqual(getattr(self.client, method)(path, json=body).status_code, 403)
        self.assertEqual(self.client.get('/api/me').headers['cache-control'], 'no-store')
        self.assertIn('max-age', self.client.get('/assets/echarts.min.js').headers['cache-control'])
        self.assertEqual(self.client.get('/assets/unknown').headers['cache-control'], 'no-store')
