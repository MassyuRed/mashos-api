"""Fixed recovery phases. Only the parent owns the PostgreSQL connection."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib import request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PHASES = ('accept','reply','resume','fallback','restore')
REGION = 'asia-northeast1'
TARGET = 'd3119c0afbf2553bb12603a2bbc8bb65fe36488106747a280669ec645f271faf'
DBNAME = 'emlis_disposable_trial'
MARK = 'emlis-r-'


class Direct(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def credential(number, name):
    direct = request.build_opener(request.ProxyHandler({}), Direct())
    meta = request.Request('http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token',
                           headers={'Metadata-Flavor':'Google'})
    with direct.open(meta,timeout=20) as response:
        token = json.load(response)['access_token']
    url = ('https://secretmanager.googleapis.com/v1/projects/'+number+'/secrets/'+name+'/versions/1:access')
    with direct.open(request.Request(url, headers={'Authorization':'Bearer '+token}),timeout=20) as response:
        secret = json.load(response)
    assert secret['name'].endswith('/secrets/'+name+'/versions/1')
    value = base64.b64decode(secret['payload']['data'],validate=True).decode('ascii')
    assert re.fullmatch('[a-zA-Z0-9]{56}',value)
    return value


def connection(env, phase, stamp):
    import psycopg
    if env.get('REC_LOCAL')=='yes':
        assert not any(k in env for k in ('K_SERVICE','CLOUD_RUN_JOB','CLOUD_RUN_EXECUTION'))
        endpoint = {'host':'pg','user':'fixture','password':'only-local-rehearsal'}
    else:
        project, number = env['REC_PROJECT'], env['REC_NUMBER']
        assert hashlib.sha256(project.encode()).hexdigest()==TARGET and re.fullmatch('[1-9][0-9]{4,19}',number)
        name = MARK+stamp
        assert env['CLOUD_RUN_JOB']=='emlis-recover-'+phase+'-'+stamp
        assert env['CLOUD_RUN_EXECUTION'].startswith(env['CLOUD_RUN_JOB']+'-')
        assert env['CLOUD_RUN_TASK_ATTEMPT']=='0' and env['CLOUD_RUN_TASK_COUNT']=='1'
        path = '/cloudsql/'+project+':'+REGION+':'+name
        endpoint = {'host':path,'user':'postgres','password':credential(number,name)}
    def open_db(dbname):
        # Only connection establishment may wait for the Cloud SQL socket.
        for attempt in range(8):
            try:
                return psycopg.connect(**endpoint,dbname=dbname,autocommit=True,connect_timeout=8,
                       application_name='emlis-recovery-'+phase,sslmode='disable',prepare_threshold=None)
            except psycopg.OperationalError:
                if attempt==7: raise
                time.sleep(3)
    if phase=='accept':
        with open_db('postgres') as admin:
            assert admin.info.server_version//10000==17
            assert not admin.execute('select 1 from pg_database where datname=%s',(DBNAME,)).fetchall()
            admin.execute('create database '+DBNAME)
    return open_db(DBNAME)


def perform(conn, phase, stamp, run):
    from recover_db import Db
    from recover_diary import submit, commit, resume, verify, checkpoint
    db = Db(conn)
    assert conn.info.dbname==DBNAME and conn.autocommit
    conn.execute("set synchronous_commit = 'on'")
    assert conn.execute("select current_setting('fsync')='on' and current_setting('synchronous_commit')='on'").fetchone()==(True,)
    # A different database server start is required after the reply commit.
    start, = conn.execute('select pg_postmaster_start_time()').fetchone()
    assert conn.execute('select pg_try_advisory_lock(78509241)').fetchone()==(True,)
    slot = PHASES.index(phase)
    db.prepare(first=slot==0)
    if slot==0:
        conn.execute("""create table recovery_model.trial_checks (
            step int primary key, stamp text not null, launch text unique not null, started timestamptz not null,
            items jsonb not null, digest text not null)""")
        conn.execute('revoke all on recovery_model.trial_checks from public,anon,authenticated,service_role')
        items = submit(db)
    else:
        record = conn.execute("""select step,stamp,launch,started,items,digest
            from recovery_model.trial_checks order by step""").fetchall()
        assert len(record)==slot and all(v[0]==i and v[1]==stamp and v[2]!=run for i,v in enumerate(record))
        _,_,_,previous,items,digest = record[-1]
        assert checkpoint(db,items)==digest
        if phase=='reply':
            commit(db,items)
        elif phase=='resume':
            assert start>previous
            resume(db,items)
            verify(db,items)
        else:
            from recover_old import rollback, restore
            if phase=='fallback':
                rollback(db,items)
            else:
                restore(db,items)
            assert checkpoint(db,items)==digest
    after = checkpoint(db,items)
    conn.execute("""insert into recovery_model.trial_checks values (%s,%s,%s,%s,%s::jsonb,%s)""",
                 (slot,stamp,run,start,json.dumps(items),after))
    assert conn.execute('select count(distinct launch) from recovery_model.trial_checks').fetchone()==(slot+1,)
    assert conn.info.transaction_status.name=='IDLE'
    print('RECOVERY_OK',phase,flush=True)
    # The container's PID 1 terminates with an open DB session. No atexit,
    # graceful server shutdown, in-memory handover or disk shared by clients.
    os._exit(0)


def main():
    assert __debug__ and len(sys.argv)==1 and os.geteuid()!=0
    sys.path[:0]=list(map(str,(ROOT,HERE,HERE/'tests',ROOT/'ai/tests')))
    env=dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1',
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    phase, stamp = env['REC_PHASE'],env['REC_STAMP']
    assert phase in PHASES and re.fullmatch('t[1-9][0-9]{3,19}-2',stamp)
    run = hashlib.sha256(env.get('CLOUD_RUN_EXECUTION',phase).encode()).hexdigest()
    perform(connection(env,phase,stamp),phase,stamp,run)


if __name__=='__main__':
    try:
        main()
    except BaseException as exc:
        tb = exc.__traceback__
        while tb is not None:
            fn = Path(tb.tb_frame.f_code.co_filename).name
            if re.fullmatch(r'(?:test|link|recover)_[a-z_]+\.py',fn):
                print('RECOVERY_TRACE',fn,tb.tb_lineno,flush=True)
            tb = tb.tb_next
        sys.exit('RECOVERY_STOP '+type(exc).__name__)
