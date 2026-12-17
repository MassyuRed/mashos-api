"""Simulate Cloud Shell reads and grants. No live subprocess, token or cloud connection."""
import datetime as dt
import hashlib
from pathlib import Path
import runpy
import subprocess
import pytest

HERE = Path(__file__).resolve().parent
OPS = HERE.parent if HERE.name == 'tests' else HERE
SCRIPT = OPS/'soak_trial_setup.py'
PRIOR = OPS/'rollback_trial_setup.py'
PROJECT = 'synthetic-project'
NUMBER = '123456789011'


def scenario(case, start=None):
    old = runpy.run_path(str(PRIOR))
    src = SCRIPT.read_text()
    for key, pin in [('API_RUN','50000000001'), ('API_PIN','a'*40)]:
        src = src.replace('__'+key+'__',pin)
    s = {'__name__':'fixture'}
    exec(compile(src, str(SCRIPT), 'exec'), s)
    s['HASH'] = hashlib.sha256(PROJECT.encode()).hexdigest()
    start=start or dt.datetime(2026,12,17,6,30,tzinfo=dt.timezone.utc)
    s['now'] = lambda: start
    assert s['TRIAL_ATTRS']==old['TRIAL_ATTRS']
    assert s['PREVIOUS_API_RUN']=='49979151537'
    assert s['PREVIOUS_API_PIN']=='c09bf9d761c21fef62b3e196edc6c997be0b6d9f'
    assert s['PREVIOUS_UNTIL']=='2026-12-17T06:55:30Z'
    first_rule=old['TRIAL_RULE'].replace(old['API_RUN'],s['PREVIOUS_API_RUN']).replace(
        old['API_PIN'],s['PREVIOUS_API_PIN'])
    assert s['PREVIOUS_RULE']==first_rule
    assert s['PREVIOUS_TITLE']=='EmlisSoak49979151537pc09bf9d761'
    assert s['PREVIOUS_SERVICE']=='emlis-resident-primary-t49979151537-2'
    assert s['PREVIOUS_TARGET']=='emlis-r-t49979151537-2'
    assert s['ROLLBACK_UNTIL']=='2026-12-17T04:38:49Z'
    for name in ('API_RUN','API_PIN','TITLE','TARGET','SERVICE'):
        assert s['ROLLBACK_'+name]==old[name]
    for name in ('TITLE','TARGET','SERVICE','UNTIL'):
        assert s['LOGIN_'+name]==old['PREVIOUS_'+name]
        assert s['WEB_TRIAL_'+name]==old['WEB_TRIAL_'+name]
    for name in ('PERMS','EXTRA','UPDATE_ROLE','INVOKER','TOKEN_ROLE','WEB_ACCOUNT','RUNTIME','USERS','REPO','UNTIL'):
        assert s[name]==old[name]
    assert s['SERVICE']=='emlis-resident-primary-t'+s['API_RUN']+'-2'
    assert s['TARGET']=='emlis-r-t'+s['API_RUN']+'-2'
    base = 'projects/'+NUMBER+'/locations/global/workloadIdentityPools/'+s['POOL']
    provider = base+'/providers/'+s['PROVIDER']
    reg = 'projects/'+PROJECT+'/locations/'+s['REGION']+'/repositories/'+s['REPO']
    subject = 'principal://iam.googleapis.com/'+base+'/subject/'+s['CLAIMS']['repository_id']
    browser='principal://iam.googleapis.com/'+base+'/subject/1158105946'
    def member(a):
        return 'serviceAccount:'+a+'@'+PROJECT+'.iam.gserviceaccount.com'
    pub, dep = map(member, s['USERS'])
    runtime = list(map(member, s['RUNTIME']))
    api = member('emlis-probe-api')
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
    for prior in ('REC','DUR','FAIL','RES','REJOIN','RESULT','REGEN','REFRESH','DELIVERY','WEB_TRIAL','LOGIN','ROLLBACK','PREVIOUS'):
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
    previous_host = s['DELIVERY_SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    bindings.append(binding(dep,s['INVOKER'],s['DELIVERY_TITLE'],
                            "request.host == '"+previous_host+"' && "+time(s['DELIVERY_UNTIL'])))
    if case=='old-host':
        bindings[-1]['condition']['expression']=bindings[-1]['condition']['expression'].replace(previous_host,host)
    if case=='old-access':
        bindings[-1]['members'].append(api)
    old_web_host = s['WEB_TRIAL_SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    bindings.append(binding([dep,api],s['INVOKER'],s['WEB_TRIAL_TITLE'],
                            "request.host == '"+old_web_host+"' && "+time(s['WEB_TRIAL_UNTIL'])))
    web_host = old['PREVIOUS_SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    prior_host_rule = "request.host == '"+web_host+"' && "+time(s['LOGIN_UNTIL'])
    if case=='prior-host':
        prior_host_rule=prior_host_rule.replace(web_host,host)
    if case=='prior-separated':
        for who in (dep,api):
            bindings.append(binding(who,s['INVOKER'],s['LOGIN_TITLE'],prior_host_rule))
    else:
        bindings.append(binding([dep,api],s['INVOKER'],s['LOGIN_TITLE'],prior_host_rule))
    if case=='prior-extra':
        bindings[-1]['members'].append(worker)
    if case=='prior-missing':
        bindings[-1]['members'].pop()
    expiry = (start+dt.timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
    prior_token = binding(browser,old['TOKEN_ROLE'],s['LOGIN_TITLE'],time(s['LOGIN_UNTIL']))
    web_token = binding(browser,old['TOKEN_ROLE'],s['WEB_TRIAL_TITLE'],time(s['WEB_TRIAL_UNTIL']))
    token_bindings = [web_token,prior_token]
    if case=='web-token-absent':
        token_bindings.pop(0)
    if case=='prior-token-duplicate':
        token_bindings.append(prior_token)
    if case=='prior-token-absent':
        token_bindings.clear()
    if case=='prior-token-extended':
        prior_token['condition']['expression']=time(expiry)
    if case=='prior-token-owner':
        prior_token['members']=[subject]
    if case=='early-token':
        token_bindings.append(binding(browser,s['TOKEN_ROLE'],s['TITLE'],time(expiry)))
    if case=='broad-token':
        token_bindings.append(binding(browser,'roles/iam.workloadIdentityUser'))
    if case=='direct':
        bindings.append(binding(browser,s['INVOKER']))
    if case=='pool-wide':
        bindings.append(binding('principalSet://iam.googleapis.com/'+base+'/*',s['INVOKER']))
    predicate = "request.host == '"+host+"' && "+time(expiry)
    if case=='host':
        bindings.append(binding(dep,s['INVOKER'],s['TITLE'],predicate.replace(host,'foreign.run.app')))
    if case=='caller':
        bindings.append(binding(worker,s['INVOKER'],s['TITLE'],predicate))
    if case=='broad':
        bindings.append(binding(dep,s['INVOKER'],s['TITLE'],time(expiry)))
    if case=='public':
        bindings.append(binding('allUsers',s['INVOKER']))
    if case=='web-new-host':
        bindings.append(binding(api,s['INVOKER'],s['TITLE'],predicate))
    update_name = prefix + s['UPDATE_ROLE']
    role_config = dict(name=update_name, title=s['UPDATE_ROLE'], stage='GA', includedPermissions=['run.services.update'])
    existing_role = role_config.copy()
    previous_host = old['SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    prior_call = binding(dep,s['INVOKER'],old['TITLE'],
                         "request.host == '"+previous_host+"' && "+time(s['ROLLBACK_UNTIL']))
    if case=='rollback-host':
        prior_call['condition']['expression']=predicate
    if case=='rollback-extra':
        prior_call['members'].append(worker)
    if case!='rollback-missing':
        bindings.append(prior_call)
    previous_update = binding(dep,update_name,old['TITLE'],time(s['ROLLBACK_UNTIL']))
    if case=='rollback-extended':
        previous_update['condition']['expression']=time(expiry)
    if case=='rollback-wrong-member':
        previous_update['members']=[worker]
    if case=='rollback-unconditional':
        del previous_update['condition']
    if case=='rollback-duplicate':
        bindings.append(previous_update)
    if case=='rollback-drift':
        previous_update['role']='roles/run.admin'
    if case!='rollback-no-update':
        bindings.append(previous_update)
    first_host = s['PREVIOUS_SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    first_call = binding(dep,s['INVOKER'],s['PREVIOUS_TITLE'],
                         "request.host == '"+first_host+"' && "+time(s['PREVIOUS_UNTIL']))
    if case=='first-scope':
        first_call['condition']['expression']=first_call['condition']['expression'].replace(first_host,host)
    if case=='first-extended':
        first_call['condition']['expression']=first_call['condition']['expression'].replace(s['PREVIOUS_UNTIL'],expiry)
    if case=='first-web':
        first_call['members'].append(api)
    if case=='first-update':
        bindings.append(binding(dep,update_name,s['PREVIOUS_TITLE'],time(s['PREVIOUS_UNTIL'])))
    if case!='first-missing':
        bindings.append(first_call)
    if case=='first-relabeled':
        prior=next(b for b in bindings if b['condition']['title']==s['PREVIOUS_TITLE'] and b['role']=='roles/cloudsql.client')
        prior['condition']['expression']=prior['condition']['expression'].replace(s['PREVIOUS_TARGET'],s['TARGET'])
    if case=='new-update':
        bindings.append(binding(dep,update_name,s['TITLE'],time(expiry)))
    if case=='update-other-trial':
        bindings.append(binding(dep,update_name,s['LOGIN_TITLE'],time(s['LOGIN_UNTIL'])))
    if case=='standby':
        bindings.append(binding(dep,s['INVOKER'],s['TITLE'],predicate.replace('primary','standby')))
    if case=='missing-role':
        existing_role=None
    if case=='wide-role':
        existing_role['includedPermissions']=['run.services.update','run.services.setIamPolicy']
    if case=='deleted-role':
        existing_role['deleted']=True
    if case=='wrong-role':
        existing_role['name']=prefix+'Other'
    if case=='extra-update':
        bindings.append(binding('user:outsider@invalid',update_name))
    if case=='unbound-update':
        bindings.append(dict(role=update_name,members=[dep]))
    if case=='wrong-deployer':
        bindings.append(binding(worker,update_name,s['TITLE'],time(expiry)))
    if case=='missing':
        bindings.remove(next(b for b in bindings if b['condition']['title']==s['REC_TITLE']))
    rule = {'other':'true','incomplete':s['TRIAL_RULE'],'login-provider':old['PREVIOUS_RULE'],
            'outdated':s['DELIVERY_RULE'],'rollback-provider':old['TRIAL_RULE'],
            'two-runs':first_rule+' || '+s['TRIAL_RULE']}.get(case,first_rule)
    attrs = s['ATTRS'] if case=='mapping' else old['TRIAL_ATTRS']
    info = None
    versions = []
    changes = []
    inventory_calls = 0

    def read(project,step,*args,**kw):
        nonlocal rule, info, inventory_calls, existing_role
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
                assert role!=update_name and who in (worker,dep)
                if role==s['INVOKER']:
                    assert who==dep and expression==predicate and inventory_calls>=2
                    if case=='extended':
                        expression=expression.replace(expiry,s['UNTIL'])
                else:
                    assert role in (prefix+'EmlisRecoverySQL',prefix+'EmlisRecoverySecret',
                                    'roles/cloudsql.client','roles/secretmanager.secretAccessor')
                    assert s['TARGET'] in expression and expression.endswith(time(expiry))
                bindings.append(binding(who,role,s['TITLE'],expression))
            elif step=='select':
                assert token_bindings==[web_token,prior_token]
                assert args[3]=='update-oidc' and args[-1]=='--attribute-condition='+s['TRIAL_RULE']
                assert not any(arg.startswith('--attribute-mapping') for arg in args)
                assert attrs==s['TRIAL_ATTRS']
                assert sum(b['condition']['title']==s['TITLE'] for b in bindings)==6
                rule=s['TRIAL_RULE']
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
            return dict(bindings=[entry]+(token_bindings if name=='emlis-probe-api' else []))
        if step=='providers':
            return [dict(name=provider)]
        if step=='provider':
            return dict(name=provider,state='ACTIVE',attributeMapping=attrs,attributeCondition=rule,
                        oidc=dict(issuerUri=s['ISSUER'],allowedAudiences=['other'] if case=='audience' else []))
        if step=='sql-inventory':
            return [{'name':'existing'}] if case=='existing-sql' else []
        if step=='run-inventory':
            assert args==('run','services','list') and not kw['optional']
            inventory_calls+=1
            if case=='existing-service' or (case=='race' and inventory_calls==3):
                return [{'name':'other-service'}]
            return []
        if step=='update-role':
            assert args==('iam','roles','describe',s['UPDATE_ROLE'])
            assert not kw['optional']
            if case=='role-drift' and changes:
                existing_role['stage']='DISABLED'
            return existing_role
        if step=='previous-secret':
            name={'old-secret':old['TARGET'],'first-secret':s['PREVIOUS_TARGET']}.get(case)
            return {'name':'existing'} if args[2]==name else None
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


@pytest.mark.parametrize('case', ('normal','prior-separated'))
def test_one_host_and_repeat(capsys,case):
    s,changes,bindings = scenario(case)
    s['setup'](PROJECT)
    assert changes == ['create-secret','first-version'] + ['grant']*6 + ['select']
    update = [b for b in bindings if b['role'].endswith('/'+s['UPDATE_ROLE'])]
    assert len(update)==1 and update[0]['members']==['serviceAccount:emlis-trial-deploy@'+PROJECT+'.iam.gserviceaccount.com']
    assert update[0]['condition']['expression']=="request.time < timestamp('2026-12-17T04:38:49Z')"
    assert update[0]['condition']['title']==s['ROLLBACK_TITLE']

    assert sum(b['condition']['title']==s['TITLE'] and b['role']==s['INVOKER'] for b in bindings)==1
    changes.clear()
    s['setup'](PROJECT)
    assert changes==[]
    out=capsys.readouterr().out
    assert out.count('Emlis-SOAK-READY '+s['API_RUN']+' 2026-12-17T08:30:00Z')==2
    assert PROJECT not in out and NUMBER not in out


@pytest.mark.parametrize('case', ('host','caller','broad','public','missing','prior-expiry','other','audience',
                                  'web-new-host','web-token-absent','wide-role','deleted-role','wrong-role',
                                  'wrong-deployer','extra-update','role-drift','extended','unbound-update','mapping','old-access','old-host',
                                  'early-token','broad-token','direct','pool-wide','outdated',
                                  'prior-token-duplicate','prior-token-absent','prior-token-extended',
                                  'prior-token-owner','prior-host','prior-extra','prior-missing',
                                  'incomplete','existing-sql','existing-service','old-secret','project','race',
                                  'rollback-extended','rollback-host','rollback-extra','rollback-missing',
                                  'rollback-wrong-member','rollback-unconditional','rollback-duplicate',
                                  'rollback-drift','rollback-no-update','new-update','update-other-trial',
                                  'missing-role','standby','login-provider','rollback-provider','two-runs',
                                  'first-scope','first-extended','first-web','first-update','first-missing',
                                  'first-relabeled','first-secret'))
def test_reject(case):
    s,changes,bindings=scenario(case)
    with pytest.raises(SystemExit,match='Emlis-STOP'):
        s['setup'](PROJECT if case!='project' else 'other')
    create = ['create-secret','first-version']
    if case=='role-drift':
        assert changes==create
    elif case=='extended':
        assert changes==create+['grant']*6
    elif case=='race':
        assert changes==create+['grant']*6
        assert 'select' not in changes
    else:
        assert changes==[]


def test_restricted_workflows():
    s,_,_=scenario('normal')
    ref='refs/heads/agent/emlis-cloud-run-prep-20261216'
    common={'repository_owner_id':'175191163','actor_id':'175191163','runner_environment':'github-hosted',
            'event_name':'push','ref':ref,'run_attempt':'2'}
    api={**common,'repository_id':'1110966051','repository_visibility':'public',
         'workflow_ref':'MassyuRed/mashos-api/.github/workflows/emlis-tokyo-probe.yml@'+ref,
         'run_id':s['API_RUN'],'sha':s['API_PIN'],'workflow_sha':s['API_PIN'],'environment':'emlis-validation-tokyo'}
    attrs=s['TRIAL_ATTRS']
    assert attrs['google.subject']=='assertion.repository_id'
    assert attrs['attribute.environment']=="('environment' in assertion) ? string(assertion.environment) : 'absent'"
    assert len(attrs)-1<=50 and max(map(len,attrs.values()))<=2048
    rule=s['TRIAL_RULE']
    assert len(rule)<=4096 and s['DELIVERY_RUN'] not in rule and s['DELIVERY_PIN'] not in rule
    assert all(s['ROLLBACK_'+key] not in rule for key in ('API_RUN','API_PIN'))
    assert all(s['PREVIOUS_'+key] not in rule for key in ('API_RUN','API_PIN'))
    assert all(s['LOGIN_'+key] not in rule for key in ('API_RUN','API_PIN','WEB_RUN','WEB_PIN'))
    assert ' || ' not in rule and s['WEB_REPO_ID'] not in rule
    parts=rule.split(' && ')
    assert parts[0]=="('environment' in assertion)"
    assert set(parts[1:])=={f"string(assertion.{key}) == '{v}'" for key,v in api.items()}


@pytest.mark.parametrize('key,value', [('API_RUN','123'), ('API_RUN','49928720946'), ('API_PIN','0'*40),
                                       ('API_RUN','PREVIOUS_API_RUN'), ('API_RUN','ROLLBACK_API_RUN'), ('API_RUN','LOGIN_WEB_RUN'), ('API_RUN','LOGIN_API_RUN'),
                                       ('API_PIN','PREVIOUS_API_PIN'), ('API_PIN','ROLLBACK_API_PIN'), ('API_PIN','LOGIN_WEB_PIN'), ('API_PIN','LOGIN_API_PIN'),
                                       ('API_PIN','bad')])
def test_invalid_pins(key,value):
    s,changes,_=scenario('normal')
    s[key]=s.get(value,value)
    with pytest.raises(SystemExit,match='Emlis-STOP .*pin'):
        s['setup'](PROJECT)
    assert not changes


@pytest.mark.parametrize('projects,code,success', [(['other',PROJECT],0,True), (['other'],0,False),
                                                     ([PROJECT,PROJECT],0,False), ([PROJECT],1,False)])
def test_project_selection(monkeypatch,capsys,projects,code,success):
    s,_,_=scenario('normal')
    def fake_run(args,**kw):
        assert args==['gcloud','projects','list','--quiet','--format=value(projectId)']
        assert kw['stdin']==subprocess.DEVNULL and kw['stdout']==kw['stderr']==subprocess.PIPE
        assert kw['env']['CLOUDSDK_CORE_DISABLE_FILE_LOGGING']=='true'
        return subprocess.CompletedProcess(args,code,'\n'.join(projects),PROJECT)
    monkeypatch.setattr(subprocess,'run',fake_run)
    if success:
        assert s['validation_project']()==PROJECT
    else:
        with pytest.raises(SystemExit,match='^Emlis-STOP target$'):
            s['validation_project']()
    assert capsys.readouterr()==('','')


def test_resume_before_provider_update():
    s,changes,_=scenario('normal')
    read=s['command']
    def interrupted(project,step,*args,**kw):
        if step=='select':
            raise subprocess.TimeoutExpired('simulated',1)
        return read(project,step,*args,**kw)
    s['command']=interrupted
    with pytest.raises(subprocess.TimeoutExpired):
        s['setup'](PROJECT)
    assert changes[-1]=='grant'
    changes.clear()
    s['command']=read
    s['setup'](PROJECT)
    assert changes==['select']


@pytest.mark.parametrize('when,code', [
    ('2026-12-17T04:38:48+00:00','prior-window'),
    ('2026-12-17T06:17:00+00:00','prior-window'),
    ('2027-01-15T06:45:44+00:00','expired'),
])
def test_window_boundaries(when,code):
    s,changes,_=scenario('normal')
    s['now']=lambda: dt.datetime.fromisoformat(when)
    with pytest.raises(SystemExit,match='^Emlis-STOP '+code+'$'):
        s['setup'](PROJECT)
    assert not changes


def test_expiry_never_extended():
    s,changes,_=scenario('normal')
    s['setup'](PROJECT)
    changes.clear()
    s['now']=lambda: dt.datetime(2026,12,17,8,30,tzinfo=dt.timezone.utc)
    with pytest.raises(SystemExit,match='^Emlis-STOP expiry$'):
        s['setup'](PROJECT)
    assert not changes


@pytest.mark.parametrize('warning',['WARNING: Partial results', 'One region unreachable',''])
def test_global_inventory(monkeypatch,warning):
    script=runpy.run_path(str(SCRIPT))
    monkeypatch.setenv('CLOUDSDK_RUN_REGION','other-region')
    monkeypatch.setenv('CLOUDSDK_REGIONAL_ENDPOINT_MODE','regional')
    def fake_run(args,**kw):
        assert kw['env']['CLOUDSDK_RUN_REGION']==''
        assert kw['env']['CLOUDSDK_RUN_PLATFORM']=='managed'
        assert kw['env']['CLOUDSDK_REGIONAL_ENDPOINT_MODE']=='global'
        return subprocess.CompletedProcess(args,0,'[]',warning)
    monkeypatch.setattr(subprocess,'run',fake_run)
    args=(PROJECT,'run-inventory','run','services','list')
    if warning:
        with pytest.raises(SystemExit,match='^Emlis-STOP run-inventory$'):
            script['command'](*args,read=True)
    else:
        assert script['command'](*args,read=True)==[]


@pytest.mark.parametrize('step',['create-secret','first-version','grant','select'])
def test_resume_interrupted_write(step):
    s,changes,_=scenario('normal')
    original=s['command']
    def interrupted(project,operation,*args,**kw):
        value=original(project,operation,*args,**kw)
        if operation==step:
            raise subprocess.TimeoutExpired('simulated',1)
        return value
    s['command']=interrupted
    with pytest.raises(subprocess.TimeoutExpired):
        s['setup'](PROJECT)
    s['command']=original
    s['setup'](PROJECT)
    assert changes==['create-secret','first-version']+['grant']*6+['select']


def test_deny_changed_role_before_selection():
    s,changes,bindings=scenario('normal')
    original=s['command']
    def race(project,operation,*args,**kw):
        result=original(project,operation,*args,**kw)
        if operation=='update-role' and changes.count('grant')==6:
            return dict(result, includedPermissions=['run.services.update','run.services.setIamPolicy'])
        return result
    s['command']=race
    with pytest.raises(SystemExit,match='^Emlis-STOP update-role$'):
        s['setup'](PROJECT)
    assert changes.count('grant')==6 and 'select' not in changes
    assert not any(b['role'].endswith('/'+s['UPDATE_ROLE']) and b['condition']['title']==s['TITLE'] for b in bindings)


@pytest.mark.parametrize('elapsed,ok', [(899,True), (900,False), (901,False)])
def test_endurance_window_on_repeat(elapsed,ok):
    s,changes,_=scenario('normal')
    start=s['now']()
    s['setup'](PROJECT)
    changes.clear()
    s['now']=lambda: start+dt.timedelta(seconds=elapsed)
    if ok:
        s['setup'](PROJECT)
    else:
        with pytest.raises(SystemExit,match='^Emlis-STOP short-window$'):
            s['setup'](PROJECT)
    assert not changes


def test_late_provider_reply_does_not_print_ready(capsys):
    s,changes,_=scenario('normal')
    original=s['command']
    def delayed(project,operation,*args,**kw):
        result=original(project,operation,*args,**kw)
        if operation=='select':
            s['now']=lambda: dt.datetime(2026,12,17,6,45,tzinfo=dt.timezone.utc)
        return result
    s['command']=delayed
    with pytest.raises(SystemExit,match='^Emlis-STOP short-window$'):
        s['setup'](PROJECT)
    assert changes[-1]=='select'
    assert 'Emlis-SOAK-READY' not in capsys.readouterr().out


@pytest.mark.parametrize('minute,second', [(17,1), (55,29), (55,30), (59,59)])
def test_first_grants_untouched_during_handover(minute,second):
    from copy import deepcopy
    start=dt.datetime(2026,12,17,6,minute,second,tzinfo=dt.timezone.utc)
    s,changes,bindings=scenario('normal',start)
    previous=deepcopy(bindings)
    first=[b for b in bindings if b['condition']['title']==s['PREVIOUS_TITLE']]
    assert sum(len(b['members']) for b in first)==6
    s['setup'](PROJECT)
    assert bindings[:len(previous)]==previous
    for b in bindings[len(previous):]:
        condition=b['condition']
        assert condition['title']==s['TITLE']
        assert s['PREVIOUS_API_RUN'] not in condition['expression']
        assert s['PREVIOUS_UNTIL'] not in condition['expression']
        assert not b['role'].endswith('/'+s['UPDATE_ROLE'])


def _fake_token(claims):
    import base64
    import json
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
    return 'fixture.' + encoded + '.fixture'


@pytest.mark.parametrize('stale', ('run_id','sha','workflow_sha','run_attempt'))
def test_runner_rejects_first_credentials(monkeypatch,stale):
    # Feed fake claims through the same pre-exchange checks as the Tokyo client.
    s,_,_=scenario('normal')
    c=runpy.run_path(str(OPS/'tokyo_probe.py'))
    audience='urn:emlis:offline'
    claims={**s['CLAIMS'],'iss':s['ISSUER'],'aud':audience,'run_id':s['API_RUN'],
            'sha':s['API_PIN'],'workflow_sha':s['API_PIN'],'run_attempt':'2'}
    for k,v in [('GITHUB_RUN_ID',s['API_RUN']),('GITHUB_SHA',s['API_PIN']),('GITHUB_RUN_ATTEMPT','2'),
                ('ACTIONS_ID_TOKEN_REQUEST_URL','https://offline.actions.githubusercontent.com/'),
                ('ACTIONS_ID_TOKEN_REQUEST_TOKEN','fixture')]:
        monkeypatch.setenv(k,v)
    read=c['identity']
    monkeypatch.setitem(read.__globals__,'http',lambda *_: {'value':_fake_token(claims)})
    assert read(audience)==_fake_token(claims)
    claims[stale]={'run_id':s['PREVIOUS_API_RUN'],'run_attempt':'3'}.get(stale,s['PREVIOUS_API_PIN'])
    with pytest.raises(c['Stop'],match='^identity '+stale+'$'):
        read(audience)


def test_old_id_token_cannot_target_new_host(monkeypatch):
    s,_,_=scenario('normal')
    c=runpy.run_path(str(OPS/'tokyo_delivery.py'))
    client=c['Delivery'].__new__(c['Delivery'])
    client.project,client.provider=PROJECT,'//offline'
    old='https://'+s['PREVIOUS_SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    current='https://'+s['SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    assert old!=current
    token=_fake_token(dict(aud=old,email='emlis-trial-deploy@'+PROJECT+'.iam.gserviceaccount.com',exp=9999999999))
    def mock_request(url,*args,**kwargs):
        if url.endswith(':generateIdToken'):
            assert args[1]['audience']==current
            return dict(token=token)
        assert url.endswith('/v1/token')
        return dict(access_token='fixture')
    monkeypatch.setitem(c['T'],'identity',lambda _: 'fixture')
    monkeypatch.setitem(c['T'],'http',mock_request)
    with pytest.raises(c['T']['Stop'],match='^token claims$'):
        client.token(current)


def test_cleanup_delay_covers_issued_deployment_token(monkeypatch):
    c=runpy.run_path(str(OPS/'tokyo_probe.py'))
    client=c['Trial'].__new__(c['Trial'])
    client.project,client.provider,client.cache=PROJECT,'//offline',{}
    end=dt.datetime.fromisoformat('2026-12-17T06:07:00+00:00')
    s,_,_=scenario('normal')
    earliest=dt.datetime.fromisoformat(s['AFTER_CLEANUP'].replace('Z','+00:00'))
    def mock_request(url,*args,**kwargs):
        if url.endswith(':generateAccessToken'):
            assert args[1]['lifetime']=='600s' and earliest>end+dt.timedelta(seconds=600)
        else:
            assert url.endswith('/v1/token')
        return dict(accessToken='fixture',access_token='fixture')
    monkeypatch.setitem(c['Trial'].credential.__globals__,'identity',lambda _: 'fixture')
    monkeypatch.setitem(c['Trial'].credential.__globals__,'http',mock_request)
    for identity in ('deploy','publish'):
        assert client.credential(identity)=='fixture'


@pytest.mark.parametrize("mode", ["ordinary", "empty", "error", "invalid", "timeout", "wrong-project"])
def test_limited_previous_log_read(monkeypatch, mode):
    s = runpy.run_path(str(SCRIPT))
    trace = s["prior_trace"]
    monkeypatch.setitem(trace.__globals__, "HASH", hashlib.sha256(PROJECT.encode()).hexdigest())
    service = s["PREVIOUS_SERVICE"]
    worker = service.replace("-primary-", "-standby-")

    def read(args, **kwargs):
        assert args[:3] == ["gcloud","logging","read"]
        assert mode != "wrong-project"
        assert service in args[3] and worker in args[3] and '06:02:00Z' in args[3] and '06:05:00Z' in args[3]
        assert "--project="+PROJECT in args and "--limit=50" in args
        assert not any("permissions" in arg or "billing" in arg or "add-iam" in arg for arg in args)
        if mode == "timeout":
            raise subprocess.TimeoutExpired(args,40)
        rows = [{"resource":{"labels":{"service_name":role}}, "textPayload":msg} for role,msg in (
            (service, "SOAK_TRACE soak_audit.py 83"), (service,"SOAK_STOP AssertionError"),
            (worker,"SOAK_STOP OperationalError"), (worker, "SOAK_STOP arbitrary"),
            ("other","SOAK_STOP KeyError"), (service, "SOAK_TRACE soak_api.py 12 private"),
            (service, "arbitrary"), (worker, "SOAK_STOP OperationalError"))]
        data = "{" if mode == "invalid" else s["json"].dumps([] if mode == "empty" else rows)
        return subprocess.CompletedProcess(args, int(mode=="error"), data, "sensitive")
    monkeypatch.setattr(subprocess, "run", read)
    if mode == "wrong-project":
        with pytest.raises(SystemExit):
            trace("unexpected")
    else:
        expected = {"ordinary":"api-soak_audit-83,api-AssertionError,worker-OperationalError","empty":"no-match"}
        assert trace(PROJECT) == expected.get(mode,"unavailable")
