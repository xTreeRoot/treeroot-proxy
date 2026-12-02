"""Current connector protocol and accounting through the real Go HTTP server."""
import base64
import io
import json
import os
import time
import unittest
import uuid
import zipfile
from connector_version import CONNECTOR_VERSION
from fixture_db import database
from http_fixture import Client
import test_app


@unittest.skipUnless(os.environ.get('TREEROOT_GO_PANEL_BIN'), 'set TREEROOT_GO_PANEL_BIN')
class EgressTests(unittest.TestCase):
    setUp = test_app.PanelTests.setUp

    def create(self):
        response = self.client.post('/api/egress', headers=self.headers, json={'name': 'Fixture Mac'})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def pair(self, device):
        path = '/api/egress/' + device['id']
        response = self.client.post(path + '/setup', headers=self.headers, json={})
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            setup = json.loads(archive.read('setup.json'))
            self.assertEqual(setup['driver_version'], CONNECTOR_VERSION)
        blob = b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + b'a' * 32
        body = {'token': setup['token'], 'public_key': 'ssh-ed25519 ' + base64.b64encode(blob).decode()}
        response = self.client.post(path + '/pair', json=body)
        self.assertEqual(response.status_code, 200)
        return body, {'Authorization': 'Bearer ' + response.json()['agent_token']}

    def heartbeat(self, records=None, sampled=10, upload=0, download=0, run='a' * 32):
        return {'records': records or [], 'driver_version': CONNECTOR_VERSION,
                'traffic': {'run_id': run, 'sampled_at': sampled, 'upload': upload, 'download': download}}

    def record(self, **values):
        return {'event_key': uuid.uuid4().hex, 'ts': int(time.time()), 'domain': 'example.org',
                'port': 443, 'method': 'CONNECT', 'outcome': 'success',
                'upload': 123, 'download': 456, 'duration_ms': 789, **values}

    def test_current_protocol_is_required_and_disable_revokes_access(self):
        self.assertEqual(self.client.get('/api/egress/version').json(), {'version': CONNECTOR_VERSION})
        self.assertEqual(Client(self.server.address).get('/api/egress/version').status_code, 401)
        device = self.create()
        pair, agent = self.pair(device)
        path = '/api/egress/' + device['id']
        self.assertEqual(self.client.post(path + '/pair', json=pair).status_code, 403)
        valid = self.heartbeat()
        self.assertEqual(self.client.post(path + '/heartbeat', json=valid).status_code, 403)
        for invalid in ({}, {'records': []}, valid | {'driver_version': 'v2026.10.01.1'}, valid | {'traffic': None}):
            self.assertEqual(self.client.post(path + '/heartbeat', headers=agent, json=invalid).status_code, 422)
        self.assertEqual(self.client.post(path + '/heartbeat', headers=agent, json=valid).status_code, 200)
        self.assertTrue(self.client.get('/api/egress').json()[0]['online'])
        self.client.patch(path, headers=self.headers, json={'enabled': False})
        self.assertEqual(self.client.post(path + '/heartbeat', headers=agent, json=valid).status_code, 403)

    def test_records_retry_deduplicate_and_credentials_are_device_specific(self):
        first, second = self.create(), self.create()
        _, agent = self.pair(first)
        record = self.record()
        path = '/api/egress/' + first['id'] + '/heartbeat'
        for _ in range(2):
            response = self.client.post(path, headers=agent, json=self.heartbeat([record]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['accepted'], [record['event_key']])
        other = '/api/egress/' + second['id'] + '/heartbeat'
        self.assertEqual(self.client.post(other, headers=agent, json=self.heartbeat([record])).status_code, 403)
        self.assertEqual(self.client.post(path, headers=agent, json=self.heartbeat([record | {'upload': -1}])).status_code, 422)
        result = self.client.get('/api/egress/records', params={'kind': 'request'}).json()
        self.assertEqual(result['total'], 1)
        self.assertEqual((result['items'][0]['upload'], result['items'][0]['download']), (123, 456))
        totals = self.client.get('/api/egress/overview').json()
        self.assertEqual((totals['upload'], totals['download'], totals['connections']), (123, 456, 1))
        for secret in ('access_code', 'proxy_password', 'agent_hash', 'pair_hash', 'public_key', 'port'):
            self.assertNotIn(secret, first)

    def test_totals_survive_detail_retention_restart_and_device_deletion(self):
        device = self.create()
        _, agent = self.pair(device)
        path = '/api/egress/' + device['id']
        self.client.post(path + '/heartbeat', headers=agent, json=self.heartbeat([self.record()]))
        with database(self.server.database) as db:
            db.execute("DELETE FROM egress_events WHERE kind='request'")
        self.server.restart()
        self.client.address = self.server.address
        self.assertEqual(self.client.get('/api/egress/overview').json()['total_download'], 456)
        self.assertEqual(self.client.request('DELETE', path, headers=self.headers, json={}).status_code, 200)
        summary = self.client.get('/api/egress/overview').json()
        self.assertEqual((summary['total_upload'], summary['total_download'], summary['connections']), (123, 456, 0))
        with database(self.server.database) as db:
            self.assertEqual(db.execute('SELECT connections FROM egress_totals').fetchone()[0], 1)
        self.assertEqual(self.client.get('/api/egress').json(), [])
        self.assertEqual(self.client.post(path + '/restore', headers=self.headers, json={}).status_code, 200)
        restored = self.client.get('/api/egress').json()[0]
        self.assertFalse(restored['enabled'])
        self.assertFalse(restored['paired'])

    def test_live_rates_use_process_deltas_and_reset_after_restart(self):
        device = self.create()
        _, agent = self.pair(device)
        path = '/api/egress/' + device['id'] + '/heartbeat'
        self.client.post(path, headers=agent, json=self.heartbeat(sampled=10, upload=100, download=200))
        self.client.post(path, headers=agent, json=self.heartbeat(sampled=15, upload=150, download=350))
        rates = self.client.get('/api/egress/rates').json()
        self.assertEqual((rates['speed_upload'], rates['speed_download']), (10, 30))
        self.client.post(path, headers=agent, json=self.heartbeat(sampled=1, run='b' * 32))
        self.assertIsNone(self.client.get('/api/egress/rates').json()['speed_upload'])

    def test_only_explicit_periods_are_accepted_and_daily_cards_stay_fixed(self):
        path = '/api/egress/overview'
        for invalid in ('', ' ', ' 24 ', '0', '25', '169'):
            self.assertEqual(self.client.get(path, params={'hours': invalid}).status_code, 422)
        self.assertEqual(self.client.get(path).json()['hours'], 24)
        self.assertEqual(len(self.client.get(path, params={'hours': 168}).json()['series']), 168)
        device = self.create()
        _, agent = self.pair(device)
        self.client.post('/api/egress/' + device['id'] + '/heartbeat', headers=agent,
                         json=self.heartbeat([self.record(ts=int(time.time()) - 2 * 86400)]))
        day = self.client.get(path, params={'hours': 24}).json()
        week = self.client.get(path, params={'hours': 168}).json()
        self.assertEqual((day['day_upload'], day['day_download']), (0, 0))
        self.assertEqual((week['day_upload'], week['day_download']), (0, 0))
        self.assertEqual(sum(point['download'] for point in day['series']), 0)
        self.assertEqual(sum(point['download'] for point in week['series']), 456)

    def test_blacklist_changes_reach_current_heartbeats(self):
        rule = self.client.post('/api/egress/blacklist', headers=self.headers, json={'host': ' Blocked.Example.com '})
        self.assertEqual(rule.status_code, 200)
        self.assertEqual(rule.json()['host'], 'blocked.example.com')
        self.assertEqual(self.client.post('/api/egress/blacklist', headers=self.headers, json={'host': 'blocked.example.com'}).status_code, 409)
        device = self.create()
        _, agent = self.pair(device)
        path = '/api/egress/' + device['id'] + '/heartbeat'
        self.assertIn('blocked.example.com', self.client.post(path, headers=agent, json=self.heartbeat()).json()['blacklist'])
        self.client.patch('/api/egress/blacklist/' + str(rule.json()['id']), headers=self.headers, json={'enabled': False})
        self.assertNotIn('blocked.example.com', self.client.post(path, headers=agent, json=self.heartbeat()).json()['blacklist'])
