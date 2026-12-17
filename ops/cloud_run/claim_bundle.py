"""Build the four-wave lost-acknowledgement trial using the soak harness."""
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'soak_bundle.py'))
PKG = BASE['PKG']


def bundle():
    return BASE['bundle'](claims=True)


if __name__ == '__main__':
    dest = Path(sys.argv[1]).resolve()
    if not __debug__ or dest.suffix != '.tar' or dest.is_relative_to(HERE.parents[1]):
        raise SystemExit('outside repository only')
    data = bundle()
    with dest.open('xb') as out:
        PKG['write_tar'](data, out)
    print(PKG['digest'](dest.read_bytes()), len(data))
