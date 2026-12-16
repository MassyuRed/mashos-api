"""Only extend the source bundle that passed the Tokyo resident trial."""
import hashlib
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
PREVIOUS = runpy.run_path(str(HERE / 'resident_bundle.py'))
ROOT, PKG, S = PREVIOUS['ROOT'], PREVIOUS['PKG'], PREVIOUS['S']
PREVIOUS_PIN = '262399ef83ddeef7bcf95bfe90194a22536a4c1d2b25796aab6d917440207779'
SOURCES = ('rejoin_workers.py', 'rejoin_entry.py', 'rejoin_replay.py',
           'rejoin_store.sql', 'rejoin_finish.sql', 'rejoin_receiver.sql', 'resident_race.py')
MODIFIED = ('astor_worker.py', 'astor_job_queue.py', 'astor_material_snapshots.py')


def bundle():
    files = PREVIOUS['bundle']()
    with tempfile.TemporaryFile() as check:
        PKG['write_tar'](files, check)
        check.seek(0)
        if hashlib.file_digest(check, 'sha256').hexdigest() != PREVIOUS_PIN:
            raise ValueError('base mismatch')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sub = root / S['INFERENCE']
        sub.mkdir(parents=True)
        prefix = 'stages/worker/' + S['INFERENCE'] + '/'
        for name in MODIFIED:
            (sub / name).write_bytes(files[prefix + name])
        S['apply_candidate'](root, MODIFIED, 'resident_claim.patch')
        for name in MODIFIED:
            files[prefix + name] = (sub / name).read_bytes()
    for name in SOURCES:
        path = HERE / name
        if path != path.resolve() or not path.is_file():
            raise RuntimeError('missing trial source')
        files['ops/cloud_run/' + name] = path.read_bytes()
    if files['Dockerfile'].count(b'resident_entry.py') != 1:
        raise RuntimeError('launch command')
    files['Dockerfile'] = files['Dockerfile'].replace(b'resident_entry.py', b'rejoin_entry.py')
    if any(PKG['SECRET'].search(v) or b'\0' in v for v in files.values()):
        raise RuntimeError('unexpected content')
    return files


if __name__ == '__main__':
    import sys
    dest = Path(sys.argv[1]).resolve()
    if dest.suffix != '.tar' or dest.is_relative_to(ROOT):
        raise ValueError('outside repo only')
    with dest.open('xb') as stream:
        PKG['write_tar'](bundle(), stream)
    print(PKG['digest'](dest.read_bytes()))
