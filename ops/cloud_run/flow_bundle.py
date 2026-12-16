"""Allow-list a test image from the same four pre-reviewed sources. No checkout or credentials."""
from pathlib import Path
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PKG = runpy.run_path(str(HERE / 'sandbox_package.py'))
S = PKG['STAGE']
OPS = 'ops/cloud_run/'
HARNESS = """
# The runner cannot fetch code. Restore only the already verified candidate inputs.
import runpy
from pathlib import Path
import shutil
_original = runpy.run_path(str(Path(__file__).with_name('source_tools.py')))
INFERENCE = _original['INFERENCE']
apply_candidate = _original['apply_candidate']

def stage(repo, name, dest, *, candidate=False, rollback=False):
    if not candidate or rollback or name not in ('worker','api'):
        raise RuntimeError("unapproved build")
    shutil.copytree(Path(__file__).resolve().parents[2] / 'stages' / name, dest)
    (dest / 'ai/data/state').mkdir(exist_ok=True)
"""
SOURCES = """initial_job_runtime.patch initial_worker.py post_save.py aggregate_effects.py
    cron_candidate.py cron_entry.py schedule_once.py""".split()
TESTS = """test_admitted_recovery test_aggregate_jobs test_atomic_save test_dispatch
    test_initial_job_runtime test_initial_reply_stop test_notification_jobs
    test_paid_initial test_post_save test_recovery_model test_tokyo_diary_flow
    test_tokyo_schedule_flow test_schedule_once notification_fixture tier_fixture""".split()
FIXTURES = """admitted_model aggregate_fixture aggregate_jobs atomic_save coexist dispatch
    effects initial_job_rpc notification_jobs paid_model pattern_fixture pattern_jobs
    post_dispatch recovery_model safety_model submission_key schedule_once""".split()
APPS = ['ai/tests/test_emlis_' + n + '_application.py' for n in
        ('q2','q3','natural_reply','natural_question')] + ['ai/tests/helpers/emlis_q2_postgres.cjs']


def original_trial(name):
    """Read the byte-identical, hash-checked 12/16 rehearsal rather than today's client cases."""
    if name not in ('tests/test_tokyo_diary_flow.py', 'link_diary.py', 'recover_old.py'):
        raise ValueError('Unknown historical case')
    return S['git'](ROOT, 'show', 'ced900f42fc44cc28daf86a9dde5153079db956c:' + OPS + name)


def bundle():
    files = {}
    def put(name, data):
        if name in files or PKG['SECRET'].search(data) or b'\0' in data:
            raise ValueError('invalid source ' + name)
        files[name] = data
    def add(path, name=None):
        source = ROOT / path
        if source.resolve() != source or not source.is_file():
            raise ValueError('missing source ' + path)
        put(name or path, source.read_bytes())
    def pinned(path):
        put(path, S['git'](ROOT, 'show', S['SHARED'] + ':' + path))
    deps = {}
    with tempfile.TemporaryDirectory() as scratch:
        for role in ('api','worker','push','daily'):
            stage = Path(scratch) / role
            S['stage'](ROOT, role, stage, candidate=True)
            verified = PKG['reviewed_files'](stage, role)
            for path, data in verified.items():
                if path.startswith('ai/'):
                    put('stages/' + role + '/' + path, data)
            for lib, version in PKG['VERSIONS'][role]['dependencies'].items():
                if deps.setdefault(lib, version) != version:
                    raise ValueError('conflicting versions')
    commit, req, _ = S['TARGETS']['api']
    for path, data in S['blobs'](ROOT, commit, S['INFERENCE']+'/requirements.txt', req):
        if path.startswith('ai/'):
            put(path, data)
    for path in APPS:
        pinned(path)
    for name in SOURCES:
        add(OPS+name)
    for name in TESTS:
        # Preserve the exact historical rehearsal bundle. Current-client tests run separately.
        if name == 'test_tokyo_diary_flow':
            key = OPS+'tests/'+name+'.py'
            put(key, original_trial('tests/'+name+'.py'))
        else:
            add(OPS+'tests/'+name+'.py')
    for name in FIXTURES:
        add(OPS+'tests/'+name+'.sql')
    refs = set()
    for path, data in files.items():
        if path.startswith(('ai/tests/', OPS+'tests/')):
            refs.update(re.findall(rb'\b[0-9]{14}_[a-z0-9_]+\.sql\b', data))
    for name in sorted(refs):
        pinned('supabase/migrations/' + name.decode())
    add(OPS+'stage.py', OPS+'source_tools.py')
    put(OPS+'stage.py', HARNESS.encode())
    add(OPS+'Dockerfile.flow','Dockerfile')
    add(OPS+'flow_entry.py','flow_entry.py')
    deps.update(packaging='26.4', pytest='8.4.1', iniconfig='2.1.0', pluggy='1.6.0', pygments='2.19.2')
    put('requirements.txt', ''.join(k+'=='+v+'\n' for k,v in sorted(deps.items())).encode())
    return files


if __name__ == '__main__':
    import sys
    out = Path(sys.argv[1])
    if out.suffix != '.tar' or out.resolve().is_relative_to(ROOT):
        raise SystemExit('Use a new tar file outside the repository')
    with out.open('xb') as stream:
        PKG['write_tar'](bundle(), stream)
    print(PKG['digest'](out.read_bytes()))
