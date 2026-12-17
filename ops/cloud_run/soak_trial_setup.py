"""Cloud Shell only. Authorize one synthetic, bounded Tokyo endurance run.

Only the completed first endurance trial may hand over to this pinned run.
The deployment identity can invoke the exact primary host. The worker has
no invocation grant. Prior service update authority must have expired.
Do not grant that authority again, change shared roles or extend deadlines.
"""
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import string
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


def cloud_env():
    return dict(os.environ, CLOUDSDK_CORE_LOG_HTTP='false', CLOUDSDK_CORE_DISABLE_FILE_LOGGING='true',
               CLOUDSDK_CORE_DISABLE_USAGE_REPORTING='true', CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK='true')


def validation_project():
    # Do not read or change the Cloud Shell default. Never echo the inventory.
    result = subprocess.run(['gcloud','projects','list','--quiet','--format=value(projectId)'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=120, env=cloud_env(), encoding='utf-8')
    matches = [line.strip() for line in result.stdout.splitlines()
               if hashlib.sha256(line.strip().encode()).hexdigest() == HASH]
    check(result.returncode == 0 and len(matches) == 1, 'target')
    return matches[0]


def command(project, step, *args, read=False, optional=False, password=False):
    env = cloud_env()
    if step == 'run-inventory':
        # Do not inherit a regional filter from a user's Cloud Shell profile.
        env.update(CLOUDSDK_RUN_REGION='', CLOUDSDK_RUN_PLATFORM='managed', CLOUDSDK_REGIONAL_ENDPOINT_MODE='global')
    if password:
        check(args == ('secrets','versions','add',TARGET,'--data-file=-'), 'secret-step')
        check('--data-file=-' in args and not read, 'secret-input')
        # Never put the password in argv, a file, an environment variable or a log.
        while True:
            value = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(56))
            if any(c.isupper() for c in value) and any(c.islower() for c in value) and any(c.isdigit() for c in value):
                break
        source = {'input':value}
    else:
        source = {'stdin':subprocess.DEVNULL}
    for index in range(4):
        r = subprocess.run(['gcloud', *args, '--project=' + project, '--quiet', '--format=json'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, **source,
                           timeout=300, env=env, encoding='utf-8')
        msg = r.stderr.upper()
        if r.returncode == 0:
            if step == 'run-inventory':
                check(not any(x in msg for x in ('PARTIAL','UNREACHABLE','INCOMPLETE','FAILED','WARNING:','ERROR:')),
                      'run-inventory')
            if step == 'sql-inventory':
                check(not any(word in msg for word in ('PARTIAL','UNREACHABLE','INCOMPLETE','FAILED TO RETRIEVE')),
                      'sql-inventory')
            return json.loads(r.stdout.strip() or '{}') if read else None
        absent = any(x in msg for x in ('NOT_FOUND','NOT FOUND','DOES NOT EXIST','CANNOT FIND'))
        if optional and absent and 'PERMISSION_DENIED' not in msg and 'PERMISSION DENIED' not in msg:
            return None
        # A retry must never create an extra password version. The next launch
        # can inspect an interrupted create and resume at the missing step.
        if not password and index < 3 and (absent or any(x in msg for x in (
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


LINK_UNTIL = '2026-12-16T09:57:20Z'
REC_RUN = '49762511903'
REC_PIN = 'c017bf94706dab290322f07cb2f889a70b2b00aa'
REC_RULE = LINK_RULE.replace(LINK_PIN, REC_PIN).replace(LINK_RUN, REC_RUN)
REC_TARGET = 'emlis-r-t'+REC_RUN+'-2'
REC_TITLE = 'EmlisRecovery'+REC_RUN+'p'+REC_PIN[:10]
REC_UNTIL = '2026-12-16T11:23:26Z'
DUR_RUN = '49770416278'
DUR_PIN = '14ce155a8168f6c198559dc3d8d272898002ddbd'
DUR_RULE = REC_RULE.replace(REC_PIN, DUR_PIN).replace(REC_RUN, DUR_RUN)
DUR_TARGET = 'emlis-r-t'+DUR_RUN+'-2'
DUR_TITLE = 'EmlisDurable'+DUR_RUN+'p'+DUR_PIN[:10]
DUR_UNTIL = '2026-12-16T12:06:53Z'
FAIL_RUN = '49780309852'
FAIL_PIN = 'b5fb2b567fbdd227b2c466189a240fd5cd5e9017'
FAIL_RULE = DUR_RULE.replace(DUR_PIN, FAIL_PIN).replace(DUR_RUN, FAIL_RUN)
FAIL_TARGET = 'emlis-r-t'+FAIL_RUN+'-2'
FAIL_TITLE = 'EmlisFailover'+FAIL_RUN+'p'+FAIL_PIN[:10]
FAIL_UNTIL = '2026-12-16T13:02:09Z'
RES_RUN = '49787680516'
RES_PIN = 'c4e3de71a32d4c7da511db6effeede1c4fec1824'
RES_RULE = FAIL_RULE.replace(FAIL_PIN, RES_PIN).replace(FAIL_RUN, RES_RUN)
RES_TARGET = 'emlis-r-t'+RES_RUN+'-2'
RES_TITLE = 'EmlisResident'+RES_RUN+'p'+RES_PIN[:10]
RES_UNTIL = '2026-12-16T13:42:22Z'
REJOIN_RUN = '49793645266'
REJOIN_PIN = 'e1a5007dcf0e97ff9ee2fd0a3fa811c29f729c92'
REJOIN_RULE = RES_RULE.replace(RES_PIN, REJOIN_PIN).replace(RES_RUN, REJOIN_RUN)
REJOIN_TARGET = 'emlis-r-t'+REJOIN_RUN+'-2'
REJOIN_TITLE = 'EmlisRejoin'+REJOIN_RUN+'p'+REJOIN_PIN[:10]
REJOIN_UNTIL = '2026-12-16T14:15:35Z'
RESULT_RUN = '49803261147'
RESULT_PIN = '88c4f26844fb9efc006aa9163677388811ab920b'
RESULT_RULE = REJOIN_RULE.replace(REJOIN_PIN, RESULT_PIN).replace(REJOIN_RUN, RESULT_RUN)
RESULT_TARGET = 'emlis-r-t'+RESULT_RUN+'-2'
RESULT_TITLE = 'EmlisResult'+RESULT_RUN+'p'+RESULT_PIN[:10]
RESULT_UNTIL = '2026-12-16T15:09:22Z'
REGEN_RUN = '49810742515'
REGEN_PIN = 'f2548963cfc7069ae92212602aab2151a9496915'
REGEN_RULE = RESULT_RULE.replace(RESULT_PIN, REGEN_PIN).replace(RESULT_RUN, REGEN_RUN)
REGEN_TARGET = 'emlis-r-t'+REGEN_RUN+'-2'
REGEN_TITLE = 'EmlisRegen'+REGEN_RUN+'p'+REGEN_PIN[:10]
REGEN_UNTIL = '2026-12-16T15:46:59Z'
REFRESH_RUN = '49818284924'
REFRESH_PIN = '99681016e820e3bd3ae28d70a848511f7385183b'
REFRESH_RULE = REGEN_RULE.replace(REGEN_PIN, REFRESH_PIN).replace(REGEN_RUN, REFRESH_RUN)
REFRESH_TARGET = 'emlis-r-t'+REFRESH_RUN+'-2'
REFRESH_TITLE = 'EmlisRefresh'+REFRESH_RUN+'p'+REFRESH_PIN[:10]
REFRESH_UNTIL = '2026-12-16T16:25:49Z'
DELIVERY_RUN = '49928720946'
DELIVERY_PIN = '376fa4126af93e44bb36e0ac501cbc7b4ae05ab3'
DELIVERY_RULE = REFRESH_RULE.replace(REFRESH_PIN, DELIVERY_PIN).replace(REFRESH_RUN, DELIVERY_RUN)
DELIVERY_TARGET = 'emlis-r-t'+DELIVERY_RUN+'-2'
DELIVERY_SERVICE = 'emlis-resident-primary-t'+DELIVERY_RUN+'-2'
DELIVERY_TITLE = 'EmlisDelivery'+DELIVERY_RUN+'p'+DELIVERY_PIN[:10]
DELIVERY_UNTIL = '2026-12-17T01:14:42Z'

WEB_TRIAL_API_RUN = '49935216538'
WEB_TRIAL_API_PIN = '1892044580bbdeb4ce437a77fc3e4ca826c0b18f'
WEB_TRIAL_WEB_RUN = '49936198388'
WEB_TRIAL_WEB_PIN = '8aea041460ae11ea7f1633eea99b85d8e4633b40'
WEB_TRIAL_TARGET = 'emlis-r-t'+WEB_TRIAL_API_RUN+'-2'
WEB_TRIAL_SERVICE = 'emlis-resident-primary-t'+WEB_TRIAL_API_RUN+'-2'
WEB_TRIAL_TITLE = 'EmlisWeb'+WEB_TRIAL_API_RUN+'w'+WEB_TRIAL_WEB_RUN+'p'+WEB_TRIAL_API_PIN[:10]+WEB_TRIAL_WEB_PIN[:10]
WEB_TRIAL_UNTIL = '2026-12-17T01:57:22Z'

LOGIN_API_RUN = '49955769669'
LOGIN_API_PIN = 'cc11e3761478a4d8bf2a5bf4a4698fbbb32bfc28'
LOGIN_WEB_RUN = '49956011740'
LOGIN_WEB_PIN = '9ab1d4f1d3a67f08b3ee4b07a93eccba3da5fe9a'
LOGIN_UNTIL = '2026-12-17T04:07:12Z'
LOGIN_TARGET = 'emlis-r-t'+LOGIN_API_RUN+'-2'
LOGIN_SERVICE = 'emlis-resident-primary-t'+LOGIN_API_RUN+'-2'
LOGIN_TITLE = ('EmlisLogin'+LOGIN_API_RUN+'w'+LOGIN_WEB_RUN+'p'
                  +LOGIN_API_PIN[:10]+LOGIN_WEB_PIN[:10])
ROLLBACK_API_RUN = '49960583138'
ROLLBACK_API_PIN = 'e42154e6129680f6db5d4254c4d7e74342104a01'
ROLLBACK_UNTIL = '2026-12-17T04:38:49Z'
ROLLBACK_TARGET = 'emlis-r-t'+ROLLBACK_API_RUN+'-2'
ROLLBACK_SERVICE = 'emlis-resident-primary-t'+ROLLBACK_API_RUN+'-2'
ROLLBACK_TITLE = 'EmlisRollback'+ROLLBACK_API_RUN+'p'+ROLLBACK_API_PIN[:10]

PREVIOUS_API_RUN = '49979151537'
PREVIOUS_API_PIN = 'c09bf9d761c21fef62b3e196edc6c997be0b6d9f'
PREVIOUS_UNTIL = '2026-12-17T06:55:30Z'
PREVIOUS_TARGET = 'emlis-r-t'+PREVIOUS_API_RUN+'-2'
PREVIOUS_SERVICE = 'emlis-resident-primary-t'+PREVIOUS_API_RUN+'-2'
PREVIOUS_TITLE = 'EmlisSoak'+PREVIOUS_API_RUN+'p'+PREVIOUS_API_PIN[:10]
# Attempt 2 ended at 06:07:00Z. Keep the exact old grants and their end time.
# The deployment client requested 600-second access tokens. The old ID
# token targets the old service host only. Verify the old resources are gone.
AFTER_CLEANUP = '2026-12-17T06:17:01Z'

API_RUN = '49990350395'
API_PIN = 'fd56e26f4eee794a9bdd1b925169b8b1652cf111'
UPDATE_ROLE = 'EmlisTrialRevision'
WEB_REPO_ID = '1158105946'
TOKEN_ROLE = 'roles/iam.serviceAccountOpenIdTokenCreator'
WEB_ACCOUNT = 'emlis-probe-api'


def public_rule(run_id, pin):
    claims = {**CLAIMS, 'run_id':run_id, 'sha':pin, 'workflow_sha':pin,
              'run_attempt':'2', 'repository_visibility':'public'}
    return "('environment' in assertion) && " + ' && '.join(
        f"string(assertion.{key}) == '{v}'" for key,v in claims.items())


# Retain the previous mapping. Restrict the condition to one public API
# workflow, commit, execution and attempt. No browser or fallback subject.
TRIAL_ATTRS = {**ATTRS, 'attribute.environment':"('environment' in assertion) ? string(assertion.environment) : 'absent'",
               'attribute.repository_visibility':'string(assertion.repository_visibility)'}
PREVIOUS_RULE = public_rule(PREVIOUS_API_RUN, PREVIOUS_API_PIN)
TRIAL_RULE = public_rule(API_RUN, API_PIN)
TARGET = 'emlis-r-t'+API_RUN+'-2'
SERVICE = 'emlis-resident-primary-t'+API_RUN+'-2'
TITLE = 'EmlisSoak'+API_RUN+'p'+API_PIN[:10]
LABELS = {'emlis':'recovery', 'trial':'t'+API_RUN+'-2', 'commit':API_PIN}
APIS = {'sqladmin.googleapis.com','secretmanager.googleapis.com'}
EXTRA = {
    'EmlisRecoverySQL': ['cloudsql.instances.create', 'cloudsql.instances.get',
                         'cloudsql.instances.restart', 'cloudsql.instances.delete'],
    'EmlisRecoverySecret': ['secretmanager.secrets.get','secretmanager.secrets.delete'],
}


def setup(project):
    check(hashlib.sha256(project.encode()).hexdigest() == HASH, 'target')
    start = now()
    limit = min(start + dt.timedelta(hours=2), DEADLINE)
    check(start < limit, 'expired')
    check(start >= dt.datetime.fromisoformat(ROLLBACK_UNTIL.replace('Z','+00:00')), 'prior-window')
    check(start >= dt.datetime.fromisoformat(AFTER_CLEANUP.replace('Z','+00:00')), 'prior-window')
    previous_runs = {RUN_ID, NEW_RUN, LINK_RUN, REC_RUN, DUR_RUN, FAIL_RUN, RES_RUN, REJOIN_RUN,
                     RESULT_RUN, REGEN_RUN, REFRESH_RUN, DELIVERY_RUN, WEB_TRIAL_API_RUN, WEB_TRIAL_WEB_RUN,
                     LOGIN_API_RUN, LOGIN_WEB_RUN, ROLLBACK_API_RUN, PREVIOUS_API_RUN}
    previous_pins = {PIN, NEW_PIN, LINK_PIN, REC_PIN, DUR_PIN, FAIL_PIN, RES_PIN, REJOIN_PIN,
                     RESULT_PIN, REGEN_PIN, REFRESH_PIN, DELIVERY_PIN, WEB_TRIAL_API_PIN, WEB_TRIAL_WEB_PIN,
                     LOGIN_API_PIN, LOGIN_WEB_PIN, ROLLBACK_API_PIN, PREVIOUS_API_PIN, '0'*40}
    check(re.fullmatch('[1-9][0-9]{9,19}', API_RUN) and API_RUN not in previous_runs
          and re.fullmatch('[0-9a-f]{40}', API_PIN) and API_PIN not in previous_pins, 'pin')
    check(len(TRIAL_RULE)<=4096 and len(TRIAL_ATTRS)-1<=50 and
          all(len(value)<=2048 and ',' not in value for value in TRIAL_ATTRS.values()), 'provider-size')

    def read(step,*args,optional=False):
        return command(project,step,*args,read=True,optional=optional)
    print('Emlis 1/6  Checking the existing Tokyo project', flush=True)
    p = read('project','projects','describe',project)
    number = str(p.get('projectNumber',''))
    check(p['projectId']==project and p['name']=='Emlis Validation' and p['lifecycleState']=='ACTIVE'
          and re.fullmatch('[1-9][0-9]{4,19}',number), 'identity')
    services={s['config']['name'] for s in read('services','services','list','--enabled')}
    check({'run.googleapis.com','artifactregistry.googleapis.com'} | APIS <= services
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
    print('Emlis 2/6  Checking the original 30 day limit',flush=True)
    def email(account):
        return account+'@'+project+'.iam.gserviceaccount.com'
    pub,deploy=['serviceAccount:'+email(account) for account in USERS]
    principal='principal://iam.googleapis.com/'+parent+'/subject/'+CLAIMS['repository_id']
    web_principal='principal://iam.googleapis.com/'+parent+'/subject/'+WEB_REPO_ID
    for name, allowed in {**PERMS, **EXTRA}.items():
        role=read('roles','iam','roles','describe',name)
        check(not role.get('deleted') and role['stage']=='GA' and set(role['includedPermissions'])==set(allowed)
              and (name not in EXTRA or role.get('title')==name), 'role')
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
    old_link = "request.host == '"+host+"' && request.time < timestamp('"+LINK_UNTIL+"')"

    for name in USERS+RUNTIME:
        account = read('identity','iam','service-accounts','describe',email(name))
        check(account['email']==email(name) and account.get('displayName')==MARK
              and not account.get('disabled'), 'account')
        if name == WEB_ACCOUNT:
            continue  # Verified below against the actual trial deadline.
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
              and prov.get('attributeMapping')==TRIAL_ATTRS
              and oidc.get('issuerUri')==ISSUER
              and not oidc.get('allowedAudiences') and not oidc.get('jwksJson')
              and (not oidc.get('discoveryUri') or oidc['discoveryUri']==ISSUER+'/.well-known/openid-configuration'),
              'identity-source')
        return prov.get('attributeCondition')

    before = current()
    check(before in (PREVIOUS_RULE, TRIAL_RULE), 'unexpected-run')
    fresh = before == PREVIOUS_RULE
    worker = 'serviceAccount:'+email('emlis-probe-worker')
    # Cloud SQL condition names contain a project ID. Secret Manager uses
    # the project number and differentiates version 1 from the alias latest.
    sql = 'projects/'+project+'/instances/'+TARGET
    secret = 'projects/'+number+'/secrets/'+TARGET
    version = secret+'/versions/1'
    client = 'roles/cloudsql.client'
    accessor = 'roles/secretmanager.secretAccessor'
    resources = {
        (deploy, prefix+'EmlisRecoverySQL'): ('sqladmin.googleapis.com/Instance', sql),
        (worker, client): ('sqladmin.googleapis.com/Instance', sql),
        (deploy, prefix+'EmlisRecoverySecret'): ('secretmanager.googleapis.com/Secret', secret),
        (deploy, accessor): ('secretmanager.googleapis.com/SecretVersion', version),
        (worker, accessor): ('secretmanager.googleapis.com/SecretVersion', version),
    }

    # The API deployment identity alone can invoke this new host.
    delivery_label = SERVICE+'-'+number
    check(len(SERVICE)<50 and len(delivery_label)<=63, 'service-length')
    delivery_host = delivery_label+'.'+REGION+'.run.app'
    caller = (deploy, INVOKER)
    callers = (caller, ('serviceAccount:'+email(WEB_ACCOUNT), INVOKER))
    updater = (deploy, prefix+UPDATE_ROLE)
    required = set(resources) | {caller}

    def expression(pair, expiry):
        if pair == updater:
            check(expiry == ROLLBACK_UNTIL, 'prior-update-only')
            return "request.time < timestamp('"+expiry+"')"
        if pair in callers:
            return "request.host == '"+delivery_host+"' && request.time < timestamp('"+expiry+"')"
        kind, resource = resources[pair]
        return ("resource.type == '"+kind+"' && resource.name == '"+resource+
                "' && request.time < timestamp('"+expiry+"')")

    def deadline(value):
        check(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',value), 'expiry-format')
        end = dt.datetime.fromisoformat(value.replace('Z','+00:00'))
        check(now() < end <= limit, 'expiry')
        return end

    def check_browser():
        # Both previous token grants must be unchanged. The new provider
        # condition excludes the browser and we do not change account IAM.
        policy = read('account','iam','service-accounts','get-iam-policy',email(WEB_ACCOUNT))
        original_bindings = []
        previous = {WEB_TRIAL_TITLE:WEB_TRIAL_UNTIL, LOGIN_TITLE:LOGIN_UNTIL}
        for b in policy.get('bindings',[]):
            if b['role'] != TOKEN_ROLE:
                original_bindings.append(b)
                continue
            condition = b.get('condition',{})
            end = previous.pop(condition.get('title'), None)
            check(end and b['members']==[web_principal]
                  and condition.get('expression')=="request.time < timestamp('"+end+"')", 'prior-token')
        check(not previous, 'prior-token')
        check_grants({'bindings':original_bindings},{(deploy,'roles/iam.serviceAccountUser')})

    def grants():
        old, link, found, expiry = [], set(), set(), None
        prior_trials = {
            REC_TITLE: (REC_TARGET, REC_UNTIL, set()),
            DUR_TITLE: (DUR_TARGET, DUR_UNTIL, set()),
            FAIL_TITLE: (FAIL_TARGET, FAIL_UNTIL, set()),
            RES_TITLE: (RES_TARGET, RES_UNTIL, set()),
            REJOIN_TITLE: (REJOIN_TARGET, REJOIN_UNTIL, set()),
            RESULT_TITLE: (RESULT_TARGET, RESULT_UNTIL, set()),
            REGEN_TITLE: (REGEN_TARGET, REGEN_UNTIL, set()),
            REFRESH_TITLE: (REFRESH_TARGET, REFRESH_UNTIL, set()),
            DELIVERY_TITLE: (DELIVERY_TARGET, DELIVERY_UNTIL, set()),
            WEB_TRIAL_TITLE: (WEB_TRIAL_TARGET, WEB_TRIAL_UNTIL, set()),
            LOGIN_TITLE: (LOGIN_TARGET, LOGIN_UNTIL, set()),
            ROLLBACK_TITLE: (ROLLBACK_TARGET, ROLLBACK_UNTIL, set()),
            PREVIOUS_TITLE: (PREVIOUS_TARGET, PREVIOUS_UNTIL, set()),
        }
        prior_extra = {DELIVERY_TITLE: {caller}, WEB_TRIAL_TITLE: set(callers),
                         LOGIN_TITLE: set(callers), ROLLBACK_TITLE: {caller, updater}, PREVIOUS_TITLE: {caller}}
        prior_services = {DELIVERY_TITLE: DELIVERY_SERVICE, WEB_TRIAL_TITLE: WEB_TRIAL_SERVICE,
                          LOGIN_TITLE: LOGIN_SERVICE, ROLLBACK_TITLE: ROLLBACK_SERVICE,
                          PREVIOUS_TITLE: PREVIOUS_SERVICE}
        for b in read('grants','projects','get-iam-policy',project)['bindings']:
            who, role = set(b['members']), b['role']
            check(who.isdisjoint({'allUsers','allAuthenticatedUsers'}), 'public-grant')
            condition = b.get('condition',{})
            key, value = condition.get('title',''), condition.get('expression','')
            if key == title:
                check(role == INVOKER and who and who <= members and who.isdisjoint(link)
                      and value == old_link, 'link-grant')
                link.update(who)
            elif key in prior_trials:
                # Verify even expired bindings against their original targets
                # and end times. Never carry an old deadline to this trial.
                previous, end, seen = prior_trials[key]
                check(who, 'prior-members')
                for member in who:
                    pair = (member,role)
                    check((pair in resources or pair in prior_extra.get(key, set()))
                          and pair not in seen and value == expression(pair,end).replace(
                              TARGET,previous).replace(SERVICE,prior_services.get(key,'')), 'prior-grant')
                    seen.add(pair)
            elif key == TITLE:
                dates = re.findall(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',value)
                check(who and len(dates) == 1 and expiry in (None,dates[0]), 'grant-window')
                expiry = dates[0]
                deadline(expiry)
                for member in who:
                    pair = (member,role)
                    check(pair in required and pair not in found and value == expression(pair,expiry),
                          'grant-target')
                    found.add(pair)
            elif (who.intersection(members | {pub,deploy,principal,web_principal}) or
                  any('/'+parent+'/' in member for member in who) or
                  role==prefix+UPDATE_ROLE or role in {prefix+r for r in EXTRA} or
                  key.startswith(('EmlisRecovery','EmlisDurable','EmlisFailover','EmlisResident',
                                  'EmlisRejoin','EmlisResult','EmlisRegen','EmlisRefresh',
                                  'EmlisDelivery','EmlisWeb','EmlisLogin','EmlisRollback','EmlisSoak'))):
                old.append(b)
        check_grants({'bindings':old}, original)
        check(link == members, 'link-members')
        for key, (_,_,seen) in prior_trials.items():
            check(seen == set(resources) | prior_extra.get(key, set()), 'prior-members')
        return found, expiry

    found, prior = grants()
    check_browser()
    check(fresh or found==required, 'missing-grants')
    print('Emlis 3/6  Checking for an empty Cloud Run and Cloud SQL project',flush=True)
    def empty():
        # All regions, with no filter, limit or instance-name exception.
        check(read('sql-inventory','sql','instances','list') == [], 'nonempty-sql')

    def no_services():
        check(read('run-inventory','run','services','list')==[], 'existing-service')

    def check_old_role():
        # The earlier role definition remains, with its single expired grant.
        role = read('update-role','iam','roles','describe',UPDATE_ROLE)
        check(role and role['name']==prefix+UPDATE_ROLE and role['title']==UPDATE_ROLE
              and not role.get('deleted') and role['stage']=='GA'
              and role['includedPermissions']==['run.services.update'], 'update-role')

    empty()
    no_services()
    for previous in (REC_TARGET, DUR_TARGET, FAIL_TARGET, RES_TARGET, REJOIN_TARGET, RESULT_TARGET,
                     REGEN_TARGET, REFRESH_TARGET, DELIVERY_TARGET, WEB_TRIAL_TARGET, LOGIN_TARGET,
                     ROLLBACK_TARGET, PREVIOUS_TARGET):
        check(read('previous-secret','secrets','describe',previous,optional=True) is None, 'previous-secret')
    check_old_role()
    print('Emlis 4/6  Preparing one expiring Tokyo password',flush=True)
    def inspect():
        info = read('secret','secrets','describe',TARGET,optional=True)
        if info is None:
            return None
        check(info['name'] == secret and info.get('labels') == LABELS
              and info.get('replication') == {'userManaged':{'replicas':[{'location':REGION}]}}
              and not any(info.get(k) for k in ('topics','rotation','versionAliases','versionDestroyTtl')),
              'secret-mismatch')
        deadline(info['expireTime'])
        check(not read('secret-policy','secrets','get-iam-policy',TARGET).get('bindings'), 'secret-policy')
        return info['expireTime']

    expiry = inspect()
    if expiry is None:
        check(fresh and not found and now()+dt.timedelta(minutes=105) < limit, 'secret-missing')
        expiry = limit.strftime('%Y-%m-%dT%H:%M:%SZ')
        command(project,'create-secret','secrets','create',TARGET,
                '--replication-policy=user-managed','--locations='+REGION,
                '--expire-time='+expiry,'--labels='+','.join(k+'='+v for k,v in LABELS.items()))
        check(inspect() == expiry, 'secret-creation')
    check(prior in (None,expiry), 'grant-expiry')
    check(deadline(expiry)>now()+dt.timedelta(minutes=105), 'short-window')

    def versions():
        return read('versions','secrets','versions','list',TARGET)

    def only_first(rows):
        return len(rows)==1 and rows[0]['name']==version and rows[0]['state']=='ENABLED'

    rows = versions()
    if rows == []:
        check(fresh and not found and read('first-check','secrets','versions','describe','1',
              '--secret='+TARGET,optional=True) is None, 'empty-secret')
        command(project,'first-version','secrets','versions','add',TARGET,'--data-file=-',password=True)
        for n in range(4):
            rows = versions()
            if rows:
                break
            time.sleep(2)
    check(only_first(rows), 'secret-version')

    print('Emlis 5/6  Restricting the trial database, password and primary HTTPS host',flush=True)
    check(current()==before and grants()==(found,prior), 'grant-change')
    check_browser()
    check_old_role()
    for pair in (*resources, caller):
        if pair not in found:
            empty()
            if pair == caller:
                no_services()
                check(current()==before, 'provider-changed')
            deadline(expiry)
            member, role = pair
            command(project,'grant','projects','add-iam-policy-binding',project,'--member='+member,
                    '--role='+role, '--condition=title='+TITLE+',expression='+expression(pair,expiry))
    check(grants()==(required,expiry) and inspect()==expiry and only_first(versions()), 'verify-grants')
    print('Emlis 6/6  Verifying the replacement Tokyo endurance run',flush=True)
    check_browser()
    empty()
    no_services()
    check_old_role()
    check(current()==before, 'provider-changed')
    check(deadline(expiry) > now()+dt.timedelta(minutes=105), 'short-window')
    if fresh:
        command(project,'select',*providers,'update-oidc',PROVIDER,*flags,
                '--attribute-condition='+TRIAL_RULE)
    check(current()==TRIAL_RULE and grants()==(required,expiry), 'verify')
    check(deadline(expiry) > now()+dt.timedelta(minutes=105), 'short-window')
    print('Emlis-SOAK-READY',API_RUN,expiry)


def prior_trace(project):
    """Optional read only. Return fixed labels and source locations from the first trial."""
    check(hashlib.sha256(project.encode()).hexdigest() == HASH, 'target')
    standby = PREVIOUS_SERVICE.replace('-primary-', '-standby-')
    query = ('resource.type="cloud_run_revision" AND resource.labels.location="asia-northeast1" '
             'AND (resource.labels.service_name="' + PREVIOUS_SERVICE + '" OR '
             'resource.labels.service_name="' + standby + '") '
             'AND timestamp>="2026-12-17T06:02:00Z" AND timestamp<"2026-12-17T06:05:00Z" '
             'AND textPayload=~"^SOAK_(TRACE|STOP) "')
    try:
        output = subprocess.run(['gcloud','logging','read',query,'--project='+project,'--limit=50',
                                 '--order=asc','--quiet','--format=json(resource.labels.service_name,textPayload)'],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=40, env=cloud_env(), encoding='utf-8')
        if output.returncode != 0:
            return 'unavailable'
        codes = []
        for item in json.loads(output.stdout):
            role = {PREVIOUS_SERVICE:'api', standby:'worker'}.get(item['resource']['labels']['service_name'])
            message = item.get('textPayload', '').strip()
            if not role:
                continue
            line = re.fullmatch(r'SOAK_TRACE ((?:soak|rollback|login|rejoin|recover|initial|post|pattern)_[a-z_]{1,30})\.py ([1-9][0-9]{0,3})', message)
            stop = re.fullmatch(r'SOAK_STOP (AssertionError|OperationalError|InterfaceError|AdminShutdown|TimeoutError|ConnectionError|ValueError|RuntimeError|TypeError|KeyError|PermissionError)', message)
            if line:
                codes.append(role+'-'+line[1]+'-'+line[2])
            elif stop:
                codes.append(role+'-'+stop[1])
        return ','.join(dict.fromkeys(codes))[:500] or 'no-match'
    except Exception:
        return 'unavailable'


if __name__ == '__main__':
    try:
        check(len(sys.argv)==1, 'unexpected-arguments')
        project = validation_project()
        print('Emlis-PREVIOUS', prior_trace(project), flush=True)
        setup(project)
    except subprocess.TimeoutExpired:
        sys.exit('Emlis-STOP timeout')
    except Exception as exc:
        tb = exc.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        sys.exit('Emlis-STOP response ' + str(tb.tb_lineno))
