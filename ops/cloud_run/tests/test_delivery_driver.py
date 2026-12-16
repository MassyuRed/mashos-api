"""Simulate the pinned Tokyo driver without Docker or Google requests."""
import hashlib
from pathlib import Path
import runpy
from urllib.error import HTTPError

import pytest

OPS = Path(__file__).resolve().parents[1]
DRIVER = runpy.run_path(str(OPS/'tokyo_delivery.py'))
Delivery, T = DRIVER['Delivery'], DRIVER['T']
PROJECT = 'synthetic-fixture'
NUMBER = '123456789011'
RUN = '49999999999'


@pytest.fixture
def plan(monkeypatch):
    monkeypatch.setitem(T['PLAN'],'PROJECT_HASH',hashlib.sha256(PROJECT.encode()).hexdigest())
    monkeypatch.setenv('GITHUB_RUN_ID',RUN)
    monkeypatch.setenv('GITHUB_SHA','c'*40)
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')


@pytest.mark.parametrize('attempt',['1','3','4'])
def test_no_other_attempt(plan, monkeypatch, attempt):
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT',attempt)
    with pytest.raises(T['Stop']):
        Delivery(NUMBER+':'+PROJECT)


@pytest.mark.parametrize('fault',['none','auth-disabled','tamper','verify','browser','anonymous','revision'])
def test_request_and_cleanup(plan,monkeypatch,fault):
    deployment = Delivery(NUMBER+':'+PROJECT)
    observed = []
    state = {}
    driver = Delivery.exercise_jobs.__globals__
    host = 'emlis-resident-primary-t'+RUN+'-2-'+NUMBER+'.asia-northeast1.run.app'
    def upload(_):
        deployment.uploads.append('worker')
        deployment.images['worker']='sha256:'+'a'*64
    def launched():
        deployment.pending = True
    def access(initial=False):
        assert initial
        deployment.owned_secret = True
    def job(phase):
        assert phase=='prepare'
        observed.append(phase)
    def request(kind,path,body=None,method=None):
        assert kind=='deploy'
        if method=='DELETE':
            assert '?etag=' in path and state['labels']['emlis-trial']==deployment.stamp
            state.clear()
            observed.append('reader')
            return {}
        if body is not None:
            assert not state and path.endswith('?serviceId=emlis-resident-primary-t'+RUN+'-2')
            assert body['ingress']=='INGRESS_TRAFFIC_ALL' and body['invokerIamDisabled'] is False
            state.update(body,etag='abc',terminalCondition={'state':'CONDITION_SUCCEEDED'},
                         latestReadyRevision='rev',latestCreatedRevision='rev')
            if fault=='auth-disabled':
                state['invokerIamDisabled']=True
            if fault=='tamper':
                state['template']['containers'][0]['image']='other'
            return {}
        if not state:
            raise HTTPError('mock',404,'not found',{},None)
        return state
    class Client:
        def __init__(self, domain, timeout):
            assert domain==host
        def request(self,method,path,headers):
            assert method=='GET' and path=='/analysis/kokoro-weather?period=today'
            self.status=200 if headers.get('X-Serverless-Authorization')=='Bearer test' or fault=='anonymous' else 403
        def close(self): pass
        def getresponse(self): return self
        def read(self,n): return b''
        def getheaders(self): return []
    def testcall(call):
        observed.append('check')
        if fault=='verify': raise AssertionError('stale')
    def browser(call):
        observed.append('browser')
        if fault=='browser': raise AssertionError('browser')
        if fault=='revision': state.update(latestReadyRevision='rev2',latestCreatedRevision='rev2')
    deployment.precheck=lambda: None
    deployment.inspect_secret=access
    deployment.upload=upload
    deployment.launch=launched
    deployment.run_job=job
    deployment.request=request
    deployment.wait=lambda *a,**kw: None
    deployment.token=lambda audience:'test' if audience=='https://'+host else None
    deployment.drop=lambda:observed.append('db')
    deployment.remove_secret=lambda:observed.append('secret')
    deployment.remove_image=lambda role:observed.append(role)
    monkeypatch.setattr(driver['http'].client,'HTTPSConnection',Client)
    monkeypatch.setitem(driver['checks'],'check',testcall)
    monkeypatch.setitem(driver,'browser',browser)
    if fault=='none':
        deployment.start({})
        assert observed[:3]==['prepare','check','browser']
    else:
        with pytest.raises(T['Stop'],match='incomplete'):
            deployment.start({})
    assert observed[-4:]==['reader','db','secret','worker']
    assert not deployment.created and not state
