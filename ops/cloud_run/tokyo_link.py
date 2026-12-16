"""Verify the sealed image on an internal Docker network before any Tokyo access."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE/'tokyo_probe.py'))
guard, emit, docker = T['guard'], T['emit'], T['docker']
ROLES = ('api','worker','push','daily')
CMD = ['python','-IB','ops/cloud_run/link_entry.py']
PIN = 'be585de387f8757f06dc138a4d8e85c2470d1f9bb5d840014e7117555213be9d'
TTL = 420


def bundle():
    flow = runpy.run_path(str(HERE/'flow_bundle.py'))
    files = flow['bundle']()
    for file in ('link_entry.py','link_database.py','link_diary.py','link_schedule.py','link_queries.json'):
        src = HERE/file
        data = flow['original_trial'](file) if file == 'link_diary.py' else src.read_bytes()
        guard(src.resolve()==src and not flow['PKG']['SECRET'].search(data) and b'\0' not in data, 'trial file')
        files['ops/cloud_run/'+file] = data
    stem, old = files['Dockerfile'].rsplit(b'\nCMD ',1)
    guard(json.loads(old) == ['python','-IB','flow_entry.py'], 'base image')
    files['Dockerfile'] = stem + b'\nCMD ' + json.dumps(CMD).encode() + b'\n'
    return files, flow['PKG']['write_tar']


def credentials(url):
    token = {r:secrets.token_hex(32) for r in ROLES}
    hashes = {k:hashlib.sha256(v.encode()).hexdigest() for k,v in token.items()}
    result = {'db':{'LINK_ROLE':'db','LINK_HASHES':json.dumps(hashes,separators=(',',':'))}}
    for r in ROLES:
        result[r] = {'LINK_ROLE':r,'LINK_PROOF':token[r],'LINK_URL':url}
    return result


def rehearse(iid):
    # No published ports, internet gateway, cloud metadata, host mounts or real credentials.
    net = 'link-'+secrets.token_hex(6)
    ids = {}
    docker('network','create','--internal',net)
    try:
        env = credentials('http://db:8080')
        def start(role):
            settings = [arg for k,v in env[role].items() for arg in ('-e',k+'='+v)]
            ids[role] = docker('run','--detach','--network',net,'--network-alias',role,
                '--read-only','--tmpfs','/tmp:rw,nosuid,nodev,size=750m','--cpus=1','--memory=2g',
                '--cap-drop=ALL','--security-opt=no-new-privileges','-e','LINK_LOCAL=yes',*settings,iid)
        start('db')
        ready = """import urllib.request as u, urllib.error, time
for i in range(100):
    try:
        if u.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status==200: break
    except OSError: time.sleep(0.5)
else: raise TimeoutError
try:
    u.urlopen('http://127.0.0.1:8080/check', data=b'{}', timeout=2)
except urllib.error.HTTPError as e: assert e.code==403
else: raise RuntimeError"""
        docker('exec',ids['db'],'python','-IB','-c',ready)
        for role in ROLES:
            start(role)
        remaining = set(ROLES)
        deadline = time.monotonic()+395
        while remaining:
            time.sleep(2)
            guard(time.monotonic()<deadline, 'rehearsal timeout')
            for role in list(remaining):
                state = json.loads(docker('inspect','-f','{{json .State}}',ids[role]))
                if not state['Running']:
                    output = docker('logs',ids[role]).splitlines()
                    guard(state['ExitCode']==0 and 'LINK_OK '+role in output, 'rehearsal '+role)
                    remaining.remove(role)
                    emit('OFFLINE_LINK_OK',role)
    except Exception:
        for role,cid in ids.items():
            for line in docker('logs',cid).splitlines():
                if re.fullmatch(r'LINK_TRACE (?:test|link)_[a-z_]+\.py [0-9]+',line):
                    emit(role,line)
        raise
    finally:
        if ids:
            docker('rm','-f',*ids.values())
        docker('network','rm',net)


def build(work):
    files, writer = bundle()
    with tempfile.TemporaryFile() as context:
        writer(files,context)
        context.seek(0)
        guard(hashlib.file_digest(context,'sha256').hexdigest()==PIN,'bundle')
        context.seek(0)
        result = subprocess.run(['docker','build','--quiet','-'],stdin=context,timeout=540,
            capture_output=True,text=True,env={k:os.environ[k] for k in ('HOME','PATH')})
    iid = result.stdout.strip()
    guard(result.returncode==0 and re.fullmatch('sha256:[0-9a-f]{64}',iid),'build')
    obj, = json.loads(docker('image','inspect',iid))
    cfg = obj['Config']
    guard(obj['Size']<=1024**3 and obj['Architecture']=='amd64' and obj['Os']=='linux'
          and cfg['Cmd']==CMD and cfg['User']=='65532:65532' and not cfg.get('Entrypoint')
          and not cfg.get('ExposedPorts') and not cfg.get('Volumes'),'image')
    emit('LINK_BUILD_OK',obj['Size'])
    rehearse(iid)
    work.write_text(json.dumps({'worker':iid}))


class Link(T['Trial']):
    roles = ('worker',)

    def __init__(self, target):
        guard(os.environ['GITHUB_RUN_ATTEMPT']=='2','single attempt')
        super().__init__(target)
        self.service = 'emlis-probe-api-'+self.stamp
        self.url = 'https://'+self.service+'-'+self.number+'.'+T['REGION']+'.run.app'
        self.settings = credentials(self.url)

    def create(self, role):
        database = role=='db'
        account = 'api' if database else role
        name = self.service if database else 'emlis-link-'+role+'-'+self.stamp
        root = self.location+('/services' if database else '/jobs')
        path = root+'/'+name
        self.stage = 'create '+role
        image = T['HOST']+'/'+self.project+'/emlis-check/emlis-probe-worker@'+self.images['worker']
        env = [{'name':k,'value':v} for k,v in self.settings[role].items()]
        container = {'image':image,'resources':{'limits':{'cpu':'1','memory':'2Gi'}},'env':env}
        identity = 'emlis-probe-'+account+'@'+self.project+'.iam.gserviceaccount.com'
        unit = {'serviceAccount':identity,'containers':[container]}
        body = {'labels':{'emlis-trial':self.stamp}}
        if database:
            container['resources'].update(cpuIdle=True,startupCpuBoost=False)
            container.update(ports=[{'containerPort':8080}],startupProbe={
                'httpGet':{'path':'/healthz','port':8080},'periodSeconds':5,'timeoutSeconds':3,'failureThreshold':20})
            unit.update(timeout='45s',maxInstanceRequestConcurrency=8,scaling={'minInstanceCount':0,'maxInstanceCount':1})
            body.update(ingress='INGRESS_TRAFFIC_ALL',template=unit)
        else:
            unit.update(timeout=str(TTL)+'s',maxRetries=0)
            body.update(template={'parallelism':1,'taskCount':1,'template':unit})
        # Track only fresh names. Never remove an existing resource on a conflict.
        try:
            self.request('deploy',path)
        except T['error'].HTTPError as exc:
            if exc.code != 404:
                raise
        else:
            raise T['Stop']('name in use')
        self.created[role] = path
        try:
            op = self.request('deploy',root+('?serviceId=' if database else '?jobId=')+name,body)
        except T['error'].HTTPError as exc:
            if exc.code == 409:
                self.created.pop(role)
            raise
        self.wait(op)
        self.stage = 'verify '+role
        state = self.request('deploy',path)
        guard(state['labels'].get('emlis-trial')==self.stamp and not state.get('reconciling')
              and state['terminalCondition']['state']=='CONDITION_SUCCEEDED','not ready')
        actual = state['template'] if database else state['template']['template']
        c, = actual['containers']
        limits = c['resources']['limits']
        guard(c['image']==image and actual['serviceAccount']==identity and not actual.get('volumes')
              and not any(c.get(k) for k in ('command','args','volumeMounts'))
              and len(c['env'])==len(env) and {e['name']:e['value'] for e in c['env']}==self.settings[role]
              and limits.get('cpu') in ('1','1000m') and limits.get('memory') in ('2Gi','2048Mi')
              and set(limits)=={'cpu','memory'}, 'unit')
        if database:
            guard(state.get('ingress')=='INGRESS_TRAFFIC_ALL' and not state.get('invokerIamDisabled')
                  and not state.get('defaultUriDisabled') and not state.get('customAudiences')
                  and actual['scaling']['maxInstanceCount']==1 and not actual['scaling'].get('minInstanceCount')
                  and c['startupProbe']['httpGet']['path']=='/healthz'
                  and state['latestReadyRevision']==state['latestCreatedRevision'],'authenticated service')
            emit('TOKYO_DB_READY')
        else:
            guard(state['template']['taskCount']==state['template']['parallelism']==1
                  and not actual.get('maxRetries') and actual['timeout']==str(TTL)+'s','job limits')
            emit('JOB_READY',role)
        return state['etag']

    def start(self, images):
        self.precheck()
        try:
            self.upload(images)
            self.create('db')
            tags = {r:self.create(r) for r in ROLES}
            runs = {}
            for r in ROLES:
                self.stage = 'execute '+r
                runs[r] = self.request('deploy',self.created[r]+':run',{'etag':tags[r]})
                emit('RUN_ONCE',r)
            deadline = time.monotonic()+TTL+120
            while runs:
                guard(time.monotonic()<deadline,'trial timeout')
                time.sleep(4)
                for r,op in list(runs.items()):
                    self.stage = 'result '+r
                    if not op.get('done'):
                        name = op['name']
                        guard(re.fullmatch(r'projects/[^/]+/locations/asia-northeast1/operations/[A-Za-z0-9_.:-]+',name)
                              and name.split('/')[1] in (self.project,self.number),'operation path')
                        op = self.request('deploy',name)
                        runs[r] = op
                    if op.get('done'):
                        result = self.wait(op)
                        guard(result.get('completionTime') and result.get('succeededCount')==1
                              and not result.get('failedCount') and not result.get('retriedCount'),'task incomplete')
                        emit('TOKYO_LINK_OK',r)
                        del runs[r]
            emit('TOKYO_LINK_VERIFIED 3_plans 3_replays 3_restarts plus_notification plus_daily')
        except Exception as exc:
            T['report'](self.stage,exc)
            raise T['Stop']('incomplete') from None
        finally:
            failed = False
            for r in reversed(list(self.created)):
                try:
                    self.remove(r)
                except Exception as exc:
                    T['report'](self.stage,exc)
                    failed = True
            for r in self.uploads:
                try:
                    self.remove_image(r)
                except Exception as exc:
                    T['report'](self.stage,exc)
                    failed = True
            guard(not failed,'cleanup incomplete')
        emit('TOKYO_LINK_CLEAN')


if __name__=='__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-link-build.json'
        if sys.argv[1:]==['build']:
            build(work)
        elif sys.argv[1:]==['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Link(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
