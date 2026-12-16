"""Attach only the input refresh rehearsal to the pinned regeneration trial."""
import hashlib
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'regen_bundle.py'))
ROOT, PKG = BASE['ROOT'], BASE['PKG']
PREVIOUS_PIN = '1817c57e449a07f53e0278971bc867d66a9979b9d7c1ad727e8b0143b2f03988'
SOURCES = ('refresh_entry.py', 'refresh_work.py', 'refresh_store.sql',
           'refresh_store.py', 'refresh_graph.py', 'refresh_analysis.py')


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
    if files['Dockerfile'].count(b'regen_entry.py') != 1:
        raise ValueError('launch command')
    files['Dockerfile'] = files['Dockerfile'].replace(b'regen_entry.py', b'refresh_entry.py')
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
