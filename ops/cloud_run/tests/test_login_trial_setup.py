"""Simulate Cloud Shell reads and grants. No live subprocess, token or cloud connection."""
import datetime as dt
import hashlib
from pathlib import Path
import runpy
import subprocess
import pytest

HERE = Path(__file__).resolve().parent
OPS = HERE.parent if HERE.name == 'tests' else HERE
SCRIPT = OPS/'login_trial_setup.py'
PRIOR = OPS/'web_trial_setup.py'
PROJECT = 'synthetic-project'
NUMBER = '123456789011'


def scenario(case):
    old = runpy.run_path(str(PRIOR))
    src = SCRIPT.read_text()
    for key, pin in [('API_RUN','50000000001'), ('API_PIN','a'*40), ('WEB_RUN','50000000002'), ('WEB_PIN','b'*40)]:
        src = src.replace('__'+key+'__',pin)
    s = {'__name__':'fixture'}
    exec(compile(src, str(SCRIPT), 'exec'), s)
    s['HASH'] = hashlib.sha256(PROJECT.encode()).hexdigest()
    s['now'] = lambda: dt.datetime(2026,12,17,2,tzinfo=dt.timezone.utc)
    assert s['PREVIOUS_RULE']==old['TRIAL_RULE'] and s['TRIAL_ATTRS']==old['TRIAL_ATTRS']
    assert s['PREVIOUS_UNTIL']=='2026-12-17T01:57:22Z'
    for name in ('API_RUN','API_PIN','WEB_RUN','WEB_PIN','TITLE','TARGET','SERVICE'):
        assert s['PREVIOUS_'+name]==old[name]
    for name in ('PERMS','EXTRA','INVOKER','TOKEN_ROLE','WEB_ACCOUNT','RUNTIME','USERS','REPO','UNTIL'):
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
    for prior in ('REC','DUR','FAIL','RES','REJOIN','RESULT','REGEN','REFRESH','DELIVERY','PREVIOUS'):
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
    web_host = old['SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    prior_host_rule = "request.host == '"+web_host+"' && "+time(s['PREVIOUS_UNTIL'])
    if case=='prior-host':
        prior_host_rule=prior_host_rule.replace(web_host,host)
    if case=='prior-separated':
        for who in (dep,api):
            bindings.append(binding(who,s['INVOKER'],old['TITLE'],prior_host_rule))
    else:
        bindings.append(binding([dep,api],s['INVOKER'],old['TITLE'],prior_host_rule))
    if case=='prior-extra':
        bindings[-1]['members'].append(worker)
    if case=='prior-missing':
        bindings[-1]['members'].pop()
    expiry = '2026-12-17T04:00:00Z'
    prior_token = binding(browser,old['TOKEN_ROLE'],old['TITLE'],time(s['PREVIOUS_UNTIL']))
    token_bindings = [prior_token]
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
    if case=='missing':
        bindings.pop()
    rule = {'other':'true','incomplete':s['TRIAL_RULE'],
            'outdated':s['DELIVERY_RULE']}.get(case,old['TRIAL_RULE'])
    attrs = s['ATTRS'] if case=='mapping' else old['TRIAL_ATTRS']
    info = None
    versions = []
    changes = []
    inventory_calls = 0

    def read(project,step,*args,**kw):
        nonlocal rule, info, inventory_calls, attrs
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
                    assert who in (dep,api) and expression==predicate
                    if who==api:
                        previous=bindings[-1]
                        assert previous==binding(dep,s['INVOKER'],s['TITLE'],expression)
                        previous['members'].append(api)
                        return
                else:
                    assert s['TARGET'] in expression and expression.endswith(time(expiry))
                bindings.append(binding(who,role,s['TITLE'],expression))
            elif step=='grant-token':
                assert token_bindings==[prior_token]
                assert args==('iam','service-accounts','add-iam-policy-binding',api.split(':')[1],
                              '--member='+browser,'--role=roles/iam.serviceAccountOpenIdTokenCreator',
                              '--condition=title='+s['TITLE']+',expression='+time(expiry))
                assert bindings[-1]==binding([dep,api],s['INVOKER'],s['TITLE'],predicate)
                token_bindings.append(binding(browser,s['TOKEN_ROLE'],s['TITLE'],time(expiry)))
                if case=='bad-mint':
                    token_bindings[-1]['members']=[subject]
                if case=='mint-duration':
                    token_bindings[-1]['condition']['expression']=time(s['UNTIL'])
            elif step=='select':
                assert token_bindings==[prior_token,binding(browser,s['TOKEN_ROLE'],s['TITLE'],time(expiry))]
                assert args[3]=='update-oidc' and args[-1]=='--attribute-condition='+s['TRIAL_RULE']
                assert args[-2].startswith('--attribute-mapping=')
                attrs=dict(item.split('=',1) for item in args[-2].split('=',1)[1].split(','))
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
            assert kw['optional'] and args[3]==s['SERVICE'] and '--region=asia-northeast1' in args
            inventory_calls+=1
            if case=='existing-service' or (case=='race' and inventory_calls==2):
                return {'name':'existing'}
            return None
        if step=='previous-secret':
            return {'name':'existing'} if case=='old-secret' and args[2]==old['TARGET'] else None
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
    assert changes == ['create-secret','first-version'] + ['grant']*7 + ['grant-token','select']
    assert sum(b['condition']['title']==s['TITLE'] and b['role']==s['INVOKER'] for b in bindings)==1
    changes.clear()
    s['setup'](PROJECT)
    assert changes==[]
    out=capsys.readouterr().out
    assert out.count('Emlis-LOGIN-READY '+s['API_RUN']+' '+s['WEB_RUN']+' 2026-12-17T04:00:00Z')==2
    assert PROJECT not in out and NUMBER not in out


@pytest.mark.parametrize('case', ('host','caller','broad','public','missing','prior-expiry','other','audience',
                                  'bad-mint','mint-duration','mapping','old-access','old-host',
                                  'early-token','broad-token','direct','pool-wide','outdated',
                                  'prior-token-duplicate','prior-token-absent','prior-token-extended',
                                  'prior-token-owner','prior-host','prior-extra','prior-missing',
                                  'incomplete','existing-sql','existing-service','old-secret','project','race'))
def test_reject(case):
    s,changes,bindings=scenario(case)
    with pytest.raises(SystemExit,match='Emlis-STOP'):
        s['setup'](PROJECT if case!='project' else 'other')
    if case in ('bad-mint','mint-duration'):
        assert changes==['create-secret','first-version'] + ['grant']*7 + ['grant-token']
    elif case=='race':
        assert changes==['create-secret','first-version'] + ['grant']*5
        assert not any(b['role']==s['INVOKER'] and b['condition']['title']==s['TITLE'] for b in bindings)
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
    web={**common,'repository_id':'1158105946','repository_visibility':'private',
         'workflow_ref':'MassyuRed/emlis-web/.github/workflows/emlis-web-tokyo.yml@'+ref,
         'run_id':s['WEB_RUN'],'sha':s['WEB_PIN'],'workflow_sha':s['WEB_PIN']}
    attrs=s['TRIAL_ATTRS']
    assert attrs['google.subject']=='assertion.repository_id'
    assert attrs['attribute.environment']=="('environment' in assertion) ? string(assertion.environment) : 'absent'"
    assert len(attrs)-1<=50 and max(map(len,attrs.values()))<=2048
    rule=s['TRIAL_RULE']
    assert len(rule)<=4096 and s['DELIVERY_RUN'] not in rule and s['DELIVERY_PIN'] not in rule
    assert all(s['PREVIOUS_'+key] not in rule for key in ('API_RUN','API_PIN','WEB_RUN','WEB_PIN'))
    public,private=rule.split(' || ')
    for branch,guard,claims in ((public,"('environment' in assertion)",api),
                                (private,"!('environment' in assertion)",web)):
        assert branch[0]=='(' and branch[-1]==')'
        parts=branch[1:-1].split(' && ')
        assert parts[0]==guard and set(parts[1:])=={f"string(assertion.{key}) == '{v}'" for key,v in claims.items()}


@pytest.mark.parametrize('key,value', [('API_RUN','123'), ('WEB_RUN','49928720946'), ('WEB_PIN','0'*40),
                                       ('API_RUN','PREVIOUS_API_RUN'), ('WEB_RUN','PREVIOUS_WEB_RUN'),
                                       ('WEB_PIN','PREVIOUS_API_PIN'), ('API_PIN','PREVIOUS_WEB_PIN'),
                                       ('API_PIN','bad'), ('WEB_PIN','API_PIN'), ('API_RUN','WEB_RUN')])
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
    assert changes[-1]=='grant-token'
    changes.clear()
    s['command']=read
    s['setup'](PROJECT)
    assert changes==['select']


@pytest.mark.parametrize('when,code', [
    ('2026-12-17T01:57:21+00:00','prior-window'),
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
    s['now']=lambda: dt.datetime(2026,12,17,4,tzinfo=dt.timezone.utc)
    with pytest.raises(SystemExit,match='^Emlis-STOP expiry$'):
        s['setup'](PROJECT)
    assert not changes
