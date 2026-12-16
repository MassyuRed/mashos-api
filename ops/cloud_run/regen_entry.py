"""Terminate a real application process with three in-memory and three uncommitted analyses."""
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVICES = ('primary', 'standby')
PHASES = ('prepare', *SERVICES, 'verify')
CASES = ('reconnect', 'held')


def report(exc):
    tb = exc.__traceback__
    while tb:
        f = Path(tb.tb_frame.f_code.co_filename).name
        if re.fullmatch(r'(?:regen|result|paired|rejoin|resident|durable|failover|recover|astor)_[a-z_]+\.py', f):
            print('REGEN_TRACE', f, tb.tb_lineno, flush=True)
        tb = tb.tb_next
    print('REGEN_STOP', type(exc).__name__, flush=True)


def endpoints(connect, case):
    import rejoin_entry as base
    a, b = base.DATABASES[case]
    return lambda: connect(a), lambda: connect(b)


def execute_case(connect, phase, case):
    from durable_entry import offline_transports
    sys.addaudithook(offline_transports)
    from rejoin_workers import run
    import rejoin_replay
    import paired_submit
    import regen_work
    source, receiver = endpoints(connect, case)
    run(source, case, phase)
    if phase == 'prepare':
        rejoin_replay.prepare(receiver)
        paired_submit.prepare(receiver)
        regen_work.install(receiver)
    if phase == 'verify':
        regen_work.verify(source, receiver, case)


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
                report(exc)
                os._exit(91)
        jobs[case] = pid
    while jobs:
        for case, pid in tuple(jobs.items()):
            child, status = os.waitpid(pid, os.WNOHANG)
            if child:
                assert child == pid and os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
                c.execute("insert into rejoin.results(phase,scenario) values(%s,%s)", (phase,case))
                print('REGEN_CASE_OK', phase, case, flush=True)
                del jobs[case]
        assert time.monotonic() < deadline
        if jobs:
            time.sleep(.2)


def drive(connect, c, phase, stamp, actor):
    from durable_entry import offline_transports
    import rejoin_entry as base
    until = time.monotonic() + (510 if phase in SERVICES else 222)

    def wait(sql, limit):
        end = min(until, time.monotonic()+limit)
        while c.execute(sql).fetchone() != (True,):
            assert time.monotonic() < end
            time.sleep(.25)

    if phase in SERVICES:
        wait("select released is not null from rejoin.trial", 320)
    if phase == 'verify':
        wait("""select count(*)=2 and count(distinct backend)=2 from rejoin.launch
            where phase in ('primary','standby') and running is null and done is null""", 35)
        assert c.execute("""update rejoin.trial set released=clock_timestamp()
            where prepared is not null and released is null""").rowcount == 1
        wait("select done is not null from rejoin.launch where phase='standby'", 194)

    assert c.execute('update rejoin.launch set running=clock_timestamp() where phase=%s and running is null',
                     (phase,)).rowcount == 1
    children(connect, c, phase, min(until, time.monotonic() + (163 if phase in SERVICES else 66)))
    if phase in SERVICES:
        wait("select count(*)=6 from rejoin.results", 48)
        sys.addaudithook(offline_transports)
        import regen_work as work
        import resident_race
        resident_race._stage()
        resident_race.trial.daily._stage('worker')
        if phase == 'primary':
            import paired_submit
            for case in CASES:
                paired_submit.run(*endpoints(connect, case), case)
            sessions, memory = [], []
            for case in CASES:
                work.open_work(*endpoints(connect, case), case, actor, sessions, memory)
            assert len(sessions) == len(memory) == 6
            assert c.execute("""update rejoin.trial set staged=clock_timestamp()
                where staged is null""").rowcount == 1
            wait('select observed is not null from rejoin.trial', 34)
            assert [x.info.transaction_status.name for x in sessions] == ['IDLE']*3 + ['INTRANS']*3
            assert c.execute("""update rejoin.trial set stopping=clock_timestamp()
                where stopping is null""").rowcount == 1
            print('REGEN_CRASH_WINDOW', flush=True)
            os.kill(os.getpid(), signal.SIGKILL)
            raise RuntimeError('survived signal')
        wait('select staged is not null from rejoin.trial', 84)
        for case in CASES:
            work.observe(endpoints(connect, case)[1], case)
        assert c.execute("update rejoin.trial set observed=clock_timestamp() where observed is null").rowcount == 1
        # Wait across a UTC second so a stale copy cannot pass as a fresh write.
        time.sleep(2)
        for case in CASES:
            work.recover(*endpoints(connect, case), case, actor)
        # The original supervisor connection must also have vanished.
        wait("""select not exists(select 1 from pg_stat_activity a join rejoin.launch l
             on a.pid=l.backend where l.phase='primary' and a.datname=current_database())""", 14)
    assert c.execute("update rejoin.launch set done=clock_timestamp() where phase=%s and done is null",
                     (phase,)).rowcount == 1
    if phase == 'prepare':
        c.execute("update rejoin.trial set prepared=clock_timestamp()")
    elif phase == 'verify':
        assert set(c.execute("select phase,scenario from rejoin.results").fetchall()) == {
            (p, k) for p in PHASES for k in CASES}
        assert c.execute("""select count(*)=2 and bool_and(
            t.prepared<=s.entered and s.entered<=t.released and t.released<=s.running
            and s.running<t.staged and t.staged<=t.observed and t.observed<=t.stopping
            and case when s.phase='primary' then s.done is null
                     else t.stopping<s.done and s.done<=v.running end
            and v.running<v.done)
            from rejoin.trial t cross join rejoin.launch s cross join rejoin.launch v
            where s.phase in ('primary','standby') and v.phase='verify'""").fetchone() == (True,)
        assert c.execute("""update rejoin.trial set verified=clock_timestamp()
            where stamp=%s and verified is null and started=pg_postmaster_start_time()""",
            (stamp,)).rowcount == 1
        print('REGEN_VERIFIED', flush=True)
    print('REGEN_OK', phase, flush=True)


def main():
    if not __debug__ or os.geteuid() == 0 or len(sys.argv) != 1:
        raise RuntimeError('non-root trial only')
    sys.path[:0] = list(map(str, (ROOT, HERE, HERE/'tests', ROOT/'ai/tests')))
    import rejoin_entry as base
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin', HOME='/tmp', TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1', PYTHON_DOTENV_DISABLED='1',
                      EMLIS_CRON_CONTEXTS=str(ROOT/'stages'), PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase, stamp = env['REC_PHASE'], env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2', stamp)
    assert base.CASES == CASES and base.PHASES == PHASES
    if phase == 'primary':
        # The container init holds no database handles. It cannot close, commit,
        # or roll back an interrupted writer. Exit only after checking SIGKILL.
        pid = os.fork()
        if pid:
            child, status = os.waitpid(pid, 0)
            assert child == pid and os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
            os._exit(137)
    port = None
    if phase in SERVICES:
        assert env['PORT'] == '8080'
        port = socket.socket()
        port.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        port.bind(('0.0.0.0',8080))
        port.listen(64)
    connect = base.factory(env, phase, stamp)
    if phase == 'prepare':
        base.init(connect, stamp)
    with connect(base.CONTROL) as c:
        if phase == 'prepare':
            c.execute("""alter table rejoin.trial add column staged timestamptz,
                      add column observed timestamptz, add column stopping timestamptz""")
        assert c.execute("""select stamp=%s and started=pg_postmaster_start_time()
            from rejoin.trial""", (stamp,)).fetchone() == (True,)
        actor = str(uuid.uuid4())
        if c.execute("""insert into rejoin.launch(phase, actor, backend)
            values(%s,%s,pg_backend_pid()) on conflict(phase) do nothing""",
            (phase, actor)).rowcount:
            drive(connect, c, phase, stamp, actor)
        else:
            assert phase in SERVICES
            print('REGEN_REPLACEMENT_IDLE', flush=True)
    if port:
        while True:
            connection, _ = port.accept()
            connection.close()


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        report(exc)
        sys.exit(1)
