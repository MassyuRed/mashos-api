"""One synthetic writer job, one independent read-only chart service. No external notifications."""
from contextvars import ContextVar
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PHASES = ('prepare', 'primary')
STATES = ('before', 'edit', 'delete', 'secret', 'empty')


def prepare(db, stamp):
    import delivery_probe as probe
    import refresh_work as work
    probe.install(db, stamp)
    db.execute('''create table refresh.frozen(phase text not null, id uuid not null, item jsonb not null,
                  primary key(phase,id)); revoke all on refresh.frozen from public''')

    def freeze(name, case):
        assert name in STATES and case in work.CASES
        count = db.execute('''insert into refresh.frozen select %s,id,item from refresh.inputs
                            where scenario=%s''', (name,case)).rowcount
        assert count > 0

    freeze('before','edit')
    for case in work.CASES:
        assert work.store.inputs(db,case) == work.expected(case,1)
        for version in range(2,work.LAST[case]+1):
            work.change(db,case,version)
        assert work.store.inputs(db,case) == work.expected(case,work.LAST[case])
        freeze(case,case)
    db.execute("""update refresh.inputs set item=jsonb_set(item,'{is_secret}','true')
                  where scenario='secret' and item->>'user_id'=%s""",(work.store.daily.OWNER,))
    freeze('empty','secret')
    assert db.execute('select count(distinct phase) from refresh.frozen').fetchone() == (len(STATES),)


def application(reader, stamp):
    import delivery_probe as probe
    from starlette.responses import Response
    selected = ContextVar('fixture_state')
    reader.execute('set default_transaction_read_only=on')
    app = probe.chart_app(reader, stamp, snapshot=selected)
    assert reader.execute('select count(distinct phase) from refresh.frozen').fetchone() == (len(STATES),)

    async def serve(scope, receive, send):
        if scope['type'] != 'http' or scope['path'] != probe.PATH:
            return await Response(status_code=404)(scope,receive,send)
        if scope['method'] != 'GET':
            return await app(scope,receive,send)
        values = [v.decode('latin1') for k,v in scope['headers'] if k==b'x-emlis-scenario']
        if len(values) != 1 or values[0] not in STATES:
            return await Response(status_code=400)(scope,receive,send)
        token = selected.set(values[0])
        try:
            await app(scope,receive,send)
        finally:
            selected.reset(token)
    return serve


def main():
    if not __debug__ or os.geteuid()==0 or len(sys.argv)!=1:
        raise RuntimeError('non-root isolated trial required')
    sys.path[:0] = list(map(str,(ROOT/'stages/api/ai/services/ai_inference',HERE,ROOT,
                                HERE/'tests',ROOT/'ai/tests')))
    import rejoin_entry as base
    from durable_entry import offline_transports
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1',
                      ACTIVE_USERS_MIDDLEWARE_ENABLED='false',EMLIS_CRON_CONTEXTS=str(ROOT/'stages'))
    phase,stamp = env['REC_PHASE'],env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2',stamp)
    connect = base.factory(env,phase,stamp)
    sys.addaudithook(offline_transports)
    if phase=='prepare':
        with connect('postgres') as admin:
            assert not admin.execute('select 1 from pg_database where datname=%s',(base.CONTROL,)).fetchall()
            admin.execute('create database '+base.CONTROL)
    with connect(base.CONTROL) as db:
        db.execute("set statement_timeout='12s'")
        if phase=='prepare':
            prepare(db,stamp)
            print('DELIVERY_PREPARED',flush=True)
        else:
            import uvicorn
            assert env['PORT']=='8080'
            app = application(db,stamp)
            uvicorn.run(app,host='0.0.0.0',port=8080,log_level='critical',access_log=False,
                        proxy_headers=False,ws='none',lifespan='off',timeout_graceful_shutdown=5)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        import traceback
        for line in traceback.extract_tb(exc.__traceback__):
            name = Path(line.filename).name
            if re.fullmatch('(?:delivery|refresh)_[a-z_]+[.]py',name):
                print('DELIVERY_TRACE',name,line.lineno,flush=True)
        print('DELIVERY_STOP',type(exc).__name__,flush=True)
        sys.exit(1)
