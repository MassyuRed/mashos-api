"""Rebuild the tested result bundle and change only the analysis worker and this trial."""
import hashlib
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'result_bundle.py'))
ROOT, PKG = BASE['ROOT'], BASE['PKG']
PREVIOUS_PIN = '85fb23fe7b74a442d9ddca0237d1640e16251913a9a3a487a7f99b83f373ef1e'
SOURCES = ('regen_entry.py', 'regen_work.py')
DAILY = 'ai/services/analysis_engine/emotion_structure_engine/daily.py'
MONTHLY = DAILY.replace('daily.py', 'monthly.py')
OLD = '8e87e42e85293c238f33197013b35f8a4462aa049abb9169023734d3c28a1f53'
NEW = '73aac16a0a18d25ba19bcb964c97c48ca054b1e61b234690e7f98fe4a4f3b5dc'


def bundle():
    files = BASE['bundle']()
    with tempfile.TemporaryFile() as stream:
        PKG['write_tar'](files, stream)
        stream.seek(0)
        if hashlib.file_digest(stream, 'sha256').hexdigest() != PREVIOUS_PIN:
            raise ValueError('unexpected source revision')
    key = 'stages/worker/' + DAILY
    daily = ROOT / DAILY
    if daily.resolve() != daily or PKG['digest'](files[key]) != OLD:
        raise ValueError('worker source')
    files[key] = daily.read_bytes()
    if PKG['digest'](files[key]) != NEW:
        raise ValueError('unexpected daily change')
    month = ROOT / MONTHLY
    key = 'stages/worker/' + MONTHLY
    if month.resolve() != month or PKG['digest'](files[key]) != '57021c29dedbbe6ecddb18734250aac66bf16fc198e61a28103bede014be4f23':
        raise ValueError('monthly source')
    files[key] = month.read_bytes()
    if PKG['digest'](files[key]) != 'e7adf3046b94e176c9651fd574d2ffcc1ee7b0f4624ff83ecc62b146eb1e1107':
        raise ValueError('unexpected monthly change')
    for name in SOURCES:
        path = HERE / name
        target = 'ops/cloud_run/' + name
        if path != path.resolve() or not path.is_file() or target in files:
            raise RuntimeError('unexpected trial file')
        files[target] = path.read_bytes()
    if files['Dockerfile'].count(b'result_entry.py') != 1:
        raise ValueError('launch command')
    files['Dockerfile'] = files['Dockerfile'].replace(b'result_entry.py', b'regen_entry.py')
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
