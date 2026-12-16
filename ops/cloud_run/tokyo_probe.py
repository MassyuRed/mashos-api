"""Four fixed, non-business startup checks. No live inputs, traffic, scheduler or public artifacts."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time
from urllib import request, parse, error

HERE = Path(__file__).resolve().parent
PLAN = runpy.run_path(str(HERE / 'sandbox_plan.py'))
REGION = PLAN['REGION']
HOST = REGION + '-docker.pkg.dev'
AR = 'https://artifactregistry.googleapis.com/v1/'
RUN = 'https://run.googleapis.com/v2/'
SCOPE = 'https://www.googleapis.com/auth/cloud-platform'
REF = 'refs/heads/agent/emlis-cloud-run-prep-20261216'
PINS = {
    'api': 'c620cb834776eb3a709c86920c152e11514e748ee8cf42b501278f96767bde79',
    'worker': '454bf81bf18b446c64bb594e343034cb283770838405ad03321a29768aefa73e',
    'push': 'b9373cb7d280af59aeb7a5fe168994c84c7c76946939644d54675441b195c0d6',
    'daily': 'cc62ee08690bfa1c1aeb53343d03f0fc44cde7a414ede3afb60b4af7782f9817',
}


class Stop(Exception):
    """Only fixed, non-sensitive reasons may appear in logs."""


def guard(ok, reason):
    if not ok:
        raise Stop(reason)


def emit(*args):
    print(*args, flush=True)


def docker(*args, data=None, config=None):
    env = {'PATH':os.environ['PATH'], 'HOME':os.environ['HOME']}
    if config:
        env['DOCKER_CONFIG'] = config
    res = subprocess.run(['docker', *args], input=data, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env, timeout=240)
    guard(res.returncode == 0, 'docker ' + args[0])
    return res.stdout.decode().strip()


def build(work):
    pkg = runpy.run_path(str(HERE / 'sandbox_package.py'))
    offline = runpy.run_path(str(HERE / 'shell_probe.py'))
    images = {}
    total = 0
    with tempfile.TemporaryDirectory() as root:
        for role, pin in PINS.items():
            tar = Path(root) / (role + '.tar')
            pkg['make'](role, tar, HERE.parents[1])
            data = tar.read_bytes()
            guard(hashlib.sha256(data).hexdigest() == pin, 'inputs ' + role)
            short = offline['check'](role, data)
            obj, = json.loads(docker('image', 'inspect', short))
            guard(obj['Architecture'] == 'amd64' and obj['Os'] == 'linux'
                  and obj['Config']['User'] == '65532:65532'
                  and obj['Config']['Cmd'] == ['python', '-B', 'sandbox_entry.py']
                  and not obj['Config'].get('Entrypoint'), 'entry')
            images[role] = obj['Id']
            total += obj['Size']
            emit('OFFLINE_OK', role, obj['Size'])
    guard(total <= 2 * 1024**3, 'image budget')
    work.write_text(json.dumps(images))


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


client = request.build_opener(NoRedirect())


def http(url, token=None, body=None, method=None):
    headers = {'Accept':'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if body is not None:
        headers['Content-Type'] = 'application/json'
    data = None if body is None else json.dumps(body).encode()
    req = request.Request(url, data, headers, method=method)
    with client.open(req, timeout=35) as response:
        return json.loads(response.read() or b'{}')


def identity(audience):
    url = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    parsed = parse.urlsplit(url)
    guard(parsed.scheme == 'https' and parsed.hostname.endswith('.actions.githubusercontent.com'), 'issuer host')
    url += ('&' if parsed.query else '?') + parse.urlencode({'audience':audience})
    token = http(url, os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN'])['value']
    claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '==='))
    expected = {
        'iss':'https://token.actions.githubusercontent.com', 'aud':audience,
        'repository_id':'1110966051', 'repository_owner_id':'175191163', 'actor_id':'175191163',
        'event_name':'push', 'ref':REF, 'environment':'emlis-validation-tokyo',
        'workflow_ref':'MassyuRed/mashos-api/.github/workflows/emlis-tokyo-probe.yml@' + REF,
        'workflow_sha':os.environ['GITHUB_SHA'], 'sha':os.environ['GITHUB_SHA'],
        'run_id':os.environ['GITHUB_RUN_ID'], 'run_attempt':os.environ['GITHUB_RUN_ATTEMPT'],
        'runner_environment':'github-hosted',
    }
    for key, value in expected.items():
        guard(str(claims.get(key)) == value, 'identity ' + key)
    return token


def payloads(project, number, digests, stamp):
    # Translate the reviewed v1 plan to Cloud Run v2 create-only calls.
    docs = PLAN['render'](project, digests, lambda *_: {
        'projectId':project, 'projectNumber':number, 'lifecycleState':'ACTIVE'})
    result = {}
    for role, doc in docs.items():
        spec = doc['spec']['template']['spec']
        src = spec if role == 'api' else spec['template']['spec']
        container, = src['containers']
        unit = {'serviceAccount':src['serviceAccountName'], 'containers':[container],
                'timeout':str(src['timeoutSeconds']) + 's'}
        labels = {'emlis-trial':stamp}
        if role == 'api':
            container['resources'].update(cpuIdle=True, startupCpuBoost=False)
            unit.update(scaling={'minInstanceCount':0,'maxInstanceCount':1}, maxInstanceRequestConcurrency=1)
            result[role] = {'labels':labels,'template':unit, 'ingress':'INGRESS_TRAFFIC_INTERNAL_ONLY'}
        else:
            unit['maxRetries'] = src['maxRetries']
            result[role] = {'labels':labels, 'template':{'template':unit, 'parallelism':1, 'taskCount':1}}
    return result


class Trial:
    roles = tuple(PINS)
    job_seconds = 180
    complete = 'TOKYO_FOUR_STARTUPS_CLEAN'

    def specs(self):
        return payloads(self.project, self.number, self.images, self.stamp)

    def __init__(self, target):
        self.number, self.project = target.split(':')
        guard(hashlib.sha256(self.project.encode()).hexdigest() == PLAN['PROJECT_HASH']
              and re.fullmatch('[1-9][0-9]{4,19}', self.number), 'target')
        run, attempt = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT']
        guard(re.fullmatch('[1-9][0-9]{3,19}', run) and attempt in ('2','3'), 'attempt')
        self.stamp = 't' + run + '-' + attempt
        self.location = 'projects/' + self.project + '/locations/' + REGION
        self.repo = self.location + '/repositories/emlis-check'
        self.provider = ('//iam.googleapis.com/projects/' + self.number
                         + '/locations/global/workloadIdentityPools/emlis-gh-tokyo/providers/startup')
        self.cache = {}
        self.stage = 'start'
        self.images = {}
        self.uploads = []
        self.created = {}

    def credential(self, kind):
        if kind not in self.cache or self.cache[kind][0] < time.monotonic():
            assertion = identity('https:' + self.provider)
            response = http('https://sts.googleapis.com/v1/token', body={
                'grantType':'urn:ietf:params:oauth:grant-type:token-exchange', 'audience':self.provider,
                'subjectTokenType':'urn:ietf:params:oauth:token-type:jwt', 'subjectToken':assertion,
                'requestedTokenType':'urn:ietf:params:oauth:token-type:access_token', 'scope':SCOPE})
            email = 'emlis-trial-' + kind + '@' + self.project + '.iam.gserviceaccount.com'
            issued = http('https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/' +
                          email + ':generateAccessToken', response['access_token'],
                          {'scope':[SCOPE], 'lifetime':'600s'})
            self.cache[kind] = (time.monotonic() + 330, issued['accessToken'])
        return self.cache[kind][1]

    def request(self, kind, path, body=None, method=None):
        root = RUN if kind == 'deploy' else AR
        return http(root + path, self.credential(kind), body, method)

    def precheck(self):
        self.stage = 'project'
        info = http('https://cloudresourcemanager.googleapis.com/v3/projects/' + self.number +
                    '?fields=name,projectId,displayName,state', self.credential('deploy'))
        guard(info['name'] == 'projects/' + self.number and info['projectId'] == self.project
              and info['displayName'] == 'Emlis Validation' and info['state'] == 'ACTIVE', 'project')
        self.stage = 'registry'
        repo = self.request('publish', self.repo)
        guard(repo['format'] == 'DOCKER' and repo['labels'].get('emlis') == 'trial'
              and repo['vulnerabilityScanningConfig'].get('enablementConfig') == 'DISABLED'
              and repo.get('cleanupPolicies') and not repo.get('cleanupPolicyDryRun'), 'registry rules')
        emit('TOKYO_TARGET_OK')

    def upload(self, images):
        guard(set(images) == set(self.roles) and len(set(images.values())) == len(self.roles), 'image set')
        with tempfile.TemporaryDirectory() as config:
            self.stage = 'login'
            docker('login','--username','oauth2accesstoken','--password-stdin','https://' + HOST,
                   data=self.credential('publish').encode(), config=config)
            for role in self.roles:
                self.stage = 'upload ' + role
                iid = images[role]
                guard(re.fullmatch('sha256:[0-9a-f]{64}',iid), 'image')
                name = 'emlis-probe-' + role
                tag = HOST + '/' + self.project + '/emlis-check/' + name + ':' + self.stamp
                docker('tag',iid,tag,config=config)
                self.uploads.append(role)
                out = docker('push',tag,config=config)
                match = re.search(r'digest: (sha256:[0-9a-f]{64})', out)
                guard(match, 'digest')
                self.images[role] = match[1]
                emit('PUSH_OK', role, match[1])

    def wait(self, op, kind='deploy', seconds=300):
        deadline = time.monotonic() + seconds
        while not op.get('done'):
            name = op['name']
            guard(re.fullmatch(r'projects/[^/]+/locations/asia-northeast1/operations/[A-Za-z0-9_.:-]+', name)
                  and name.split('/')[1] in (self.project, self.number), 'operation path')
            guard(time.monotonic() < deadline, 'timeout')
            time.sleep(3)
            op = self.request(kind, name)
        if op.get('error'):
            raise Stop('operation ' + str(int(op['error']['code'])))
        return op.get('response',{})

    def exercise(self, role, body):
        api = role == 'api'
        root = self.location + ('/services' if api else '/jobs')
        name = 'emlis-probe-' + role + '-' + self.stamp
        path = root + '/' + name
        self.stage = 'create ' + role
        guard(body['labels'] == {'emlis-trial':self.stamp}, 'label')
        self.created[role] = path
        op = self.request('deploy', root + ('?serviceId=' if api else '?jobId=') + name, body)
        self.wait(op)
        self.stage = 'verify ' + role
        state = self.request('deploy', path)
        guard(state['labels'].get('emlis-trial') == self.stamp and not state.get('reconciling')
              and state['terminalCondition']['state'] == 'CONDITION_SUCCEEDED', 'not ready')
        unit = state['template'] if api else state['template']['template']
        container, = unit['containers']
        guard(container['image'].endswith('@' + self.images[role])
              and unit['serviceAccount'] == 'emlis-probe-' + role + '@' + self.project + '.iam.gserviceaccount.com'
              and not any(container.get(k) for k in ('command','args','env','volumeMounts')), 'unexpected unit')
        if api:
            guard(state.get('ingress') == 'INGRESS_TRAFFIC_INTERNAL_ONLY' and not state.get('invokerIamDisabled')
                  and unit['scaling']['maxInstanceCount'] == 1 and not unit['scaling'].get('minInstanceCount')
                  and container['startupProbe']['httpGet']['path'] == '/healthz'
                  and state['latestReadyRevision'] == state['latestCreatedRevision'], 'private service')
            emit('PRIVATE_STARTUP_OK', role)
        else:
            limits = container['resources']['limits']
            memory = body['template']['template']['containers'][0]['resources']['limits']['memory']
            guard(limits.get('cpu') in ('1','1000m') and set(limits)=={'cpu','memory'}
                  and limits.get('memory') in (memory, {'1Gi':'1024Mi','2Gi':'2048Mi'}[memory])
                  and state['template']['parallelism']==1, 'job resources')
            guard(state['template']['taskCount'] == 1 and not unit.get('maxRetries')
                  and unit['timeout'] == str(self.job_seconds) + 's', 'job limits')
            self.stage = 'execute ' + role
            result = self.wait(self.request('deploy', path + ':run', {'etag':state['etag']}),
                               seconds=self.job_seconds + 120)
            guard(result.get('completionTime') and result.get('succeededCount') == 1
                  and not result.get('failedCount') and not result.get('retriedCount'), 'task incomplete')
            emit('ONE_TASK_OK', role)

    def remove(self, role):
        self.stage = 'cleanup ' + role
        path = self.created[role]
        try:
            item = self.request('deploy', path)
        except error.HTTPError as exc:
            if exc.code != 404:
                raise
        else:
            guard(item.get('labels',{}).get('emlis-trial') == self.stamp, 'ownership')
            delete = path + '?' + parse.urlencode({'etag':item['etag']})
            self.wait(self.request('deploy', delete, method='DELETE'), seconds=120)
            try:
                after = self.request('deploy', path)
                guard(after.get('deleteTime'), 'still present')
            except error.HTTPError as exc:
                if exc.code != 404:
                    raise
        self.created.pop(role)
        emit('REMOVED',role)

    def remove_image(self, role):
        self.stage = 'image cleanup ' + role
        package = self.repo + '/packages/emlis-probe-' + role
        tag = package + '/tags/' + self.stamp
        try:
            target = self.request('publish', tag)['version']
        except error.HTTPError as exc:
            if exc.code == 404 and role not in self.images:
                emit('NO_COMPLETE_TAG', role)
                return
            raise
        digest = target.rsplit('/', 1)[-1]
        guard(re.fullmatch(r'sha256:[0-9a-f]{64}', digest)
              and digest == self.images.get(role, digest), 'uploaded version')
        path = package + '/versions/' + digest
        item = self.request('publish', path + '?view=FULL')
        tags = item.get('relatedTags', [])
        guard(item['name'] == target and len(tags) == 1
              and tags[0]['name'].endswith('/packages/emlis-probe-' + role + '/tags/' + self.stamp)
              and tags[0]['version'] == target, 'tag ownership')
        self.request('publish', tag, method='DELETE')
        # Never force deletion of a version if a different tag has appeared.
        op = self.request('publish', path, method='DELETE')
        guard(not op.get('error'), 'image delete')
        for _ in range(20):
            try:
                self.request('publish', path)
            except error.HTTPError as exc:
                if exc.code == 404:
                    try:
                        self.request('publish', tag)
                    except error.HTTPError as missing:
                        if missing.code == 404:
                            emit('IMAGE_REMOVED', role)
                            return
                        raise
                    raise Stop('tag still present')
                raise
            time.sleep(2)
        raise Stop('image still present')

    def start(self, images):
        self.precheck()
        try:
            self.upload(images)
            specs = self.specs()
            guard(set(specs) == set(self.roles), 'unexpected roles')
            for role, spec in specs.items():
                self.exercise(role, spec)
                self.remove(role)
        except Exception as exc:
            report(self.stage, exc)
            raise Stop('incomplete') from None
        finally:
            failed = False
            for role in list(self.created):
                try:
                    self.remove(role)
                except Exception as exc:
                    report(self.stage, exc)
                    failed = True
            for role in self.uploads:
                try:
                    self.remove_image(role)
                except Exception as exc:
                    report(self.stage, exc)
                    failed = True
            guard(not failed, 'cleanup incomplete')
        emit(self.complete)


def report(stage, exc):
    reason = type(exc).__name__
    if isinstance(exc, Stop):
        reason = str(exc)
    elif isinstance(exc, error.HTTPError):
        reason = 'HTTP ' + str(exc.code)
        try:
            msg = json.load(exc)['error']['message']
            for perm in re.findall(r'\b(?:iam|run|artifactregistry|serviceusage|resourcemanager)\.[A-Za-z]+\.[A-Za-z]+\b',msg):
                reason += ' ' + perm
        except Exception:
            pass
    emit('STOP',stage,reason)


if __name__ == '__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP']) / 'emlis-build-ids.json'
        if sys.argv[1:] == ['build']:
            build(work)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT'] == '1':
                identity('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Trial(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise Stop('mode')
    except Exception as exc:
        report(trial.stage if trial else 'local', exc)
        sys.exit(1)
