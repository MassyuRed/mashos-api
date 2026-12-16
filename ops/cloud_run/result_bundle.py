"""Use the exact previous rehearsal sources and add only result trial files."""
import hashlib
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'rejoin_bundle.py'))
ROOT, PKG = BASE['ROOT'], BASE['PKG']
PREVIOUS_PIN = '6a6a5e9333beb03a30a6a61c697e260d7cc141f687a7f5ca7fbddc769f0389be'
SOURCES = ('result_entry.py', 'result_work.py', 'result_generate.py',
           'result_store.sql', 'paired_submit.py', 'paired_submit.sql')


def bundle():
    files = BASE['bundle']()
    with tempfile.TemporaryFile() as stream:
        PKG['write_tar'](files, stream)
        stream.seek(0)
        if hashlib.file_digest(stream, 'sha256').hexdigest() != PREVIOUS_PIN:
            raise ValueError('unexpected source revision')
    for name in SOURCES:
        path = HERE / name
        target = 'ops/cloud_run/' + name
        if path != path.resolve() or not path.is_file() or target in files:
            raise RuntimeError('unexpected trial file')
        files[target] = path.read_bytes()
    if files['Dockerfile'].count(b'rejoin_entry.py') != 1:
        raise ValueError('launch command')
    files['Dockerfile'] = files['Dockerfile'].replace(b'rejoin_entry.py', b'result_entry.py')
    if any(PKG['SECRET'].search(v) or b'\0' in v for v in files.values()):
        raise RuntimeError('unexpected trial input')
    return files


if __name__ == '__main__':
    import sys
    dest = Path(sys.argv[1]).resolve()
    if dest.suffix != '.tar' or dest.is_relative_to(ROOT):
        raise ValueError('outside repo only')
    with dest.open('xb') as stream:
        PKG['write_tar'](bundle(), stream)
    print(PKG['digest'](dest.read_bytes()))
