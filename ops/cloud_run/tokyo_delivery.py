"""Compare the current chart reads through Chrome and an IAM-protected, temporary Cloud Run endpoint."""
import base64
import hashlib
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
RES = runpy.run_path(str(HERE / 'tokyo_resident.py'))
REC, T = RES['REC'], RES['T']
guard, emit, docker = T['guard'], T['emit'], T['docker']
Cleanup = runpy.run_path(str(HERE/'rejoin_cleanup.py'))['cleanup_checks'](T)
checks = runpy.run_path(str(HERE/'delivery_checks.py'))
browser = runpy.run_path(str(HERE/'delivery_browser.py'))['browser']
PHASES = ('prepare','primary')
PIN = 'e65490817252b6a90cf00cac96d9f52db1472527a0cc1777460bc707d895bba0'
CMD = ['python','-IB','ops/cloud_run/delivery_entry.py']

LOCAL_CLIENT = """
import base64, http.client, json, sys
method, path, headers = json.load(sys.stdin)
c = http.client.HTTPConnection('127.0.0.1',8080,timeout=15)
c.request(method,path,headers=headers)
r = c.getresponse()
print(json.dumps([r.status,{k.lower():v for k,v in r.getheaders()},base64.b64encode(r.read()).decode()]))
"""


def offline(iid, phases, restart_after):
    guard(phases == PHASES and restart_after is None, 'plan')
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
        for phase in PHASES:
            cid = launched[phase] = docker('run','-d','--network',net,'--read-only','--tmpfs',
                '/tmp:rw,nosuid,nodev,size=750m','--cpus=1','--memory=2g','--cap-drop=ALL',
                '--security-opt=no-new-privileges','-e','REC_LOCAL=yes','-e','REC_STAMP=t12345678900-2',
                '-e','PORT=8080','-e','REC_PHASE='+phase,iid)
            if phase=='prepare':
                guard(docker('wait',cid)=='0' and 'DELIVERY_PREPARED' in docker('logs',cid).splitlines(),'prepare')
        docker('exec',cid,'python','-IB','-c',"""
import socket,time
for n in range(80):
    try:
        socket.create_connection(('127.0.0.1',8080),1).close()
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError('startup')
""")
        def call(method,path,headers):
            answer = docker('exec','-i',cid,'python','-IB','-c',LOCAL_CLIENT,
                            data=json.dumps([method,path,headers]).encode())
            status, out, body = json.loads(answer)
            return status, out, base64.b64decode(body,validate=True)
        checks['check'](call)
        browser(call)
        guard(docker('inspect','--format','{{.State.Running}}',cid)=='true','server exited')
    except Exception:
        for key,cid in launched.items():
            if key!='db':
                for line in docker('logs',cid).splitlines():
                    if re.fullmatch(r'DELIVERY_(?:TRACE [a-z_]+[.]py [0-9]+|STOP [A-Za-z]+)',line):
                        emit(line)
        raise
    finally:
        for cid in reversed(list(launched.values())):
            docker('rm','-fv',cid)
        docker('volume','rm',net)
        docker('network','rm',net)


class Delivery(Cleanup, RES['Resident']):
    phases = PHASES

    def spec(self,role):
        guard(role=='primary','one chart reader')
        obj = super().spec(role)
        obj.update(ingress='INGRESS_TRAFFIC_ALL',defaultUriDisabled=False,invokerIamDisabled=False)
        return obj

    def token(self, audience):
        assertion = T['identity']('https:'+self.provider)
        response = T['http']('https://sts.googleapis.com/v1/token',body={
            'grantType':'urn:ietf:params:oauth:grant-type:token-exchange','audience':self.provider,
            'subjectTokenType':'urn:ietf:params:oauth:token-type:jwt','subjectToken':assertion,
            'requestedTokenType':'urn:ietf:params:oauth:token-type:access_token','scope':T['SCOPE']})
        email = 'emlis-trial-deploy@'+self.project+'.iam.gserviceaccount.com'
        issued = T['http']('https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/'+email+
                           ':generateIdToken',response['access_token'],{'audience':audience,'includeEmail':True})
        value = issued['token']
        claims = json.loads(base64.urlsafe_b64decode(value.split('.')[1]+'==='))
        guard(claims['aud']==audience and claims['email']==email and claims['exp']>time.time()+240,'token claims')
        return value

    def await_web(self, revision):
        # The single-repository rehearsal never keeps a service running for other callers.
        pass

    def exercise_jobs(self):
        self.run_job('prepare')
        revision = self.service('primary')
        self.stage = 'invoke chart'
        name = 'emlis-resident-primary-'+self.stamp
        host = name+'-'+self.number+'.'+T['REGION']+'.run.app'
        guard(len(host.split('.')[0])<=63 and self.created['primary']==self.location+'/services/'+name,'endpoint')
        allowed = {checks['PATH'],*(checks['PATH']+'?'+q for q in checks['QUERIES'])}
        limit = time.monotonic()+220
        def request(method,path,headers):
            guard(method in ('GET','OPTIONS','POST') and path in allowed and time.monotonic()<limit,'scope')
            connection = http.client.HTTPSConnection(host,timeout=18)
            try:
                connection.request(method,path,headers=headers)
                answer = connection.getresponse()
                data = answer.read(2**20)
                guard(len(data)<2**20 and not 300<=answer.status<400,'invalid response')
                return answer.status,{k.lower():v for k,v in answer.getheaders()},data
            finally:
                connection.close()
        self.stage = 'iam check'
        token = self.token('https://'+host)
        def call(method,path,headers):
            return request(method,path,{**headers,'X-Serverless-Authorization':'Bearer '+token})
        # Wait only for the authenticated read endpoint. Never retry any writes.
        sample = {'Origin':checks['ORIGIN'],'Authorization':'Bearer fixture-access',
                  'X-Emlis-Scenario':'before','X-Platform':'web'}
        path = checks['PATH']+'?period=today'
        for attempt in range(12):
            if call('GET',path,sample)[0]==200:
                break
            time.sleep(3)
        else:
            raise T['Stop']('invocation unavailable')
        guard(request('GET',path,{'X-Emlis-Scenario':'before'})[0] in (401,403),'anonymous reader')
        guard(request('GET',path,sample)[0] in (401,403),'missing Cloud Run identity')
        emit('TOKYO_DELIVERY_IAM_OK')
        self.stage = 'compare responses'
        checks['check'](call)
        self.stage = 'chrome'
        browser(call)
        guard(self.inspect_service('primary')==revision,'revision change')
        self.await_web(revision)
        self.remove('primary')
        emit('TOKYO_DELIVERY_VERIFIED')


if __name__ == '__main__':
    trial=None
    try:
        guard(__debug__,'checks disabled')
        work=Path(os.environ['RUNNER_TEMP'])/'emlis-delivery.json'
        if sys.argv[1:]==['build']:
            REC['build'](work,bundle='delivery_bundle.py',pin=PIN,cmd=CMD,
                         phases=PHASES,restart_after=None,rehearsal=offline)
        elif sys.argv[1:]==['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial=Delivery(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_DELIVERY_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
