"""One managed Tokyo recovery rehearsal. No business endpoints or real entries."""
import base64
from datetime import datetime, timezone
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
from urllib import error, parse

HERE=Path(__file__).resolve().parent
T=runpy.run_path(str(HERE/'tokyo_probe.py'))
guard,emit,docker=T['guard'],T['emit'],T['docker']
PHASES=runpy.run_path(str(HERE/'recover_entry.py'))['PHASES']
PIN='117acdf4ba8699b645d03eddd6d8a542617131bc7edb7ad361f544fc199a59b5'
CMD=['python','-IB','ops/cloud_run/recover_entry.py']
SECONDS=240
REGION=T['REGION']
SQL='https://sqladmin.googleapis.com/v1/projects/'
SM='https://secretmanager.googleapis.com/v1/projects/'


def offline(iid):
    # Fresh, network-isolated PG17 on a separate volume, no secret from Google.
    net='pg-'+secrets.token_hex(6)
    docker('pull','postgres:17-bookworm')
    docker('network','create','--internal',net)
    db=None
    try:
        docker('volume','create',net)
        db=docker('run','-d','--network',net,'--network-alias','pg','--mount',
                  'type=volume,source='+net+',target=/var/lib/postgresql/data',
                  '-e','POSTGRES_PASSWORD=local-only-setup','postgres:17-bookworm',
                  '-c','log_min_error_statement=panic','-c','jit=off')
        def ready():
            docker('exec',db,'bash','-ec',
                   'for i in {1..60}; do pg_isready -h 127.0.0.1 -U postgres && exit 0; sleep 1; done; exit 1')
        ready()
        docker('exec',db,'psql','-U','postgres','-v','ON_ERROR_STOP=1','-c',
            "create role fixture login createdb createrole nosuperuser nobypassrls password 'only-local-rehearsal'")
        for phase in PHASES:
            p=subprocess.run(['docker','run','--rm','--network',net,'--read-only','--tmpfs',
                '/tmp:rw,nosuid,nodev,size=750m','--cpus=1','--memory=2g','--cap-drop=ALL',
                '--security-opt=no-new-privileges','-e','REC_LOCAL=yes','-e','REC_STAMP=t12345678900-2',
                '-e','REC_PHASE='+phase,iid],timeout=SECONDS,capture_output=True,text=True,
                env={k:os.environ[k] for k in ('PATH','HOME')})
            for line in (p.stdout+'\n'+p.stderr).splitlines():
                if re.fullmatch(r'RECOVERY_(?:TRACE [a-z_]+\.py [0-9]+|STOP [A-Za-z]+)',line):
                    emit(line)
            guard(not p.returncode and 'RECOVERY_OK '+phase in p.stdout.splitlines(),'offline '+phase)
            emit('OFFLINE_RECOVERY_OK',phase)
            if phase=='reply':
                docker('kill','--signal=KILL',db)
                docker('start',db)
                ready()
                emit('OFFLINE_POSTGRES_RESTARTED')
    finally:
        if db:
            docker('rm','-fv',db)
        docker('volume','rm',net)
        docker('network','rm',net)


def build(work):
    m=runpy.run_path(str(HERE/'recover_bundle.py'))
    with tempfile.TemporaryFile() as src:
        m['PKG']['write_tar'](m['bundle'](),src)
        src.seek(0)
        guard(hashlib.file_digest(src,'sha256').hexdigest()==PIN,'bundle')
        src.seek(0)
        p=subprocess.run(['docker','build','--quiet','-'],stdin=src,timeout=540,capture_output=True,
            text=True,env={k:os.environ[k] for k in ('PATH','HOME')})
    iid=p.stdout.strip()
    guard(not p.returncode and re.fullmatch('sha256:[0-9a-f]{64}',iid),'build')
    obj,=json.loads(docker('image','inspect',iid))
    cfg=obj['Config']
    guard(obj['Size']<=1024**3 and obj['Architecture']=='amd64' and obj['Os']=='linux'
          and cfg['Cmd']==CMD and cfg['User']=='65532:65532' and not cfg.get('Entrypoint')
          and not cfg.get('ExposedPorts') and not cfg.get('Volumes'),'image')
    emit('RECOVERY_BUILD_OK',obj['Size'])
    offline(iid)
    work.write_text(json.dumps({'worker':iid}))


class Recovery(T['Trial']):
    roles=('worker',)

    def __init__(self,target):
        guard(os.environ['GITHUB_RUN_ATTEMPT']=='2','single attempt')
        super().__init__(target)
        self.name='emlis-r-'+self.stamp
        self.secret=SM+self.number+'/secrets/'+self.name
        self.base=SQL+self.project
        self.server=self.base+'/instances/'+self.name
        self.conn=self.project+':'+REGION+':'+self.name
        self.labels={'emlis':'recovery','trial':self.stamp,'commit':os.environ['GITHUB_SHA']}
        self.tag={**self.labels,'nonce':secrets.token_hex(12)}
        self.pending=False
        self.seen=False
        self.owned_secret=False

    def call(self,url,body=None,method=None):
        guard(url.startswith((self.secret,self.base+'/')),'scope')
        for n in range(4):
            try:
                return T['http'](url,self.credential('deploy'),body,method)
            except error.HTTPError as exc:
                if n==3 or body is not None or method or exc.code not in (429,500,502,503,504):
                    raise
            except (TimeoutError, error.URLError):
                if n==3 or body is not None or method: raise
            time.sleep(4)

    def inspect_secret(self,initial=False):
        self.stage='secret check'
        data=self.call(self.secret)
        guard(data['name']=='projects/'+self.number+'/secrets/'+self.name and data['labels']==self.labels
              and data['replication']['userManaged']['replicas']==[{'location':REGION}],'secret ownership')
        self.owned_secret=True
        if initial:
            expires=datetime.fromisoformat(data['expireTime'].replace('Z','+00:00'))
            left=(expires-datetime.now(timezone.utc)).total_seconds()
            guard(5400<=left<=7200,'grant window')
        return data['etag']

    def remove_secret(self):
        etag=self.inspect_secret()
        self.stage='secret delete'
        self.call(self.secret+'?'+parse.urlencode({'etag':etag}),method='DELETE')
        try:
            self.call(self.secret)
        except error.HTTPError as exc:
            if exc.code!=404: raise
        else:
            raise T['Stop']('secret present')
        emit('TRIAL_SECRET_REMOVED')

    def poll(self,op,limit):
        name=op.get('name','')
        guard(re.fullmatch('[a-zA-Z0-9_.:-]{3,180}',name) and op.get('targetId')==self.name
              and op.get('targetProject')==self.project,'sql operation')
        until=time.monotonic()+limit
        while op.get('status')!='DONE':
            guard(time.monotonic()<until,'sql timeout')
            time.sleep(8)
            op=self.call(self.base+'/operations/'+name)
        if op.get('error',{}).get('errors'):
            code=str(op['error']['errors'][0].get('code',''))
            raise T['Stop']('sql operation '+(code if re.fullmatch('[A-Z_]{2,60}',code) else 'error'))

    def inspect(self,state):
        guard(state.get('name')==self.name and state.get('project')==self.project
              and state.get('region')==REGION and all(state['settings']['userLabels'].get(k)==v
                   for k,v in self.tag.items()),'db ownership')
        self.seen=True

    def available(self):
        for n in range(31):
            state=self.call(self.server)
            self.inspect(state)
            if state.get('state')=='RUNNABLE': break
            time.sleep(4)
        s=state['settings']
        ip=s['ipConfiguration']
        backup=s.get('backupConfiguration',{})
        guard(state.get('state')=='RUNNABLE' and state['databaseVersion']=='POSTGRES_17'
              and state.get('connectionName')==self.conn and s.get('tier')=='db-f1-micro'
              and s['edition']=='ENTERPRISE' and s.get('availabilityType')=='ZONAL'
              and str(s.get('dataDiskSizeGb'))=='10' and s.get('dataDiskType')=='PD_SSD'
              and not s.get('storageAutoResize') and not s.get('deletionProtectionEnabled')
              and s.get('connectorEnforcement')=='REQUIRED' and not ip.get('authorizedNetworks')
              and ip.get('sslMode') in ('ENCRYPTED_ONLY','TRUSTED_CLIENT_CERTIFICATE_REQUIRED')
              and not backup.get('enabled') and not backup.get('pointInTimeRecoveryEnabled')
              and not s.get('finalBackupConfig',{}).get('enabled'),'sql configuration')

    def launch(self):
        self.stage='secret version'
        data=self.call(self.secret+'/versions/1:access')
        guard(data['name']=='projects/'+self.number+'/secrets/'+self.name+'/versions/1','version')
        password=base64.b64decode(data['payload']['data'],validate=True).decode('ascii')
        guard(re.fullmatch('[a-zA-Z0-9]{56}',password),'password format')
        self.stage='create postgres'
        settings={'edition':'ENTERPRISE','tier':'db-f1-micro','availabilityType':'ZONAL',
            'dataDiskType':'PD_SSD','dataDiskSizeGb':'10','storageAutoResize':False,
            'userLabels':self.tag,'connectorEnforcement':'REQUIRED','deletionProtectionEnabled':False,
            'ipConfiguration':{'ipv4Enabled':True,'authorizedNetworks':[],'sslMode':'ENCRYPTED_ONLY'},
            'backupConfiguration':{'enabled':False,'pointInTimeRecoveryEnabled':False},
            'finalBackupConfig':{'enabled':False}}
        self.pending=True
        try:
            op=self.call(self.base+'/instances',{'name':self.name,'region':REGION,'databaseVersion':'POSTGRES_17',
                         'settings':settings,'rootPassword':password})
        except error.HTTPError as exc:
            if exc.code in (400,401,403,404,409,412,422,429):
                self.pending=False
            raise
        del password,data
        emit('SQL_CREATE_ACCEPTED')
        self.stage='wait postgres'
        self.poll(op,960)
        self.stage='verify postgres'
        self.available()
        emit('TOKYO_POSTGRES_READY')

    def restart(self):
        self.stage='postgres restart'
        self.available()
        self.poll(self.call(self.server+'/restart',method='POST'),540)
        self.available()
        emit('TOKYO_POSTGRES_RESTARTED')

    def drop(self):
        self.stage='delete postgres'
        until=time.monotonic()+850
        deleted=False
        while time.monotonic()<until:
            try:
                item=self.call(self.server)
            except error.HTTPError as exc:
                if exc.code==404 and (self.seen or deleted):
                    emit('POSTGRES_REMOVED')
                    return
                if deleted and exc.code==403:
                    emit('POSTGRES_DELETE_OPERATION_DONE')
                    return
                if exc.code==404 and not self.seen:
                    time.sleep(9)
                    continue
                raise
            self.inspect(item)
            if item.get('state') in ('PENDING_CREATE','PENDING_DELETE') or deleted:
                time.sleep(9)
                continue
            try:
                op=self.call(self.server,method='DELETE')
            except error.HTTPError as exc:
                if exc.code not in (409,429,500,502,503,504): raise
                time.sleep(10)
                continue
            emit('SQL_DELETE_ACCEPTED')
            try:
                self.poll(op,650)
                deleted=True
            except error.HTTPError as exc:
                if exc.code not in (403,404): raise
            time.sleep(4)
        raise T['Stop']('deletion unconfirmed')

    def run_job(self,phase):
        guard(phase in PHASES and not self.created,'isolated phase')
        root=self.location+'/jobs'
        name='emlis-recover-'+phase+'-'+self.stamp
        path=root+'/'+name
        self.stage='new job '+phase
        image=T['HOST']+'/'+self.project+'/emlis-check/emlis-probe-worker@'+self.images['worker']
        settings={'REC_PROJECT':self.project,'REC_NUMBER':self.number,'REC_PHASE':phase,'REC_STAMP':self.stamp}
        env=[{'name':k,'value':v} for k,v in settings.items()]
        mounts=[{'name':'cloudsql','mountPath':'/cloudsql'}]
        volumes=[{'name':'cloudsql','cloudSqlInstance':{'instances':[self.conn]}}]
        container={'image':image,'resources':{'limits':{'cpu':'1','memory':'2Gi'}},
                   'env':env,'volumeMounts':mounts}
        identity='emlis-probe-worker@'+self.project+'.iam.gserviceaccount.com'
        unit={'serviceAccount':identity,'containers':[container],'volumes':volumes,
              'timeout':str(SECONDS)+'s','maxRetries':0}
        body={'labels':{'emlis-trial':self.stamp},'template':{'taskCount':1,'parallelism':1,'template':unit}}
        try:
            self.request('deploy',path)
        except error.HTTPError as exc:
            if exc.code!=404: raise
        else:
            raise T['Stop']('existing job')
        self.created[phase]=path
        try:
            op=self.request('deploy',root+'?jobId='+name,body)
        except error.HTTPError as exc:
            if exc.code==409: self.created.pop(phase)
            raise
        self.wait(op,seconds=160)
        state=self.request('deploy',path)
        guard(state['labels'].get('emlis-trial')==self.stamp and not state.get('reconciling')
              and state['terminalCondition']['state']=='CONDITION_SUCCEEDED','job readiness')
        actual=state['template']['template']
        c,=actual['containers']
        vol,=actual['volumes']
        mount,=c['volumeMounts']
        limits=c['resources']['limits']
        guard(c['image']==image and actual['serviceAccount']==identity and vol['name']==mount['name']=='cloudsql'
              and vol['cloudSqlInstance']['instances']==[self.conn] and mount['mountPath']=='/cloudsql'
              and not c.get('command') and not c.get('args') and len(c['env'])==4
              and {e['name']:e['value'] for e in c['env']}==settings
              and limits.get('cpu') in ('1','1000m') and limits.get('memory') in ('2Gi','2048Mi')
              and set(limits)=={'cpu','memory'} and state['template']['taskCount']==state['template']['parallelism']==1
              and not actual.get('maxRetries') and actual['timeout']==str(SECONDS)+'s','job configuration')
        self.stage='start '+phase
        emit('START_ONCE',phase)
        result=self.wait(self.request('deploy',path+':run',{'etag':state['etag']}),seconds=SECONDS+100)
        guard(result.get('completionTime') and result.get('succeededCount')==1
              and not result.get('failedCount') and not result.get('retriedCount'),'task failed')
        emit('TOKYO_RECOVERED',phase)
        self.remove(phase)

    def start(self,images):
        self.precheck()
        try:
            self.inspect_secret(initial=True)
            self.upload(images)
            self.launch()
            for phase in PHASES:
                self.run_job(phase)
                if phase=='reply':
                    self.restart()
            emit('TOKYO_RESTORE_VERIFIED')
        except Exception as exc:
            T['report'](self.stage,exc)
            raise T['Stop']('incomplete') from None
        finally:
            failed=False
            def clean(f,*args):
                nonlocal failed
                try: f(*args)
                except Exception as exc:
                    T['report'](self.stage,exc)
                    failed=True
            for phase in list(self.created):
                clean(self.remove,phase)
            if self.pending:
                clean(self.drop)
            if self.owned_secret:
                clean(self.remove_secret)
            for role in self.uploads:
                clean(self.remove_image,role)
            guard(not failed,'cleanup incomplete')
        emit('TOKYO_RECOVERY_CLEAN')


if __name__=='__main__':
    trial=None
    try:
        work=Path(os.environ['RUNNER_TEMP'])/'emlis-recovery.json'
        if sys.argv[1:]==['build']:
            build(work)
        elif sys.argv[1:]==['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial=Recovery(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
