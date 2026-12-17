"""Update one private Tokyo API, return to its exact prior revision, then resume."""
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

HERE = Path(__file__).resolve().parent
D = runpy.run_path(str(HERE / 'tokyo_delivery.py'))
T, guard, emit, docker = (D[name] for name in ('T', 'guard', 'emit', 'docker'))
PHASES = ('prepare', 'primary')
PIN = '502247e884e90542c52c0c92a15e255cf7673bdb1bfa7637bda6bad8bc7d90a5'
CMD = ['python', '-IB', 'ops/cloud_run/rollback_entry.py']

PLAN = (('before', 'a'), ('update', 'b'), ('rollback', 'a'), ('resume', 'b'))
LATEST = 'TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST'
REVISION = 'TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION'
READY = '/rollback/ready'


def accepted(raw, step, profile, revision):
    obj = json.loads(raw)
    return obj == dict(step=step, profile=profile, revision=revision, ok=True) and obj['ok'] is True


def exercise(switch, call, *, cloud):
    # Only readiness reads may be retried during propagation. A lost POST
    # response is ambiguous and must stop this run instead of replaying it.
    earliest = 0
    versions = {}
    prefix = 'TOKYO' if cloud else 'OFFLINE'
    for step, profile in PLAN:
        revision = switch(step, profile)
        guard(versions.setdefault(profile, revision) == revision
              and len(set(versions.values())) == len(versions), 'unexpected revision')
        for _ in range(20):
            try:
                status, raw = call('GET', READY, True)
                if status == 200 and accepted(raw, 'ready', profile, revision):
                    break
                guard(status in (200, 401, 403, 404, 429, 500, 502, 503, 504), 'readiness status')
            except (TimeoutError, ConnectionError, http.client.IncompleteRead):
                pass
            time.sleep(3)
        else:
            raise T['Stop']('revision unavailable')
        if cloud:
            guard(call('GET', READY, False)[0] in (401, 403), 'anonymous access')
        if step == 'resume':
            time.sleep(max(0, earliest - time.monotonic()))
        status, raw = call('POST', '/rollback/' + step, True)
        guard(status == 200 and accepted(raw, step, profile, revision), 'failed ' + step)
        if step == 'update':
            earliest = time.monotonic() + 62
        emit(prefix + '_ROLLBACK_OK', step, profile)
    guard(set(versions) == {'a','b'}, 'incomplete exercise')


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
                         '/tmp:rw,nosuid,nodev,size=128m', '--cpus=1', '--memory=2g', '--cap-drop=ALL',
                         '--security-opt=no-new-privileges', '-e', 'REC_LOCAL=yes', '-e', 'REC_STAMP=t12345678900-2',
                         '-e', 'PORT=8080', *env, iid)
            cleanup.callback(docker, 'rm', '-fv', cid)
            launched.append(cid)
            if phase == 'prepare':
                guard(docker('wait', cid) == '0' and 'ROLLBACK_PREPARED' in docker('logs', cid).splitlines(),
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

        def switch(step, profile):
            if step != 'before':
                docker('stop', '-t', '8', launched[-1])
            launch('primary', '-e', 'REC_PROFILE=' + profile)
            return 'local-' + profile

        def call(method, path, authenticated):
            wire = base64.b64encode(b'{}').decode() if method == 'POST' else None
            raw = docker('exec', '-i', launched[-1], 'python', '-IB', '-c', CLIENT,
                         data=json.dumps([method, path, {'Content-Type':'application/json'}, wire]).encode())
            status, _, data = json.loads(raw)
            return status, base64.b64decode(data, validate=True)

        try:
            launch('prepare', '-e', 'REC_PHASE=prepare')
            exercise(switch, call, cloud=False)
            guard(docker('inspect', '--format', '{{.State.Running}}', launched[-1]) == 'true', 'server exited')
        except Exception:
            for cid in launched:
                for line in docker('logs', cid).splitlines():
                    if re.fullmatch(r'ROLLBACK_(?:TRACE [a-z_]+[.]py [0-9]+|STOP [A-Za-z]+)', line):
                        emit(line)
            raise
    emit('OFFLINE_ROLLBACK_CLEAN')


class Rollback(D['Delivery']):
    phases = PHASES
    template_profile = 'a'

    def spec(self, role):
        obj = super().spec(role)
        # Keep the same strictly checked four variables. The service is
        # always primary. Only the job uses the original REC_PHASE.
        settings = obj['template']['containers'][0]['env']
        phase, = [e for e in settings if e['name'] == 'REC_PHASE']
        phase.update(name='REC_PROFILE', value=self.template_profile)
        return obj

    def short(self, revision):
        short = revision.rsplit('/', 1)[-1]
        path = self.created['primary']
        guard(re.fullmatch(path.rsplit('/', 1)[1] + r'-[a-z0-9-]+', short)
              and revision in (short, path + '/revisions/' + short,
                               path.replace('/' + self.project + '/', '/' + self.number + '/') + '/revisions/' + short),
              'foreign revision')
        return short

    def state(self, target, latest):
        # The top-level template continues to describe B while A is receiving
        # traffic. Check both the template and traffic reconciliation.
        guard(self.short(self.inspect_service('primary')) == latest, 'template changed')
        path = self.created['primary']
        state = self.request('deploy', path)
        guard(not state.get('reconciling') and state['labels']['emlis-trial'] == self.stamp
              and state['terminalCondition']['state'] == 'CONDITION_SUCCEEDED'
              and state['generation'] == state['observedGeneration']
              and self.short(state['latestReadyRevision']) == self.short(state['latestCreatedRevision']) == latest
              and state.get('etag') and state.get('uid'), 'service changed')
        if hasattr(self, 'service_uid'):
            guard(state['uid'] == self.service_uid, 'replaced service')
        self.service_uid = state['uid']
        active, = state['trafficStatuses']
        guard(active['percent'] == 100 and not active.get('tag') and
              self.short(active['revision']) == target, 'route not confirmed')
        return state

    def switch(self, step, profile):
        self.stage = 'route ' + step
        if step == 'before':
            self.old = self.short(self.service('primary'))
            self.latest = self.old
            target = self.old
        else:
            state = self.state(self.active, self.latest)
            path = self.created['primary']
            guard(path == self.location + '/services/emlis-resident-primary-' + self.stamp
                  and set(self.created) == {'primary'}, 'scope')
            body = dict(name=path, etag=state['etag'])
            if step == 'update':
                guard(profile == 'b' and self.latest == self.old, 'repeat update')
                self.template_profile = 'b'
                body.update(template=self.spec('primary')['template'], traffic=[dict(type=LATEST, percent=100)])
                mask = 'template,traffic'
            else:
                guard(step in ('rollback', 'resume') and self.latest != self.old, 'route order')
                target = self.old if profile == 'a' else self.latest
                body['traffic'] = [dict(type=REVISION, revision=target, percent=100)]
                mask = 'traffic'
            self.stage = 'patch ' + step
            self.wait(self.request('deploy', path + '?updateMask=' + mask, body, method='PATCH'), seconds=220)
            if step == 'update':
                target = self.latest = self.short(self.inspect_service('primary'))
                guard(self.latest != self.old, 'missing new revision')
        self.state(target, self.latest)
        self.active = target
        self.stage = 'check ' + step
        return target

    def exercise_jobs(self):
        self.run_job('prepare')
        host = 'emlis-resident-primary-' + self.stamp + '-' + self.number + '.' + T['REGION'] + '.run.app'
        guard(len(host.split('.')[0]) <= 63, 'endpoint')
        token = self.token('https://' + host)

        def call(method, path, authenticated):
            guard((method == 'GET' and path == READY) or
                  (method == 'POST' and authenticated and path in {'/rollback/' + s for s, _ in PLAN}), 'scope')
            headers = {'Content-Type': 'application/json'}
            if authenticated:
                headers['X-Serverless-Authorization'] = 'Bearer ' + token
            conn = http.client.HTTPSConnection(host, timeout=32)
            try:
                conn.request(method, path, body=b'{}' if method == 'POST' else None, headers=headers)
                response = conn.getresponse()
                data = response.read(4096)
                guard(len(data) < 4096 and not 300 <= response.status < 400, 'invalid response')
                return response.status, data
            finally:
                conn.close()

        exercise(self.switch, call, cloud=True)
        self.state(self.latest, self.latest)
        emit('TOKYO_ROLLBACK_VERIFIED two_revisions one_service')
        self.remove('primary')


if __name__ == '__main__':
    trial = None
    try:
        guard(__debug__, 'checks disabled')
        work = Path(os.environ['RUNNER_TEMP']) / 'emlis-rollback-images.json'
        if sys.argv[1:] == ['build']:
            D['REC']['build'](work, bundle='rollback_bundle.py', pin=PIN, cmd=CMD, phases=PHASES,
                              restart_after=None, rehearsal=offline)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT'] == '1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Rollback(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_ROLLBACK_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local', exc)
        sys.exit(1)
