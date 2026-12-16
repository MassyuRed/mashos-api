"""Build the isolated chart API exercise, never a production image."""
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
STAGE = runpy.run_path(str(HERE / 'stage_delivery.py'))
PKG = STAGE['BASE']['PKG']


def bundle():
    files = STAGE['sources']()
    for path in ('ops/cloud_run/tests/test_tokyo_diary_flow.py','ops/cloud_run/link_diary.py',
                 'ops/cloud_run/recover_old.py'):
        files.pop(path, None)
    files['ops/cloud_run/delivery_entry.py'] = (HERE/'delivery_entry.py').read_bytes()
    if files['Dockerfile'].count(b'refresh_entry.py') != 1:
        raise ValueError('launch command')
    files['Dockerfile'] = files['Dockerfile'].replace(b'refresh_entry.py',b'delivery_entry.py')
    if any(PKG['SECRET'].search(v) or b'\0' in v for v in files.values()):
        raise ValueError('unexpected trial file')
    return files


if __name__ == '__main__':
    dest = Path(sys.argv[1]).resolve()
    if dest.suffix != '.tar' or dest.is_relative_to(STAGE['BASE']['ROOT']):
        raise SystemExit('outside repository only')
    with dest.open('xb') as stream:
        PKG['write_tar'](bundle(),stream)
    print(PKG['digest'](dest.read_bytes()))
