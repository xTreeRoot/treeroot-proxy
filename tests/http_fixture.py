"""Exercise the real Go HTTP server without a Python application server."""
import http.client
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from urllib.parse import urlencode

from fixture_db import initialize

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://testserver'


class Response:
    def __init__(self, status, headers, content):
        self.status_code, self.headers, self.content = status, headers, content

    def json(self):
        return json.loads(self.content)


class Client:
    def __init__(self, address):
        self.address = address
        self.cookies = {}

    def close(self):
        pass

    def request(self, method, path, *, json=None, params=None, headers=None):
        if params:
            path += ('&' if '?' in path else '?') + urlencode(params)
        headers = dict(headers or {})
        if self.cookies:
            headers.setdefault('Cookie', '; '.join(key + '=' + value for key, value in self.cookies.items()))
        payload = None
        if json is not None:
            payload = __import__('json').dumps(json).encode()
            headers['Content-Type'] = 'application/json'
        connection = http.client.HTTPConnection(self.address, timeout=6)
        try:
            connection.request(method, path, payload, headers)
            response = connection.getresponse()
            values = {key.lower(): value for key, value in response.getheaders()}
            result = Response(response.status, values, response.read())
            if 'set-cookie' in values:
                key, value = values['set-cookie'].split(';', 1)[0].split('=', 1)
                if value:
                    self.cookies[key] = value
                else:
                    self.cookies.pop(key, None)
            return result
        finally:
            connection.close()

    def get(self, path, **kwargs):
        return self.request('GET', path, **kwargs)

    def post(self, path, **kwargs):
        return self.request('POST', path, **kwargs)

    def patch(self, path, **kwargs):
        return self.request('PATCH', path, **kwargs)


class GoServer:
    def __init__(self, folder, password='fixture-password'):
        self.folder = Path(folder)
        self.database = initialize(self.folder, password)
        self.failure = self.folder / 'fail-xray'
        fake = self.folder / 'xray-fixture'
        fake.write_text('#!' + sys.executable + '\nimport sys\nfrom pathlib import Path\n'
                        'if Path(' + repr(str(self.failure)) + ').exists():sys.exit(1)\n'
                        'print("Added 1 user(s)" if "adu" in sys.argv else "Removed 1 user(s)" if "rmu" in sys.argv else "{}")\n')
        fake.chmod(0o700)
        self.xray = self.folder / 'xray.json'
        self.xray.write_text(json.dumps({'inbounds': [{'tag': 'websocket-in', 'settings': {'clients': []}}],
                                         'outbounds': [], 'routing': {'rules': []}, 'log': {}}))
        self.config = self.folder / 'config.json'
        self.config.write_text(json.dumps(dict(base_url=BASE, data_dir=str(self.folder), ws_path='/fixture-ws',
            xray_config=str(self.xray), xray_binary=str(fake), access_log=str(self.folder / 'access.log'),
            egress_ssh_host='192.0.2.1', egress_known_hosts='fixture-host-key')))
        self.start()

    def start(self):
        self.process = subprocess.Popen([str(Path(os.environ['TREEROOT_GO_PANEL_BIN']).resolve()),
            '-listen', '127.0.0.1:0', '-collect=false', '-limits='], cwd=ROOT,
            env=dict(os.environ, TREEROOT_CONFIG=str(self.config)), stdout=subprocess.PIPE)
        if not select.select([self.process.stdout], [], [], 15)[0]:
            self.close()
            raise RuntimeError('Go test server startup timed out')
        self.address = self.process.stdout.readline().decode().strip()
        if not self.address.startswith('127.0.0.1:'):
            self.close()
            raise RuntimeError('Go test server failed to start')

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.process.stdout.close()

    def restart(self):
        self.close()
        self.start()
