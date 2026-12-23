"""Disposable local PostgreSQL only; no production connection or data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import asyncio, socket, subprocess, sys
from unittest.mock import AsyncMock, patch
import pgserver, psycopg

candidate = Path(__file__).resolve().parents[1] / 'consent-gated-take-candidate.sql'
boot = '''
CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA emlis_delivery;
CREATE SCHEMA emlis_health_consent;
CREATE TABLE emlis_health_consent.fixture (owner uuid primary key, allowed boolean not null);
CREATE FUNCTION emlis_health_consent.server_status(u uuid) RETURNS jsonb LANGUAGE sql AS $$
 SELECT jsonb_build_object('version','v1','revision',1,'granted',COALESCE((SELECT allowed FROM emlis_health_consent.fixture WHERE owner=u),false)) $$;
CREATE TABLE public.emotions (id uuid primary key, user_id uuid, created_at timestamptz, memo text,
 emotion_details jsonb, emotion_strength_avg float8, is_secret boolean);
CREATE TABLE public.emlis_input_threads (id uuid, original_emotion_id uuid, state text, revision int,
 user_id uuid, issued_count int, processing_deadline_at timestamptz, active_attempt_id uuid);
CREATE TABLE public.emlis_thread_events (thread_id uuid, kind text, idempotency_key text, attempt_id uuid, payload jsonb, seq int);
CREATE TABLE emlis_delivery.initial (input_id uuid primary key, owner_id uuid, state text, worker_id uuid, request_id uuid,
 token uuid, expires_at timestamptz, claims int, queued_at timestamptz, source_hash bytea, tier text);
CREATE TABLE emlis_delivery.effects (input_id uuid, kind text, state text, worker_id uuid, request_id uuid,
 token uuid, expires_at timestamptz, claims int, queued_at timestamptz, original_time timestamptz, primary key(input_id,kind));
CREATE FUNCTION public.subscription_effective_tier(uuid) RETURNS text LANGUAGE sql AS $$ SELECT 'free'::text $$;
CREATE FUNCTION public.emlis_parent_visible(timestamptz,text,timestamptz) RETURNS boolean LANGUAGE sql AS $$ SELECT true $$;
'''
with TemporaryDirectory(prefix='consent-take-pg-') as td:
    bin_dir=Path(pgserver.__file__).parent/'pginstall'/'bin'
    data=str(Path(td)/'pg')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
    subprocess.run([str(bin_dir/'initdb'),'-D',data,'-U','postgres','-A','trust','--encoding=UTF8','--no-locale'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    subprocess.run([str(bin_dir/'pg_ctl'),'-D',data,'-l',str(Path(td)/'postgres.log'),'-o',f"-h 127.0.0.1 -p {port} -k ''",'-w','start'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        with psycopg.connect(f'postgresql://postgres@127.0.0.1:{port}/postgres',autocommit=True) as db:
            db.execute("SET TIME ZONE 'UTC'")
            db.execute(boot)
            db.execute(candidate.read_text())
            def seed(grant):
                owner,source=uuid4(),uuid4()
                db.execute('INSERT INTO emlis_health_consent.fixture VALUES(%s,%s)',(owner,grant))
                db.execute("INSERT INTO public.emotions VALUES(%s,%s,now(),'fictional',null,1,false)",(source,owner))
                db.execute("INSERT INTO emlis_delivery.initial SELECT id,user_id,'waiting',null,null,null,null,0,now(),sha256(convert_to(to_jsonb(e)::text,'UTF8')),'free' FROM public.emotions e WHERE id=%s",(source,))
                return owner,source
            owner,source=seed(False)
            assert db.execute('SELECT public.emlis_cloud_take(%s,%s,false)',(uuid4(),uuid4())).fetchone()[0] is None
            assert db.execute('SELECT state,token,expires_at FROM emlis_delivery.initial WHERE input_id=%s',(source,)).fetchone()==('inspect',None,None)
            assert db.execute('SELECT public.emlis_cloud_take(%s,%s,false)',(uuid4(),uuid4())).fetchone()[0] is None
            owner2,source2=seed(True)
            got=db.execute('SELECT public.emlis_cloud_take(%s,%s,false)',(uuid4(),uuid4())).fetchone()[0]
            assert got['user_id']==str(owner2) and got['input_id']==str(source2)
            # A denied effect is parked before its source record is returned.
            db.execute("INSERT INTO emlis_delivery.effects VALUES(%s,'ingest','waiting',null,null,null,null,0,now(),now())",(source,))
            assert db.execute('SELECT public.emlis_cloud_take_effect(%s,%s,false)',(uuid4(),uuid4())).fetchone()[0] is None
            assert db.execute('SELECT state,token,expires_at FROM emlis_delivery.effects WHERE input_id=%s',(source,)).fetchone()==('inspect',None,None)
            db.execute("INSERT INTO emlis_delivery.effects VALUES(%s,'ingest','waiting',null,null,null,null,0,now(),now())",(source2,))
            got=db.execute('SELECT public.emlis_cloud_take_effect(%s,%s,false)',(uuid4(),uuid4())).fetchone()[0]
            assert got['material']['user_id']==str(owner2) and got['material']['memo']=='fictional'
            # Exercise the actual worker transport against this disposable DB,
            # then withdraw after claim and before the worker obtains records.
            sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'ai/services/ai_inference'))
            import emlis_cloud_transport, initial_worker, health_consent_guard
            class Store:
                async def _rpc(self, name, payload):
                    assert name in ('emlis_cloud_take','emlis_cloud_take_effect')
                    result = db.execute('SELECT public.' + name + '(%s,%s,%s)',
                        (payload['p_worker_id'],payload['p_request_id'],payload['p_recover'])).fetchone()[0]
                    # The future receipt-bearing RPC is still under development;
                    # this adapter simulates its two extra fields only.
                    if result is not None:
                        result.update(consent_version='v1', consent_revision=1)
                    return result
            class Response:
                status_code=200
                def __init__(self, grant): self.grant=grant
                def json(self): return {'version':'v1','revision':1,'granted':self.grant}
            async def transport_checks():
                denied, denied_input = seed(False)
                assert await emlis_cloud_transport.take(Store()) is None
                assert db.execute('SELECT state FROM emlis_delivery.initial WHERE input_id=%s',(denied_input,)).fetchone()[0]=='inspect'
                # Regrant alone cannot reactivate an inspect job.
                db.execute('UPDATE emlis_health_consent.fixture SET allowed=true WHERE owner=%s',(denied,))
                assert await emlis_cloud_transport.take(Store()) is None
                permitted, ready_input = seed(True)
                assignment = await emlis_cloud_transport.take(Store())
                assert assignment['input_id']==str(ready_input)
                db.execute('UPDATE emlis_health_consent.fixture SET allowed=false WHERE owner=%s',(permitted,))
                service=type('Service',(),{})()
                service.run_initial_job=AsyncMock()
                with patch.object(health_consent_guard,'sb_post_rpc',AsyncMock(return_value=Response(False))):
                    try:
                        await initial_worker._finish(service,assignment)
                    except health_consent_guard.ConsentRequired:
                        pass
                    else:
                        raise AssertionError('withdrawal should stop worker')
                service.run_initial_job.assert_not_awaited()
            asyncio.run(transport_checks())
            print('4 isolated SQL cases plus transport, regrant and withdrawal checks passed')
    finally:
        subprocess.run([str(bin_dir/'pg_ctl'),'-D',data,'-m','immediate','-w','stop'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
