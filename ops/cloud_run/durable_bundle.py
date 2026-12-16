"""Seal the offline notification and aggregation trial without live configuration."""
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
OPS = 'ops/cloud_run/'
FLOW = runpy.run_path(str(HERE / 'flow_bundle.py'))
ROOT, PKG, S = FLOW['ROOT'], FLOW['PKG'], FLOW['S']
SOURCES = (
    'durable_entry.py', 'durable_daily.py', 'durable_push.py', 'durable_push.sql',
    'durable_dispatch.py', 'durable_emotion.py', 'durable_emotion.sql',
    'recover_entry.py', 'recover_db.py', 'link_schedule.py', 'notification_reconcile.sql',
    'tests/web_push_state.sql',
)


def bundle():
    files = {k:v for k,v in FLOW['bundle']().items()
             if k not in ('flow_entry.py', 'Dockerfile', 'ai/tests/helpers/emlis_q2_postgres.cjs')}
    for f in (*SOURCES, 'Dockerfile.durable'):
        path = HERE / f
        if path != path.resolve() or not path.is_file():
            raise RuntimeError('trial input ' + f)
        files[OPS+f if f != 'Dockerfile.durable' else 'Dockerfile'] = path.read_bytes()
    unique = 'supabase/migrations/20261130190000_emotion_notification_unique_token_owners.sql'
    files[unique] = S['git'](ROOT, 'show', S['SHARED'] + ':' + unique)
    files['requirements.txt'] += b'psycopg[binary]==3.3.6\n'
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
