"""One Tokyo trial of regeneration after termination before a durable checkpoint."""
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
RES = runpy.run_path(str(HERE / 'tokyo_resident.py'))
REC, T = RES['REC'], RES['T']
guard, emit, docker = T['guard'], T['emit'], T['docker']
ENTRY = runpy.run_path(str(HERE / 'regen_entry.py'))
PHASES, CASES, SERVICES = ENTRY['PHASES'], ENTRY['CASES'], ENTRY['SERVICES']
PIN = '1817c57e449a07f53e0278971bc867d66a9979b9d7c1ad727e8b0143b2f03988'
Cleanup = runpy.run_path(str(HERE / 'rejoin_cleanup.py'))['cleanup_checks'](T)


class Regen(Cleanup, RES['Resident']):
    phases = PHASES


def offline(iid, phases, restart_after):
    guard(phases == PHASES == ('prepare','primary','standby','verify') and restart_after is None
          and SERVICES == ('primary','standby') and CASES == ('reconnect','held'), 'plan')
    net = 'pg-'+secrets.token_hex(6)
    docker('pull','postgres:17-bookworm')
    docker('network','create','--internal',net)
    launched = {}
    try:
        docker('volume','create',net)
        db = launched['db'] = docker('run','-d','--network',net,'--network-alias','pg','--mount',
            'type=volume,source='+net+',target=/var/lib/postgresql/data',
            '-e','POSTGRES_PASSWORD=local-only-setup','postgres:17-bookworm',
            '-c','log_min_error_statement=panic','-c','jit=off')
        docker('exec',db,'bash','-ec',
            'for i in {1..60}; do pg_isready -h 127.0.0.1 -U postgres && exit 0; sleep 1; done; exit 1')
        docker('exec',db,'psql','-U','postgres','-v','ON_ERROR_STOP=1','-c',
            "create role fixture login createdb createrole nosuperuser nobypassrls password 'only-local-rehearsal'")

        def start(phase):
            guard(phase not in launched and phase in phases,'once')
            launched[phase] = docker('run','-d','--network',net,'--read-only','--tmpfs',
                '/tmp:rw,nosuid,nodev,size=750m','--cpus=1','--memory=2g','--cap-drop=ALL',
                '--security-opt=no-new-privileges','-e','REC_LOCAL=yes','-e','REC_STAMP=t12345678900-2',
                '-e','PORT=8080','-e','REC_PHASE='+phase,iid)

        def lines(phase):
            return docker('logs',launched[phase]).splitlines()

        def traces(phase):
            for line in lines(phase):
                if re.fullmatch(r'REGEN_(?:TRACE [a-z_]+\.py [0-9]+|STOP [A-Za-z]+)',line):
                    emit(line)

        def alive(phase):
            return docker('inspect','--format','{{.State.Running}}',launched[phase])=='true'

        def phase_ok(phase):
            log = lines(phase)
            guard(not any(s.startswith(('REGEN_TRACE', 'REGEN_STOP')) for s in log), 'phase error')
            expected = ['REGEN_CASE_OK '+phase+' '+item for item in CASES]
            if phase == 'primary':
                expected.append('REGEN_CRASH_WINDOW')
            else:
                expected.append('REGEN_OK '+phase)
            if phase == 'verify':
                expected.extend([
                    'REGEN_SAVED_OK reconnect before_checkpoint=3 regenerated=3 results=3 downstream=3',
                    'REGEN_SAVED_OK held uncommitted=3 regenerated=3 results=3 downstream=3',
                    'REGEN_VERIFIED',
                ])
            markers = ('REGEN_CASE_OK', 'REGEN_OK', 'REGEN_CRASH_WINDOW', 'REGEN_SAVED_OK',
                       'REGEN_VERIFIED')
            guard(sorted(s for s in log if s.startswith(markers)) == sorted(expected), 'phase evidence')
            for record in expected:
                emit(record)

        def primary_exit():
            # No kill from this driver. The worker must stop in the recorded
            # save window; an out-of-memory kill is not evidence of the test.
            cid = launched['primary']
            guard(docker('wait',cid) == '137', 'primary exit')
            guard(docker('inspect','--format','{{.State.OOMKilled}}',cid) == 'false', 'primary oom')
            phase_ok('primary')
            emit('REGEN_PRIMARY_KILLED')

        start('prepare')
        guard(docker('wait',launched['prepare'])=='0','prepare')
        phase_ok('prepare')
        for phase in (*SERVICES,'verify'):
            start(phase)
        stopped = False
        until = time.monotonic()+233
        while alive('verify'):
            guard(time.monotonic()<until and alive('standby'), 'takeover timeout')
            if not stopped and not alive('primary'):
                primary_exit()
                stopped = True
            time.sleep(2)
        guard(docker('wait',launched['verify'])=='0' and alive('standby'), 'verification')
        if not stopped:
            # The primary and verifier may both have exited between probes.
            guard(not alive('primary'), 'primary survived')
            primary_exit()
        phase_ok('standby')
        phase_ok('verify')
    except Exception:
        for phase in phases:
            if phase in launched:
                traces(phase)
        raise
    finally:
        for cid in reversed(list(launched.values())):
            docker('rm','-fv',cid)
        docker('volume','rm',net)
        docker('network','rm',net)


if __name__ == '__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-regen.json'
        if sys.argv[1:] == ['build']:
            REC['build'](work,bundle='regen_bundle.py',pin=PIN,
                         cmd=['python','-IB','ops/cloud_run/regen_entry.py'],
                         phases=PHASES,restart_after=None,rehearsal=offline)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial=Regen(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_REGEN_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
