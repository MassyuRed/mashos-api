"""Cloud Shell only. Select one linked Tokyo trial and allow the four existing
runtime identities to invoke its exact Cloud Run URL for at most one hour.
This standalone script never creates workloads, identities or permanent keys.
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HASH = 'd3119c0afbf2553bb12603a2bbc8bb65fe36488106747a280669ec645f271faf'
PIN = '144293eedcb7d03b5ee253a5aba57db79b18917d'
RUN_ID = '49736778342'
REGION = 'asia-northeast1'
POOL = 'emlis-gh-tokyo'
PROVIDER = 'startup'
ISSUER = 'https://token.actions.githubusercontent.com'
REF = 'refs/heads/agent/emlis-cloud-run-prep-20261216'
CLAIMS = {
    'repository_id':'1110966051', 'repository_owner_id':'175191163', 'actor_id':'175191163',
    'event_name':'push', 'environment':'emlis-validation-tokyo', 'ref':REF,
    'runner_environment':'github-hosted', 'run_id':RUN_ID, 'workflow_sha':PIN, 'sha':PIN,
    'workflow_ref':'MassyuRed/mashos-api/.github/workflows/emlis-tokyo-probe.yml@' + REF,
}
ATTRS = {'google.subject':'assertion.repository_id', 'attribute.run_attempt':'string(assertion.run_attempt)'}
ATTRS.update({'attribute.' + key:'string(assertion.' + key + ')' for key in CLAIMS})
RULE = ' && '.join(f"string(assertion.{key}) == '{v}'" for key,v in CLAIMS.items())
RULE += " && string(assertion.run_attempt) in ['2','3']"
PERMS = {
    'EmlisTrialRun': ['resourcemanager.projects.get', 'run.services.create','run.services.get',
                      'run.services.delete','run.jobs.create','run.jobs.get','run.jobs.delete',
                      'run.jobs.run','run.executions.get','run.operations.get','run.revisions.get'],
    'EmlisTrialPurge': ['artifactregistry.tags.delete','artifactregistry.versions.delete'],
}
REPO = 'emlis-check'
PLACE = '--location=' + REGION
RUNTIME = ['emlis-probe-' + r for r in ('api','worker','push','daily')]
USERS = ['emlis-trial-publish', 'emlis-trial-deploy']
MARK = 'Emlis Tokyo trial ' + RUN_ID


def check(ok, reason):
    if not ok:
        sys.exit('Emlis-STOP ' + reason)


def command(project, step, *args, read=False):
    env = dict(os.environ, CLOUDSDK_CORE_LOG_HTTP='false', CLOUDSDK_CORE_DISABLE_FILE_LOGGING='true',
               CLOUDSDK_CORE_DISABLE_USAGE_REPORTING='true', CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK='true')
    for index in range(4):
        r = subprocess.run(['gcloud', *args, '--project=' + project, '--quiet', '--format=json'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                           timeout=300, env=env, encoding='utf-8')
        if r.returncode == 0:
            return json.loads(r.stdout.strip() or '{}') if read else None
        msg = r.stderr.upper()
        absent = any(x in msg for x in ['NOT_FOUND','NOT FOUND','DOES NOT EXIST','CANNOT FIND'])
        if index < 3 and (absent or any(x in msg for x in (
                'UNAVAILABLE','SERVICE_DISABLED','HAS NOT BEEN USED','PLEASE TRY AGAIN','ABORTED',
                'CONCURRENT','SERVICE ACCOUNT DOES NOT EXIST','RESOURCE_EXHAUSTED'))):
            time.sleep(6 * (index+1))
            continue
        code = next((x for x in ['PERMISSION_DENIED','NOT_FOUND','INVALID_ARGUMENT','ALREADY_EXISTS',
            'FAILED_PRECONDITION','UNAUTHENTICATED','RESOURCE_EXHAUSTED','UNAVAILABLE',
            'UNRECOGNIZED ARGUMENTS','SERVICE_DISABLED'] if x in msg), 'CHECK')
        sys.exit('Emlis-STOP ' + step + ' ' + code)


NEW_PIN = 'bf58b005ec2ff07a1f030e1c179abc178f525efe'
NEW_RUN = '49742432106'
UNTIL = '2027-01-15T06:45:44Z'
NEXT_RULE = RULE.replace(PIN, NEW_PIN).replace(RUN_ID, NEW_RUN).replace("in ['2','3']", "== '2'")


LINK_RUN = '49757948488'
LINK_PIN = 'dc00a9113d93247f9325734cdaeae297d85fe226'
LINK_RULE = NEXT_RULE.replace(NEW_PIN, LINK_PIN).replace(NEW_RUN, LINK_RUN)
INVOKER = 'roles/run.servicesInvoker'
DEADLINE = dt.datetime.fromisoformat(UNTIL.replace('Z', '+00:00'))


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def setup(project):
    check(hashlib.sha256(project.encode()).hexdigest() == HASH, 'target')
    start = now()
    check(start < DEADLINE, 'expired')
    check(re.fullmatch('[1-9][0-9]{9,19}', LINK_RUN) and LINK_RUN not in (RUN_ID, NEW_RUN)
          and re.fullmatch('[0-9a-f]{40}', LINK_PIN) and LINK_PIN not in ('0' * 40, NEW_PIN, PIN)
          and LINK_RULE.count(LINK_PIN) == 2 and "string(assertion.run_id) == '"+LINK_RUN+"'" in LINK_RULE
          and LINK_RULE.endswith("string(assertion.run_attempt) == '2'"), 'pin')

    def read(step,*args):
        return command(project,step,*args,read=True)
    print('Emlis 1/4  Checking the existing Tokyo project', flush=True)
    p = read('project','projects','describe',project)
    number = str(p.get('projectNumber',''))
    check(p['projectId']==project and p['name']=='Emlis Validation' and p['lifecycleState']=='ACTIVE'
          and re.fullmatch('[1-9][0-9]{4,19}',number), 'identity')
    services={s['config']['name'] for s in read('services','services','list','--enabled')}
    check({'run.googleapis.com','artifactregistry.googleapis.com'}<=services
          and 'containerscanning.googleapis.com' not in services, 'services')
    repos=read('inventory','artifacts','repositories','list','--location=all')
    check(len(repos)==1 and repos[0]['name'].endswith('/locations/'+REGION+'/repositories/'+REPO),
          'inventory')
    repo=read('registry','artifacts','repositories','describe',REPO,PLACE)
    check(repo['name']==repos[0]['name'] and repo.get('description')==MARK
          and repo['labels']['emlis']=='trial' and repo['format']=='DOCKER'
          and repo['vulnerabilityScanningConfig']['enablementConfig']=='DISABLED'
          and repo.get('cleanupPolicies') and not repo.get('cleanupPolicyDryRun'), 'registry')
    pools=['iam','workload-identity-pools']
    pool=read('pool',*pools,'describe',POOL,'--location=global')
    parent='projects/'+number+'/locations/global/workloadIdentityPools/'+POOL
    check(pool['name']==parent and pool.get('state')=='ACTIVE' and not pool.get('disabled')
          and pool.get('description')==MARK+' until '+UNTIL, 'pool')
    print('Emlis 2/4  Checking the original 30 day limit',flush=True)
    def email(account):
        return account+'@'+project+'.iam.gserviceaccount.com'
    pub,deploy=['serviceAccount:'+email(account) for account in USERS]
    principal='principal://iam.googleapis.com/'+parent+'/subject/'+CLAIMS['repository_id']
    for name, allowed in PERMS.items():
        role=read('roles','iam','roles','describe',name)
        check(not role.get('deleted') and role['stage']=='GA' and set(role['includedPermissions'])==set(allowed),'role')
    def check_grants(policy,expected):
        actual=set()
        for b in policy.get('bindings',[]):
            condition=b.get('condition',{})
            check(len(b['members'])==1 and condition.get('title')=='EmlisTokyo'+PIN[:10]
                  and condition.get('expression')=="request.time < timestamp('"+UNTIL+"')", 'grant-condition')
            actual.add((b['members'][0],b['role']))
        check(actual==expected,'grant-set')
    prefix='projects/'+project+'/roles/'
    original = {(pub,'roles/artifactregistry.writer'), (pub,prefix+'EmlisTrialPurge'),
                (deploy,'roles/artifactregistry.reader'), (deploy,prefix+'EmlisTrialRun')}
    members = {'serviceAccount:'+email(a) for a in RUNTIME}
    service = 'emlis-probe-api-t'+LINK_RUN+'-2'
    label = service+'-'+number
    check(len(service) < 50 and len(label) <= 63, 'service')
    # Cloud Run supports IAM request.host. resource.name is not supported.
    # Use the deterministic, untagged URL only. No suffix matches or alternate hosts.
    host = label+'.'+REGION+'.run.app'
    title = 'EmlisLink'+LINK_RUN+'p'+LINK_PIN[:10]
    expression = "request.host == '"+host+"' && request.time < timestamp('{}')"
    limit = min(start + dt.timedelta(hours=1), DEADLINE)

    def grants():
        policy = read('grants','projects','get-iam-policy',project)
        operators, callers, expiry = [], set(), None
        for b in policy['bindings']:
            who = set(b['members'])
            condition = b.get('condition',{})
            if who.intersection({pub,deploy}):
                operators.append(b)
            if not who.intersection(members) and condition.get('title') != title:
                continue
            check(b['role'] == INVOKER and who and who <= members and not who.intersection(callers)
                  and condition.get('title') == title, 'caller-grant')
            value = condition.get('expression','')
            dates = re.findall(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', value)
            check(len(dates)==1 and value == expression.format(dates[0])
                  and expiry in (None,dates[0]), 'caller-condition')
            expiry = dates[0]
            callers.update(who)
        check_grants({'bindings':operators},original)
        return callers, expiry

    for name in USERS+RUNTIME:
        account = read('identity','iam','service-accounts','describe',email(name))
        check(account['email']==email(name) and account.get('displayName')==MARK
              and not account.get('disabled'), 'account')
        policy = read('account','iam','service-accounts','get-iam-policy',email(name))
        check_grants(policy,{(principal,'roles/iam.workloadIdentityUser')} if name in USERS else
                             {(deploy,'roles/iam.serviceAccountUser')})
    providers=[*pools,'providers']
    flags=['--location=global','--workload-identity-pool='+POOL]
    target=parent+'/providers/'+PROVIDER
    def current():
        listed=read('providers',*providers,'list',*flags)
        check([item['name'] for item in listed]==[target], 'shared-pool')
        prov=read('provider',*providers,'describe',PROVIDER,*flags)
        oidc=prov.get('oidc',{})
        check(prov['name']==target and prov.get('state')=='ACTIVE' and not prov.get('disabled')
              and prov.get('attributeMapping')==ATTRS and oidc.get('issuerUri')==ISSUER
              and not oidc.get('allowedAudiences') and not oidc.get('jwksJson')
              and (not oidc.get('discoveryUri') or oidc['discoveryUri']==ISSUER+'/.well-known/openid-configuration'),
              'identity-source')
        return prov.get('attributeCondition')

    print('Emlis 3/4  Verifying access to the single Tokyo service',flush=True)
    before = current()
    check(before in (NEXT_RULE,LINK_RULE), 'unexpected-run')
    callers, expiry = grants()
    # Recover partial additions with the original expiry. A selected run may
    # never recreate removed permissions or obtain a fresh invocation window.
    check(before != LINK_RULE or callers == members, 'missing-grants')
    if expiry is None:
        expiry = limit.strftime('%Y-%m-%dT%H:%M:%SZ')
    end = dt.datetime.fromisoformat(expiry.replace('Z','+00:00'))
    check(now() < end <= limit, 'caller-expiry')
    for member in sorted(members-callers):
        check(now() < end, 'expired')
        command(project,'grant','projects','add-iam-policy-binding',project,
                '--member='+member, '--role='+INVOKER,
                '--condition=title='+title+',expression='+expression.format(expiry))
    check(grants() == (members,expiry), 'verify-grants')

    print('Emlis 4/4  Selecting the single verified GitHub run',flush=True)
    check(current()==before and now() < end, 'provider-changed')
    if before==NEXT_RULE:
        command(project,'select',*providers,'update-oidc',PROVIDER,*flags,'--attribute-condition='+LINK_RULE)
    check(current()==LINK_RULE and grants()==(members,expiry) and now() < end, 'verify')
    print('Emlis-LINK-READY',LINK_RUN,expiry)


if __name__ == '__main__':
    try:
        check(len(sys.argv)==2, 'project-required')
        setup(sys.argv[1])
    except subprocess.TimeoutExpired:
        sys.exit('Emlis-STOP timeout')
    except Exception as exc:
        tb = exc.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        sys.exit('Emlis-STOP response ' + str(tb.tb_lineno))
