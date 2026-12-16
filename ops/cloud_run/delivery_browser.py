"""Synthetic cross-origin Chrome reads. Only the parent callback handles IAM."""
from base64 import b64encode
from contextlib import ExitStack
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import ssl
import subprocess
import tempfile
import threading

ORIGIN = 'https://127.0.0.1:3180'
RELAY = 'https://127.0.0.1:3181'
PATHS = ('/analysis/kokoro-weather?period=today',
         '/analysis/kokoro-weather?period=month&include_records=true&start_date=2026-10-01&end_date=2026-10-31')
PAGE = r"""<!doctype html><meta charset="utf-8"><script>
(async () => {
  const revisions = [];
  for (const [state, counts] of [['before', [2,6]], ['delete', [1,5]]]) {
    for (const [i, path] of PATHS.entries()) {
      const r = await fetch('RELAY' + path, {redirect:'error', credentials:'omit',
        headers:{Authorization:'Bearer fixture-access','X-Platform':'web','X-Emlis-Scenario':state}});
      const data = await r.json();
      if (!r.ok || r.type !== 'cors' || data.summary.input_count !== counts[i] ||
          !/^[0-9a-f]{64}$/.test(data.revision) || revisions[i] === data.revision) throw Error();
      revisions[i] = data.revision;
    }
  }
})().then(() => fetch('/NONCE/ok'), () => fetch('/NONCE/fail'));
</script>"""


def browser(call, executable=None):
    if not __debug__:
        raise RuntimeError('assertions required')
    chrome = executable or shutil.which('google-chrome')
    if not chrome:
        raise RuntimeError('Chrome unavailable')
    nonce = secrets.token_hex(24)
    page = PAGE.replace('PATHS', json.dumps(PATHS)).replace('RELAY', RELAY).replace('NONCE', nonce).encode()
    done, passed = threading.Event(), threading.Event()
    options, reads = set(), []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body=b'', headers=None):
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.server.server_port == 3181:
                return self.forward()
            if self.headers.get('Host') != '127.0.0.1:3180':
                return self.reply(403)
            if self.path == '/' + nonce:
                return self.reply(200, page, {'Content-Type': 'text/html', 'Cache-Control': 'no-store',
                    'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; connect-src 'self' " + RELAY})
            if self.path in ('/' + nonce + '/ok', '/' + nonce + '/fail'):
                self.reply(204)
                if self.path.endswith('/ok'):
                    passed.set()
                done.set()
                return
            self.reply(404)

        def forward(self):
            try:
                assert self.headers.get('Host') == '127.0.0.1:3181' and self.server.server_port == 3181
                assert self.path in PATHS and self.headers.get('Origin') == ORIGIN
                headers = {'Origin': ORIGIN}
                if self.command == 'OPTIONS':
                    names = self.headers['Access-Control-Request-Headers']
                    assert {k.strip().lower() for k in names.split(',')} == {
                        'authorization', 'x-platform', 'x-emlis-scenario'}
                    assert self.headers['Access-Control-Request-Method'] == 'GET'
                    headers.update({'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': names})
                else:
                    state = self.headers['X-Emlis-Scenario']
                    assert state in ('before', 'delete') and self.headers['X-Platform'] == 'web'
                    assert self.headers['Authorization'] == 'Bearer fixture-access'
                    headers.update({'Authorization': 'Bearer fixture-access', 'X-Platform': 'web',
                                    'X-Emlis-Scenario': state})
                code, out, body = call(self.command, self.path, headers)
                assert code == 200 and out['access-control-allow-origin'] == ORIGIN
                if self.command == 'OPTIONS':
                    options.add(self.path)
                else:
                    reads.append((state, self.path))
                allowed = ('access-control-allow-origin', 'access-control-allow-headers',
                           'access-control-allow-methods', 'access-control-max-age', 'content-type', 'cache-control')
                self.reply(code, body, {k: out[k] for k in allowed if k in out})
            except Exception:
                done.set()
                self.reply(502)

        do_OPTIONS = forward

    with tempfile.TemporaryDirectory() as tmp, ExitStack() as resources:
        env = {'HOME': tmp, 'TMPDIR': tmp, 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
        key, cert = (str(Path(tmp) / name) for name in ('key.pem', 'cert.pem'))

        def openssl(*args):
            return subprocess.run(['openssl', *args], env=env, cwd=tmp, stdin=subprocess.DEVNULL,
                                  capture_output=True, check=True, timeout=15).stdout

        openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=127.0.0.1',
                '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', key, '-out', cert)
        pin = b64encode(sha256(openssl('pkey', '-in', key, '-pubout', '-outform', 'DER')).digest()).decode()
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        for port in (3180, 3181):
            server = resources.enter_context(ThreadingHTTPServer(('127.0.0.1', port), Handler))
            server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            resources.callback(server.shutdown)
        with subprocess.Popen([chrome, '--headless', '--disable-background-networking', '--disable-sync',
                '--no-first-run', '--disable-extensions', '--disable-component-update', '--no-proxy-server',
                '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', '--user-data-dir=' + tmp + '/profile',
                '--ignore-certificate-errors-spki-list=' + pin, ORIGIN + '/' + nonce],
                env=env, cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True) as proc:
            try:
                for _ in range(180):
                    if done.wait(.5) or proc.poll() is not None:
                        break
                assert passed.is_set() and options == set(PATHS)
                assert reads == [(state, path) for state in ('before', 'delete') for path in PATHS]
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(5)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
    print('DELIVERY_CHROME_OK', flush=True)
