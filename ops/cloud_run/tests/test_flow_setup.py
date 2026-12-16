"""Cloud Shell is never invoked. Validate a one-run substitution against the previous trial."""
from hashlib import sha256
from pathlib import Path
import runpy
import pytest
import datetime as dt

OPS = Path(__file__).resolve().parents[1]
OLD = runpy.run_path(str(OPS / 'tokyo_setup.py'))
S = runpy.run_path(str(OPS / 'flow_setup.py'))
PROJECT = 'offline-only'


@pytest.mark.parametrize('case',('old','same','other','deadline','roles','audience','other-repository',
                                 'account','project','extra-provider','missing','overdue','wrong-target'))
def test_reselect(monkeypatch, case, capsys):
    g = S['setup'].__globals__
    monkeypatch.setitem(g, 'HASH', sha256(PROJECT.encode()).hexdigest())
    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027,1,15 if case=='overdue' else 1,7,tzinfo=tz)
    monkeypatch.setattr(dt,'datetime',Clock)
    assert S['RULE']==OLD['RULE'] and S['ATTRS']==OLD['ATTRS']
    assert S['PIN'] not in S['NEXT_RULE'] and S['RUN_ID'] not in S['NEXT_RULE']
    assert S['NEXT_RULE'].count(S['NEW_PIN'])==2 and S['NEW_RUN'] in S['NEXT_RULE']
    number='1234567'
    base='projects/'+number+'/locations/global/workloadIdentityPools/'+S['POOL']
    reg='projects/'+PROJECT+'/locations/'+S['REGION']+'/repositories/'+S['REPO']
    provider=base+'/providers/'+S['PROVIDER']
    rule={'same':S['NEXT_RULE'],'other':'true'}.get(case,S['RULE'])
    subject='principal://iam.googleapis.com/'+base+'/subject/'+S['CLAIMS']['repository_id']
    pub,dep=['serviceAccount:'+name+'@'+PROJECT+'.iam.gserviceaccount.com' for name in S['USERS']]
    changes=[]
    def bind(who,role):
        return dict(role=role, members=[who], condition=dict(title='EmlisTokyo'+S['PIN'][:10],
            expression="request.time < timestamp('"+S['UNTIL']+"')"))
    def read(project,step,*args,**kw):
        nonlocal rule
        assert project==PROJECT
        if not kw.get('read'):
            assert step=='select' and args[3]=='update-oidc'
            assert args[-1]=='--attribute-condition='+S['NEXT_RULE']
            rule=S['NEXT_RULE']
            changes.append(step)
            return
        if step=='project':
            return dict(projectId=PROJECT,projectNumber=number,name='Emlis Validation',lifecycleState='ACTIVE')
        if step=='services':
            return [dict(config=dict(name=s+'.googleapis.com')) for s in ['run','artifactregistry']]
        if step=='inventory':
            return [dict(name=reg)]*(1+(case=='other-repository'))
        if step=='registry':
            return dict(name=reg,description=S['MARK'],labels={'emlis':'trial'},format='DOCKER',
                        vulnerabilityScanningConfig=dict(enablementConfig='DISABLED'),cleanupPolicies={'enabled':True})
        if step=='pool':
            return dict(name=base,state='ACTIVE',description=S['MARK']+' until '+
                        ('2027-01-16T01:00:00Z' if case=='deadline' else S['UNTIL']))
        if step=='roles':
            return dict(stage='GA',includedPermissions=S['PERMS'][args[-1]]+(['other'] if case=='roles' else []))
        if step=='grants':
            prefix='projects/'+project+'/roles/'
            bindings=[bind(pub,'roles/artifactregistry.writer'),bind(pub,prefix+'EmlisTrialPurge'),
                      bind(dep,'roles/artifactregistry.reader'),bind(dep,prefix+'EmlisTrialRun')]
            if case=='project':
                bindings.append(bind(dep,'roles/other'))
            if case=='missing':
                bindings.pop()
            return dict(bindings=bindings)
        if step=='account':
            name=args[-1].split('@')[0]
            entry=(bind(subject,'roles/iam.workloadIdentityUser') if name in S['USERS']
                   else bind(dep,'roles/iam.serviceAccountUser'))
            if case=='account':
                del entry['condition']
            return dict(bindings=[entry])
        if step=='providers':
            return [dict(name=provider)]*(1+(case=='extra-provider'))
        assert step=='provider'
        return dict(name=provider,state='ACTIVE',attributeMapping=S['ATTRS'],attributeCondition=rule,
                    oidc=dict(issuerUri=S['ISSUER'],allowedAudiences=['other'] if case=='audience' else []))
    monkeypatch.setitem(g,'command',read)
    if case in ('old','same'):
        S['setup'](PROJECT)
        assert changes==(['select'] if case=='old' else [])
        out=capsys.readouterr().out
        assert 'Emlis-FLOW-READY' in out and PROJECT not in out
    else:
        with pytest.raises(SystemExit,match='Emlis-STOP'):
            S['setup'](PROJECT if case!='wrong-target' else 'other-project')
        assert not changes
