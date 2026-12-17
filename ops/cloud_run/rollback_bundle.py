"""Two independently staged, pinned API profiles for one synthetic revision trial."""
import hashlib
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LOGIN = runpy.run_path(str(HERE / 'login_bundle.py'))
PKG, PREFIX = LOGIN['PKG'], LOGIN['PREFIX']
BASE = 'b3185277549f18fc4fb1232d3f4ba489db0b63cb632773b6cfb79b95c7c829a5'


def bundle():
    prior = LOGIN['bundle']()
    with tempfile.TemporaryFile() as f:
        PKG['write_tar'](prior, f)
        f.seek(0)
        if hashlib.file_digest(f, 'sha256').hexdigest() != BASE:
            raise ValueError('unexpected login bundle')
    for name in ('login_entry.py', 'tokyo_login_auth.py', 'tests/login_gotrue.py', 'tests/login_postgrest.py'):
        del prior[PREFIX + name]
    with tempfile.TemporaryDirectory() as tmp:
        source = LOGIN['STAGE']['stage'](Path(tmp) / 'rollback', rollback=True)
        for f in source.parents[1].rglob('*'):
            if f.is_file():
                name = 'stages/rollback/' + f.relative_to(source.parents[2]).as_posix()
                prior[name] = f.read_bytes()
    submit = 'ai/services/ai_inference/api_emotion_submit.py'
    if (b'Submission receipt unavailable' not in prior['stages/rollback/' + submit]
            or prior['stages/api/' + submit] == prior['stages/rollback/' + submit]):
        raise ValueError('missing separate rollback profile')
    for name in ('rollback_entry.py', 'rollback_pending.py'):
        f = HERE / name
        if not f.is_file() or f.resolve() != f:
            raise ValueError('invalid trial file')
        prior[PREFIX + name] = f.read_bytes()
    prior['Dockerfile'] = b''.join(
        line for line in LOGIN['DOCKER'].splitlines(keepends=True)
        if not line.startswith((b'FROM supabase/', b'FROM postgrest/', b'COPY --from='))
    ).replace(b'login_entry.py', b'rollback_entry.py')
    if any(PKG['SECRET'].search(x) or b'\0' in x for x in prior.values()):
        raise ValueError('unexpected trial data')
    return prior


if __name__ == '__main__':
    dest = Path(sys.argv[1]).resolve()
    if not __debug__ or dest.suffix != '.tar' or dest.is_relative_to(HERE.parents[1]):
        raise SystemExit('outside repository only')
    files = bundle()
    with dest.open('xb') as out:
        PKG['write_tar'](files, out)
    print(PKG['digest'](dest.read_bytes()), len(files))
