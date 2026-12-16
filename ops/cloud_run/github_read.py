"""One-time Cloud Shell setup for the pinned Emlis validation read.

Run with the validation project ID as the only argument. No key, service
account, compute resource or billing change. Only the project number (a
routing identifier, not a credential) and the expiry are returned on success.
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time

TARGET = 'd3119c0afbf2553bb12603a2bbc8bb65fe36488106747a280669ec645f271faf'
PIN = 'c918348dcce6678568baf3947fc6755801edd384'
POOL, PROVIDER = 'emlis-gh-read', 'validation'
ISSUER = 'https://token.actions.githubusercontent.com'
ROLE = 'EmlisValidationProjectRead'
PERMISSION = 'resourcemanager.projects.get'
REF = 'refs/heads/agent/emlis-cloud-run-prep-20261216'
CLAIMS = {
    'repository_id': '1110966051', 'repository_owner_id': '175191163',
    'actor_id': '175191163', 'ref': REF, 'event_name': 'push',
    'environment': 'emlis-validation-read', 'runner_environment': 'github-hosted',
    'workflow_ref': 'MassyuRed/mashos-api/.github/workflows/emlis-validation-read.yml@' + REF,
    'workflow_sha': PIN, 'sha': PIN,
}
MAPPING = {'google.subject': 'assertion.repository_id'}
MAPPING.update({'attribute.' + key: 'assertion.' + key for key in CLAIMS})
CONDITION = ' && '.join(f"assertion.{key} == '{value}'" for key, value in CLAIMS.items())
SERVICES = ('iam.googleapis.com', 'cloudresourcemanager.googleapis.com',
            'iamcredentials.googleapis.com', 'sts.googleapis.com')


def require(ok, step):
    if not ok:
        raise SystemExit('Emlis-STOP ' + step)


def run(project, step, *args, missing=False):
    env = dict(os.environ, CLOUDSDK_CORE_LOG_HTTP='false', CLOUDSDK_CORE_DISABLE_FILE_LOGGING='true',
               CLOUDSDK_CORE_DISABLE_USAGE_REPORTING='true', CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK='true')
    for attempt in range(4):
        r = subprocess.run(['gcloud', *args, '--project=' + project, '--quiet', '--format=json'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                           timeout=240, env=env, encoding='utf-8')
        if not r.returncode:
            if step in ('apis', 'pool-create', 'role-create', 'provider-create', 'grant'):
                return
            return json.loads(r.stdout.strip() or ('[]' if step == 'providers' else '{}'))
        message = r.stderr.upper()
        if missing and ('NOT_FOUND' in message or 'DOES NOT EXIST' in message or 'NOT FOUND' in message):
            return None
        if any(x in message for x in ('SERVICE_DISABLED', 'HAS NOT BEEN USED', 'UNAVAILABLE',
                                      'NOT_FOUND', 'NOT FOUND', 'DOES NOT EXIST')):
            if attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
        kind = next((code for code in ('PERMISSION_DENIED', 'SERVICE_DISABLED', 'NOT_FOUND',
                    'INVALID_ARGUMENT', 'FAILED_PRECONDITION', 'ALREADY_EXISTS', 'UNAUTHENTICATED',
                    'RESOURCE_EXHAUSTED', 'UNAVAILABLE', 'UNRECOGNIZED ARGUMENTS') if code in message), 'CHECK')
        raise SystemExit('Emlis-STOP ' + step + ' ' + kind)


def setup(project):
    require(hashlib.sha256(project.encode()).hexdigest() == TARGET, 'target')
    def g(*args, **kw):
        return run(project, *args, **kw)

    p = g('project', 'projects', 'describe', project)
    number = str(p.get('projectNumber', ''))
    require(p.get('projectId') == project and p.get('lifecycleState') == 'ACTIVE'
            and p.get('name') == 'Emlis Validation' and re.fullmatch(r'[1-9][0-9]{4,19}', number), 'identity')
    print('Emlis 1/3  Enabling identity and project lookup APIs', flush=True)
    g('apis', 'services', 'enable', *SERVICES)
    print('Emlis 2/3  Checking the GitHub identity and read role', flush=True)
    w = ['iam', 'workload-identity-pools']
    location = ['--location=global']
    parent = 'projects/' + number + '/locations/global/workloadIdentityPools/' + POOL
    pool_args = [*w, 'describe', POOL, *location]
    pool = g('pool-read', *pool_args, missing=True)
    if pool is None:
        g('pool-create', *w, 'create', POOL, *location, '--display-name=Emlis GitHub read')
        pool = g('pool-verify', *pool_args)
    require(pool.get('name') == parent and pool.get('state') == 'ACTIVE' and not pool.get('disabled')
            and pool.get('mode', 'FEDERATION_ONLY') in ('FEDERATION_ONLY', 'MODE_UNSPECIFIED'), 'pool-match')

    provider_flags = [*location, '--workload-identity-pool=' + POOL]
    providers = [*w, 'providers']
    path = parent + '/providers/' + PROVIDER
    def inventory():
        rows = g('providers', *providers, 'list', *provider_flags)
        require(isinstance(rows, list) and all(x['name'] == path for x in rows), 'pool-shared')
        return rows
    if not inventory():
        g('provider-create', *providers, 'create-oidc', PROVIDER, *provider_flags, '--issuer-uri=' + ISSUER,
          '--attribute-mapping=' + ','.join(k + '=' + v for k, v in MAPPING.items()),
          '--attribute-condition=' + CONDITION)
    obj = g('provider-read', *providers, 'describe', PROVIDER, *provider_flags)
    oidc = obj.get('oidc', {})
    require(obj.get('name') == path and obj.get('state') == 'ACTIVE' and not obj.get('disabled')
            and oidc.get('issuerUri') == ISSUER and not oidc.get('allowedAudiences')
            and not oidc.get('jwksJson')
            and (not oidc.get('discoveryUri') or oidc['discoveryUri'] == ISSUER + '/.well-known/openid-configuration')
            and obj.get('attributeMapping') == MAPPING and obj.get('attributeCondition') == CONDITION,
            'provider-match')

    name = f'projects/{project}/roles/{ROLE}'
    role_args = ['iam', 'roles', 'describe', ROLE]
    role = g('role-read', *role_args, missing=True)
    if role is None:
        g('role-create', 'iam', 'roles', 'create', ROLE, '--title=Emlis validation project read',
          '--permissions=' + PERMISSION, '--stage=GA')
        role = g('role-verify', *role_args)
    require(role.get('name') == name and role.get('includedPermissions') == [PERMISSION]
            and role.get('stage') == 'GA' and not role.get('deleted'), 'role-match')

    print('Emlis 3/3  Checking the 24 hour read grant', flush=True)
    pool_uri = 'iam.googleapis.com/' + parent + '/'
    member = 'principal://' + pool_uri + 'subject/' + CLAIMS['repository_id']
    title = 'EmlisRead' + PIN[:10]
    def grants():
        policy = g('policy-read', 'projects', 'get-iam-policy', project)
        return [b for b in policy['bindings'] if b['role'] == name
                or any(pool_uri in m for m in b.get('members', []))]

    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    maximum = now + dt.timedelta(hours=24)
    present = grants()
    if not present:
        until = maximum.strftime('%Y-%m-%dT%H:%M:%SZ')
        expr = f"request.time < timestamp('{until}')"
        g('grant', 'projects', 'add-iam-policy-binding', project, '--role=' + name, '--member=' + member,
          '--condition=title=' + title + ',expression=' + expr)
        present = grants()
    require(len(present) == 1 and present[0].get('role') == name
            and present[0].get('members') == [member], 'other-grant')
    cond = present[0].get('condition', {})
    match = re.fullmatch(r"request\.time < timestamp\('(\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\dZ)'\)", cond.get('expression', ''))
    require(match and cond.get('title') == title, 'condition')
    expires = dt.datetime.fromisoformat(match[1].replace('Z', '+00:00'))
    require(now < expires <= maximum, 'expiry')
    print('Emlis-READY', number, match[1])


if __name__ == '__main__':
    try:
        require(len(sys.argv) == 2, 'project-required')
        setup(sys.argv[1])
    except subprocess.TimeoutExpired:
        sys.exit('Emlis-STOP timeout')
    except Exception:
        sys.exit('Emlis-STOP response')
