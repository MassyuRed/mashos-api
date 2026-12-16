"""Two independently scheduled services and an isolated PG17 transport check.

One private database per scenario and a separate receiving database per case.
Only the preparation phase can create databases or install trial procedures.
"""
import hashlib
import os
from pathlib import Path
import re
import socket
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVICES = ('primary', 'standby')
PHASES = ('prepare', *SERVICES, 'verify')
CONTROL = 'emlis_disposable_control'
DATABASES = {
    'reconnect': ('emlis_disposable_loop', 'emlis_disposable_snapshot'),
    'held': ('emlis_disposable_held', 'emlis_disposable_held_snapshot'),
}
CASES = tuple(DATABASES)
NAMES = [CONTROL, *(db for pair in DATABASES.values() for db in pair)]


def factory(env, phase, stamp):
    import psycopg
    from recover_entry import MARK, REGION, TARGET, credential
    from failover_entry import ensure
    if env.get('REC_LOCAL') == 'yes':
        assert not any(k in env for k in ('K_SERVICE','K_REVISION','CLOUD_RUN_JOB','CLOUD_RUN_EXECUTION'))
        endpoint = {'host':'pg','user':'fixture','password':'only-local-rehearsal'}
        endpoint['hostaddr'] = socket.gethostbyname(endpoint['host'])
    else:
        project, number = env['REC_PROJECT'], env['REC_NUMBER']
        assert hashlib.sha256(project.encode()).hexdigest() == TARGET
        assert re.fullmatch('[1-9][0-9]{4,19}', number)
        if phase in SERVICES:
            prefix = 'emlis-resident-' + phase + '-' + stamp
            assert env['K_SERVICE'] == prefix and env['K_REVISION'].startswith(prefix + '-')
            assert 'CLOUD_RUN_JOB' not in env
        else:
            job = 'emlis-recover-' + phase + '-' + stamp
            assert env['CLOUD_RUN_JOB'] == job and env['CLOUD_RUN_EXECUTION'].startswith(job + '-')
            assert env['CLOUD_RUN_TASK_ATTEMPT'] == '0' and env['CLOUD_RUN_TASK_COUNT'] == '1'
        name = MARK + stamp
        path = '/cloudsql/' + project + ':' + REGION + ':' + name
        endpoint = {'host':path,'user':'postgres','password':credential(number, name)}

    def connect(name):
        assert name in NAMES or (phase == 'prepare' and name == 'postgres')
        for attempt in range(8):
            try:
                con = psycopg.connect(**endpoint, dbname=name, autocommit=True, connect_timeout=8,
                    application_name='emlis-resident-' + phase, sslmode='disable', prepare_threshold=None)
                break
            except psycopg.OperationalError:
                if attempt == 7:
                    raise
                time.sleep(3)
        assert con.info.dbname == name
        ensure(con)
        if phase == 'prepare' and name not in ('postgres', CONTROL):
            con.execute("create temp table emlis_rejoin_init(id int)")
        return con
    return connect


def init(connect, stamp):
    with connect('postgres') as admin:
        assert not admin.execute('select 1 from pg_database where datname=any(%s)', (NAMES,)).fetchall()
        for name in NAMES:
            admin.execute('create database ' + name)
    with connect(CONTROL) as c:
        c.execute("""create schema rejoin;
            create table rejoin.trial(stamp text primary key, started timestamptz not null,
                prepared timestamptz, released timestamptz, verified timestamptz);
            create table rejoin.launch(phase text primary key, actor uuid not null unique,
                backend int not null, entered timestamptz not null default clock_timestamp(),
                running timestamptz, done timestamptz);
            create table rejoin.results(phase text references rejoin.launch(phase), scenario text,
                recorded timestamptz not null default clock_timestamp(), primary key(phase,scenario))""")
        c.execute("insert into rejoin.trial values(%s,pg_postmaster_start_time())", (stamp,))


def execute_case(connect, phase, case):
    from durable_entry import offline_transports
    sys.addaudithook(offline_transports)
    from rejoin_workers import run
    import rejoin_replay
    src, dst = DATABASES[case]
    def source():
        return connect(src)
    def receiver():
        return connect(dst)
    run(source, case, phase)
    if phase == 'prepare':
        rejoin_replay.prepare(receiver)
    elif phase == 'verify':
        import resident_race
        resident_race._stage()
        resident_race.trial.daily._stage('worker')
        rejoin_replay.run(source, receiver, case)


def trace(exc):
    tb = exc.__traceback__
    while tb:
        f = Path(tb.tb_frame.f_code.co_filename).name
        if re.fullmatch(r'(?:rejoin|resident|durable|failover|recover|astor)_[a-z_]+\.py', f):
            print('REJOIN_TRACE', f, tb.tb_lineno, flush=True)
        tb = tb.tb_next
    print('REJOIN_STOP', type(exc).__name__, flush=True)


def children(connect, c, phase, deadline):
    jobs = {}
    for case in CASES:
        pid = os.fork()
        if pid == 0:
            try:
                os.closerange(3, 1048576)
                execute_case(connect, phase, case)
                os._exit(0)
            except BaseException as exc:
                trace(exc)
                os._exit(91)
        jobs[case] = pid
    until = min(deadline, time.monotonic() + (164 if phase in SERVICES else 92))
    while jobs:
        for case, pid in tuple(jobs.items()):
            child, status = os.waitpid(pid, os.WNOHANG)
            if child:
                assert child == pid and os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
                c.execute("insert into rejoin.results(phase,scenario) values(%s,%s)", (phase,case))
                print("REJOIN_CASE_OK", phase, case, flush=True)
                del jobs[case]
        assert time.monotonic() < until
        if jobs:
            time.sleep(.25)


def drive(connect, c, phase, stamp, deadline):
    def wait(statement, seconds):
        until = min(deadline, time.monotonic() + seconds)
        while c.execute(statement).fetchone() != (True,):
            assert time.monotonic() < until
            time.sleep(.4)
    if phase in SERVICES:
        wait('select released is not null from rejoin.trial', 330)
    if phase == 'verify':
        wait("""select count(*)=2 and count(distinct backend)=2 from rejoin.launch
            where phase in ('primary','standby') and running is null and done is null""", 42)
        assert c.execute("""update rejoin.trial set released=clock_timestamp()
            where prepared is not null and released is null""").rowcount == 1
        # No wake-up, queue mutation or manual recovery command from this job.
        wait("""select count(*)=2 from rejoin.launch where phase in
            ('primary','standby') and done is not null""", 172)
    assert c.execute("update rejoin.launch set running=clock_timestamp() where phase=%s and running is null",
                     (phase,)).rowcount == 1
    children(connect, c, phase, deadline)
    assert c.execute("update rejoin.launch set done=clock_timestamp() where phase=%s and done is null",
                     (phase,)).rowcount == 1
    if phase == 'prepare':
        c.execute("update rejoin.trial set prepared=clock_timestamp()")
    elif phase == 'verify':
        assert set(c.execute("select phase,scenario from rejoin.results").fetchall()) == {
            (p, k) for p in PHASES for k in CASES}
        assert c.execute("""select count(*)=2 and bool_and(
            t.prepared<=s.entered and s.entered<=t.released and t.released<=s.running
            and s.running<s.done and s.done<=v.running and v.running<v.done)
            from rejoin.trial t cross join rejoin.launch s cross join rejoin.launch v
            where s.phase in ('primary','standby') and v.phase='verify'""").fetchone() == (True,)
        assert c.execute("""update rejoin.trial set verified=clock_timestamp()
            where stamp=%s and verified is null and started=pg_postmaster_start_time()""",
            (stamp,)).rowcount == 1
        print("REJOIN_VERIFIED", flush=True)
    print('REJOIN_OK', phase, flush=True)


def main():
    assert __debug__ and os.geteuid() != 0 and len(sys.argv) == 1
    sys.path[:0] = list(map(str, (ROOT, HERE, HERE/'tests', ROOT/'ai/tests')))
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin', HOME='/tmp', TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                      EMLIS_CRON_CONTEXTS=str(ROOT/'stages'), PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase, stamp = env['REC_PHASE'], env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2', stamp)
    port = None
    if phase in SERVICES:
        assert env['PORT'] == '8080'
        port = socket.socket()
        port.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        port.bind(('0.0.0.0',8080))
        port.listen(64)
    deadline = time.monotonic() + (505 if phase in SERVICES else 225)
    connect = factory(env, phase, stamp)
    if phase == 'prepare':
        init(connect, stamp)
    with connect(CONTROL) as c:
        assert c.execute("""select stamp=%s and started=pg_postmaster_start_time()
            from rejoin.trial""", (stamp,)).fetchone() == (True,)
        # A restarted service cannot impersonate the suspended process.
        if c.execute("""insert into rejoin.launch(phase, actor, backend)
            values(%s,%s,pg_backend_pid()) on conflict(phase) do nothing""",
            (phase, uuid.uuid4())).rowcount:
            drive(connect, c, phase, stamp, deadline)
        else:
            assert phase in SERVICES
            print("REJOIN_REPLACEMENT_IDLE", flush=True)
    if port:
        while True:
            connection, _ = port.accept()
            connection.close()


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        trace(exc)
        sys.exit(1)
