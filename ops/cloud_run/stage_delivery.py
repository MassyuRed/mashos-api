"""Build an isolated non-deployable source tree for the HTTPS and PDF checks."""
import hashlib
from pathlib import Path
import runpy
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'refresh_bundle.py'))
REMOVE = runpy.run_path(str(HERE / 'retire_input_secret.py'))
PREVIOUS = 'bd0856b1caa9d89398e6e4d9ec3609c25a009bc85fe264031cf7bd425ce083b3'


def sources():
    files = BASE['bundle']()
    with tempfile.TemporaryFile() as archive:
        BASE['PKG']['write_tar'](files, archive)
        archive.seek(0)
        if hashlib.file_digest(archive, 'sha256').hexdigest() != PREVIOUS:
            raise RuntimeError('Unexpected refresh fixture')
    for prefix in ('', 'stages/api/', 'stages/worker/', 'stages/daily/', 'stages/push/'):
        REMOVE['overlay'](files, prefix)
    for name in ('delivery_probe.py', 'delivery_oracle.json'):
        files['ops/cloud_run/'+name] = (HERE / name).read_bytes()
    return files


def stage(dest):
    if dest.is_relative_to(BASE['ROOT']) or dest.exists():
        raise ValueError('Provide a new directory outside this repository')
    files = sources()
    # The previous scripts include old request payloads. Do not run those clients
    # in the delivery exercise or expose any deployable entrypoint.
    for name in ('Dockerfile', 'ops/cloud_run/tests/test_tokyo_diary_flow.py',
                 'ops/cloud_run/link_diary.py', 'ops/cloud_run/recover_old.py'):
        files.pop(name, None)
    dest.mkdir(mode=0o700)
    try:
        for name, data in files.items():
            target = dest / name
            if not target.resolve().is_relative_to(dest) or BASE['PKG']['SECRET'].search(data) or b'\x00' in data:
                raise ValueError('Unexpected trial input')
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as out:
                out.write(data)
        for prefix in ('', 'stages/api/', 'stages/worker/', 'stages/daily/', 'stages/push/'):
            (dest / prefix / 'ai/data/state').mkdir()
    except BaseException:
        shutil.rmtree(dest)
        raise


if __name__ == '__main__':
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit('python -B ops/cloud_run/stage_delivery.py NEW_DIRECTORY')
    stage(Path(sys.argv[1]).resolve())
    print('DELIVERY_STAGE_READY')
