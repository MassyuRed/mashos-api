"""Try the login candidate offline, then let only the pinned private browser write in Tokyo."""
import base64
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import time
import traceback
from uuid import UUID

HERE = Path(__file__).resolve().parent
D = runpy.run_path(str(HERE / 'tokyo_delivery.py'))
T, guard, emit, docker = (D[name] for name in ('T', 'guard', 'emit', 'docker'))
PHASES = ('prepare', 'primary')
PIN = 'b3185277549f18fc4fb1232d3f4ba489db0b63cb632773b6cfb79b95c7c829a5'
CMD = ['python', '-IB', 'ops/cloud_run/login_entry.py']
ORIGIN = 'https://127.0.0.1:3180'
READY = '/login/ready'
VERIFY = '/login/verify'
RESULT = {'verified': True, 'records': 3, 'jobs': 3, 'effects': 18}
WINDOW = 300

# Run inside the offline API container. All login inputs / outputs use private
# pipes between the check process and docker exec, never command line arguments.
CLIENT = """
import base64, http.client, json, sys
method, path, headers, data = json.load(sys.stdin)
body = None if data is None else base64.b64decode(data, validate=True)
c = http.client.HTTPConnection('127.0.0.1', 8080, timeout=22)
try:
    c.request(method, path, headers=headers, body=body)
    r = c.getresponse()
    raw = r.read(2**20)
    assert len(raw) < 2**20
    print(json.dumps([r.status, {k.lower():v for k,v in r.getheaders()}, base64.b64encode(raw).decode()]))
finally:
    c.close()
"""


def offline(iid, phases, restart_after):
    guard(phases == PHASES and restart_after is None, 'plan')
    check = runpy.run_path(str(HERE / 'login_checks.py'))['check']
    net = 'pg-' + secrets.token_hex(6)
    docker('pull', 'postgres:17-bookworm')
    with ExitStack() as cleanup:
        docker('network', 'create', '--internal', net)
        cleanup.callback(docker, 'network', 'rm', net)
        docker('volume', 'create', net)
        cleanup.callback(docker, 'volume', 'rm', net)
        db = docker('run', '-d', '--network', net, '--network-alias', 'pg', '--mount',
                    'type=volume,source=' + net + ',target=/var/lib/postgresql/data',
                    '-e', 'POSTGRES_PASSWORD=local-only-setup', 'postgres:17-bookworm',
                    '-c', 'log_min_error_statement=panic', '-c', 'jit=off')
        cleanup.callback(docker, 'rm', '-fv', db)
        docker('exec', db, 'bash', '-ec',
               'for i in {1..60}; do pg_isready -h 127.0.0.1 -U postgres && exit 0; sleep 1; done; exit 1')
        docker('exec', db, 'psql', '-U', 'postgres', '-v', 'ON_ERROR_STOP=1', '-c',
               "create role fixture login createdb createrole nosuperuser nobypassrls password 'only-local-rehearsal'")
        launched = []
        try:
            for phase in PHASES:
                cid = docker('run', '-d', '--network', net, '--read-only', '--tmpfs',
                             '/tmp:rw,nosuid,nodev,size=750m', '--cpus=1', '--memory=2g', '--cap-drop=ALL',
                             '--security-opt=no-new-privileges', '-e', 'REC_LOCAL=yes', '-e', 'REC_STAMP=t12345678900-2',
                             '-e', 'PORT=8080', '-e', 'REC_PHASE=' + phase, iid)
                cleanup.callback(docker, 'rm', '-fv', cid)
                launched.append(cid)
                if phase == 'prepare':
                    guard(docker('wait', cid) == '0' and 'LOGIN_PREPARED' in docker('logs', cid).splitlines(),
                          'prepare')
            docker('exec', cid, 'python', '-IB', '-c', """
import socket, time
for _ in range(80):
    try:
        socket.create_connection(('127.0.0.1', 8080), 1).close()
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError('startup')
""")

            def call(method, path, headers, body=None):
                wire = None if body is None else base64.b64encode(body).decode()
                raw = docker('exec', '-i', cid, 'python', '-IB', '-c', CLIENT,
                             data=json.dumps([method, path, headers, wire]).encode())
                status, out, data = json.loads(raw)
                return status, out, base64.b64decode(data, validate=True)

            check(call)
            guard(docker('inspect', '--format', '{{.State.Running}}', cid) == 'true', 'server exited')
        except Exception as exc:
            for frame in traceback.extract_tb(exc.__traceback__):
                if Path(frame.filename).name == 'login_checks.py':
                    emit('LOGIN_CHECK_TRACE', frame.lineno)
            for cid in launched:
                for line in docker('logs', cid).splitlines():
                    if re.fullmatch(r'LOGIN_(?:TRACE [a-z_]+[.]py [0-9]+|STOP [A-Za-z]+)', line):
                        emit(line)
            raise
    emit('OFFLINE_LOGIN_CLEAN')


def ready(body):
    result = json.loads(body)
    guard(set(result) == {'ready', 'users'} and result['ready'] is True, 'readiness')
    users = result['users']
    guard(set(users) == {'normal', 'recover', 'resend'}, 'scenarios')
    ids = set()
    for pair in users.values():
        guard(type(pair) is list and len(pair) == 2, 'accounts')
        for uid in pair:
            guard(str(UUID(uid)) == uid, 'account ID')
            ids.add(uid)
    guard(len(ids) == 6, 'separate users')


def verified(data):
    result = json.loads(data)
    return (result == RESULT and result['verified'] is True
            and all(type(result[k]) is int for k in ('records', 'jobs', 'effects')))


class Login(D['Delivery']):
    """Inherit the one-instance IAM checks and the recovery driver's finally cleanup."""
    phases = PHASES

    def await_web(self, revision, get):
        self.stage = 'private login window'
        guard(set(self.created) == {'primary'}, 'unexpected services')
        until = time.monotonic() + WINDOW
        emit('TOKYO_LOGIN_WINDOW_OPEN', WINDOW)
        while time.monotonic() < until:
            status, data = get(VERIFY)
            if status == 200:
                guard(verified(data), 'record totals')
                # Give the private browser its own opportunity to read and
                # validate the same totals before removing the service.
                time.sleep(30)
                status, data = get(VERIFY)
                guard(status == 200 and verified(data), 'final totals')
                guard(self.inspect_service('primary') == revision, 'revision change')
                emit('TOKYO_LOGIN_VERIFIED records=3 jobs=3 effects=18')
                return
            guard(status == 409, 'verification unavailable')
            time.sleep(max(0, min(6, until - time.monotonic())))
        raise T['Stop']('private login timeout')

    def exercise_jobs(self):
        self.run_job('prepare')
        revision = self.service('primary')
        self.stage = 'login IAM check'
        name = 'emlis-resident-primary-' + self.stamp
        host = name + '-' + self.number + '.' + T['REGION'] + '.run.app'
        guard(len(host.split('.')[0]) <= 63 and self.created['primary'] == self.location + '/services/' + name,
              'endpoint')
        token = self.token('https://' + host)

        def get(path, authenticated=True):
            # Do not send any login or record data from the public runner.
            guard(path in (READY, VERIFY), 'scope')
            headers = {'Origin': ORIGIN}
            if authenticated:
                headers['X-Serverless-Authorization'] = 'Bearer ' + token
            conn = http.client.HTTPSConnection(host, timeout=18)
            try:
                conn.request('GET', path, headers=headers)
                response = conn.getresponse()
                raw = response.read(65536)
                guard(len(raw) < 65536 and not 300 <= response.status < 400, 'invalid response')
                return response.status, raw
            finally:
                conn.close()

        for _ in range(12):
            status, body = get(READY)
            if status == 200:
                ready(body)
                break
            guard(status in (401, 403, 404, 429, 500, 502, 503, 504), 'startup status')
            time.sleep(3)
        else:
            raise T['Stop']('invocation unavailable')
        guard(get(READY, False)[0] in (401, 403), 'anonymous access')
        emit('TOKYO_LOGIN_IAM_OK')
        self.await_web(revision, get)
        self.remove('primary')


if __name__ == '__main__':
    trial = None
    try:
        guard(__debug__, 'checks disabled')
        work = Path(os.environ['RUNNER_TEMP']) / 'emlis-login-images.json'
        if sys.argv[1:] == ['build']:
            D['REC']['build'](work, bundle='login_bundle.py', pin=PIN, cmd=CMD, phases=PHASES,
                              restart_after=None, rehearsal=offline)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT'] == '1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Login(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_LOGIN_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local', exc)
        sys.exit(1)
