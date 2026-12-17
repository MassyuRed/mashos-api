"""Fixed synthetic workload on two separate services and a dedicated test cluster."""
import asyncio
import logging
import os
from pathlib import Path
import re
import sys
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / 'stages/api/ai/services/ai_inference'


async def serve_worker(connect, stamp, local, claims):
    import soak_worker

    async def close_probe(reader, writer):
        writer.close()
        await writer.wait_closed()

    # The non-HTTP worker has no application routes. The API separately
    # requires a DB heartbeat before accepting the first synthetic input.
    async with await asyncio.start_server(close_probe, '0.0.0.0', 8080):
        await asyncio.wait_for(soak_worker.run(connect, stamp, local, claims=claims), 75 * 60)


def main():
    assert __debug__ and os.geteuid() != 0 and sys.argv[1:] in ([], ['claim'])
    claims = sys.argv[1:] == ['claim']
    logging.disable(logging.CRITICAL)
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin', HOME='/tmp', TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                      ACTIVE_USERS_MIDDLEWARE_ENABLED='false', SUPABASE_URL='https://127.0.0.1:3180',
                      SUPABASE_SERVICE_ROLE_KEY='fictional-key', SUPABASE_ANON_KEY='fictional-key',
                      ASTOR_WORKER_QUEUE_ENABLED='true', COCOLON_ANALYSIS_OBSERVED_MODE='development')
    phase, stamp = env['REC_PHASE'], env['REC_STAMP']
    local = env.get('REC_LOCAL') == 'yes'
    assert phase in ('prepare', 'primary', 'standby') and re.fullmatch('t[1-9][0-9]{3,19}-2', stamp)
    sys.path[:0] = list(map(str, (SOURCE, HERE, HERE / 'tests', ROOT / 'ai/tests', ROOT)))
    import rejoin_entry as base
    import rollback_entry
    connect = base.factory(env, phase, stamp)
    sys.addaudithook(rollback_entry.offline)
    if phase == 'prepare':
        import soak_api
        with connect('postgres') as admin:
            assert not admin.execute('select 1 from pg_database where datname=%s', (base.CONTROL,)).fetchall()
            admin.execute('create database ' + base.CONTROL)
        with connect(base.CONTROL) as db:
            soak_api.prepare(db, stamp)
            if claims:
                import claim_session
                claim_session.prepare(db)
        print('SOAK_PREPARED', flush=True)
        return

    assert env['PORT'] == '8080' and (SOURCE / 'initial_submission.py').is_file()
    if phase == 'standby':
        asyncio.run(serve_worker(connect, stamp, local, claims))
    else:
        import soak_api
        import uvicorn
        app = soak_api.application(connect, SOURCE, stamp, local, claims=claims)
        uvicorn.run(app, host='0.0.0.0', port=8080, log_level='critical', access_log=False,
                    proxy_headers=False, ws='none', lifespan='off', timeout_graceful_shutdown=4)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        for frame in traceback.extract_tb(exc.__traceback__):
            name = Path(frame.filename).name
            if re.fullmatch(r'(?:claim|soak|rollback|login|rejoin|recover|initial|post|pattern)_[a-z_]+[.]py', name):
                print('SOAK_TRACE', name, frame.lineno, flush=True)
        print('SOAK_STOP', type(exc).__name__, flush=True)
        sys.exit(1)
