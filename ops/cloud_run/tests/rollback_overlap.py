"""Race the recovery API against an open save in a fresh local PostgreSQL 17.

First build the pinned rollback_bundle.py archive outside the checkout. Run
EMLIS_TEST_PG_BIN=/path/to/pg17/bin python -IB tests/rollback_overlap.py /tmp/rb.tar
as an unprivileged user with the Python dependencies from that archive. Each
scenario owns its cluster. No hosted DB argument or ambient libpq settings.
"""
import asyncio
from contextlib import contextmanager
import hashlib
import logging
import multiprocessing
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

import httpx
import psycopg
from psycopg import sql

CHECKSUM = "502247e884e90542c52c0c92a15e255cf7673bdb1bfa7637bda6bad8bc7d90a5"
DB = 'emlis_disposable_control'
STAMP = 't12345678900-2'
SQL_TALLIES = """
    select (select count(*) from public.emotions),
           (select count(*) from recovery_model.receipts),
           (select count(*) from recovery_model.jobs),
           (select count(*) from recovery_model.effects)
"""
CLEAN = (1,0,0,0)
STORED = (2,1,1,6)
SQL_GATE = """
    create function recovery_model.hold_local_commit()
        returns trigger language plpgsql security invoker set search_path='' as $$
    begin
        if (select count(*) from public.emotions)<>2 or
           (select count(*) from recovery_model.receipts where input_id=new.id)<>1 or
           (select count(*) from recovery_model.jobs where input_id=new.id and state='queued')<>1 or
           (select count(*) from recovery_model.effects where input_id=new.id and state='pending')<>6 then
           raise exception 'Write set incomplete';
        end if;
        perform pg_advisory_xact_lock(37982038);
        return new;
    end $$;
    create constraint trigger hold_test_before_commit after insert on public.emotions
        deferrable initially deferred for each row execute function recovery_model.hold_local_commit()
"""
SQL_WAIT = """
    select p.pid from pg_stat_activity p join pg_locks l on l.pid=p.pid
    where p.usename='fixture' and p.application_name='roll-local-b' and p.datname=current_database()
        and p.client_addr=inet '127.0.0.1' and p.backend_type='client backend'
        and p.state='active' and p.wait_event_type='Lock' and p.wait_event='advisory'
        and l.locktype='advisory' and not l.granted and l.objid=37982038
        and pg_blocking_pids(p.pid)=array[pg_backend_pid()]
"""
SQL_SELECT = """
    select owner_id::text,other_id::text,legacy_id::text,receipt::text
    from recovery_model.rollback_trial
"""


@contextmanager
def pg17(binaries):
    with tempfile.TemporaryDirectory(prefix='emlis-overlap-', dir='/tmp') as tmp:
        parent = Path(tmp)
        data = parent / 'pgdata'

        def pg(exe, *cmd):
            subprocess.run([binaries / exe, '-D', data, *cmd], cwd=parent,
                           env=dict(PATH=os.defpath, HOME=tmp, LANG='C'),
                           stdout=subprocess.DEVNULL, check=True, timeout=30)

        admin = secrets.token_hex(30)
        key = parent / 'pass'
        key.write_text(admin + '\n')
        pg('initdb', '-U', 'postgres', '--no-locale', '-E', 'UTF8', '--auth-local=reject',
           '--auth-host=scram-sha-256', '--pwfile=' + str(key))
        key.unlink()
        password = secrets.token_hex(30)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]

        def connect(name):
            return psycopg.connect(hostaddr='127.0.0.1', host='127.0.0.1', port=port, user='postgres',
                                   dbname=name, password=admin, autocommit=True, connect_timeout=5, sslmode='disable')

        try:
            pg('pg_ctl', 'start', '-l', 'log', '-w', '-o',
               f"-k '' -p {port} -h 127.0.0.1 -c jit=off -c log_min_error_statement=panic")
            with connect('postgres') as db:
                assert db.info.server_version // 10000 == 17
                assert db.execute('show data_directory').fetchone() == (str(data),)
                assert db.execute('show listen_addresses').fetchone() == ('127.0.0.1',)
                verifier = db.pgconn.encrypt_password(password.encode(), b'fixture', b'scram-sha-256').decode()
                db.execute(sql.SQL("create role fixture login createdb createrole nosuperuser nobypassrls "
                                   "password {}").format(sql.Literal(verifier)))
                print('PG17 READY', db.info.server_version, flush=True)
            yield port, password, connect
        finally:
            if (data / 'postmaster.pid').exists():
                pg('pg_ctl', 'stop', '-m', 'fast', '-w')
                print('PG17 STOPPED', flush=True)


def child(stage, profile, port, password, expected, operation):
    logging.disable(logging.CRITICAL)
    os.environ.clear()
    os.environ.update(HOME='/tmp', PATH=os.defpath, PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                      ACTIVE_USERS_MIDDLEWARE_ENABLED='false', SUPABASE_URL='https://127.0.0.1:3180',
                      SUPABASE_SERVICE_ROLE_KEY='fictional-key', SUPABASE_ANON_KEY='fictional-key')
    ops = stage / 'ops/cloud_run'
    source = stage / 'stages' / ('api' if profile == 'b' else 'rollback') / 'ai/services/ai_inference'
    sys.path[:0] = list(map(str, (source, ops, ops / 'tests', stage / 'ai/tests', stage)))
    import rollback_entry as api
    assert Path(api.__file__).resolve() == ops / 'rollback_entry.py'
    sys.addaudithook(api.offline)

    def connect(dbname):
        conn = psycopg.connect(hostaddr='127.0.0.1', host='pg', port=port, dbname=dbname, user='fixture',
                               password=password, autocommit=True, prepare_threshold=None,
                               connect_timeout=5, sslmode='disable', application_name='roll-local-' + profile)
        assert conn.info.hostaddr == '127.0.0.1' and conn.info.port == port
        assert conn.info.server_version // 10000 == 17 and conn.info.dbname == dbname
        assert conn.execute('select not rolsuper and not rolbypassrls from pg_roles '
                            'where rolname=current_user').fetchone() == (True,)
        conn.execute("set synchronous_commit=on")
        conn.execute("set statement_timeout='60s'")
        conn.execute("set time zone 'UTC'")
        return conn

    if profile == 'setup':
        import tokyo_login_rest

        def local_only(db, stamp):
            assert db.info.dbname == DB and stamp == STAMP and db.info.hostaddr == '127.0.0.1' and db.info.port == port
            return '127.0.0.1', port

        tokyo_login_rest._endpoint = local_only
        with connect('postgres') as db:
            db.execute('create database emlis_disposable_control')
        with connect(DB) as db:
            api.prepare(db, STAMP)
        return
    asyncio.run(exercise(connect, source, api, profile, expected, operation))


async def exercise(connect, source, api, profile, expected, operation):
    with connect(DB) as writer, connect(DB) as reader:
        for db in (writer, reader):
            db.execute('set role service_role')
        reader.execute('set default_transaction_read_only=on')
        owner, other, old, key = reader.execute(SQL_SELECT).fetchone()
        prior, current = api.records(key)
        visible = [(old, prior)]
        if expected == 'both':
            uid, = reader.execute('select input_id::text from recovery_model.receipts '
                                  'where owner_id=%s and submission_id=%s', (owner, key)).fetchone()
            visible.insert(0, (uid, current))
        with api.routes(source, writer, reader, [owner, other]) as store:
            transport = httpx.ASGITransport(app=store.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url='http://fixture', trust_env=False) as client:
                await api.history(client, store, visible)
                if profile == 'a':
                    assert operation == 'guard'
                    await api.submit(client, key, current, guarded=True)
                    await api.history(client, store, visible)
                    print('A owner', len(visible), 'other 0 guarded 503', flush=True)
                    return
                assert profile == 'b'
                headers = {'Authorization':'Bearer one', 'X-Platform':'web', 'Idempotency-Key':key}
                response = await client.post('/emotion/submit', headers=headers, json=current)
                print('B', operation, response.status_code, flush=True)
                if operation == 'disconnect':
                    assert response.status_code in (500, 502, 503) and writer.closed
                    return
                assert response.status_code == 200
                saved = response.json()['id']
                if expected == 'both':
                    assert saved == uid
                else:
                    visible.insert(0, (saved, current))
                store.verify_saved(owner, key, current, saved)
                await api.history(client, store, visible)


def stop(process):
    if process.is_alive():
        process.terminate()
        process.join(5)
    if process.is_alive():
        process.kill()
        process.join(5)
    assert not process.is_alive()


def scenario(lab, binaries, disconnected):
    ctx = multiprocessing.get_context('spawn')
    with pg17(binaries) as (port, password, connect):
        def start(profile, expected='prior', operation='guard', background=False):
            process = ctx.Process(target=child, args=(lab, profile, port, password, expected, operation))
            process.start()
            if background:
                return process
            try:
                process.join(30)
                assert process.exitcode == 0
            finally:
                stop(process)

        start('setup')
        with connect(DB) as admin:
            assert admin.info.hostaddr == '127.0.0.1' and admin.info.port == port
            assert admin.execute('select current_database(), inet_server_addr()::text').fetchone() == (DB,'127.0.0.1/32')
            assert admin.execute(SQL_TALLIES).fetchone() == CLEAN
            old_record, = admin.execute('select to_jsonb(e) from public.emotions e').fetchone()
            admin.execute(SQL_GATE)
            admin.execute('select pg_advisory_lock(37982038)')
            writer = start('b', operation='disconnect' if disconnected else 'commit', background=True)
            try:
                limit = time.monotonic() + 25
                while not (blocked := admin.execute(SQL_WAIT).fetchall()):
                    assert writer.is_alive() and time.monotonic() < limit
                    time.sleep(.04)
                assert len(blocked) == 1
                assert admin.execute(SQL_TALLIES).fetchone() == CLEAN
                print('B held before commit, outside tally', CLEAN, flush=True)
                start('a')
                assert admin.execute(SQL_WAIT).fetchall() == blocked
                assert admin.execute(SQL_TALLIES).fetchone() == CLEAN
                if disconnected:
                    # Only the fixture backend waiting on this session's lock is eligible.
                    assert admin.execute('select pg_terminate_backend(pid,5000) from (' + SQL_WAIT +
                                         ') held').fetchall() == [(True,)]
                assert admin.execute('select pg_advisory_unlock(37982038)').fetchone() == (True,)
                writer.join(15)
                assert writer.exitcode == 0
            finally:
                stop(writer)
            assert admin.execute(SQL_TALLIES).fetchone() == (CLEAN if disconnected else STORED)
            if disconnected:
                start('a')
                start('b', operation='recover')
            start('a', expected='both')
            assert admin.execute(SQL_TALLIES).fetchone() == STORED

            def snapshot():
                tables = ('public.emotions', 'recovery_model.receipts', 'recovery_model.jobs', 'recovery_model.effects')
                return tuple(admin.execute('select jsonb_agg(to_jsonb(x) order by to_jsonb(x)) from '
                                           + table + ' x').fetchone()[0] for table in tables)

            before = snapshot()
            start('b', expected='both', operation='same-key')
            assert snapshot() == before and old_record in before[0]
            assert admin.execute(SQL_TALLIES).fetchone() == STORED
            print('PASS', 'termination-recovery' if disconnected else 'commit-retry', STORED, flush=True)


if __name__ == '__main__':
    if not __debug__ or not os.geteuid() or len(sys.argv) != 2:
        raise RuntimeError('unprivileged user, assertions and one archive required')
    binaries = Path(os.environ['EMLIS_TEST_PG_BIN']).resolve(strict=True)
    for name in list(os.environ):
        if name.startswith('PG'):
            del os.environ[name]
    with tempfile.TemporaryDirectory(dir='/tmp') as folder, Path(sys.argv[1]).open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == CHECKSUM
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive:
            archive.extractall(folder, filter='data')
        for disconnected in (False, True):
            scenario(Path(folder), binaries, disconnected)
