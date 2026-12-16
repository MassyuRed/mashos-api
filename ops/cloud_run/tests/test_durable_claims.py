"""Optional offline cross-connection check. Fresh local PostgreSQL only."""
import os
import runpy
import secrets
import socket
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest

ROOT=Path(__file__).resolve().parents[1]
dispatch=runpy.run_path(str(ROOT/'durable_dispatch.py'))
Request,prepare,begin_send,reconcile=(dispatch[k] for k in ('Request','prepare','begin_send','reconcile'))

def check(open_conn):
    with open_conn() as conn:
        conn.execute((ROOT/'durable_push.sql').read_text())
        def fixture():
            uid=uuid.uuid4()
            conn.execute("insert into trial_push.settings values (%s,true,'12:00','Asia/Tokyo')",(uid,))
            ids=[conn.execute("""insert into trial_push.candidates(user_id,distribution_key,report_family,created_at)
            values (%s,'2026-11-01','fixture_eligible',now()) returning id""",(uid,)).fetchone()[0]]
            r=Request.build(uid,"example","example","test",{'distribution_key':'2026-11-01'})
            return uid,ids,r
        for _ in range(8):
            uid,ids,r=fixture()
            ready=threading.Barrier(4,timeout=12)
            # All four clients must have seen the same prepared row before
            # any is allowed to request permission for this delivery.
            def sender(_):
                with open_conn() as c:
                    attempt=prepare(c,r,ids)
                    assert attempt
                    ready.wait()
                    if begin_send(c,r,attempt):
                        c.execute("""insert into trial_provider.receipts(attempt,user_id,distribution_key,target_hash,message_hash)
                            values(%s,%s,%s,%s,%s)""",(attempt,*r.fields()))
                        return True
                    return False
            with ThreadPoolExecutor(max_workers=4) as pool:
                assert sum(pool.map(sender,range(4)))==1
            # All four readers now receive independent copies of the same
            # acceptance. Only one may finalize the pending record.
            def restore(_):
                with open_conn() as c:
                    def evidence(k):
                        rows=c.execute("""select provider_id,attempt,user_id,distribution_key,target_hash,message_hash,'accepted'
                                          from trial_provider.receipts where attempt=%s""",(k,)).fetchall()
                        ready.wait()
                        return rows
                    reconcile(c,evidence)
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(restore,range(4)))
            assert prepare(conn,r,ids) is None
            assert conn.execute("select count(*) from trial_provider.receipts where user_id=%s",(uid,)).fetchone()==(1,)
            assert conn.execute("select count(*) from trial_push.deliveries where user_id=%s and send_status='sent'",(uid,)).fetchone()==(1,)
        for mutation in ['disabled','changed','destination','content','candidate']:
            uid,ids,r=fixture()
            attempt=prepare(conn,r,ids)
            if mutation=='disabled':
                conn.execute("update trial_push.settings set notification_enabled=false where user_id=%s",(uid,))
            elif mutation=='changed':
                conn.execute("update trial_push.candidates set delivered_at=now() where user_id=%s",(uid,))
            elif mutation=='candidate':
                conn.execute("""insert into trial_push.candidates(user_id,distribution_key,report_family,created_at)
                    values (%s,'2026-11-01','next',now())""",(uid,))
            elif mutation=='destination':
                r=Request.build(uid,"new address","example","test",{'distribution_key':'2026-11-01'})
            else:
                r=Request.build(uid,"example","example","new content",{'distribution_key':'2026-11-01'})
            assert begin_send(conn,r,attempt) is False

def run(*args):
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
def test_concurrent_dispatch_on_disposable_pg17():
    path=os.environ.get("EMLIS_STANDALONE_PG_BIN")
    if not path:
        pytest.skip("Provide the PostgreSQL 17 binary directory")
    import psycopg
    BIN=Path(path).resolve()
    assert subprocess.check_output([BIN/'postgres','--version']).startswith(b'postgres (PostgreSQL) 17.')
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp); data=p/'cluster'; key=p/'pw'; pw=secrets.token_hex(26)
        key.write_text(pw+'\n')
        with socket.socket() as tmp_socket:
            tmp_socket.bind(('127.0.0.1',0));port=tmp_socket.getsockname()[1]
        run(BIN/'initdb','-D',data,'-U','a','--no-locale','--encoding=UTF8','--auth-host=scram-sha-256','--auth-local=reject','--pwfile='+str(key))
        run(BIN/'pg_ctl','start','-D',data,'-l',p/'pg.log','-w','-o',f"-k '' -h 127.0.0.1 -p {port} -c jit=off")
        try:
            def connect(db='emlis_disposable_push',user='test'):
                return psycopg.connect(host="127.0.0.1",port=port,dbname=db,user=user,password=pw,autocommit=True,prepare_threshold=None)
            with connect('postgres','a') as c:
                c.execute(psycopg.sql.SQL("create role test login nosuperuser nobypassrls password {}").format(psycopg.sql.Literal(pw)))
                c.execute('create database emlis_disposable_push owner test')
            check(connect)
        finally:
            run(BIN/'pg_ctl','-D',data,'stop','-m','fast','-w')
