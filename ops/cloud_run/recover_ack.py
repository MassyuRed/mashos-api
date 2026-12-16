"""Additional local PG17 check. Run this file with no arguments, outside Cloud Run.

Uses an empty loopback-only cluster with generated credentials. The short-lived
client process kills itself after the targeted query and before replying to
the staged child. Signal exit alone does not qualify as a successful check.
"""
import json
import os
from pathlib import Path
import resource
import runpy
import secrets
import signal
import socket
import subprocess
import sys
import tempfile

import psycopg

HERE = Path(__file__).resolve().parent
PHASES = ('begin','pre','api0','api1','api2','reply0','reply1','reply2','read')


def local():
    assert __debug__ and os.geteuid()!=0 and 'CLOUD_RUN_JOB' not in os.environ
    bins=Path(os.environ['EMLIS_STANDALONE_PG_BIN']).resolve(strict=True)
    assert subprocess.check_output([bins/'postgres','--version']).startswith(b'postgres (PostgreSQL) 17.')
    base=dict(HOME=os.environ['HOME'],PATH=os.environ['PATH'],LC_ALL='C.UTF-8',PYTHON_DOTENV_DISABLED='1')
    password=secrets.token_hex(24)
    package=runpy.run_path(str(HERE/'recover_bundle.py'))
    files=package['bundle']()
    with tempfile.TemporaryDirectory(prefix='emlis-local-') as root:
        temp=Path(root)
        key=temp/'key'
        data=temp/'cluster'
        for name,content in files.items():
            target=temp/'sample'/name
            assert target.resolve().is_relative_to(temp/'sample')
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(content)
        key.write_text(password+'\n')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port=probe.getsockname()[1]
        def run(*args):
            subprocess.run(args,check=True,env=base,timeout=70,stdout=subprocess.DEVNULL)
        run(bins/'initdb','-D',data,'-U','fixture_admin','--no-locale','-E','UTF8',
            '--auth-host=scram-sha-256','--auth-local=reject','--pwfile='+str(key))
        key.unlink()
        def boot():
            run(bins/'pg_ctl','start','-D',data,'-l',temp/'pg.log','-w','-o',
                f"-k '' -h 127.0.0.1 -p {port} -c jit=off -c log_min_error_statement=panic")
        boot()
        try:
            env=dict(base,FIXTURE_PORT=str(port),LOCAL_KEY=password)
            for phase in PHASES:
                r=subprocess.run([sys.executable,'-B',str(HERE/'recover_ack.py'),phase],cwd=temp/'sample',
                                 env=env,timeout=210,capture_output=True,text=True)
                if phase in ('begin','read'):
                    assert r.returncode==0 and ('OK '+phase) in r.stdout.splitlines(),phase
                else:
                    assert r.returncode==-signal.SIGKILL and ('lost acknowledgement at '+phase) in r.stdout.splitlines(),phase
                print('CHECKED',phase,flush=True)
                if phase=='reply2':
                    run(bins/'pg_ctl','-D',data,'stop','-m','immediate','-w')
                    boot()
        finally:
            if (data/'postmaster.pid').exists():
                run(bins/'pg_ctl','-D',data,'stop','-m','fast','-w')


def child(phase):
    assert __debug__ and phase in PHASES and 'CLOUD_RUN_JOB' not in os.environ
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    from uuid import uuid4
    root=Path.cwd()
    src=root/'ops/cloud_run'
    assert root.name=='sample' and root.parent.name.startswith('emlis-local-') and (root.parent/'cluster/PG_VERSION').read_text().strip()=='17'
    sys.path[:0]=list(map(str,(root,src,src/'tests',root/'ai/tests')))
    from recover_db import Db
    from recover_diary import diary,rows,follow,_pending,_committed,resume,verify
    opt=dict(host="127.0.0.1",user="fixture",port=int(os.environ['FIXTURE_PORT']),password=os.environ.pop("LOCAL_KEY"),autocommit=True,prepare_threshold=None)
    if phase=='begin':
        with psycopg.connect(**dict(opt,dbname='postgres',user='fixture_admin')) as admin:
            admin.execute(psycopg.sql.SQL('create role fixture login createdb createrole nosuperuser nobypassrls password {}').format(psycopg.sql.Literal(opt['password'])))
        with psycopg.connect(dbname='postgres',**opt) as admin:
            admin.execute('create database ack_trial')
    conn=psycopg.connect(dbname='ack_trial',**opt)
    db=Db(conn)
    db.prepare(phase=='begin')
    if phase=='begin':
        conn.execute('create table ack_fixture (seq int, meta jsonb)')
        for i,tier in enumerate(diary.TIERS):
            user=str(uuid4())
            rows(db,'insert into auth.users values ($1)',user)
            rows(db,'insert into public.profiles values ($1,$2)',user,tier)
            viewer,muted=(follow(db,user)['viewer_user_id'] for _ in range(2))
            rows(db,'insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled) values ($1,$2,false)',muted,user)
            m=dict(user=user,receipt=str(uuid4()),tier=tier,viewer=viewer,muted=muted,notify=False)
            conn.execute('insert into ack_fixture values (%s,%s::jsonb)',(i,json.dumps(m)))
        return
    metas=[r[0] for r in conn.execute("select meta from ack_fixture order by seq").fetchall()]
    if phase!='pre' and not phase.startswith('api'):
        for m in metas:m['key']=diary._record(db,m)
    original=db.query
    def abrupt(sql,params=(),role=None,*,error_message=False):
        r=original(sql,params,role,error_message=error_message)
        trigger='emlis_submit_once(' in sql if not phase.startswith('reply') else ('emlis_initial_job_commit(' in sql and 'OBSERVATION' in str(params))
        if trigger and phase.startswith('reply') and r.get('code') in ('42501','P9901'):
            return r
        if trigger:
            assert 'code' not in r
            if phase.startswith('reply'):
                assert conn.execute("select count(*) from recovery_model.jobs where state='done'").fetchone()==(int(phase[-1])+1,)
            print('lost acknowledgement at',phase,flush=True)
            os.kill(os.getpid(),signal.SIGKILL)
        return r
    if phase=='pre':
        conn.execute('BEGIN')
        db.query=abrupt
        diary._run(db,metas[0],'api','submit')
        raise AssertionError('missing precommit')
    if phase.startswith('api'):
        i=int(phase[-1])
        for table in ('public.emotions','recovery_model.receipts','recovery_model.jobs'):
            assert conn.execute('select count(*) from '+table).fetchone()==(i,)
        db.query=abrupt
        diary._run(db,metas[i],'api','submit')
        raise AssertionError('missing api')
    if phase.startswith('reply'):
        i=int(phase[-1])
        assert conn.execute("select count(*) from recovery_model.jobs where state='done'").fetchone()==(i,)
        ready=conn.execute("select input_id::text from recovery_model.jobs where state='queued' order by ready_at,input_id").fetchone()[0]
        m=next(m for m in metas if m['key']==ready)
        db.query=abrupt
        diary._run(db,m,'worker','commit')
        raise AssertionError('missing commit')
    assert phase=='read'
    _committed(db,metas)
    _pending(db,metas)
    resume(db,metas)
    verify(db,metas)


if __name__=='__main__':
    if len(sys.argv)==1:
        local()
    elif len(sys.argv)==2:
        child(sys.argv[1])
        print('OK',sys.argv[1],flush=True)
    else:
        raise SystemExit(64)
