"""Use the last Tokyo trial's simulated final IAM policy. No network, subprocess or live secret."""
from copy import deepcopy
import datetime as dt
import hashlib
from pathlib import Path
import runpy
import subprocess

import pytest

TESTS = Path(__file__).resolve().parent
OPS = TESTS.parent
SETUP = OPS / 'claim_trial_setup.py'
PRIOR = runpy.run_path(str(TESTS / 'test_soak_trial_setup.py'))
PROJECT, NUMBER = PRIOR['PROJECT'], PRIOR['NUMBER']
START = dt.datetime(2026, 12, 17, 8, 10, tzinfo=dt.timezone.utc)
SOAK_END = '2026-12-17T08:26:50Z'


def scenario(start=START):
    # Generate the previous run's exact bindings and attribute condition.
    # Keep those objects unchanged, even when testing during the old time window.
    previous, _, bindings = PRIOR['scenario']('normal', start=dt.datetime.fromisoformat(
        SOAK_END.replace('Z', '+00:00')) - dt.timedelta(hours=2))
    previous['setup'](PROJECT)
    old_read = previous['command']
    old_provider = old_read(PROJECT, 'provider', read=True)
    assert old_provider['attributeCondition'] == previous['TRIAL_RULE']
    assert previous['API_RUN'] == '49990917121'
    assert previous['API_PIN'] == '6670ccc5d926423a19dc214745428b3b428a21fa'

    code = SETUP.read_text()
    assert ('__API_RUN__' in code) == ('__API_PIN__' in code)
    code = code.replace('__API_RUN__', '50000000001').replace('__API_PIN__', 'a'*40)
    s = {'__name__': 'offline'}
    exec(compile(code, str(SETUP), 'exec'), s)
    prior_script = OPS/'soak_trial_setup.py'
    assert hashlib.sha256(prior_script.read_bytes()).hexdigest() == (
        '946a0538676775f587aa407eb8fb1cf9be9e1b7e78027c84ae2d712951a4a896')
    assert s['HASH'] == runpy.run_path(str(prior_script))['HASH']
    s['HASH'] = previous['HASH']
    s['now'] = lambda: start
    assert s['PREVIOUS_RULE'] == previous['TRIAL_RULE']
    assert s['PREVIOUS_UNTIL'] == SOAK_END
    for key in ('TITLE','SERVICE','TARGET','API_RUN','API_PIN'):
        assert s['PREVIOUS_'+key] == previous[key]
        assert s['FIRST_'+key] == previous['PREVIOUS_'+key]
    for key in ('TRIAL_ATTRS','EXTRA','PERMS','UPDATE_ROLE','ROLLBACK_UNTIL','UNTIL','POOL','PROVIDER',
                'REGION','USERS','RUNTIME','INVOKER','TOKEN_ROLE','WEB_ACCOUNT','WEB_REPO_ID','REPO'):
        assert s[key] == previous[key]

    def account(name):
        return 'serviceAccount:'+name+'@'+PROJECT+'.iam.gserviceaccount.com'
    deploy, worker = account('emlis-trial-deploy'), account('emlis-probe-worker')
    secret = 'projects/'+NUMBER+'/secrets/'+s['TARGET']
    sql = 'projects/'+PROJECT+'/instances/'+s['TARGET']
    role = 'projects/'+PROJECT+'/roles/'
    host = s['SERVICE']+'-'+NUMBER+'.asia-northeast1.run.app'
    until = (start + dt.timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
    clock = "request.time < timestamp('"+until+"')"

    def resource(kind, name):
        return "resource.type == '"+kind+"' && resource.name == '"+name+"' && "+clock
    expected = {
        (deploy,role+'EmlisRecoverySQL'):resource('sqladmin.googleapis.com/Instance',sql),
        (worker,'roles/cloudsql.client'):resource('sqladmin.googleapis.com/Instance',sql),
        (deploy,role+'EmlisRecoverySecret'):resource('secretmanager.googleapis.com/Secret',secret),
        (deploy,s['INVOKER']):"request.host == '"+host+"' && "+clock,
    }
    for name in (worker, deploy):
        expected[name,'roles/secretmanager.secretAccessor'] = resource(
            'secretmanager.googleapis.com/SecretVersion',secret+'/versions/1')
    cloud = dict(bindings=bindings, original=deepcopy(bindings), writes=[], provider=old_provider,
                 expected=expected, seen=set(), secret=None, versions=[], old_targets=set(),
                 existing=None, sql=[], run=[])
    def call(project, step, *args, **kw):
        assert project == PROJECT
        if not kw.get('read'):
            cloud['writes'].append(step)
            if step=='create-secret':
                assert args[:3] == ('secrets','create',s['TARGET'])
                assert '--expire-time='+until in args and '--locations=asia-northeast1' in args
                assert cloud['secret'] is None and s['PREVIOUS_TARGET'] in cloud['old_targets']
                cloud['secret'] = dict(name=secret, labels=s['LABELS'], expireTime=until,
                    replication={'userManaged':{'replicas':[{'location':'asia-northeast1'}]}})
            elif step=='first-version':
                assert kw['password'] and not cloud['versions']
                assert args == ('secrets','versions','add',s['TARGET'],'--data-file=-')
                cloud['versions'].append(dict(name=secret+'/versions/1',state='ENABLED'))
            elif step=='grant':
                assert args[:3] == ('projects','add-iam-policy-binding',project)
                title, expression = args[5].split(',expression=')
                assert title == '--condition=title='+s['TITLE']
                pair = args[3].removeprefix('--member='), args[4].removeprefix('--role=')
                assert pair not in cloud['seen'] and expected[pair] == expression
                cloud['seen'].add(pair)
                bindings.append(dict(members=[pair[0]], role=pair[1],
                                     condition=dict(title=s['TITLE'],expression=expression)))
            else:
                assert step == 'select' and cloud['seen'] == set(expected)
                assert args[:5] == ('iam','workload-identity-pools','providers','update-oidc',s['PROVIDER'])
                assert args[5:] == ('--location=global','--workload-identity-pool='+s['POOL'],
                                    '--attribute-condition='+s['TRIAL_RULE'])
                cloud['provider']['attributeCondition'] = s['TRIAL_RULE']
            return
        if step=='provider':
            return cloud['provider']
        if step=='previous-secret':
            assert args[2] != s['TARGET'] and kw['optional']
            cloud['old_targets'].add(args[2])
            return {'name':'existing'} if args[2] == cloud['existing'] else None
        if step=='run-inventory':
            assert args == ('run','services','list')
            return cloud['run']
        if step=='sql-inventory':
            assert args == ('sql','instances','list')
            return cloud['sql']
        if step in ('secret','versions','first-check','secret-policy'):
            assert s['TARGET'] in args or '--secret='+s['TARGET'] in args
            return {'secret':cloud['secret'],'versions':cloud['versions'],'first-check':None,'secret-policy':{}}[step]
        return old_read(project,step,*args,**kw)
    s['command'] = call
    return s, cloud


def test_exact_scope():
    s,cloud = scenario()
    assert s['TITLE']=='EmlisClaim'+s['API_RUN']+'p'+s['API_PIN'][:10]
    assert s['TARGET']=='emlis-r-t'+s['API_RUN']+'-2'
    assert s['SERVICE']=='emlis-resident-primary-t'+s['API_RUN']+'-2'
    assert s['LABELS']=={'emlis':'recovery','trial':'t'+s['API_RUN']+'-2','commit':s['API_PIN']}
    rule=cloud['provider']['attributeCondition'].replace(s['PREVIOUS_API_RUN'],s['API_RUN']).replace(
        s['PREVIOUS_API_PIN'],s['API_PIN'])
    assert rule==s['TRIAL_RULE']
    assert "string(assertion.run_attempt) == '2'" in rule
    assert "string(assertion.repository_visibility) == 'public'" in rule
    assert ' || ' not in rule and s['WEB_REPO_ID'] not in rule
    assert s['TRIAL_ATTRS']==cloud['provider']['attributeMapping']


@pytest.mark.parametrize('instant', [
    '2026-12-17T07:57:08Z', '2026-12-17T08:10:00Z', '2026-12-17T08:26:49Z',
    '2026-12-17T08:26:50Z', '2026-12-17T08:45:00Z', '2026-12-18T02:30:00Z'])
def test_hand_over_once(instant,capsys):
    start = dt.datetime.fromisoformat(instant.replace('Z','+00:00'))
    s,c = scenario(start)
    capsys.readouterr()
    s['setup'](PROJECT)
    assert c['writes'] == ['create-secret','first-version']+['grant']*6+['select']
    assert c['bindings'][:len(c['original'])] == c['original']
    seen = c['old_targets']
    assert {s[p+'_TARGET'] for p in ('FIRST','PREVIOUS','ROLLBACK','LOGIN','WEB_TRIAL')} <= seen
    c['writes'].clear()
    s['setup'](PROJECT)
    assert not c['writes']
    output = capsys.readouterr().out
    expiry = (start+dt.timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
    assert output.count('Emlis-CLAIM-READY '+s['API_RUN']+' '+expiry) == 2
    assert PROJECT not in output and NUMBER not in output


@pytest.mark.parametrize('name', ['FIRST','PREVIOUS','ROLLBACK'])
@pytest.mark.parametrize('what', ['secret','host','sql','expiry','member','web','missing','duplicate','update'])
def test_old_configuration_must_match(name,what):
    s,c=scenario()
    prior = [b for b in c['bindings'] if b['condition']['title']==s[name+'_TITLE']]
    invoke = next(b for b in prior if b['role']==s['INVOKER'])
    database = next(b for b in prior if b['role']=='roles/cloudsql.client')
    if what=='secret':
        c['existing']=s[name+'_TARGET']
    elif what=='host':
        invoke['condition']['expression']=invoke['condition']['expression'].replace(s[name+'_SERVICE'],s['SERVICE'])
    elif what=='sql':
        database['condition']['expression']=database['condition']['expression'].replace(s[name+'_TARGET'],s['TARGET'])
    elif what=='expiry':
        invoke['condition']['expression']=invoke['condition']['expression'].replace(s[name+'_UNTIL'],s['UNTIL'])
    elif what=='member':
        invoke['members']=['serviceAccount:emlis-probe-worker@'+PROJECT+'.iam.gserviceaccount.com']
    elif what=='web':
        invoke['members'].append('serviceAccount:emlis-probe-api@'+PROJECT+'.iam.gserviceaccount.com')
    elif what=='missing':
        c['bindings'].remove(database)
    elif what=='duplicate':
        c['bindings'].append(invoke)
    else:
        c['bindings'].append(dict(invoke, role='projects/'+PROJECT+'/roles/EmlisTrialRevision'))
    with pytest.raises(SystemExit,match='^Emlis-STOP '):
        s['setup'](PROJECT)
    assert c['writes']==[]


@pytest.mark.parametrize('key', ['API_RUN','API_PIN'])
@pytest.mark.parametrize('name', ['PREVIOUS','FIRST','ROLLBACK','LOGIN','WEB_TRIAL'])
def test_old_pins_rejected(key,name):
    s,c=scenario()
    s[key]=s[name+'_'+key]
    with pytest.raises(SystemExit,match='^Emlis-STOP pin$'):
        s['setup'](PROJECT)
    assert c['writes']==[]


@pytest.mark.parametrize('what', ['run','sql','update','project','audience','older-provider','two-runs','mapping','public'])
def test_reject_other_authority(what):
    s,c=scenario()
    if what in ('run','sql'):
        c[what]=[{'name':'existing'}]
    elif what=='update':
        c['bindings'].append(dict(role='projects/'+PROJECT+'/roles/EmlisTrialRevision',members=['unknown']))
    elif what=='audience':
        c['provider']['oidc']['allowedAudiences']=['other']
    elif what=='older-provider':
        c['provider']['attributeCondition']=s['public_rule'](s['FIRST_API_RUN'],s['FIRST_API_PIN'])
    elif what=='two-runs':
        c['provider']['attributeCondition']+=' || '+s['TRIAL_RULE']
    elif what=='mapping':
        c['provider']['attributeMapping']={}
    elif what=='public':
        c['bindings'].append(dict(role=s['INVOKER'],members=['allUsers']))
    with pytest.raises(SystemExit,match='^Emlis-STOP '):
        s['setup']('wrong' if what=='project' else PROJECT)
    assert c['writes']==[]


@pytest.mark.parametrize('stopped', ['create-secret','first-version','grant','select'])
def test_resume_interrupted_write(stopped):
    s,c=scenario()
    call=s['command']
    def interrupted(project,step,*args,**kw):
        result=call(project,step,*args,**kw)
        if step==stopped:
            raise subprocess.TimeoutExpired('simulated',1)
        return result
    s['command']=interrupted
    with pytest.raises(subprocess.TimeoutExpired):
        s['setup'](PROJECT)
    s['command']=call
    s['setup'](PROJECT)
    assert c['writes']==['create-secret','first-version']+['grant']*6+['select']


@pytest.mark.parametrize('delta,code', [(899,None),(900,'short-window'),(7200,'expiry')])
def test_deadline_not_extended(delta,code):
    s,c=scenario()
    s['setup'](PROJECT)
    c['writes'].clear()
    s['now']=lambda: START+dt.timedelta(seconds=delta)
    if code:
        with pytest.raises(SystemExit,match='^Emlis-STOP '+code+'$'):
            s['setup'](PROJECT)
    else:
        s['setup'](PROJECT)
    assert not c['writes']


@pytest.mark.parametrize('instant', ['2026-12-17T07:57:07Z','2027-01-15T06:45:44Z'])
def test_early_or_expired(instant):
    s,c=scenario(dt.datetime.fromisoformat(instant.replace('Z','+00:00')))
    with pytest.raises(SystemExit,match='^Emlis-STOP (prior-window|expired)$'):
        s['setup'](PROJECT)
    assert not c['writes']


def test_unpinned_script_cannot_grant():
    s,c=scenario()
    s['API_RUN']='__API_RUN__'
    s['API_PIN']='__API_PIN__'
    with pytest.raises(SystemExit,match='^Emlis-STOP pin$'):
        s['setup'](PROJECT)
    assert c['writes']==[]


@pytest.mark.parametrize('change', ['provider','sql','run','secret','old-deadline','old-host'])
def test_change_during_grant_does_not_select(change):
    s,c=scenario()
    original=s['command']
    def drift(project,step,*args,**kw):
        result=original(project,step,*args,**kw)
        if step=='grant' and len(c['seen'])==5:
            if change=='provider':
                c['provider']['attributeCondition']='true'
            elif change in ('sql','run'):
                c[change]=[{'name':'existing'}]
            elif change=='secret':
                c['secret']['labels']={**s['LABELS'],'commit':'0'*40}
            else:
                latest=next(b['condition'] for b in c['bindings'] if b['condition']['title']==s['PREVIOUS_TITLE']
                            and b['role']==s['INVOKER'])
                if change=='old-deadline':
                    latest['expression']=latest['expression'].replace(SOAK_END,s['UNTIL'])
                else:
                    latest['expression']=latest['expression'].replace(s['PREVIOUS_SERVICE'],s['SERVICE'])
        return result
    s['command']=drift
    with pytest.raises(SystemExit,match='^Emlis-STOP '):
        s['setup'](PROJECT)
    assert 'select' not in c['writes']


@pytest.mark.parametrize('stale', ['run_id','sha','workflow_sha','run_attempt'])
def test_reject_previous_identity(monkeypatch,stale):
    s,c=scenario()
    probe=runpy.run_path(str(OPS/'tokyo_probe.py'))
    audience='urn:emlis:offline'
    claims={**s['CLAIMS'],'iss':s['ISSUER'],'aud':audience,'run_id':s['API_RUN'],
            'sha':s['API_PIN'],'workflow_sha':s['API_PIN'],'run_attempt':'2'}
    for k,v in [('GITHUB_RUN_ID',s['API_RUN']),('GITHUB_SHA',s['API_PIN']),('GITHUB_RUN_ATTEMPT','2'),
                ('ACTIONS_ID_TOKEN_REQUEST_URL','https://offline.actions.githubusercontent.com/'),
                ('ACTIONS_ID_TOKEN_REQUEST_TOKEN','fixture')]:
        monkeypatch.setenv(k,v)
    fake_token=PRIOR['_fake_token']
    read=probe['identity']
    monkeypatch.setitem(read.__globals__,'http',lambda *_: {'value':fake_token(claims)})
    assert read(audience)==fake_token(claims)
    claims[stale]={'run_id':s['PREVIOUS_API_RUN'],'run_attempt':'3'}.get(stale,s['PREVIOUS_API_PIN'])
    with pytest.raises(probe['Stop'],match='^identity '+stale+'$'):
        read(audience)
    assert not c['writes']
