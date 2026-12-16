"""One isolated Tokyo job. No service, remote data, scheduling or retry."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE / 'tokyo_probe.py'))
guard, emit = T['guard'], T['emit']
PIN = '9c429369a58c30aa7c943cc9f817902bb580bca5f26e968d64742e75e9c9c027'
CMD = ['python', '-IB', 'flow_entry.py']


class Flow(T['Trial']):
    roles = ('worker',)
    job_seconds = 420
    complete = 'TOKYO_FLOW_CLEAN'

    def __init__(self, target):
        guard(os.environ['GITHUB_RUN_ATTEMPT'] == '2', 'one trial only')
        super().__init__(target)

    def specs(self):
        digest = self.images['worker']
        guard(re.fullmatch('sha256:[0-9a-f]{64}', digest), 'digest')
        name = 'emlis-probe-worker'
        image = T['HOST'] + '/' + self.project + '/emlis-check/' + name + '@' + digest
        unit = {'serviceAccount': name + '@' + self.project + '.iam.gserviceaccount.com',
                'timeout': str(self.job_seconds)+'s', 'maxRetries': 0,
                'containers': [{'image': image, 'resources': {'limits': {'cpu': '1', 'memory': '2Gi'}}}]}
        return {'worker': {'labels': {'emlis-trial': self.stamp},
                           'template': {'taskCount': 1, 'parallelism': 1, 'template': unit}}}


def build(work):
    binder = runpy.run_path(str(HERE / 'flow_bundle.py'))
    suite = runpy.run_path(str(HERE / 'flow_entry.py'))['GROUPS']
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'input.tar'
        with path.open('xb') as output:
            binder['PKG']['write_tar'](binder['bundle'](), output)
        guard(hashlib.sha256(path.read_bytes()).hexdigest() == PIN, 'bundle hash')
        # Do not expose Docker credentials, checkout, host files, or GitHub variables.
        env = {k:os.environ[k] for k in ('PATH','HOME')}
        with path.open('rb') as src:
            result = subprocess.run(['docker','build','--quiet','-'], stdin=src, env=env,
                                    capture_output=True, timeout=540, text=True)
        iid = result.stdout.strip()
        guard(result.returncode == 0 and re.fullmatch('sha256:[0-9a-f]{64}', iid), 'build')
        obj, = json.loads(T['docker']('image', 'inspect', iid))
        config = obj['Config']
        guard(obj['Size'] <= 1024**3 and obj['Architecture']=='amd64' and obj['Os']=='linux'
              and config['Cmd']==CMD and config['User']=='65532:65532' and not config.get('Entrypoint')
              and not config.get('ExposedPorts') and not config.get('Volumes'), 'image')
        result = subprocess.run(['docker','run','--rm','--network=none','--read-only',
                                 '--tmpfs','/tmp:rw,nosuid,nodev,size=750m','--cpus=1','--memory=2g',
                                 '--cap-drop=ALL','--security-opt=no-new-privileges',iid],
                                timeout=380, capture_output=True, text=True, env=env)
        checks = result.stdout.splitlines()
        for line in checks:
            if re.fullmatch(r'FLOW_TRACE [a-zA-Z0-9_.]+', line):
                emit(line)
            if re.fullmatch(r'FLOW_(?:STOP|CHECKED) [a-z_]+ [0-9]+', line):
                emit(line)
        guard(result.returncode == 0 and checks == ['FLOW_CHECKED '+name+' '+str(n) for name,n in suite],
              'offline checks')
        work.write_text(json.dumps({'worker':iid}))
        emit('OFFLINE_OK worker', obj['Size'])


if __name__=='__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP']) / 'emlis-flow-image.json'
        if sys.argv[1:]==['build']:
            build(work)
        elif sys.argv[1:]==['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Flow(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local', exc)
        sys.exit(1)
