"""Prove overlap, an unclean active exit and an automatic takeover on one PG17."""
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
REC = runpy.run_path(str(HERE/'tokyo_recover.py'))
T = REC['T']
guard, emit, docker = T['guard'], T['emit'], T['docker']
ENTRY = runpy.run_path(str(HERE/'failover_entry.py'))
PHASES, CASES = ENTRY['PHASES'], ENTRY['CASES']
PIN = '02cace09fd86b29eefc0ab9e08656eab9102fe4647e81e5284808ecad6d9f00f'


def offline(iid, phases, restart_after):
    guard(phases == PHASES and restart_after is None, 'plan')
    net = 'pg-' + secrets.token_hex(6)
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
                '-e','REC_PHASE='+phase,iid)

        def lines(phase):
            return docker('logs',launched[phase]).splitlines()

        def finish(phase):
            status = docker('wait',launched[phase])
            log = lines(phase)
            for ln in log:
                if re.fullmatch(r'FAILOVER_(?:TRACE [a-z_]+\.py [0-9]+|STOP [A-Za-z]+)',ln):
                    emit(ln)
            if phase == 'primary':
                guard(status == '137' and log.count('FAILOVER_CRASH_WINDOW') == 1,'forced stop')
            else:
                guard(status == '0' and log.count('FAILOVER_OK '+phase) == 1,'phase '+phase)
            cases = [ln for ln in log if ln.startswith('FAILOVER_CASE_OK ')]
            guard(cases == ['FAILOVER_CASE_OK '+phase+' '+case for case in CASES],'case count')
            for ln in cases:
                emit(ln)
            for label, flag in [('standby','FAILOVER_AUTO_CLAIM'), ('verify','FAILOVER_VERIFIED')]:
                if phase == label:
                    guard(log.count(flag)==1,'evidence')
                    emit(flag)

        start('prepare')
        finish('prepare')
        start('primary')
        start('standby')
        deadline = time.monotonic() + 170
        while 'FAILOVER_CRASH_WINDOW' not in lines('primary'):
            guard(time.monotonic()<deadline,'no crash window')
            for phase in ('primary','standby'):
                if docker('inspect','--format','{{.State.Running}}',launched[phase]) != 'true':
                    finish(phase)
                    raise T['Stop']('early exit')
            time.sleep(0.5)
        docker('kill','--signal=KILL',launched['primary'])
        finish('primary')
        emit('FAILOVER_PRIMARY_KILLED')
        finish('standby')
        start('verify')
        finish('verify')
    finally:
        for cid in reversed(list(launched.values())):
            docker('rm','-fv',cid)
        docker('volume','rm',net)
        docker('network','rm',net)


class Failover(REC['Recovery']):
    phases = PHASES
    restart_after = None

    def may_create(self, phase):
        return not self.created or (phase=='standby' and set(self.created)=={'primary'})

    def check_execution(self, result, image, failed):
        container, = result['template']['containers']
        guard(result.get('completionTime') and result.get('taskCount') == 1
              and container['image'] == image and not result.get('retriedCount')
              and not result.get('cancelledCount') and not result.get('runningCount')
              and result.get('failedCount',0) == int(failed)
              and result.get('succeededCount',0) == int(not failed),'execution outcome')

    def stopped(self, path, image):
        # The deliberate non-zero exit is verified against the execution.
        # Its failed operation is never retried. The final verifier must
        # independently prove both the witness and the interrupted write.
        deadline = time.monotonic()+95
        job = path.rsplit('/',1)[1]
        while time.monotonic()<deadline:
            state = self.request('deploy',path)
            guard(state['labels'].get('emlis-trial')==self.stamp,'owner')
            name = state.get('latestCreatedExecution',{}).get('name','')
            if name:
                short = name.rsplit('/',1)[-1]
                guard(re.fullmatch(re.escape(job)+r'-[a-z0-9-]+',short),'execution name')
                result = self.request('deploy',path+'/executions/'+short)
                if result.get('completionTime'):
                    self.check_execution(result,image,True)
                    emit('TOKYO_ACTIVE_STOPPED_ONCE',self.images['worker'])
                    return
            time.sleep(3)
        raise T['Stop']('active status timeout')

    def exercise_jobs(self):
        self.run_job('prepare')
        pair = {phase:self.provision(phase) for phase in ('primary','standby')}
        ops = {}
        for phase, (path,etag,image) in pair.items():
            self.stage = 'start '+phase
            emit('START_ONCE',phase)
            ops[phase] = self.request('deploy',path+':run',{'etag':etag})
        self.stage = 'automatic takeover'
        result = self.wait(ops['standby'],seconds=REC['SECONDS']+100)
        self.check_execution(result,pair['standby'][2],False)
        emit('TOKYO_STANDBY_RECOVERED',self.images['worker'])
        self.stage = 'confirm active exit'
        self.stopped(pair['primary'][0],pair['primary'][2])
        self.remove('primary')
        self.remove('standby')
        self.run_job('verify')
        emit('TOKYO_FAILOVER_VERIFIED')


if __name__ == '__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-failover.json'
        if sys.argv[1:] == ['build']:
            REC['build'](work, bundle='failover_bundle.py', pin=PIN,
                         cmd=['python','-IB','ops/cloud_run/failover_entry.py'],
                         phases=PHASES, restart_after=None, rehearsal=offline)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT'] == '1':
                T['identity']('urn:emlis:tokyo-offline')
                T['emit']('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Failover(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
