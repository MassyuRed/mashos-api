"""Seal only the staged worker and distribution changes into an isolated trial."""
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'durable_bundle.py'))
ROOT, PKG, S = BASE['ROOT'], BASE['PKG'], BASE['S']
SOURCES = ('failover_entry.py', 'failover_snapshot.py', 'failover_snapshot.sql',
           'failover_report.py', 'failover_report.sql', 'failover_notice.py', 'failover_push.sql')
CHANGES = (
    ('worker','failover_analysis.patch',('astor_job_queue.py',)),
    ('worker','failover_push.patch',('api_emotion_submit.py','emotion_notification.py',
                                     'web_push.py','astor_worker.py')),
    ('push','failover_report.patch',('api_cron_distribution.py',)),
)


def bundle():
    files = BASE['bundle']()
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
    for f in (*SOURCES, 'Dockerfile.failover'):
        path = HERE / f
        if path != path.resolve() or not path.is_file():
            raise RuntimeError('trial input ' + f)
        key = 'Dockerfile' if f == 'Dockerfile.failover' else 'ops/cloud_run/' + f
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
