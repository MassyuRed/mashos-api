"""Seal the persistent-worker rehearsal without any production configuration."""
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'failover_bundle.py'))
ROOT, PKG, S = BASE['ROOT'], BASE['PKG'], BASE['S']
SOURCES = ('resident_entry.py','resident_notice.py','resident_notice.sql',
           'resident_report.py','resident_report.sql','resident_loop.py')
CHANGES = (
    ('worker','resident_notice.patch',('api_emotion_log.py',)),
    ('push','resident_report.patch',('api_cron_distribution.py','api_emotion_submit.py')),
)


def bundle():
    files = BASE['bundle']()
    read = 'supabase/migrations/20261211104000_emotion_log_notification_read.sql'
    files[read] = S['git'](ROOT,'show',S['SHARED']+':'+read)
    for role, patch, names in CHANGES:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / S['INFERENCE']
            sub.mkdir(parents=True)
            prefix = 'stages/' + role + '/' + S['INFERENCE'] + '/'
            for name in names:
                (sub / name).write_bytes(files[prefix + name])
            S['apply_candidate'](root, names, patch)
            for name in names:
                files[prefix + name] = (sub / name).read_bytes()
    for f in (*SOURCES, 'Dockerfile.resident'):
        path = HERE / f
        if path != path.resolve() or not path.is_file():
            raise RuntimeError('trial input ' + f)
        key = 'Dockerfile' if f == 'Dockerfile.resident' else 'ops/cloud_run/' + f
        files[key] = path.read_bytes()
    if any(PKG['SECRET'].search(v) or b'\0' in v for v in files.values()):
        raise RuntimeError('unexpected content')
    return files


if __name__ == '__main__':
    import sys
    out = Path(sys.argv[1]).resolve()
    if out.suffix != '.tar' or out.is_relative_to(ROOT):
        raise ValueError('outside repo only')
    with out.open('xb') as stream:
        PKG['write_tar'](bundle(), stream)
    print(PKG['digest'](out.read_bytes()))
