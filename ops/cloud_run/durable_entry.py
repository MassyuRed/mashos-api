"""One phase in each container, one fresh process and database per scenario."""
import hashlib
import importlib
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PHASES = ('prepare', 'before', 'after', 'verify')
CASES = ('daily', 'push', 'emotion')


def connector(env, phase, stamp):
    import psycopg
    from recover_entry import MARK, REGION, TARGET, credential
    if env.get('REC_LOCAL') == 'yes':
        assert not any(k in env for k in ('K_SERVICE', 'CLOUD_RUN_JOB', 'CLOUD_RUN_EXECUTION'))
        import socket
        endpoint = {'host':'pg','user':'fixture','password':'only-local-rehearsal'}
        # Resolve the sole internal fixture before installing the child's
        # no-network hook. libpq receives the numeric address on every open.
        endpoint['hostaddr'] = socket.gethostbyname(endpoint['host'])
    else:
        project, number = env['REC_PROJECT'], env['REC_NUMBER']
        assert hashlib.sha256(project.encode()).hexdigest() == TARGET
        assert re.fullmatch('[1-9][0-9]{4,19}', number)
        name = MARK + stamp
        assert env['CLOUD_RUN_JOB'] == 'emlis-recover-' + phase + '-' + stamp
        assert env['CLOUD_RUN_EXECUTION'].startswith(env['CLOUD_RUN_JOB'] + '-')
        assert env['CLOUD_RUN_TASK_ATTEMPT'] == '0' and env['CLOUD_RUN_TASK_COUNT'] == '1'
        path = '/cloudsql/' + project + ':' + REGION + ':' + name
        endpoint = {'host':path, 'user':'postgres', 'password':credential(number, name)}

    def connect(dbname):
        # Wait only for the Cloud SQL proxy, never retry a transaction.
        for attempt in range(8):
            try:
                return psycopg.connect(**endpoint, dbname=dbname, autocommit=True, connect_timeout=8,
                       application_name='emlis-trial-'+phase, sslmode='disable', prepare_threshold=None)
            except psycopg.OperationalError:
                if attempt == 7:
                    raise
                time.sleep(3)
    return connect


def trace(exc):
    tb = exc.__traceback__
    while tb is not None:
        name = Path(tb.tb_frame.f_code.co_filename).name
        if re.fullmatch(r'(?:test|link|recover|durable)_[a-z_]+\.py', name):
            print('RECOVERY_TRACE', name, tb.tb_lineno, flush=True)
        tb = tb.tb_next
    print('RECOVERY_STOP', type(exc).__name__, flush=True)


def offline_transports(event, args):
    # Installed after the trial-only Cloud SQL credential exchange. Native
    # libpq owns the trial connection. No Python HTTP, SMTP or push sockets.
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'socket.sendmsg'):
        raise PermissionError('transport disabled')


def scenario(case, phase, stamp, launch, connect):
    assert case in CASES
    dbname = 'emlis_disposable_' + case
    if phase == 'prepare':
        with connect('postgres') as admin:
            assert admin.info.server_version // 10000 == 17
            assert not admin.execute('select 1 from pg_database where datname=%s',(dbname,)).fetchall()
            admin.execute('create database ' + dbname)

    def own():
        c = connect(dbname)
        assert c.info.dbname == dbname and c.autocommit and c.info.server_version // 10000 == 17
        c.execute("set synchronous_commit = 'on'")
        assert c.execute("select current_setting('fsync')='on' and current_setting('synchronous_commit')='on'").fetchone() == (True,)
        return c

    slot = PHASES.index(phase)
    with own() as ctl:
        if not slot:
            ctl.execute("create schema durable_control")
            ctl.execute("""create table durable_control.steps(
                step int primary key, stamp text not null, launch text unique not null,
                started timestamptz not null, completed boolean not null default false)""")
        started, = ctl.execute('select pg_postmaster_start_time()').fetchone()
        rows = ctl.execute('select step,stamp,launch,started,completed from durable_control.steps order by step').fetchall()
        assert len(rows) == slot and all(r[0] == i and r[1] == stamp and r[2] != launch and r[4]
                                         for i, r in enumerate(rows))
        if phase == 'verify':
            assert started > rows[-1][3]
        ctl.execute('insert into durable_control.steps(step,stamp,launch,started) values(%s,%s,%s,%s)',
                    (slot, stamp, launch, started))
    # Never inherit an open PostgreSQL session. A non-zero exit is expected
    # only at the instrumented boundary. The next job must check the evidence.
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid == 0:
        try:
            sys.addaudithook(offline_transports)
            module = importlib.import_module('durable_' + case)
            conn = own()
            if case == 'daily':
                module.run(conn, phase, open_same=own)
            else:
                module.run(conn, phase)
            assert phase in ('prepare','verify') and conn.info.transaction_status.name == 'IDLE'
            os._exit(0)
        except BaseException as exc:
            trace(exc)
            os._exit(91)
    child, status = os.waitpid(pid, 0)
    assert child == pid and os.WIFEXITED(status)
    assert os.WEXITSTATUS(status) == {'before':81, 'after':82}.get(phase, 0)
    with own() as ctl:
        assert ctl.execute("""update durable_control.steps set completed=true
            where step=%s and stamp=%s and launch=%s and not completed
            and started=pg_postmaster_start_time()""", (slot, stamp, launch)).rowcount == 1
    print('DURABLE_CASE_OK', phase, case, flush=True)


def main():
    assert __debug__ and len(sys.argv) == 1 and os.geteuid() != 0
    sys.path[:0] = list(map(str, (ROOT,HERE,HERE/'tests',ROOT/'ai/tests')))
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin', HOME='/tmp', TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase, stamp = env['REC_PHASE'], env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2', stamp)
    launch = hashlib.sha256(env.get('CLOUD_RUN_EXECUTION',phase).encode()).hexdigest()
    connect = connector(env, phase, stamp)
    for case in CASES:
        scenario(case, phase, stamp, launch, connect)
    print('RECOVERY_OK', phase, flush=True)
    os._exit(0)


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        trace(exc)
        sys.exit(1)
