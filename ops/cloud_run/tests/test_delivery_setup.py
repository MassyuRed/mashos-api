"""Simulate Cloud Shell reads and grants. No live subprocess, token or cloud connection."""
import datetime as dt
import hashlib
from pathlib import Path
import runpy
import pytest

HERE = Path(__file__).resolve().parent
OPS = HERE.parent if HERE.name == 'tests' else HERE
SCRIPT = OPS/'delivery_setup.py'
PRIOR = OPS/'refresh_setup.py' if HERE.name=='tests' else HERE.parent/'api/ops/cloud_run/refresh_setup.py'
PROJECT = 'synthetic-project'
NUMBER = '123456789011'


def scenario(case):
    old = runpy.run_path(str(PRIOR))
    src = SCRIPT.read_text()
    s = {'__name__':'fixture'}
    exec(compile(src, str(SCRIPT), 'exec'), s)
    s['HASH'] = hashlib.sha256(PROJECT.encode()).hexdigest()
    s['now'] = lambda: dt.datetime(2026,12,17,tzinfo=dt.timezone.utc)
    assert s['REFRESH_RULE'] == old['REFRESH_RULE'] and s['ATTRS'] == old['ATTRS']
    assert old['REFRESH_PIN'] not in s['DELIVERY_RULE'] and old['REFRESH_RUN'] not in s['DELIVERY_RULE']
    assert s['DELIVERY_RULE'].count(s['DELIVERY_PIN'])==2 and s['DELIVERY_RUN'] in s['DELIVERY_RULE']
    assert s['REFRESH_UNTIL']=='2026-12-16T16:25:49Z'
    assert s['TITLE'] == 'EmlisDelivery'+s['DELIVERY_RUN']+'p'+s['DELIVERY_PIN'][:10]
    assert s['SERVICE'] == 'emlis-resident-primary-t'+s['DELIVERY_RUN']+'-2'
    assert s['TARGET'] == 'emlis-r-t'+s['DELIVERY_RUN']+'-2'
    base = 'projects/'+NUMBER+'/locations/global/workloadIdentityPools/'+s['POOL']
    provider = base+'/providers/'+s['PROVIDER']
    reg = 'projects/'+PROJECT+'/locations/'+s['REGION']+'/repositories/'+s['REPO']
    subject = 'principal://iam.googleapis.com/'+base+'/subject/'+s['CLAIMS']['repository_id']
    def member(a):
        return 'serviceAccount:'+a+'@'+PROJECT+'.iam.gserviceaccount.com'
    pub, dep = map(member, s['USERS'])
    runtime = list(map(member, s['RUNTIME']))
    worker = member('emlis-probe-worker')
    prefix='projects/'+PROJECT+'/roles/'
    host = s['SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    def time(expiry):
        return "request.time < timestamp('"+expiry+"')"
    def binding(who, role, title='EmlisTokyo'+s['PIN'][:10], condition=time(s['UNTIL'])):
        return dict(members=[who] if isinstance(who,str) else who, role=role,
                    condition=dict(title=title,expression=condition))
    bindings = [binding(pub,'roles/artifactregistry.writer'),binding(pub,prefix+'EmlisTrialPurge'),
                binding(dep,'roles/artifactregistry.reader'),binding(dep,prefix+'EmlisTrialRun')]
    link_host='emlis-probe-api-t'+s['LINK_RUN']+'-2-'+NUMBER+'.asia-northeast1.run.app'
    bindings.append(binding(runtime, s['INVOKER'], 'EmlisLink'+s['LINK_RUN']+'p'+s['LINK_PIN'][:10],
                     "request.host == '"+link_host+"' && "+time(s['LINK_UNTIL'])))
    for prior in ('REC','DUR','FAIL','RES','REJOIN','RESULT','REGEN','REFRESH'):
        target, expiry, title = [s[prior+'_'+x] for x in ('TARGET','UNTIL','TITLE')]
        if prior=='REFRESH' and case=='prior-expiry':
            expiry = '2026-12-16T16:25:48Z'
        secret = 'projects/'+NUMBER+'/secrets/'+target
        sql = 'projects/'+PROJECT+'/instances/'+target
        def condition(t, name):
            return "resource.type == '"+t+"' && resource.name == '"+name+"' && "+time(expiry)
        for who,role in [(dep,prefix+'EmlisRecoverySQL'),(worker,'roles/cloudsql.client')]:
            bindings.append(binding(who,role,title,condition('sqladmin.googleapis.com/Instance',sql)))
        bindings.append(binding(dep,prefix+'EmlisRecoverySecret',title,
                                condition('secretmanager.googleapis.com/Secret',secret)))
        bindings.append(binding([dep,worker],'roles/secretmanager.secretAccessor',title,
                                condition('secretmanager.googleapis.com/SecretVersion',secret+'/versions/1')))
    expiry = '2026-12-17T02:00:00Z'
    predicate = "request.host == '"+host+"' && "+time(expiry)
    if case=='host':
        bindings.append(binding(dep,s['INVOKER'],s['TITLE'],predicate.replace(host,'foreign.run.app')))
    if case=='caller':
        bindings.append(binding(worker,s['INVOKER'],s['TITLE'],predicate))
    if case=='broad':
        bindings.append(binding(dep,s['INVOKER'],s['TITLE'],time(expiry)))
    if case=='public':
        bindings.append(binding('allUsers',s['INVOKER']))
    if case=='missing':
        bindings.pop()
    rule = {'other':'true','incomplete':s['DELIVERY_RULE']}.get(case,s['REFRESH_RULE'])
    info = None
    versions = []
    changes = []
    inventory_calls = 0

    def read(project,step,*args,**kw):
        nonlocal rule, info, inventory_calls
        assert project==PROJECT
        if not kw.get('read'):
            changes.append(step)
            if step=='create-secret':
                assert args[:3] == ('secrets','create',s['TARGET']) and '--expire-time='+expiry in args
                info = dict(name='projects/'+NUMBER+'/secrets/'+s['TARGET'],labels=s['LABELS'],
                            replication={'userManaged':{'replicas':[{'location':s['REGION']}]}},
                            expireTime=expiry)
            elif step=='first-version':
                assert kw['password'] and args[-1]=='--data-file=-' and not versions
                versions.append(dict(name=info['name']+'/versions/1',state='ENABLED'))
            elif step=='grant':
                assert args[:3]==('projects','add-iam-policy-binding',project)
                title, expression = args[-1].split(',expression=')
                assert title == '--condition=title='+s['TITLE']
                who, role = args[3].split('=')[1], args[4].split('=')[1]
                if role==s['INVOKER']:
                    assert who==dep and expression==predicate
                else:
                    assert s['TARGET'] in expression and expression.endswith(time(expiry))
                bindings.append(binding(who,role,s['TITLE'],expression))
            elif step=='select':
                assert args[3]=='update-oidc' and args[-1]=='--attribute-condition='+s['DELIVERY_RULE']
                assert sum(b['condition']['title']==s['TITLE'] for b in bindings)==6
                rule=s['DELIVERY_RULE']
            else:
                raise AssertionError(step)
            return
        if step=='project':
            return dict(projectId=PROJECT,projectNumber=NUMBER,name='Emlis Validation',lifecycleState='ACTIVE')
        if step=='services':
            return [dict(config=dict(name=x)) for x in s['APIS']|{'run.googleapis.com','artifactregistry.googleapis.com'}]
        if step=='inventory':
            return [dict(name=reg)]
        if step=='registry':
            return dict(name=reg,description=s['MARK'],labels={'emlis':'trial'},format='DOCKER',
                        vulnerabilityScanningConfig=dict(enablementConfig='DISABLED'),cleanupPolicies={'enabled':True})
        if step=='pool':
            return dict(name=base,state='ACTIVE',description=s['MARK']+' until '+s['UNTIL'])
        if step=='roles':
            allowed={**s['PERMS'],**s['EXTRA']}
            return dict(title=args[-1],stage='GA',includedPermissions=allowed[args[-1]])
        if step=='grants':
            return dict(bindings=bindings)
        if step=='identity':
            return dict(email=args[-1],displayName=s['MARK'])
        if step=='account':
            name=args[-1].split('@')[0]
            entry=(binding(subject,'roles/iam.workloadIdentityUser') if name in s['USERS']
                   else binding(dep,'roles/iam.serviceAccountUser'))
            return dict(bindings=[entry])
        if step=='providers':
            return [dict(name=provider)]
        if step=='provider':
            return dict(name=provider,state='ACTIVE',attributeMapping=s['ATTRS'],attributeCondition=rule,
                        oidc=dict(issuerUri=s['ISSUER'],allowedAudiences=['other'] if case=='audience' else []))
        if step=='sql-inventory':
            return [{'name':'existing'}] if case=='existing-sql' else []
        if step=='run-inventory':
            assert kw['optional'] and args[3]==s['SERVICE'] and '--region=asia-northeast1' in args
            inventory_calls+=1
            if case=='existing-service' or (case=='race' and inventory_calls==2):
                return {'name':'existing'}
            return None
        if step=='previous-secret':
            return {'name':'existing'} if case=='old-secret' and args[2]==s['REFRESH_TARGET'] else None
        if step=='secret':
            return info
        if step=='first-check':
            return None
        if step=='versions':
            return versions
        if step=='secret-policy':
            return {}
        raise AssertionError(step)

    s['command'] = read
    return s,changes,bindings


def test_one_host_and_repeat(capsys):
    s,changes,bindings = scenario('normal')
    s['setup'](PROJECT)
    assert changes == ['create-secret','first-version'] + ['grant']*6 + ['select']
    assert sum(b['condition']['title']==s['TITLE'] and b['role']==s['INVOKER'] for b in bindings)==1
    changes.clear()
    s['setup'](PROJECT)
    assert changes==[]
    out=capsys.readouterr().out
    assert out.count('Emlis-DELIVERY-READY')==2 and PROJECT not in out and NUMBER not in out


@pytest.mark.parametrize('case', ('host','caller','broad','public','missing','prior-expiry','other','audience',
                                  'incomplete','existing-sql','existing-service','old-secret','project','race'))
def test_reject(case):
    s,changes,bindings=scenario(case)
    with pytest.raises(SystemExit,match='Emlis-STOP'):
        s['setup'](PROJECT if case!='project' else 'other')
    if case=='race':
        assert changes==['create-secret','first-version'] + ['grant']*5
        assert not any(b['role']==s['INVOKER'] and b['condition']['title']==s['TITLE'] for b in bindings)
    else:
        assert changes==[]
