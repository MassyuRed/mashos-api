"""Two bounded recovery scenarios in the private Tokyo validation project."""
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
ENTRY = runpy.run_path(str(HERE / 'rejoin_entry.py'))
PHASES, CASES, SERVICES = ENTRY['PHASES'], ENTRY['CASES'], ENTRY['SERVICES']
PIN = '6a6a5e9333beb03a30a6a61c697e260d7cc141f687a7f5ca7fbddc769f0389be'
Cleanup = runpy.run_path(str(HERE / 'rejoin_cleanup.py'))['cleanup_checks'](T)


class Rejoin(Cleanup, RES['Resident']):
    phases = PHASES


def offline(iid, phases, restart_after):
    guard(phases == PHASES and restart_after is None,'plan')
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
                if re.fullmatch(r'REJOIN_(?:TRACE [a-z_]+\.py [0-9]+|STOP [A-Za-z]+)',line):
                    emit(line)

        def alive(phase):
            return docker('inspect','--format','{{.State.Running}}',launched[phase])=='true'

        def phase_ok(phase):
            log = lines(phase)
            guard(log.count('REJOIN_OK '+phase)==1, 'phase marker')
            expected = ['REJOIN_CASE_OK '+phase+' '+item for item in CASES]
            guard(sorted(ln for ln in log if ln.startswith('REJOIN_CASE_OK '))==sorted(expected), 'cases')
            for ln in expected:
                emit(ln)
            if phase == 'verify':
                for case in CASES:
                    outline = ('REJOIN_RESERVATIONS_OK '+case+
                               ' before=3 after_first=3 after_both=3 queued=3 confirmed=3 stable=3')
                    guard(log.count(outline)==1, 'reservations')
                    emit(outline)
                guard(log.count('REJOIN_VERIFIED')==1, 'verification')
                emit('REJOIN_VERIFIED')

        start('prepare')
        guard(docker('wait',launched['prepare'])=='0','prepare')
        phase_ok('prepare')
        for phase in (*SERVICES,'verify'):
            start(phase)
        until = time.monotonic()+233
        while alive('verify'):
            guard(time.monotonic()<until and all(alive(p) for p in SERVICES), 'takeover timeout')
            time.sleep(2)
        guard(docker('wait',launched['verify'])=='0' and all(alive(p) for p in SERVICES),'verification')
        for phase in (*SERVICES,'verify'):
            phase_ok(phase)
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
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-rejoin.json'
        if sys.argv[1:] == ['build']:
            REC['build'](work,bundle='rejoin_bundle.py',pin=PIN,
                         cmd=['python','-IB','ops/cloud_run/rejoin_entry.py'],
                         phases=PHASES,restart_after=None,rehearsal=offline)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial=Rejoin(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_REJOIN_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
