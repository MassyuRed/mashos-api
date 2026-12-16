"""Simulate Tokyo operations without accessing a cloud account or workstation Docker."""
import datetime as dt
import hashlib
from pathlib import Path
import runpy
from urllib.error import HTTPError

import pytest

DIR = Path(__file__).resolve().parents[1]
P = runpy.run_path(str(DIR / "tokyo_probe.py"))
S = runpy.run_path(str(DIR / "tokyo_setup.py"))
PROJECT, NUMBER = "test-not-live", "1234567890"
HASH = hashlib.sha256(PROJECT.encode()).hexdigest()
T = P["Trial"]
IMAGES = {name: "sha256:" + hashlib.sha256(name.encode()).hexdigest() for name in P["PINS"]}


def test_setup(monkeypatch, capsys):
    g = S["setup"].__globals__
    monkeypatch.setitem(g, "HASH", HASH)
    calls, grants = [], []
    until = (dt.datetime.now(dt.timezone.utc)+dt.timedelta(days=29)).strftime('%Y-%m-%dT%H:%M:%SZ')
    pools = dict(state='ACTIVE',description=S['MARK']+' until '+until,
                 name=f"projects/{NUMBER}/locations/global/workloadIdentityPools/{S['POOL']}")
    regname = f"projects/{PROJECT}/locations/{S['REGION']}/repositories/{S['REPO']}"
    registry = [{'name':regname}]
    def invoke(project, step, *args, **kwargs):
        assert project == PROJECT
        calls.append((step,args))
        if step == 'project':
            return dict(projectId=project,name='Emlis Validation',projectNumber=NUMBER,lifecycleState="ACTIVE")
        if step == 'services':
            return [{"config":{"name":api+'.googleapis.com'}} for api in ['iam','run','artifactregistry']]
        if step == 'inventory':
            assert '--location=all' in args
            return registry
        if step == 'registry':
            return dict(name=regname,description=S['MARK'],format="DOCKER",labels={"emlis":"trial"},
                        vulnerabilityScanningConfig={"enablementConfig":"DISABLED"},
                        cleanupPolicies={"emlis-abandoned":{"action":"DELETE","condition":
                          {"olderThan":"86400s","packageNamePrefixes":["emlis-probe-"]}}})
        if step in S['RUNTIME'] + S['USERS']:
            return dict(email=args[3],displayName=S['MARK'])
        if step in S['PERMS']:
            return dict(stage="GA",includedPermissions=S['PERMS'][step])
        parent = f"projects/{NUMBER}/locations/global/workloadIdentityPools/{S['POOL']}"
        if step == 'pool-create':
            pools.update(name=parent,state='ACTIVE',description=args[-1].split('=',1)[1])
        if step == 'pool':
            return pools or None
        if step == 'providers':
            return []
        if step == 'provider':
            return dict(name=parent+'/providers/'+S['PROVIDER'],state='ACTIVE',oidc={'issuerUri':S['ISSUER']},
                        attributeCondition=S['RULE'],attributeMapping=S['ATTRS'])
        if step in ('project-grants','verify-project'):
            return {'bindings':list(grants)}
        if args[:2]==('projects','add-iam-policy-binding'):
            role=args[-2].split('=',1)[1]
            member=args[-3].split('=',1)[1]
            cond=dict(kv.split('=',1) for kv in args[-1].split('=',1)[1].split(','))
            grants.append(dict(role=role, members=[member],condition=cond))
    monkeypatch.setitem(g,'command',invoke)
    S['setup'](PROJECT)
    out = capsys.readouterr().out
    assert 'Emlis-TOKYO-READY' in out and PROJECT not in out and NUMBER not in out
    assert len(grants)==4 and all(until in item['condition']['expression'] for item in grants)
    registry.append({'name':'other'})
    with pytest.raises(SystemExit,match='inventory'):
        S['setup'](PROJECT)
    grants = [args for _,args in calls if 'add-iam-policy-binding' in args]
    assert len(grants) == 10 and len({args[-1] for args in grants}) == 1
    assert all("request.time < timestamp" in args[-1] for args in grants)
    assert S['PIN'] in S['RULE'] and S['RUN_ID'] in S['RULE']
    assert "in ['2','3']" in S['RULE']
    assert not any("Editor" in str(args) or "roles/owner" in str(args) for args in grants)
    assert not any('update' in x or 'setIamPolicy' in x for perms in S['PERMS'].values() for x in perms)


@pytest.mark.parametrize("attempt",("0","1","4"))
def test_refuse_unapproved_attempt(monkeypatch,attempt):
    monkeypatch.setenv('GITHUB_RUN_ID', S['RUN_ID'])
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT',attempt)
    monkeypatch.setitem(P['PLAN']['render'].__globals__,'PROJECT_HASH',HASH)
    monkeypatch.setitem(P['PLAN'],'PROJECT_HASH',HASH)
    with pytest.raises(P['Stop'],match='attempt'):
        T(NUMBER+':'+PROJECT)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', S['RUN_ID'])
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    monkeypatch.setitem(P['PLAN']['render'].__globals__,'PROJECT_HASH',HASH)
    monkeypatch.setitem(P['PLAN'],'PROJECT_HASH',HASH)
    x=T(NUMBER+':'+PROJECT)
    return x


def test_reject_other_project(client):
    with pytest.raises(P['Stop'],match='target'):
        T(NUMBER+':other')


@pytest.mark.parametrize("success",(True, False))
def test_workload_lifecycle(client, success, capsys):
    trial = client
    live, started, purged = {}, [], []
    trial.precheck=lambda: None
    def upload(images):
        trial.uploads.extend(images)
        trial.images.update(images)
    trial.upload=upload
    trial.remove_image=purged.append
    def send(kind,path,body=None,method=None):
        assert kind=='deploy' and path.startswith(trial.location+'/')
        if '?etag=' in path:
            assert method=='DELETE'
            del live[path.split('?')[0]]
            return {'done':True}
        if path.endswith(':run'):
            assert body=={'etag':'checked'}
            started.append(path)
            return {'done':True,'response':{'succeededCount':1 if success else 0,'completionTime':'t'}}
        if body:
            assert not live
            root,key = path.split('?')
            full=root+'/'+key.split('=')[1]
            live[full]=dict(**body,etag='checked',terminalCondition={'state':'CONDITION_SUCCEEDED'},
                             latestReadyRevision='a',latestCreatedRevision='a')
            api='serviceId=' in path
            unit = body['template'] if api else body['template']['template']
            assert unit['timeout']=='180s'
            c,=unit['containers']
            assert not (set(c)&{'env','command','args','volumeMounts'})
            assert c['resources']['limits']=={'cpu':'1','memory':'1Gi'}
            if api:
                assert body['ingress']=='INGRESS_TRAFFIC_INTERNAL_ONLY'
                assert c['resources']['cpuIdle'] and not c['resources']['startupCpuBoost']
                assert unit['scaling']=={'minInstanceCount':0,'maxInstanceCount':1}
            else:
                assert body['template']['parallelism']==body['template']['taskCount']==1
                assert unit['maxRetries']==0
            return {'done':True}
        if path not in live:
            raise HTTPError('test',404,'absent',{},None)
        return live[path]
    trial.request=send
    if success:
        trial.start(IMAGES)
    else:
        with pytest.raises(P['Stop']):
            trial.start(IMAGES)
    out=capsys.readouterr().out
    assert ('TOKYO_FOUR_STARTUPS_CLEAN' in out) == success
    assert not live and not trial.created and set(purged)==set(IMAGES)
    assert len(started)==(3 if success else 1)
    assert PROJECT not in out and NUMBER not in out


@pytest.mark.parametrize("ownership",("one","other","multiple"))
def test_artifact_ownership_and_cleanup(client,ownership):
    root=client.repo+'/packages/emlis-probe-api'
    tag=root+'/tags/'+client.stamp
    target=root+'/versions/'+IMAGES['api']
    client.images['api']=IMAGES['api']
    deleted=[]
    def request(kind,path,body=None,method=None):
        assert kind=='publish' and not body and 'force' not in path
        if method=='DELETE':
            deleted.append(path)
            return {}
        if path in deleted:
            raise HTTPError('test',404,'absent',{},None)
        if path==tag:
            return dict(name=tag,version=target)
        assert path==target+'?view=FULL'
        tags=[dict(name=tag if ownership!='other' else 'other',version=target)]
        return dict(name=target, relatedTags=tags*2 if ownership=='multiple' else tags)
    client.request=request
    if ownership=='one':
        client.remove_image('api')
        assert deleted==[tag,target]
    else:
        with pytest.raises(P['Stop']):
            client.remove_image('api')
        assert not deleted


def test_no_delete_for_unrelated_service(client):
    client.created['api']=client.location+'/services/example'
    def unrelated(*args,**kwargs):
        assert not kwargs
        return {'labels':{'emlis-trial':'other'}}
    client.request=unrelated
    with pytest.raises(P['Stop'], match='ownership'):
        client.remove('api')
