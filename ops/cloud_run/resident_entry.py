"""Two continuously scheduled services and two bounded jobs, one disposable PG17.

The standby polls for the leader lock from startup. Neither the verifier nor
the orchestration can unlock the first worker or promote the second.
"""
import hashlib
import importlib
import os
from pathlib import Path
import re
import select
import socket
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVICES = ('primary','standby')
PHASES = ('prepare',*SERVICES,'verify')
CASES = ('notice','report','loop')
CONTROL = 'emlis_disposable_control'
LOCK = 81733717


def connect_factory(env,phase,stamp):
    import psycopg
    from recover_entry import MARK, REGION, TARGET, credential
    local = env.get('REC_LOCAL') == 'yes'
    if local:
        assert not any(k in env for k in ('K_SERVICE','K_REVISION','CLOUD_RUN_JOB','CLOUD_RUN_EXECUTION'))
        endpoint = {'host':'pg','user':'fixture','password':'only-local-rehearsal'}
        endpoint['hostaddr'] = socket.gethostbyname(endpoint['host'])
    else:
        project, number = env['REC_PROJECT'], env['REC_NUMBER']
        assert hashlib.sha256(project.encode()).hexdigest() == TARGET
        assert re.fullmatch('[1-9][0-9]{4,19}',number)
        if phase in SERVICES:
            prefix = 'emlis-resident-'+phase+'-'+stamp
            assert env['K_SERVICE']==prefix and env['K_REVISION'].startswith(prefix+'-')
            assert 'CLOUD_RUN_JOB' not in env
        else:
            job = 'emlis-recover-'+phase+'-'+stamp
            assert env['CLOUD_RUN_JOB']==job and env['CLOUD_RUN_EXECUTION'].startswith(job+'-')
            assert env['CLOUD_RUN_TASK_ATTEMPT']=='0' and env['CLOUD_RUN_TASK_COUNT']=='1'
        name = MARK + stamp
        path = '/cloudsql/'+project+':'+REGION+':'+name
        endpoint = {'host':path,'user':'postgres','password':credential(number,name)}

    def connect(name):
        from failover_entry import ensure
        assert name in ('postgres',CONTROL,*['emlis_disposable_'+k for k in CASES])
        for i in range(8):
            try:
                return ensure(psycopg.connect(**endpoint,dbname=name,autocommit=True,connect_timeout=8,
                   application_name='emlis-resident-'+phase,sslmode='disable',prepare_threshold=None))
            except psycopg.OperationalError:
                if i==7:
                    raise
                time.sleep(3)
    return connect


def setup(connect,stamp):
    with connect('postgres') as c:
        for name in (CONTROL,*['emlis_disposable_'+k for k in CASES]):
            c.execute('create database '+name)
    with connect(CONTROL) as c:
        c.execute("""create schema resident;
        create table resident.work(
            id int primary key check(id=1), stamp text not null, started timestamptz not null,
            state text not null, generation int not null default 0, actor uuid,
            blocked timestamptz, approved timestamptz, armed timestamptz,
            taken timestamptz, restored timestamptz, lost boolean not null default false);
        create table resident.launches(
            role text primary key, actor uuid not null unique, backend integer not null,
            entered timestamptz not null default clock_timestamp());
        create table resident.results(
            role text references resident.launches(role), item text not null,
            primary key(role,item));""")
        c.execute("""insert into resident.work(id,stamp,started,state)
            values(1,%s,pg_postmaster_start_time(),'new')""",(stamp,))


def waiting(port):
    # There is no application endpoint. The listener is only for startup.
    # A replacement instance must not repeat the assigned work.
    while True:
        conn,_ = port.accept()
        conn.close()


def has_lock(c):
    return c.execute('select pg_try_advisory_lock(%s)',(LOCK,)).fetchone()==(True,)


def cases(connect,c,phase,actor,local):
    from durable_entry import offline_transports
    generation = PHASES.index(phase)
    names = CASES[::-1] if phase=='standby' else CASES
    for item in names:
        assert c.execute('select actor=%s and generation=%s from resident.work',
                         (actor,generation)).fetchone()==(True,)
        interrupt = phase=='primary' and item=='loop'
        reader,writer = os.pipe()
        sys.stdout.flush()
        sys.stderr.flush()
        pid = os.fork()
        if not pid:
            try:
                # All children discard inherited access to the control session.
                os.closerange(3,writer)
                os.closerange(writer+1,1048576)
                sys.addaudithook(offline_transports)
                module = importlib.import_module('resident_'+item)
                def own():
                    return connect('emlis_disposable_'+item)
                def hold():
                    assert interrupt
                    os.write(writer,b'H')
                    time.sleep(95)
                    raise TimeoutError('missing termination')
                with own() as db:
                    options = {'hold':hold} if interrupt else {}
                    module.run(db,phase,open_same=own,**options)
                    assert db.info.transaction_status.name=='IDLE' and not interrupt
                os._exit(0)
            except BaseException as exc:
                trace(exc)
                os._exit(91)
        os.close(writer)
        if interrupt:
            assert select.select([reader],[],[],75)[0] and os.read(reader,1)==b'H'
            assert c.execute("""update resident.work set armed=clock_timestamp()
                where state='active' and approved is not null and actor=%s and generation=1""",
                (actor,)).rowcount==1
            c.execute('begin')
            assert c.execute("update resident.work set state='invalid',lost=true").rowcount==1
            assert c.info.transaction_status.name=='INTRANS'
            print('RESIDENT_CRASH_WINDOW',flush=True)
            if local:
                time.sleep(85)
                raise TimeoutError('no external stop')
            # Cloud Run terminates all processes when its PID 1 goes away.
            # The application worker is still in the middle of its claim.
            os._exit(86)
        os.close(reader)
        child,code = os.waitpid(pid,0)
        assert child==pid and os.WIFEXITED(code) and os.WEXITSTATUS(code)==0
        assert c.execute("""insert into resident.results select %s,%s from resident.work
             where actor=%s and generation=%s""",(phase,item,actor,generation)).rowcount==1
        print('RESIDENT_CASE_OK',phase,item,flush=True)


def drive(connect,c,phase,actor,local):
    from failover_entry import wait_for
    def test(statement):
        return c.execute('select '+statement+' from resident.work').fetchone()==(True,)
    if phase=='prepare':
        wait_for(lambda:has_lock(c),5)
        c.execute('update resident.work set actor=%s',(actor,))
        cases(connect,c,phase,actor,local)
        assert c.execute("update resident.work set state='ready' where state='new'").rowcount==1
    elif phase=='primary':
        wait_for(lambda:has_lock(c),5)
        assert c.execute("""update resident.work set generation=1,actor=%s,state='active'
            where state='ready' and generation=0""",(actor,)).rowcount==1
        wait_for(lambda:test('approved is not null'),330)
        cases(connect,c,phase,actor,local)
        raise RuntimeError('unexpected return')
    elif phase=='standby':
        wait_for(lambda:test("state='active'"),150)
        assert not has_lock(c)
        assert c.execute("""update resident.work set blocked=clock_timestamp()
            where generation=1 and state='active' and actor<>%s and blocked is null""",(actor,)).rowcount==1
        print('RESIDENT_STANDBY_WAITING',flush=True)
        wait_for(lambda:has_lock(c),320)
        old, = c.execute("""select actor from resident.work where state='active' and actor<>%s
            and not lost and blocked<=approved and approved<=armed and generation=1
            and armed>=clock_timestamp()-interval '60 seconds' and started=pg_postmaster_start_time()""",
            (actor,)).fetchone()
        assert c.execute("""update resident.work set generation=2,actor=%s,state='recovering',
            taken=clock_timestamp() where actor=%s and generation=1""",(actor,old)).rowcount==1
        assert c.execute("""update resident.work set state='stale'
            where actor=%s and generation=1""",(old,)).rowcount==0
        print('RESIDENT_OWNER_CHANGED',flush=True)
        cases(connect,c,phase,actor,local)
        assert c.execute("""update resident.work set restored=clock_timestamp(),state='restored'
            where actor=%s and generation=2""",(actor,)).rowcount==1
    else:
        assert phase=='verify'
        # This authorizes the start of the rehearsal only. From this point
        # through takeover the independent verifier performs only reads.
        wait_for(lambda:test('blocked is not null'),45)
        assert c.execute("""update resident.work set approved=clock_timestamp()
            where state='active' and generation=1 and armed is null and approved is null""").rowcount==1
        wait_for(lambda:test("state='restored'"),173)
        wait_for(lambda:has_lock(c),5)
        assert c.execute("""select a.actor<>b.actor and a.backend<>b.backend and b.actor=w.actor
            and a.entered<=w.blocked and b.entered<=w.blocked and w.blocked<=w.approved
            and w.approved<=w.armed and w.armed<=w.taken and w.taken<=w.armed+interval '60 seconds'
            and w.taken<=w.restored and w.started=pg_postmaster_start_time() and not w.lost
            from resident.work w cross join resident.launches a cross join resident.launches b
            where a.role='primary' and b.role='standby'""").fetchone()==(True,)
        assert c.execute("""update resident.work set state='verifying',generation=3,actor=%s
            where state='restored' and generation=2""",(actor,)).rowcount==1
        cases(connect,c,phase,actor,local)
        assert set(c.execute('select role,item from resident.results').fetchall())=={
            (p,k) for p in PHASES for k in CASES if (p,k)!=('primary','loop')}
        assert c.execute("""update resident.work set state='verified'
            where generation=3 and actor=%s""",(actor,)).rowcount==1
        print('RESIDENT_VERIFIED',flush=True)


def main():
    assert __debug__ and os.geteuid()!=0 and len(sys.argv)==1
    sys.path[:0]=list(map(str,(ROOT,HERE,HERE/'tests',ROOT/'ai/tests')))
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1',
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase,stamp=env['REC_PHASE'],env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2',stamp)
    port = None
    if phase in SERVICES:
        assert env['PORT']=='8080'
        port = socket.socket()
        port.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        port.bind(('0.0.0.0',8080))
        port.listen(64)
    connect = connect_factory(env,phase,stamp)
    if phase=='prepare':
        setup(connect,stamp)
    actor = uuid.uuid4()
    with connect(CONTROL) as ctl:
        assert ctl.execute("""select stamp=%s and started=pg_postmaster_start_time()
            from resident.work""",(stamp,)).fetchone()==(True,)
        if ctl.execute("""insert into resident.launches(role,actor,backend)
            values(%s,%s,pg_backend_pid()) on conflict(role) do nothing""",(phase,actor)).rowcount:
            drive(connect,ctl,phase,actor,env.get('REC_LOCAL')=='yes')
            print('RESIDENT_OK',phase,flush=True)
        else:
            assert phase in SERVICES
            print('RESIDENT_REPLACEMENT_IDLE',flush=True)
    if port is not None:
        waiting(port)


def trace(exc):
    tb = exc.__traceback__
    while tb:
        name=Path(tb.tb_frame.f_code.co_filename).name
        if re.fullmatch(r'(?:resident|failover|durable|recover|astor|api)_[a-z_]+\.py',name):
            print('RESIDENT_TRACE',name,tb.tb_lineno,flush=True)
        tb=tb.tb_next
    print('RESIDENT_STOP',type(exc).__name__,flush=True)


if __name__=='__main__':
    try:
        main()
    except BaseException as exc:
        trace(exc)
        sys.exit(1)
