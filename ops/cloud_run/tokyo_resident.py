"""Bounded trial of two continuously running private Cloud Run services.

Only the second invocation, pinned by the project owner, touches Google.
Creation is checked before the verify job releases the synthetic input.
"""
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import time
from urllib.error import HTTPError, URLError

HERE = Path(__file__).resolve().parent
REC = runpy.run_path(str(HERE/'tokyo_recover.py'))
T = REC['T']
guard, emit, docker = T['guard'], T['emit'], T['docker']
ENTRY = runpy.run_path(str(HERE/'resident_entry.py'))
PHASES, CASES, SERVICES = ENTRY['PHASES'], ENTRY['CASES'], ENTRY['SERVICES']
PIN = '262399ef83ddeef7bcf95bfe90194a22536a4c1d2b25796aab6d917440207779'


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
                if re.fullmatch(r'RESIDENT_(?:TRACE [a-z_]+\.py [0-9]+|STOP [A-Za-z]+)',line):
                    emit(line)

        def alive(phase):
            return docker('inspect','--format','{{.State.Running}}',launched[phase])=='true'

        def phase_ok(phase):
            log = lines(phase)
            if phase == 'primary':
                guard(log.count('RESIDENT_CRASH_WINDOW')==1,'crash window')
            else:
                guard(log.count('RESIDENT_OK '+phase)==1,'phase marker')
            names = CASES[::-1] if phase=='standby' else CASES
            expected = ['RESIDENT_CASE_OK '+phase+' '+item for item in names
                        if (phase,item)!=('primary','loop')]
            guard([ln for ln in log if ln.startswith('RESIDENT_CASE_OK ')]==expected,'case count')
            for ln in expected:
                emit(ln)
            for role, flag in [('standby','RESIDENT_STANDBY_WAITING'),('standby','RESIDENT_OWNER_CHANGED'),
                               ('verify','RESIDENT_VERIFIED')]:
                if role==phase:
                    guard(log.count(flag)==1,'witness')
                    emit(flag)

        start('prepare')
        guard(docker('wait',launched['prepare'])=='0','prepare')
        phase_ok('prepare')
        start('primary')
        start('standby')
        start('verify')
        until = time.monotonic()+127
        while 'RESIDENT_CRASH_WINDOW' not in lines('primary'):
            guard(time.monotonic()<until and all(alive(p) for p in (*SERVICES,'verify')),'early exit')
            time.sleep(.5)
        docker('kill','--signal=KILL',launched['primary'])
        guard(docker('wait',launched['primary'])=='137','forced stop')
        phase_ok('primary')
        emit('RESIDENT_PRIMARY_KILLED')
        until = time.monotonic()+214
        while alive('verify'):
            guard(time.monotonic()<until and alive('standby'),'takeover timeout')
            time.sleep(2)
        guard(docker('wait',launched['verify'])=='0' and alive('standby'),'verification')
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


class Resident(REC['Recovery']):
    phases = PHASES
    restart_after = None

    def __init__(self,target):
        super().__init__(target)
        self.unconfirmed=set()

    def may_create(self,phase):
        return (phase=='prepare' and not self.created) or (phase=='verify' and set(self.created)==set(SERVICES))

    def spec(self,role):
        guard(role in SERVICES,'service role')
        image=T['HOST']+'/'+self.project+'/emlis-check/emlis-probe-worker@'+self.images['worker']
        settings={'REC_PROJECT':self.project,'REC_NUMBER':self.number,'REC_PHASE':role,'REC_STAMP':self.stamp}
        container={
            'image':image, 'ports':[{'containerPort':8080}],
            'env':[{'name':k,'value':v} for k,v in settings.items()],
            'resources':{'limits':{'cpu':'1','memory':'2Gi'},'cpuIdle':False,'startupCpuBoost':False},
            'volumeMounts':[{'name':'cloudsql','mountPath':'/cloudsql'}],
            'startupProbe':{'tcpSocket':{'port':8080},'periodSeconds':4,'timeoutSeconds':3,'failureThreshold':20},
        }
        return {
            'labels':{'emlis-trial':self.stamp}, 'ingress':'INGRESS_TRAFFIC_INTERNAL_ONLY',
            'defaultUriDisabled':True,
            'scaling':{'scalingMode':'MANUAL','manualInstanceCount':1},
            'template':{
                'serviceAccount':'emlis-probe-worker@'+self.project+'.iam.gserviceaccount.com',
                'executionEnvironment':'EXECUTION_ENVIRONMENT_GEN2',
                'containers':[container],'timeout':'30s','maxInstanceRequestConcurrency':1,
                'volumes':[{'name':'cloudsql','cloudSqlInstance':{'instances':[self.conn]}}],
            },
        }

    def inspect_service(self,role):
        self.stage='check resident '+role
        state=self.request('deploy',self.created[role])
        expected=self.spec(role)
        scale=state['scaling']
        guard(state['labels'].get('emlis-trial')==self.stamp and not state.get('reconciling')
              and state['terminalCondition']['state']=='CONDITION_SUCCEEDED'
              and state.get('latestReadyRevision') and state['latestReadyRevision']==state['latestCreatedRevision']
              and state['ingress']==expected['ingress'] and state.get('defaultUriDisabled',False) is expected['defaultUriDisabled']
              and not state.get('invokerIamDisabled') and not state.get('customAudiences')
              and scale['scalingMode']=='MANUAL' and scale['manualInstanceCount']==1,'private service')
        unit=state['template']
        c,=unit['containers']
        v,=unit['volumes']
        m,=c['volumeMounts']
        p,=c['ports']
        wanted=expected['template']['containers'][0]
        limits=c['resources']['limits']
        guard(unit['serviceAccount']==expected['template']['serviceAccount']
              and unit['executionEnvironment']==expected['template']['executionEnvironment']
              and v['name']==m['name']=='cloudsql' and m['mountPath']=='/cloudsql'
              and v['cloudSqlInstance']['instances']==[self.conn]
              and p['containerPort']==8080 and c['image']==wanted['image']
              and unit['timeout']=='30s' and unit['maxInstanceRequestConcurrency']==1
              and c['startupProbe']['tcpSocket']['port']==8080
              and not c.get('command') and not c.get('args') and len(c['env'])==4
              and {e['name']:e['value'] for e in c['env']}=={e['name']:e['value'] for e in wanted['env']}
              and not c['resources'].get('cpuIdle') and not c['resources'].get('startupCpuBoost')
              and limits.get('cpu') in ('1','1000m') and limits.get('memory') in ('2Gi','2048Mi')
              and set(limits)=={'cpu','memory'},'service configuration')
        return state['latestReadyRevision']

    def service(self,role):
        self.stage='create resident '+role
        guard(role in SERVICES and role not in self.created,'unique service')
        name='emlis-resident-'+role+'-'+self.stamp
        root=self.location+'/services'
        path=root+'/'+name
        body=self.spec(role)
        try:
            self.request('deploy',path)
        except HTTPError as exc:
            if exc.code!=404:
                raise
        else:
            raise T['Stop']('existing service')
        self.created[role]=path
        self.unconfirmed.add(role)
        try:
            op=self.request('deploy',root+'?serviceId='+name,body)
        except HTTPError as exc:
            if exc.code==409:
                self.created.pop(role)
                self.unconfirmed.discard(role)
            raise
        self.wait(op,seconds=145)
        revision=self.inspect_service(role)
        self.unconfirmed.discard(role)
        emit('TOKYO_RESIDENT_READY',role,self.images['worker'])
        return revision

    def remove(self,role):
        if role in self.unconfirmed:
            # A timeout may have hidden a successful create. An early 404
            # is insufficient evidence that a billed service is absent.
            path=self.created[role]
            for attempt in range(6):
                try:
                    self.request('deploy',path)
                    break
                except HTTPError as exc:
                    if exc.code not in (404,409,429,500,502,503,504):
                        raise
                except (URLError,TimeoutError,ConnectionError):
                    if attempt==5:
                        raise
                if attempt<5:
                    time.sleep(5)
            else:
                raise T['Stop']('unconfirmed service create '+role)
        if role in SERVICES:
            self.stage='remove resident '+role
            for attempt in range(4):
                try:
                    super().remove(role)
                    self.unconfirmed.discard(role)
                    return
                except HTTPError as exc:
                    if attempt==3 or exc.code not in (409,429,500,502,503,504):
                        raise
                    time.sleep(5)
                except (URLError,TimeoutError,ConnectionError):
                    if attempt==3:
                        raise
                    time.sleep(5)
        else:
            super().remove(role)

    def exercise_jobs(self):
        self.run_job('prepare')
        revisions={role:self.service(role) for role in SERVICES}
        self.run_job('verify')
        for role in SERVICES:
            guard(self.inspect_service(role)==revisions[role],'revision change')
        emit('TOKYO_RESIDENT_VERIFIED')
        for role in SERVICES:
            self.remove(role)


if __name__ == '__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-resident.json'
        if sys.argv[1:] == ['build']:
            REC['build'](work,bundle='resident_bundle.py',pin=PIN,
                         cmd=['python','-IB','ops/cloud_run/resident_entry.py'],
                         phases=PHASES,restart_after=None,rehearsal=offline)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial=Resident(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
