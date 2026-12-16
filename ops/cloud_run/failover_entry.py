"""Crash the active worker while a different running worker waits on PostgreSQL.

The owner connection holds a session lock over the entire work unit. Normal
job launch, cleanup and the verifier cannot grant ownership or start a retry.
"""
import hashlib
import importlib
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CASES = ('snapshot', 'report', 'notice')
PHASES = ('prepare','primary','standby','verify')
CONTROL = 'emlis_disposable_control'
LOCK = 81733715


def trace(exc):
    tb = exc.__traceback__
    while tb is not None:
        name = Path(tb.tb_frame.f_code.co_filename).name
        if re.fullmatch(r'(?:durable|failover|recover|astor|api)_[a-z_]+\.py',name):
            print('FAILOVER_TRACE',name,tb.tb_lineno,flush=True)
        tb = tb.tb_next
    print('FAILOVER_STOP',type(exc).__name__,flush=True)


def ensure(c):
    assert c.autocommit and c.info.server_version // 10000 == 17
    c.execute("set synchronous_commit='on'")
    assert c.execute("""select current_setting('fsync')='on' and
                current_setting('synchronous_commit')='on'""").fetchone() == (True,)
    return c


def initialize(connect, stamp, launch):
    names = [CONTROL] + ['emlis_disposable_'+n for n in CASES]
    with ensure(connect('postgres')) as c:
        assert not c.execute("select 1 from pg_database where datname=any(%s)",(names,)).fetchone()
        for name in names:
            c.execute("create database "+name)
    with ensure(connect(CONTROL)) as ctl:
        ctl.execute("""create schema rehearsal;
            create table rehearsal.launches(
                phase text primary key, launch text not null unique,
                backend integer not null, entered timestamptz not null default clock_timestamp());
            create table rehearsal.work(
                id int primary key check(id=1), stamp text not null, db_started timestamptz not null,
                generation int not null default 0, state text not null, actor text,
                waiting text, saw_busy timestamptz, armed timestamptz, taken timestamptz,
                done timestamptz, lost_write boolean not null default false);
            create table rehearsal.results(
                phase text references rehearsal.launches, item text, primary key(phase,item))""")
        ctl.execute("insert into rehearsal.work(id,stamp,db_started,state) values(1,%s,pg_postmaster_start_time(),'new')",(stamp,))
        enter(ctl,'prepare',launch,stamp)


def enter(c,phase,launch,stamp):
    assert c.info.dbname==CONTROL
    assert c.execute("""select stamp=%s and db_started=pg_postmaster_start_time()
        from rehearsal.work where id=1""",(stamp,)).fetchone()==(True,)
    c.execute('insert into rehearsal.launches(phase,launch,backend) values(%s,%s,pg_backend_pid())',
              (phase,launch))


def tasks(connect,ctl,phase,launch,epoch):
    from durable_entry import offline_transports
    for case in CASES:
        assert ctl.execute("select actor=%s and generation=%s from rehearsal.work",
                           (launch,epoch)).fetchone()==(True,)
        sys.stdout.flush()
        sys.stderr.flush()
        pid = os.fork()
        if pid == 0:
            try:
                # Each child opens fresh PG sessions and has no copy of the
                # parent's live lock socket. No external push traffic.
                os.closerange(3,1048576)
                sys.addaudithook(offline_transports)
                module = importlib.import_module('failover_'+case)
                name = 'emlis_disposable_'+case
                def own():
                    db = ensure(connect(name))
                    assert db.info.dbname==name
                    return db
                with own() as db:
                    if case in ('snapshot','report'):
                        module.run(db,phase,open_same=own)
                    else:
                        module.run(db,phase)
                    assert db.info.transaction_status.name=='IDLE'
                os._exit(0)
            except BaseException as exc:
                trace(exc)
                os._exit(91)
        child,code = os.waitpid(pid,0)
        assert child==pid and os.WIFEXITED(code) and os.WEXITSTATUS(code)==0
        assert ctl.execute("""insert into rehearsal.results select %s,%s from rehearsal.work
                  where actor=%s and generation=%s""",(phase,case,launch,epoch)).rowcount==1
        print('FAILOVER_CASE_OK',phase,case,flush=True)


def claim(c):
    return c.execute("select pg_try_advisory_lock(%s)",(LOCK,)).fetchone()==(True,)


def wait_for(check,limit):
    end=time.monotonic()+limit
    while time.monotonic()<end:
        if check():
            return
        time.sleep(0.25)
    raise TimeoutError('phase timed out')


def primary(connect,c,launch,local):
    assert claim(c)
    assert c.execute("""update rehearsal.work set actor=%s,generation=1,state='active'
        where state='ready' and generation=0""",(launch,)).rowcount==1
    tasks(connect,c,'primary',launch,1)
    # The peer must have been running and actually refused the lock before
    # the crash. It receives no signal or call to promote it afterwards.
    wait_for(lambda:c.execute("select saw_busy is not null from rehearsal.work").fetchone()==(True,),105)
    assert c.execute("""update rehearsal.work set armed=clock_timestamp()
        where state='active' and actor=%s and waiting<>actor and saw_busy is not null""",(launch,)).rowcount==1
    c.execute('begin')
    assert c.execute("update rehearsal.work set lost_write=true,state='prematurely_done' where id=1").rowcount==1
    assert c.info.transaction_status.name=='INTRANS'
    print("FAILOVER_CRASH_WINDOW",flush=True)
    if local:
        # The isolated test driver kills the entire active container.
        time.sleep(90)
        raise TimeoutError('crash injection missing')
    # PID 1 abruptly exits with a non-zero status. No COMMIT, unlock,
    # signal to the standby, normal shutdown or retry of this task.
    os._exit(86)


def standby(connect,c,launch):
    wait_for(lambda:c.execute("select state='active' from rehearsal.work").fetchone()==(True,),105)
    assert not claim(c)
    assert c.execute("""update rehearsal.work set waiting=%s,saw_busy=clock_timestamp()
        where state='active' and generation=1 and actor<>%s and waiting is null
        and armed is null""",(launch,launch)).rowcount==1
    wait_for(lambda:claim(c),125)
    # Lock release alone is insufficient. Require the exact previous work,
    # prior refusal, no uncommitted writes and an unchanged DB epoch.
    prior, = c.execute("""select actor from rehearsal.work where state='active' and waiting=%s
        and actor<>(%s) and generation=1 and not lost_write and db_started=pg_postmaster_start_time()
        and armed>=saw_busy and armed>=clock_timestamp()-interval '60 seconds'""",(launch,launch)).fetchone()
    assert c.execute("""update rehearsal.work set generation=2,state='resuming',actor=%s,taken=clock_timestamp()
        where state='active' and actor=%s and generation=1 and waiting=%s""",(launch,prior,launch)).rowcount==1
    assert c.execute("""update rehearsal.work set state='stale' where actor=%s and generation=1""",
                     (prior,)).rowcount==0
    print('FAILOVER_AUTO_CLAIM',flush=True)
    tasks(connect,c,'standby',launch,2)
    assert c.execute("""update rehearsal.work set state='done',done=clock_timestamp()
        where actor=%s and generation=2 and state='resuming'""",(launch,)).rowcount==1


def verify(connect,c,launch):
    assert claim(c)
    assert c.execute("""select count(*)=4 and count(distinct launch)=4 from rehearsal.launches""").fetchone()==(True,)
    assert c.execute("""select a.backend<>b.backend and a.launch<>b.launch and b.launch=w.actor
        and b.launch=w.waiting and b.entered<=w.saw_busy and a.entered<=w.saw_busy
        and w.saw_busy<=w.armed and w.armed<=w.taken and w.taken<=w.armed+interval '60 seconds'
        and w.taken<=w.done and not lost_write and generation=2 and state='done'
        from rehearsal.work w cross join rehearsal.launches a cross join rehearsal.launches b
        where a.phase='primary' and b.phase='standby'""").fetchone()==(True,)
    assert c.execute("""update rehearsal.work set actor=%s,state='checking',generation=3
        where state='done' and generation=2""",(launch,)).rowcount==1
    tasks(connect,c,'verify',launch,3)
    assert set(c.execute("select phase,item from rehearsal.results").fetchall())=={
        (p,item) for p in PHASES for item in CASES}
    assert c.execute("""update rehearsal.work set state='verified'
        where actor=%s and state='checking' and generation=3""",(launch,)).rowcount==1
    print('FAILOVER_VERIFIED',flush=True)


def perform(connect,phase,stamp,launch,local):
    if phase=='prepare':
        initialize(connect,stamp,launch)
    with ensure(connect(CONTROL)) as c:
        if phase=='prepare':
            assert claim(c)
            assert c.execute("update rehearsal.work set actor=%s where state='new'",(launch,)).rowcount==1
            tasks(connect,c,phase,launch,0)
            assert c.execute("update rehearsal.work set state='ready' where state='new'").rowcount==1
        else:
            enter(c,phase,launch,stamp)
            if phase=='primary':
                primary(connect,c,launch,local)
            elif phase=='standby':
                standby(connect,c,launch)
            else:
                assert phase=='verify'
                verify(connect,c,launch)
    print('FAILOVER_OK',phase,flush=True)


def main():
    assert __debug__ and len(sys.argv)==1 and os.geteuid()!=0
    sys.path[:0]=list(map(str,(ROOT,HERE,HERE/'tests',ROOT/'ai/tests')))
    from durable_entry import connector
    env=dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1',
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase,stamp=env['REC_PHASE'],env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2',stamp)
    launch=hashlib.sha256(env.get('CLOUD_RUN_EXECUTION',phase).encode()).hexdigest()
    perform(connector(env,phase,stamp),phase,stamp,launch,env.get('REC_LOCAL')=='yes')


if __name__=='__main__':
    try:
        main()
    except BaseException as exc:
        trace(exc)
        sys.exit(1)
