"""Additional disposable PG17 checks. No remote database or external send."""
import asyncio
import hashlib
import importlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch

import httpx
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

HERE = Path(__file__).resolve().parent
STAGES = Path(os.environ['EMLIS_CRON_CONTEXTS']).resolve()
BIN = Path(os.environ['EMLIS_STANDALONE_PG_BIN']).resolve()


def verify(c):
    root=STAGES
    sys.path.insert(0,str(root/'worker/ai/services/ai_inference'))
    assert hashlib.sha256((Path(sys.path[0]) / "astor_job_queue.py").read_bytes()).hexdigest() == (
        "7d960c2c6134d6f79fa01d1d1006cc4f305146bd7df09a6d5ee6a91a0a4aa6d2")
    import astor_job_queue as queue
    assert Path(queue.__file__).resolve().parent == Path(sys.path[0])
    c.execute("""create temp table successor_check(job_key text primary key, job_type text, user_id uuid, payload jsonb,
         priority int, updated_at timestamptz, max_attempts int, status text, attempts int, run_after timestamptz, last_error text)""")
    tasks=[item[0] for item in c.execute("select task from rehearsal.successors order by scope")]
    assert len(tasks)==3
    async def update(path,*,params,json,prefer,**kwargs):
        assert path=="/rest/v1/astor_jobs" and prefer=="return=representation"
        key = params["job_key"][3:]
        status={"eq.running":['running'],"eq.queued":['queued'],'in.("done","failed")':['done','failed']}[params['status']]
        vals=[(sql.Identifier(k), Jsonb(v) if type(v) is dict else v) for k,v in json.items()]
        q=sql.SQL("update successor_check set {} where job_key=%s and status=any(%s) returning job_key").format(
            sql.SQL(', ').join(sql.SQL('{}=%s').format(k) for k,_ in vals))
        rec=c.execute(q,[v for _,v in vals]+[key,status]).fetchall()
        return httpx.Response(200,json=[{'job_key':k} for k, in rec])
    async def unexpected(*a,**k): raise AssertionError
    for item in tasks:
        c.execute("insert into successor_check(job_key,job_type,user_id,payload,status,attempts) values(%s,%s,%s,%s,'done',1)",
                  (item['job_key'],item['job_type'],item['user_id'],Jsonb(item['payload'])))
    with patch.multiple(queue,ensure_supabase_config=lambda:None,sb_patch=update,sb_post=unexpected):
        for item in tasks:
            asyncio.run(queue.enqueue_job(**item))
    assert c.execute("select count(*) from successor_check where status='queued' and attempts=0").fetchone()==(3,)
    print('DUPLICATE_DOWNSTREAM_REOPENED_3',flush=True)
    # Compare a narrow insert-only alternative. Do not reopen or change a completed item.
    c.execute("update successor_check set status='done', attempts=1")
    for it in tasks:
        k=it['job_key']
        prior=c.execute("select payload from successor_check where job_key=%s",(k,)).fetchone()[0]
        for attempt, expected in ((dict(it['payload']), True),
                                  (dict(it['payload'], requested_at='2026-11-02T00:00:00Z'), True),
                                  (dict(it['payload'], source_hash='mismatch'), False),
                                  (dict(it['payload'], distribution_origin=True), False)):

            with c.transaction():
                row=c.execute("""insert into successor_check (job_key,job_type,user_id,payload,status,attempts)
                    values(%s,%s,%s,%s,'queued',0) on conflict (job_key) do nothing returning job_key""",
                        (k,it['job_type'],it['user_id'],Jsonb(attempt))).fetchone()
                assert row is None
                same=c.execute("""select job_type=%s and user_id=%s and status='done' and
                         (payload-'requested_at')=(%s::jsonb-'requested_at') from successor_check where job_key=%s for share""",
                        (it['job_type'],it['user_id'],Jsonb(attempt),k)).fetchone()
                assert same==(expected,)
        assert c.execute("select status,attempts,payload from successor_check where job_key=%s",(k,)).fetchone()==('done',1,prior)
    print('DUPLICATE_DOWNSTREAM_COMPLETED_PRESERVED_3',flush=True)


def negative_cases(connect):
    def detect(module,case,events):
        verifier=importlib.import_module("durable_"+module)
        with connect("emlis_disposable_"+module) as db:
            if module=="daily":
                db.execute("set search_path to rehearsal")
            def validate():
                if module=="daily":
                    verifier._inspect(db,set(verifier.EXPECTED))
                else:
                    verifier._state(db,"after")
            validate()
            for sql in events:
                with db.transaction(force_rollback=True):
                    count=db.execute(sql).rowcount
                    assert count>=1
                    try: validate()
                    except TypeError as e: assert "delete from successors" in sql and "NoneType" in str(e)
                    except (AssertionError, ValueError, KeyError): pass
                    else: raise RuntimeError(case+" missed")
                validate()
        print("DETECTED",case,len(events),flush=True)

    detect("daily","aggregate",[
      "delete from snapshots where variant='public' and scope='emotion_daily:2026-10-31'",
      "update snapshots set data=jsonb_set(data,'{payload,views,metrics,totalAll}', '777'::jsonb) where variant='internal'",
      "update snapshots set id=gen_random_uuid() where variant='internal'",
      "update periods set done_hash=null where scope='emotion_daily:2026-10-31'",
      "delete from successors where scope='emotion_monthly:2026-10'",
      "update successors set task=jsonb_set(task,'{payload,snapshot_id}',to_jsonb(gen_random_uuid()))"])
    detect("push","notification",[
      "insert into trial_provider.receipts(attempt,user_id,distribution_key,target_hash,message_hash) select attempt,user_id,distribution_key,target_hash,message_hash from trial_provider.receipts where attempt in (select attempt from trial_push.attempts where state='accepted') limit 1",
      "delete from trial_provider.receipts where attempt in (select attempt from trial_push.attempts where state='sending')",
      "delete from trial_push.deliveries where send_status='sent'",
      "update trial_push.attempts set state='prepared' where state='sending'",
      "update trial_push.candidates set delivered_at=now() where delivered_at is null"])

def main():
    assert __debug__ and os.geteuid() != 0 and len(sys.argv) == 1
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin',HOME='/tmp',TMPDIR='/tmp',
                      PYTHONDONTWRITEBYTECODE='1',PYTHON_DOTENV_DISABLED='1',
                      EMLIS_CRON_CONTEXTS=str(STAGES))
    sys.path.insert(0, str(HERE))
    from durable_entry import PHASES, scenario, offline_transports
    assert subprocess.check_output([BIN/'postgres','--version']).startswith(b'postgres (PostgreSQL) 17.')
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        data, key, pw = root/'pg', root/'pw', secrets.token_hex(28)
        key.write_text(pw+'\n')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port = probe.getsockname()[1]
        def run(*args):
            subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
        def boot():
            run(BIN/'pg_ctl','start','-D',data,'-l',root/'log','-w','-o',
                f"-k '' -h 127.0.0.1 -p {port} -c jit=off -c log_min_error_statement=panic")
        def connect(dbname, user='fixture'):
            return psycopg.connect(host='127.0.0.1',port=port,dbname=dbname,user=user,password=pw,
                                   autocommit=True,prepare_threshold=None,connect_timeout=5)
        run(BIN/'initdb','-D',data,'-U','admin','--no-locale','--encoding=UTF8',
            '--auth-host=scram-sha-256','--auth-local=reject','--pwfile='+str(key))
        key.unlink()
        boot()
        try:
            with connect('postgres','admin') as c:
                c.execute(sql.SQL("create role fixture login createdb nosuperuser nobypassrls password {}").format(
                    sql.Literal(pw)))
            for phase in PHASES:
                if phase=='verify':
                    run(BIN/'pg_ctl','-D',data,'stop','-m','immediate','-w')
                    boot()
                for case in ('daily','push'):
                    scenario(case,phase,'local',phase,connect)
                if phase=='after':
                    # All mutations are rolled back before the restart.
                    sys.addaudithook(offline_transports)
                    negative_cases(connect)
            with connect('emlis_disposable_daily') as c:
                verify(c)
        finally:
            if (data/'postmaster.pid').exists():
                run(BIN/'pg_ctl','-D',data,'stop','-m','fast','-w')


if __name__ == '__main__':
    main()
