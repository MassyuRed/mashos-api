"""Pin the same candidate used in the revision trial and its disposable DB fixture."""
import hashlib
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'rollback_bundle.py'))
PKG, PREFIX = BASE['PKG'], BASE['PREFIX']
SOURCE = '502247e884e90542c52c0c92a15e255cf7673bdb1bfa7637bda6bad8bc7d90a5'


def cap_wait(data):
    """Preserve the original due time for an ordinary unstarted, mergeable refresh."""
    old = b"run_after=case when status='queued' then greatest(run_after,due) else due end,"
    new = b"""run_after=case
          when status='queued' and attempts=0 and last_error is null
           and p_kind in ('snapshot','account','ranking','global')
           and payload->>'trigger'='emotion_submit'
          then run_after
          when status='queued' then greatest(run_after,due)
          else due end,"""
    if data.count(old) != 1:
        raise ValueError('unexpected aggregate schedule')
    return data.replace(old, new)


def bundle(*, claims=False):
    prior = BASE['bundle']()
    with tempfile.TemporaryFile() as stream:
        PKG['write_tar'](prior, stream)
        stream.seek(0)
        if hashlib.file_digest(stream, 'sha256').hexdigest() != SOURCE:
            raise ValueError('unexpected rollback bundle')
    files = {k: v for k, v in prior.items() if not k.startswith('stages/rollback/')}
    for name in ('soak_entry.py', 'soak_api.py', 'soak_audit.py', 'soak_worker.py', 'soak_queue.py',
                 'post_save.py', 'pattern_effects.py'):
        src = HERE / name
        if not src.is_file() or src.resolve() != src or PREFIX + name in files:
            raise ValueError('unexpected worker input')
        files[PREFIX + name] = src.read_bytes()
    if claims:
        for name in ('claim_session.py','tests/claim_recovery.sql'):
            src = HERE / name
            if not src.is_file() or src.resolve() != src or PREFIX + name in files:
                raise ValueError('unexpected claim source')
            files[PREFIX + name] = src.read_bytes()
    sql = PREFIX + 'tests/aggregate_jobs.sql'
    files[sql] = cap_wait(files[sql])
    assert b'rollback_entry.py' in files['Dockerfile']
    files['Dockerfile'] = files['Dockerfile'].replace(b'rollback_entry.py', b'soak_entry.py')
    if claims:
        original = b'"ops/cloud_run/soak_entry.py"]'
        assert files['Dockerfile'].count(original) == 1
        files['Dockerfile'] = files['Dockerfile'].replace(original, b'"ops/cloud_run/soak_entry.py","claim"]')
    if any(PKG['SECRET'].search(data) or b'\0' in data for data in files.values()):
        raise ValueError('unexpected trial data')
    return files


if __name__ == '__main__':
    dest = Path(sys.argv[1]).resolve()
    if not __debug__ or dest.suffix != '.tar' or dest.is_relative_to(HERE.parents[1]):
        raise SystemExit('outside repository only')
    files = bundle()
    with dest.open('xb') as out:
        PKG['write_tar'](files, out)
    print(PKG['digest'](dest.read_bytes()), len(files))
