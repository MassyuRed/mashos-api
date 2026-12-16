"""Run the change/recompute race with independent Cloud Run services or local processes."""
import os
from pathlib import Path
import re
import socket
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVICES = ('primary','standby')
PHASES = ('prepare',*SERVICES,'verify')
CASES = ('edit','delete','secret')


def main():
    if not __debug__ or os.geteuid()==0 or len(sys.argv)!=1:
        raise RuntimeError('non-root isolated trial required')
    sys.path[:0] = list(map(str, (ROOT,HERE,HERE/'tests',ROOT/'ai/tests')))
    import rejoin_entry as base
    from durable_entry import offline_transports
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1',
                      EMLIS_CRON_CONTEXTS=str(ROOT/'stages'),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase,stamp = env['REC_PHASE'],env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2',stamp)
    port = None
    if phase in SERVICES:
        assert env['PORT']=='8080'
        port=socket.socket()
        port.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        port.bind(('0.0.0.0',8080))
        port.listen(64)
    connect = base.factory(env,phase,stamp)
    sys.addaudithook(offline_transports)
    import resident_race
    resident_race._stage()
    resident_race.trial.daily._stage('worker')
    import refresh_work as work
    assert work.CASES==CASES
    if phase=='prepare':
        with connect('postgres') as admin:
            assert not admin.execute('select 1 from pg_database where datname=%s',(base.CONTROL,)).fetchall()
            admin.execute('create database '+base.CONTROL)
    with connect(base.CONTROL) as c:
        c.execute("set statement_timeout='16s'")
        if phase=='prepare':
            work.store.install(c,stamp)
        assert c.execute("""select stamp=%s and db_start=pg_postmaster_start_time()
                       from refresh.trial""",(stamp,)).fetchone()==(True,)
        assert c.execute("insert into refresh.launch(phase,backend) values(%s,pg_backend_pid())",
                         (phase,)).rowcount==1
        if phase in SERVICES:
            work.wait(c,'select released is not null from refresh.trial',seconds=335)
        if phase=='verify':
            work.wait(c,"""select count(*)=2 and count(distinct l.backend)=2 from refresh.launch l
                join pg_stat_activity a on a.pid=l.backend and a.datname=current_database()
                  and a.application_name='emlis-resident-'||l.phase
                where l.phase in ('primary','standby') and l.started is null""",seconds=56)
            assert c.execute("""update refresh.trial set released=clock_timestamp()
                 where released is null and exists(select from refresh.launch
                 where phase='prepare' and done is not null)""").rowcount==1
            work.wait(c,"""select count(*)=2 from refresh.launch
                where phase in ('primary','standby') and done is not null""",seconds=171)
        assert c.execute("update refresh.launch set started=clock_timestamp() where phase=%s and started is null",
                         (phase,)).rowcount==1
        getattr(work,phase)(c)
        assert c.execute("update refresh.launch set done=clock_timestamp() where phase=%s and done is null",
                         (phase,)).rowcount==1
        if phase=='verify':
            assert c.execute("""select count(*)=4 and bool_and(entered<=started and started<=done)
                from refresh.launch""").fetchone()==(True,)
            assert c.execute("""select count(*)=2 from refresh.launch l join pg_stat_activity a
                on a.pid=l.backend and a.datname=current_database() and a.application_name='emlis-resident-'||l.phase
                where l.phase in ('primary','standby')""").fetchone()==(True,)
            assert c.execute("""update refresh.trial set verified=clock_timestamp()
                where stamp=%s and db_start=pg_postmaster_start_time() and verified is null""",(stamp,)).rowcount==1
            print('REFRESH_VERIFIED',flush=True)
        print('REFRESH_OK',phase,flush=True)
        if port:
            while True:
                connection,_=port.accept()
                connection.close()


if __name__=='__main__':
    try:
        main()
    except BaseException as exc:
        tb=exc.__traceback__
        while tb:
            name=Path(tb.tb_frame.f_code.co_filename).name
            if re.fullmatch(r'[a-z_]+\.py',name):
                print('REFRESH_TRACE',name,tb.tb_lineno,flush=True)
            tb=tb.tb_next
        print('REFRESH_STOP',type(exc).__name__,flush=True)
        sys.exit(1)
