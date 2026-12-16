"""Check exactly one job with synthetic credentials and simulated cloud responses."""
from pathlib import Path
from hashlib import sha256
import runpy
from urllib.error import HTTPError

import pytest

F = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tokyo_flow.py'))
T = F['T']
Flow = F['Flow']
NAME = 'local-only'
NUMBER = '123456789'
IMAGE = 'sha256:' + 'a'*64


@pytest.fixture
def target(monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID','123456789')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    monkeypatch.setitem(T['PLAN'],'PROJECT_HASH',sha256(NAME.encode()).hexdigest())
    return NUMBER+':'+NAME


@pytest.mark.parametrize('attempt',['0','1','3','4'])
def test_unapproved_attempts(target, monkeypatch, attempt):
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', attempt)
    with pytest.raises(T['Stop']):
        Flow(target)


@pytest.mark.parametrize('fault',['none','timeout','cpu','extra-env','retries','task-failed'])
def test_one_job(target, fault, capsys):
    flow = Flow(target)
    flow.precheck = lambda: None
    flow.remove_image = lambda name: cleaned.append(name)
    calls, cleaned, jobs = [], [], {}
    def upload(images):
        flow.uploads.extend(images)
        flow.images.update(images)
    flow.upload = upload
    def call(kind, path, body=None, method=None):
        assert kind == 'deploy' and path.startswith(flow.location+'/jobs')
        if method == 'DELETE':
            del jobs[path.split('?')[0]]
            return {'done': True}
        if path.endswith(':run'):
            calls.append(path)
            return {'done':True,'response':{'succeededCount':int(fault!='task-failed'),
                                           'completionTime':'t'}}
        if body:
            root, job = path.split('?jobId=')
            assert job == 'emlis-probe-worker-t123456789-2'
            jobs[root+'/'+job] = dict(body, etag='tag', terminalCondition={'state':'CONDITION_SUCCEEDED'})
            unit = body['template']['template']
            container, = unit['containers']
            assert unit['timeout']=='420s' and not unit['maxRetries']
            assert container == dict(image=T['HOST']+'/'+NAME+'/emlis-check/emlis-probe-worker@'+IMAGE,
                                     resources={'limits':{'cpu':'1','memory':'2Gi'}})
            if fault=='timeout':
                unit['timeout']='600s'
            if fault=='cpu':
                container['resources']['limits']['cpu']='4'
            if fault=='extra-env':
                container['env']=[{'name':'DB','value':'not-authorized'}]
            if fault=='retries':
                unit['maxRetries']=2
            return {'done':True}
        if path not in jobs:
            raise HTTPError(path,404,'gone',None,None)
        return jobs[path]
    flow.request = call
    if fault == 'none':
        flow.start({'worker': IMAGE})
    else:
        with pytest.raises(T['Stop']):
            flow.start({'worker': IMAGE})
    assert not jobs and cleaned==['worker']
    assert len(calls)==int(fault in ('none','task-failed'))
    assert ('TOKYO_FLOW_CLEAN' in capsys.readouterr().out)==(fault=='none')
