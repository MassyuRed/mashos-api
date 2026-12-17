"""Run the one-hour soak or four waves of post-commit disconnections in Tokyo."""
import base64
from contextlib import ExitStack
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
D = runpy.run_path(str(HERE / 'tokyo_delivery.py'))
T, guard, emit, docker = (D[name] for name in ('T', 'guard', 'emit', 'docker'))
PHASES = ('prepare', 'standby', 'primary')
CMD = ['python', '-IB', 'ops/cloud_run/soak_entry.py']
PIN = 'c883efa4bff3ba377dff9007cd93cc53c3660e8981af2805f8857fae4d4bc7f8'
CLAIM_PIN = '23281a7da6129263c074f52b9965c2a56d74f9e304c4fde06be4e2259b7f24f2'
CLAIM_FIELDS = {'claims', 'cuts', 'recovered', 'resume_ms'}
SIZES = (1, 3, 6) * 10 + (1,)
READY = '/soak/ready'
FIELDS = {'wave', 'total', 'jobs', 'replies', 'effects', 'queued', 'processed', 'skipped', 'backlog',
          'oldest_ms', 'max_ms', 'p95_ms', 'elapsed_ms', 'heartbeat_ms', 'aggregate_done',
          'aggregate_pending', 'aggregate_covered', 'aggregate_lag_ms', 'aggregate_wait_ms',
          'rotations', 'reconnects'}
STABLE = ('wave', 'total', 'jobs', 'replies', 'effects', 'max_ms', 'p95_ms', 'aggregate_done',
          'aggregate_pending', 'aggregate_covered')


def validate(data, wave, previous=None, *, claims=False):
    total = sum(SIZES[:wave + 1])
    keys = FIELDS | CLAIM_FIELDS if claims else FIELDS
    guard(type(data) is dict and set(data) == keys
          and all(type(v) is int and 0 <= v <= 8_000_000 for v in data.values()), 'metrics format')
    guard(data['wave'] == wave and data['total'] == data['jobs'] == data['replies'] == total
          and data['effects'] == total * 6 and data['processed'] == data['skipped'] == total
          and data['queued'] == total * 4 and data['backlog'] == data['oldest_ms'] == 0,
          'accounting mismatch')
    guard(data['p95_ms'] <= data['max_ms'] <= 90_000 and data['heartbeat_ms'] <= 30_000
          and data['reconnects'] <= 3 and data['rotations'] <= 5
          and data['aggregate_lag_ms'] <= 30_000 and data['aggregate_wait_ms'] <= 330_000,
          'delay limit')
    guard(data['aggregate_done'] <= data['aggregate_covered'] <= total * 4
          and (data['aggregate_pending'] == 0) == (data['aggregate_covered'] == total * 4),
          'aggregate accounting')
    if claims:
        guard(0 <= wave < 4 and data['claims'] == 7 * total and data['recovered'] == 7 * min(total, 4)
              and data['cuts'] == data['recovered'] + 7 and 0 < data['resume_ms'] <= 30000,
              'lost claim reconciliation')
        if previous:
            guard(all(data[k] >= previous[k] for k in CLAIM_FIELDS), 'claim metrics regressed')
    if previous:
        guard(all(data[k] >= previous[k] for k in ('elapsed_ms','max_ms','aggregate_done','aggregate_covered',
                                                   'reconnects','rotations')),
              'metrics regressed')
    return data


def diagnose(code, raw):
    # Never print a response or exception message. No failed write may be replayed.
    if code == 412:
        name = 'unknown'
        if isinstance(raw, bytes) and re.fullmatch(
                rb'worker_(?:gap|replaced)|(?:api|audit|queue|claim|submit|store|connect)_[1-9][0-9]{0,3}', raw):
            name = raw.decode('ascii')
        raise T['Stop']('trial check 412 ' + name)


def read(call, path, deadline, *, startup=False):
    """A failed read is repeatable. Never resubmit a POST after an uncertain result."""
    while time.monotonic() < deadline:
        try:
            code, raw = call('GET', path, True)
            diagnose(code, raw)
            if code == 200:
                return json.loads(raw)
            guard(code in (409, 429, 500, 502, 503, 504) or (startup and code in (401,403,404)),
                  'status read ' + str(int(code)))
        except (TimeoutError, ConnectionError, http.client.IncompleteRead):
            pass
        time.sleep(2)
    raise T['Stop']('drain timeout')


def report(label, metrics):
    emit(label, *(k + '=' + str(metrics[k]) for k in sorted(metrics)))


def exercise(call, *, cloud, claims=False):
    label = 'TOKYO' if cloud else 'OFFLINE'
    if claims:
        label += '_CLAIM'
    guard(read(call, READY, time.monotonic() + 80, startup=True) == {'ready': True}, 'readiness')
    if cloud:
        guard(call('GET', READY, False)[0] in (401,403), 'anonymous invocation')
    previous = None
    start = None
    limit = len(SIZES) if cloud and not claims else 4
    for wave in range(limit):
        if cloud and wave and not claims:
            target = start + 120 * wave
            time.sleep(max(0, target - time.monotonic()))
            guard(time.monotonic() <= target + 20, 'missed window')
        begin = time.monotonic()
        code, raw = call('POST', '/soak/wave/' + str(wave), True)
        diagnose(code, raw)
        if not wave:
            start = time.monotonic()  # first response to final submission spans at least one hour
        guard(code == 200 and json.loads(raw) == dict(wave=wave, total=sum(SIZES[:wave + 1])),
              'submission ' + str(wave) + ' http ' + str(int(code)))
        path = '/soak/check/' + str(wave)
        current = validate(read(call, path, begin + 95), wave, previous, claims=claims)
        elapsed = int((time.monotonic() - begin) * 1000)
        guard(elapsed <= 100_000, 'late wave')
        emit(label + '_SOAK_WAVE', wave, 'records', current['total'], 'replies', current['replies'],
             'effects', current['effects'], 'pending', current['aggregate_pending'],
             'covered', current['aggregate_covered'], 'checked_ms', elapsed)
        if wave % 5 == 0 or wave == limit - 1:
            report(label + '_SOAK_SAMPLE', current)
        previous = current
    if cloud and not claims:
        guard(current['elapsed_ms'] >= 3_600_000 and time.monotonic() - start >= 3600, 'short run')
    # Reservations have their own 20 or 300 second schedule. A reservation
    # alone is not proof that its downstream work was delivered.
    deadline = time.monotonic() + (350 if cloud else 35)
    while current['aggregate_pending']:
        guard(time.monotonic() < deadline, 'aggregate timeout')
        time.sleep(12 if cloud else 1)
        current = validate(read(call, path, deadline), wave, current, claims=claims)
    time.sleep(12 if cloud else 2)
    final = validate(read(call, path, time.monotonic() + 35), wave, current, claims=claims)
    guard(all(final[k] == current[k] for k in STABLE) and final['aggregate_done'] > 0
          and final['aggregate_covered'] == 4 * final['total'], 'late changes')
    if claims:
        guard(all(final[k] == current[k] for k in CLAIM_FIELDS), 'late claim change')
    elif cloud:
        guard(final['rotations'] + final['reconnects'] >= 4, 'session renewal')
    report(label + '_SOAK_VERIFIED', final)
    if cloud:
        guard(call('GET', READY, False)[0] in (401,403), 'anonymous invocation')
    return final


CLIENT = """
import base64, http.client, json, sys
method, path, headers, data = json.load(sys.stdin)
body = None if data is None else base64.b64decode(data, validate=True)
c = http.client.HTTPConnection('127.0.0.1', 8080, timeout=32)
try:
    c.request(method, path, headers=headers, body=body)
    r = c.getresponse()
    raw = r.read(2**20)
    assert len(raw) < 2**20
    print(json.dumps([r.status, {k.lower():v for k,v in r.getheaders()}, base64.b64encode(raw).decode()]))
finally:
    c.close()
"""


def offline(iid, phases, restart_after, *, claims=False):
    guard(phases == PHASES and restart_after is None, 'plan')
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

        def launch(phase, *env):
            cid = docker('run', '-d', '--network', net, '--read-only', '--tmpfs',
                         '/tmp:rw,nosuid,nodev,size=256m', '--cpus=1', '--memory=2g', '--cap-drop=ALL',
                         '--security-opt=no-new-privileges', '-e', 'REC_LOCAL=yes', '-e', 'REC_STAMP=t12345678900-2',
                         '-e', 'PORT=8080', *env, iid)
            cleanup.callback(docker, 'rm', '-fv', cid)
            launched.append(cid)
            if phase == 'prepare':
                guard(docker('wait', cid) == '0' and 'SOAK_PREPARED' in docker('logs', cid).splitlines(),
                      'prepare')
                return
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

        def call(method, path, authenticated):
            wire = base64.b64encode(b'{}').decode() if method == 'POST' else None
            raw = docker('exec', '-i', launched[-1], 'python', '-IB', '-c', CLIENT,
                         data=json.dumps([method, path, {'Content-Type':'application/json'}, wire]).encode())
            status, _, data = json.loads(raw)
            return status, base64.b64decode(data, validate=True)

        try:
            for phase in phases:
                launch(phase, '-e', 'REC_PHASE=' + phase)
            exercise(call, cloud=False, claims=claims)
            for cid in launched[1:]:
                guard(docker('inspect', '--format', '{{.State.Running}}', cid) == 'true', 'service exited')
        except Exception:
            for cid in launched:
                for line in docker('logs', cid).splitlines():
                    if re.fullmatch(r'SOAK_(?:TRACE [a-z_]+[.]py [0-9]+|STOP [A-Za-z]+)', line):
                        emit(line)
            raise
    emit('OFFLINE_SOAK_CLEAN')


class Soak(D['Delivery']):
    claims = False
    phases = PHASES

    def spec(self, role):
        if role == 'standby':
            # This service runs work and exposes no HTTP routes or default URI.
            return D['RES']['Resident'].spec(self, role)
        return super().spec(role)

    def window(self, minutes):
        self.stage = 'soak window'
        item = self.call(self.secret)
        guard(item['labels'] == self.labels and item['name'].endswith('/secrets/' + self.name), 'window scope')
        end = datetime.fromisoformat(item['expireTime'].replace('Z', '+00:00'))
        guard(minutes * 60 <= (end - datetime.now(timezone.utc)).total_seconds() <= 7200, 'insufficient window')

    def inspect_secret(self, initial=False):
        tag = super().inspect_secret(initial=initial)
        if initial:
            self.window(100)
        return tag

    def exercise_jobs(self):
        self.run_job('prepare')
        versions = {role:self.service(role) for role in ('standby', 'primary')}
        self.window(40 if self.claims else 82)
        host = 'emlis-resident-primary-' + self.stamp + '-' + self.number + '.' + T['REGION'] + '.run.app'
        guard(len(host.split('.')[0]) <= 63 and set(self.created) == set(versions), 'endpoint')
        token, refresh = None, 0

        count = 4 if self.claims else len(SIZES)

        def call(method, path, authenticated):
            nonlocal token, refresh
            guard((method == 'GET' and (path == READY or (authenticated and
                  path in {'/soak/check/' + str(n) for n in range(count)}))) or
                  (method == 'POST' and authenticated and
                  path in {'/soak/wave/' + str(n) for n in range(count)}), 'scope')
            self.stage = 'soak ' + path
            headers = {'Content-Type':'application/json'}
            if authenticated:
                if time.monotonic() >= refresh or token is None:
                    token = self.token('https://' + host)
                    claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '==='))
                    refresh = time.monotonic() + min(1800, claims['exp'] - time.time() - 180)
                headers['X-Serverless-Authorization'] = 'Bearer ' + token
            conn = http.client.HTTPSConnection(host, timeout=34)
            try:
                conn.request(method, path, body=b'{}' if method == 'POST' else None, headers=headers)
                response = conn.getresponse()
                data = response.read(8192)
                guard(len(data) < 8192 and not 300 <= response.status < 400, 'invalid response')
                return response.status, data
            finally:
                conn.close()

        exercise(call, cloud=True, claims=self.claims)
        for role, revision in versions.items():
            guard(self.inspect_service(role) == revision, 'revision changed')
        emit('TOKYO_SOAK_SAME_REVISIONS')
        self.remove('primary')
        self.remove('standby')


if __name__ == '__main__':
    trial = None
    try:
        guard(__debug__, 'checks disabled')
        work = Path(os.environ['RUNNER_TEMP']) / 'emlis-soak-images.json'
        claims = sys.argv[2:] == ['claim']
        guard(claims or not sys.argv[2:], 'trial mode')
        if sys.argv[1:2] == ['build']:
            D['REC']['build'](work, bundle='claim_bundle.py' if claims else 'soak_bundle.py',
                              pin=CLAIM_PIN if claims else PIN, cmd=CMD + (['claim'] if claims else []),
                              phases=PHASES, restart_after=None,
                              rehearsal=lambda *args: offline(*args, claims=claims))
        elif sys.argv[1:2] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT'] == '1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Soak(os.environ['TARGET'].strip())
                trial.claims = claims
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_SOAK_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        # Recovery.start already reported the original failure. Its last
        # operation can be a successful deletion even when the trial failed.
        if trial and isinstance(exc, T['Stop']) and str(exc) == 'incomplete':
            emit('TOKYO_SOAK_FAILED_AFTER_CLEANUP')
        else:
            T['report'](trial.stage if trial else 'local', exc)
        sys.exit(1)
