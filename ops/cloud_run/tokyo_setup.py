"""Cloud Shell only. Provision an isolated Tokyo probe; no workloads or permanent keys.

Each grant expires at the same time. A repeated setup reuses the original
deadline. Only the exact preflighted run and two successive attempts may enter.
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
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
POLICY = {'name':'emlis-abandoned', 'action':{'type':'Delete'}, 'condition':{
    'tagState':'any','packageNamePrefixes':['emlis-probe-'], 'olderThan':'1d'}}


def check(ok, reason):
    if not ok:
        sys.exit('Emlis-STOP ' + reason)


def command(project, step, *args, missing=False, read=False):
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
        if missing and absent:
            return None
        if index < 3 and (absent or any(x in msg for x in (
                'UNAVAILABLE','SERVICE_DISABLED','HAS NOT BEEN USED','PLEASE TRY AGAIN','ABORTED',
                'CONCURRENT','SERVICE ACCOUNT DOES NOT EXIST','RESOURCE_EXHAUSTED'))):
            time.sleep(6 * (index+1))
            continue
        code = next((x for x in ['PERMISSION_DENIED','NOT_FOUND','INVALID_ARGUMENT','ALREADY_EXISTS',
            'FAILED_PRECONDITION','UNAUTHENTICATED','RESOURCE_EXHAUSTED','UNAVAILABLE',
            'UNRECOGNIZED ARGUMENTS','SERVICE_DISABLED'] if x in msg), 'CHECK')
        sys.exit('Emlis-STOP ' + step + ' ' + code)


def setup(project):
    check(hashlib.sha256(project.encode()).hexdigest() == HASH, 'target')
    def g(step,*args,**kw):
        return command(project,step,*args,**kw)
    def read(step,*args,**kw):
        return g(step,*args,read=True,**kw)

    p = read('project','projects','describe',project)
    number = str(p.get('projectNumber',''))
    check(p.get('projectId') == project and p.get('name') == 'Emlis Validation'
          and p.get('lifecycleState') == 'ACTIVE' and re.fullmatch('[1-9][0-9]{4,19}',number), 'identity')
    print('Emlis 1/5  Tokyo startup services',flush=True)
    services = read('services','services','list','--enabled')
    check(isinstance(services,list) and all(x['config']['name'] != 'containerscanning.googleapis.com'
          for x in services), 'scanning-enabled')
    check({'run.googleapis.com','artifactregistry.googleapis.com'}
          <= {x['config']['name'] for x in services}, 'services-not-ready')
    print('Emlis 2/5  Private image storage and cleanup',flush=True)
    ar = ['artifacts','repositories']
    def registry():
        return read('registry', *ar,'describe',REPO,PLACE,missing=True)
    repo = registry()
    # Resume the pre-created trial only. Repository IAM policies do not accept
    # conditions. Keep the original deadline on inherited grants in the isolated
    # project, and stop before any grants if it has other repositories.
    repositories = read('inventory', *ar, 'list', '--location=all')
    check(repo and len(repositories) == 1
          and repositories[0]['name'] == repo['name']
          and repo['name'].endswith('/locations/'+REGION+'/repositories/'+REPO),'inventory')
    check(repo and repo.get('description') == MARK and repo.get('format') == 'DOCKER'
          and repo.get('labels',{}).get('emlis') == 'trial'
          and repo.get('vulnerabilityScanningConfig',{}).get('enablementConfig') == 'DISABLED','registry-match')
    if not repo.get('cleanupPolicies'):
        with tempfile.NamedTemporaryFile(mode='w',suffix='.json') as f:
            json.dump([POLICY], f)
            f.flush()
            g('cleanup',*ar,'set-cleanup-policies',REPO,PLACE,'--policy='+f.name,'--no-dry-run')
        repo = registry()
    policies = repo.get('cleanupPolicies',{})
    check(set(policies) == {POLICY['name']} and not repo.get('cleanupPolicyDryRun')
          and policies[POLICY['name']]['condition'].get('packageNamePrefixes') == ['emlis-probe-']
          and policies[POLICY['name']]['condition'].get('olderThan') == '86400s'
          and policies[POLICY['name']]['action'] == 'DELETE','cleanup-match')
    print('Emlis 3/5  Four runtime identities and two trial operators',flush=True)
    sa = ['iam','service-accounts']
    def email(name):
        return name + '@' + project + '.iam.gserviceaccount.com'
    for account in RUNTIME + USERS:
        args = [*sa, 'describe',email(account)]
        info = read(account,*args,missing=True)
        if info is None:
            g('create-'+account,*sa,'create',account,'--display-name='+MARK)
            info = read(account,*args)
        check(info.get('email') == email(account) and not info.get('disabled') and
              info.get('displayName') == MARK,'account-match')
    for role, permissions in PERMS.items():
        args = ['iam','roles','describe',role]
        info = read(role,*args,missing=True)
        if info is None:
            g('create-'+role,'iam','roles','create',role,'--title='+role,
              '--permissions='+','.join(permissions),'--stage=GA')
            info = read(role,*args)
        check(not info.get('deleted') and info.get('stage') == 'GA'
              and set(info['includedPermissions']) == set(permissions),'role-match')

    print('Emlis 4/5  Verifying the pinned GitHub run',flush=True)
    pools = ['iam','workload-identity-pools']
    desc = [*pools,'describe',POOL,'--location=global']
    pool = read('pool',*desc,missing=True)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    latest = now + dt.timedelta(days=30)
    prefix = MARK + ' until '
    check(pool, 'missing-original-pool')
    parent = 'projects/'+number+'/locations/global/workloadIdentityPools/'+POOL
    check(pool['name'] == parent and pool.get('state') == 'ACTIVE' and not pool.get('disabled')
          and pool.get('description','').startswith(prefix),'pool-match')
    until = pool['description'][len(prefix):]
    check(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ',until)
          and now < dt.datetime.fromisoformat(until.replace('Z','+00:00')) <= latest,'expiry')
    flags = ['--location=global','--workload-identity-pool='+POOL]
    providers = [*pools,'providers']
    all_providers = read('providers',*providers,'list',*flags)
    name = parent + '/providers/' + PROVIDER
    check(isinstance(all_providers,list) and all(x['name']==name for x in all_providers),'shared-pool')
    if not all_providers:
        g('provider-create',*providers,'create-oidc',PROVIDER,*flags,'--issuer-uri='+ISSUER,
          '--attribute-mapping='+','.join(k+'='+v for k,v in ATTRS.items()),'--attribute-condition='+RULE)
    prov = read('provider',*providers,'describe',PROVIDER,*flags)
    oidc = prov.get('oidc',{})
    check(prov['name'] == name and prov.get('state') == 'ACTIVE' and not prov.get('disabled')
          and prov['attributeMapping'] == ATTRS and prov['attributeCondition'] == RULE
          and oidc.get('issuerUri') == ISSUER and not oidc.get('allowedAudiences') and not oidc.get('jwksJson')
          and (not oidc.get('discoveryUri') or oidc['discoveryUri']==ISSUER+'/.well-known/openid-configuration'),
          'provider-match')

    print('Emlis 5/5  Applying 30 day trial grants',flush=True)
    principal = 'principal://iam.googleapis.com/'+parent+'/subject/'+CLAIMS['repository_id']
    pub, deploy = ['serviceAccount:' + email(x) for x in USERS]
    def binding(step, group, target, member, role, *extra):
        g(step, *group, 'add-iam-policy-binding',target,*extra,'--member='+member,'--role='+role,
          "--condition=title=EmlisTokyo" + PIN[:10] + ",expression=request.time < timestamp('" + until + "')")
    project_role = 'projects/'+project+'/roles/'
    repo_roles = [(pub,'roles/artifactregistry.writer'),(pub,project_role+'EmlisTrialPurge'),
                  (deploy,'roles/artifactregistry.reader')]
    grants = [(deploy,project_role+'EmlisTrialRun'), *repo_roles]
    def valid(b):
        return (len(b['members']) == 1 and (b['members'][0],b['role']) in grants
                and b.get('condition',{}).get('title') == 'EmlisTokyo'+PIN[:10]
                and b.get('condition',{}).get('expression') == "request.time < timestamp('" + until + "')")
    existing = read('project-grants','projects','get-iam-policy',project)
    for b in existing['bindings']:
        # A new validation runtime must not inherit project roles directly.
        check(not any('serviceAccount:'+email(x) in b['members'] for x in RUNTIME),'runtime-roles')
        if pub in b['members'] or deploy in b['members']:
            check(valid(b), 'operator-roles')
    for user,role in grants:
        if not any(b['role']==role and user in b['members'] for b in existing['bindings']):
            binding('trial-'+role.split('/')[-1],['projects'],project,user,role)
    verified = read('verify-project','projects','get-iam-policy',project)
    check({(b['members'][0],b['role']) for b in verified['bindings'] if valid(b)} == set(grants), 'grants')
    for account in RUNTIME:
        binding('use-'+account,sa,email(account),deploy,'roles/iam.serviceAccountUser')
    for account in USERS:
        binding('federate-'+account,sa,email(account),principal,'roles/iam.workloadIdentityUser')
    print('Emlis-TOKYO-READY',until)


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
