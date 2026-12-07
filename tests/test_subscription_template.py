import json
import os
from pathlib import Path
import tempfile
import unittest

from http_fixture import Client, GoServer

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / 'tests/fixtures/ddys-request-hosts.json').read_text())


def domain_route(rules, host):
    for rule in rules:
        fields = rule.split(',')
        kind = fields[0]
        if kind == 'MATCH':
            return fields[-1]
        if kind == 'DOMAIN' and host == fields[1]:
            return fields[2]
        if kind == 'DOMAIN-SUFFIX' and (host == fields[1] or host.endswith('.' + fields[1])):
            return fields[2]
    return None


class SubscriptionTemplateTests(unittest.TestCase):
    def test_ddys_hosts_use_explicit_direct_rules_before_fallback(self):
        template = json.loads((ROOT / 'subscription-template.json').read_text())
        rules = template['rules']
        self.assertEqual(rules[:len(FIXTURE['rules'])], FIXTURE['rules'])
        self.assertEqual(len(rules), len(set(rules)))
        self.assertEqual(rules[-2:], ['GEOIP,CN,DIRECT', 'MATCH,美国自建'])
        for host in FIXTURE['hosts']:
            with self.subTest(host=host):
                self.assertEqual(domain_route(rules[:len(FIXTURE['rules'])], host), 'DIRECT')
        # Do not widen the shared browser-script CDN to every jsdelivr hostname,
        # and do not use substring matching for DDYS or its media providers.
        for host in ('ddys.io.example.net', 'notddys.io', 'notbfllvip.com',
                     'cdn.jsdelivr.net.example.net', 'other.jsdelivr.net'):
            with self.subTest(host=host):
                self.assertIsNone(domain_route(rules[:len(FIXTURE['rules'])], host))

    @unittest.skipUnless(os.environ.get('TREEROOT_GO_PANEL_BIN'), 'set native Go panel binary')
    def test_native_subscription_publish_keeps_identity_and_ddys_routes(self):
        with tempfile.TemporaryDirectory() as folder:
            server = GoServer(folder)
            self.addCleanup(server.close)
            client = Client(server.address)
            login = client.post('/api/login', json={'username': 'admin', 'password': 'fixture-password'})
            self.assertEqual(login.status_code, 200)
            auth = {'X-CSRF-Token': login.json()['csrf']}
            path = '/api/vps/subscription'
            original = client.get(path).json()
            before = client.get('/sub/fixture-token/clash.yaml').json()
            source = original['source'].replace('rules:\n', 'rules:\n    - DOMAIN,fixture-custom.test,DIRECT\n', 1)
            self.assertNotEqual(source, original['source'])
            edit = dict(source=source, revision=original['revision'])
            preview = client.post(path + '/preview', json=edit, headers=auth)
            self.assertEqual(preview.status_code, 200)
            self.assertEqual(client.get(path).json(), original)
            published = client.request('PUT', path, json=edit, headers=auth)
            self.assertEqual(published.status_code, 200)
            after = client.get('/sub/fixture-token/clash.yaml').json()
            self.assertEqual(after['proxies'], before['proxies'])
            self.assertEqual(after['proxy-groups'], before['proxy-groups'])
            self.assertEqual(after['rules'][0], 'DOMAIN,fixture-custom.test,DIRECT')
            for host in FIXTURE['hosts']:
                with self.subTest(host=host):
                    self.assertEqual(domain_route(after['rules'], host), 'DIRECT')
            self.assertEqual(after['rules'][-2:], ['GEOIP,CN,DIRECT', 'MATCH,美国自建'])
            self.assertEqual(client.request('PUT', path, json=edit, headers=auth).status_code, 409)
            restore = dict(source=original['source'], revision=published.json()['revision'])
            self.assertEqual(client.request('PUT', path, json=restore, headers=auth).status_code, 200)
            self.assertEqual(client.get('/sub/fixture-token/clash.yaml').json(), before)
