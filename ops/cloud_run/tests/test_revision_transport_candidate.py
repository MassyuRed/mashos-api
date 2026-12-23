"""Real consent functions and queue SQL in disposable local Postgres; fictional data only."""
import ast, asyncio, socket, subprocess, sys, uuid
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import pgserver, psycopg
from psycopg.types.json import Jsonb
from psycopg.errors import InsufficientPrivilege

P=Path(__file__).resolve().parents[4] / 'emlis-consent-db'
baseboot=next(ast.literal_eval(n.value) for n in ast.parse((P/'check-server-consent.py').read_text()).body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='BOOT' for t in n.targets))
queueboot='\nCREATE SCHEMA emlis_delivery;\nGRANT USAGE ON SCHEMA emlis_delivery TO service_role;\nCREATE TABLE public.emotions (\n id uuid PRIMARY KEY,user_id uuid,created_at timestamp,memo text,memo_action text,category text,\n emotions text[],emotion_details jsonb,emotion_strength_avg float8,is_secret boolean,receive_emlis_questions boolean);\nCREATE TABLE public.profiles (id uuid PRIMARY KEY,subscription_tier text,display_name text DEFAULT \'fictional\',push_enabled boolean DEFAULT true);\nCREATE SCHEMA moderation_internal; GRANT USAGE ON SCHEMA moderation_internal TO service_role;\nCREATE FUNCTION moderation_internal.lock_pair(uuid,uuid) RETURNS void LANGUAGE sql AS $$ SELECT $$;\nCREATE TABLE public.recipient_fixture(owner uuid,viewer uuid);\nCREATE FUNCTION emlis_delivery.viewers(uuid,timestamptz) RETURNS uuid[] LANGUAGE sql AS $$\n SELECT coalesce(array_agg(viewer ORDER BY viewer),\'{}\'::uuid[]) FROM public.recipient_fixture WHERE owner=$1 $$;\nCREATE TABLE public.friend_emotion_feed(id uuid DEFAULT gen_random_uuid(),viewer_user_id uuid,owner_user_id uuid,owner_name text,items jsonb,created_at timestamptz,web_push_read_at timestamptz);\nCREATE VIEW public.follow_author_visibility_effective_v1 AS SELECT viewer as follower_user_id,owner as author_user_id,true as can_receive_emotion_notifications FROM public.recipient_fixture;\nCREATE TABLE public.friend_feed_reads(user_id uuid,last_read_at timestamptz);\nCREATE TABLE public.web_push_subscriptions(owner_id uuid,expires_at timestamptz);\nCREATE TABLE public.web_push_events(id uuid,source_id uuid,owner_id uuid,actor_id uuid,kind text,expires_at timestamptz);\nCREATE TABLE emlis_delivery.native(job_key text,input_id uuid,body_hash bytea);\nCREATE TABLE public.emlis_input_threads(id uuid, original_emotion_id uuid,state text,revision bigint,user_id uuid,issued_count int,processing_deadline_at timestamptz,active_attempt_id uuid);\nCREATE TABLE public.emlis_thread_events(thread_id uuid,kind text,idempotency_key text,attempt_id uuid,payload jsonb,seq int);\nCREATE TABLE emlis_delivery.initial(input_id uuid PRIMARY KEY,owner_id uuid,source_hash bytea,fingerprint text,tier text,\n queued_at timestamptz NOT NULL DEFAULT now(),state text, request_id uuid,worker_id uuid,token uuid,expires_at timestamptz,claims smallint NOT NULL DEFAULT 0,\n CHECK ((state IN (\'leased\',\'admitted\',\'started\'))=(token IS NOT NULL)),CHECK ((token IS NULL)=(expires_at IS NULL)));\nCREATE TABLE emlis_delivery.effects(input_id uuid,kind text,state text NOT NULL DEFAULT \'waiting\',token uuid,request_id uuid,\n worker_id uuid,expires_at timestamptz,claims smallint NOT NULL DEFAULT 0,requested_at timestamptz,original_time text,queued_at timestamptz NOT NULL DEFAULT now(),\n PRIMARY KEY(input_id,kind),CHECK ((state=\'leased\')=(token IS NOT NULL)),CHECK ((token IS NULL)=(expires_at IS NULL)));\nCREATE TABLE emlis_delivery.submissions(owner_id uuid,submission_id uuid,input_id uuid,PRIMARY KEY(owner_id,submission_id));\nCREATE TABLE public.astor_jobs(job_key text PRIMARY KEY, job_type text,user_id uuid,payload jsonb,status text DEFAULT \'queued\',priority int,\n run_after timestamptz,attempts int DEFAULT 0,max_attempts int DEFAULT 8,worker_id text,started_at timestamptz,finished_at timestamptz,last_error text,\n created_at timestamptz DEFAULT now(),updated_at timestamptz DEFAULT now());\nCREATE TABLE public.deep_insight_questions(id uuid,user_id uuid,lane text,answer_text text,issued_on date);\nCREATE TABLE public.test_assessment(user_id uuid,source_guard text);\nCREATE FUNCTION public.deep_insight_answer(uuid,uuid,text) RETURNS jsonb LANGUAGE sql AS $$ SELECT \'{"inserted":true}\'::jsonb $$;\nCREATE FUNCTION public.subscription_effective_tier(uuid) RETURNS text LANGUAGE sql AS $$ SELECT \'free\'::text $$;\nCREATE FUNCTION public.emlis_parent_visible(timestamp,text,timestamptz) RETURNS boolean LANGUAGE sql AS $$ SELECT true $$;\nCREATE FUNCTION public.emlis_thread_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid) RETURNS jsonb LANGUAGE sql AS $$ SELECT \'{"thread":{"state":"COMPLETED"}}\'::jsonb $$;\nGRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO service_role;\nGRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA emlis_delivery TO service_role;\n'
# Only definitions altered by this migration; others may reference unrelated real-schema return types.
funcs={'emlis_cloud_save','emlis_cloud_take','emlis_cloud_take_effect','emlis_cloud_commit','lock_effect','emlis_cloud_queue_aggregate','deep_insight_answer_and_refresh','deep_insight_record_assessment_enqueue'}
import re
raw=(P/'live-functions-20261223.sql').read_text()+(P/'live-deep-job-functions-20261223.sql').read_text()
old = '\n'.join(x for x in re.findall(r'CREATE OR REPLACE FUNCTION [\s\S]*?\$function\$;',raw) if re.search(r'FUNCTION [\w.]+\.([\w]+)\(',x)[1] in funcs)
v1='emlis-20261222-v1'; v2='emlis-20261223-v1'
with TemporaryDirectory(prefix='revision-gate-pg-') as td:
    bin_dir=Path(pgserver.__file__).parent/'pginstall'/'bin'; dat=str(Path(td)/'pg')
    with socket.socket() as sk: sk.bind(('127.0.0.1',0)); port=sk.getsockname()[1]
    subprocess.run([str(bin_dir/'initdb'),'-D',dat,'-U','postgres','-A','trust','--encoding=UTF8','--no-locale'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    subprocess.run([str(bin_dir/'pg_ctl'),'-D',dat,'-l',str(Path(td)/'postgres.log'),'-o',f"-h 127.0.0.1 -p {port} -k ''",'-w','start'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        with psycopg.connect(f'postgresql://postgres@127.0.0.1:{port}/postgres',autocommit=True) as db:
            db.execute(baseboot); db.execute(queueboot)
            for f in ('consent.sql','account-consent.sql','server-consent.sql'): db.execute((P/f).read_text())
            db.execute(old)
            db.execute("CREATE FUNCTION public.rank_emotions(text) RETURNS int LANGUAGE sql AS $$ SELECT 0 $$; CREATE FUNCTION public.rank_user_emotions(uuid,text) RETURNS int LANGUAGE sql AS $$ SELECT 0 $$; CREATE FUNCTION public.ranking_range_start(text) RETURNS timestamp LANGUAGE sql AS $$ SELECT now()::timestamp $$")
            db.execute((P/'retire-ranking.sql').read_text())
            db.execute((P/'revision-gate.sql').read_text())
            db.execute('CREATE TRIGGER assess AFTER INSERT ON public.test_assessment FOR EACH ROW EXECUTE FUNCTION public.deep_insight_record_assessment_enqueue()')
            # Grant and withdraw through the true production consent API.
            A,B,C=(uuid.uuid4() for _ in range(3))
            for u in (A,B,C):
                db.execute('INSERT INTO auth.users(id,email_confirmed_at) VALUES(%s,now())',(u,))
                db.execute("INSERT INTO public.profiles(id,subscription_tier) VALUES(%s,'premium')",(u,))
            def run(query,args=(),role='service_role'):
                with db.transaction():
                    db.execute('SET LOCAL ROLE '+role)
                    result=db.execute(query,args)
                    return result.fetchall() if result.description else []
            def choose(u,revision,decision,version=v1):
                return run('SELECT public.emlis_health_consent(%s,%s,%s)',(u,version,Jsonb({'version':version,'expected_revision':revision,'decision':decision,'health':decision=='granted','overseas':decision=='granted'})))[0][0]
            def save(u,id,version,revision):
                record={'created_at':'2026-12-23T00:00:00Z','emotions':['喜び'],'emotion_details':[{'type':'喜び'}],'memo':'test-only','is_secret':False,'receive_emlis_questions':True,'notify_followers':True}
                return run('SELECT public.emlis_cloud_save_consented(%s,%s,%s,null,null,false,%s,%s)',(u,id,Jsonb(record),version,revision))[0][0]
            def denied(fn):
                try:fn()
                except InsufficientPrivilege:return
                raise AssertionError('expected denial')
            def take(effect=False):
                n='emlis_cloud_take_effect' if effect else 'emlis_cloud_take'
                return run('SELECT public.'+n+'(%s,%s,false)',(uuid.uuid4(),uuid.uuid4()))[0][0]
            def job(u,k,version,revision):
                run("INSERT INTO astor_jobs(job_key,job_type,user_id,payload,priority,run_after,health_consent_version,health_consent_revision) VALUES (%s,'snapshot_generate_v1',%s,'{}',1,now(),%s,%s)",(k,u,version,revision))
            x=uuid.uuid4()
            denied(lambda:save(A,x,v1,1))
            assert not db.execute('SELECT 1 FROM public.emotions').fetchall()
            assert choose(A,0,'granted')['revision']==1
            assert choose(B,0,'granted')['revision']==1
            assert save(A,x,v1,1)['queued']
            assert save(B,uuid.uuid4(),v1,1)['queued']
            job(A,'a',v1,1); job(B,'b',v1,1)
            got=take(); assert got['input_id']==str(x) and got['consent_version']==v1 and got['consent_revision']==1
            effect=take(True); assert effect['owner_id']==str(A) and effect['consent_revision']==1
            assert choose(A,1,'withdrawn')['revision']==2
            assert choose(A,2,'granted')['revision']==3
            assert db.execute("SELECT state,token FROM emlis_delivery.initial WHERE input_id=%s",(x,)).fetchone()==('inspect',None)
            assert db.execute("SELECT COUNT(*) FROM emlis_delivery.effects WHERE input_id=%s AND state='inspect'",(x,)).fetchone()[0]==6
            assert db.execute("SELECT status FROM astor_jobs WHERE job_key='a'").fetchone()[0]=='failed'
            assert db.execute("SELECT status FROM astor_jobs WHERE job_key='b'").fetchone()[0]=='queued'
            denied(lambda:save(A,uuid.uuid4(),v1,1))
            denied(lambda:run('SELECT emlis_delivery.lock_effect(%s,%s,%s)',(x,effect['p_kind'],effect['p_token'])))
            job(A,'stale',v1,1); assert db.execute("SELECT status FROM astor_jobs WHERE job_key='stale'").fetchone()[0]=='failed'
            job(A,'fresh',v1,3); assert db.execute("SELECT status FROM astor_jobs WHERE job_key='fresh'").fetchone()[0]=='queued'
            y=uuid.uuid4(); assert save(A,y,v1,3)['queued']; assert take()['user_id']==str(B)
            assert take()['consent_revision']==3
            while True:
                it=take(True)
                if not it: break
                assert it['owner_id']!=str(A) or it['consent_revision']==3
                if it['p_kind'] in ('snapshot','map','account'):
                    opt={'delay':0,'observed':False,'owner':it['owner_id']}
                    assert run('SELECT public.emlis_cloud_queue_aggregate(%s,%s,%s,%s)',(it['p_input_id'],it['p_kind'],it['p_token'],Jsonb(opt)))[0][0]
            run("SELECT public.deep_insight_answer_and_refresh(%s,%s,'test',true)",(A,uuid.uuid4()))
            assert db.execute("SELECT health_consent_revision FROM astor_jobs WHERE job_key=%s",('myprofile_latest_refresh:'+str(A),)).fetchone()[0]==3
            run("INSERT INTO public.test_assessment VALUES (%s,'test-new')",(A,))
            run("INSERT INTO public.test_assessment VALUES (%s,'test-denied')",(C,))
            assert db.execute("SELECT health_consent_revision FROM astor_jobs WHERE job_key=%s",('deep_insight_records_assessment:'+str(A),)).fetchone()[0]==3
            assert db.execute("SELECT count(*) FROM astor_jobs WHERE user_id=%s",(C,)).fetchone()[0]==0
            db.execute((P/'activate-consent-v2.sql').read_text())
            denied(lambda:save(A,uuid.uuid4(),v1,3))
            assert choose(A,3,'granted',v2)['revision']==4
            z=uuid.uuid4(); assert save(A,z,v2,4)['queued']
            denied(lambda:run('SELECT public.emlis_cloud_save_consented(%s,%s,null,null,null,true,%s,%s)',(A,x,v2,4),role='authenticated'))
            # Call the actual Python transport and worker against the same isolated SQL.
            sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'ai/services/ai_inference'))
            import emlis_cloud_transport, initial_worker, emlis_thread_config, health_consent_guard
            from cocolon_meaning_experience_engine.natural_reply import PROFILE
            class Store:
                async def _rpc(self,name,payload):
                    assert name in ('emlis_cloud_take','emlis_cloud_take_effect')
                    return run('SELECT public.'+name+'(%s,%s,%s)',(payload['p_worker_id'],payload['p_request_id'],payload['p_recover']))[0][0]
            class Receipt:
                status_code=200
                def __init__(self,data): self.data=data
                def json(self): return self.data
            async def status_rpc(name,payload,timeout):
                assert name=='emlis_server_health_consent'
                return Receipt(run('SELECT public.emlis_server_health_consent(%s)',(payload['p_user_id'],))[0][0])
            async def real_transport():
                store=Store()
                service=SimpleNamespace(store=store,enforce_application_policy=True,paid_question_policy=True,
                    response_profile=PROFILE,natural_reply_source=lambda *a:None,run_initial_job=AsyncMock())
                with patch.object(emlis_thread_config,'application_mode',return_value='active'), \
                     patch.object(health_consent_guard,'sb_post_rpc',status_rpc):
                    assignment=await initial_worker._claim(service)
                    assert assignment['input_id']==str(z) and assignment['consent_revision']==4
                    assert choose(A,4,'withdrawn',v2)['revision']==5
                    assert choose(A,5,'granted',v2)['revision']==6
                    try: await initial_worker._finish(service,assignment)
                    except health_consent_guard.ConsentRequired: pass
                    else: raise AssertionError('old revision transmitted')
                    service.run_initial_job.assert_not_awaited()
                    assert db.execute('SELECT state FROM emlis_delivery.initial WHERE input_id=%s',(z,)).fetchone()[0]=='inspect'
                    fresh=uuid.uuid4(); assert save(A,fresh,v2,6)['queued']
                    service.run_initial_job=AsyncMock(return_value={'state':'COMPLETED','current_observation':True})
                    assignment=await initial_worker._claim(service)
                    assert assignment['input_id']==str(fresh) and assignment['consent_revision']==6
                    assert await initial_worker._finish(service,assignment)=='complete'
                    # Real effect take supplies owner/version/revision and preserves the lease token.
                    original=emlis_cloud_transport._process_effect_task
                    calls=[]
                    async def capture(st,task): calls.append(task); return 'queued'
                    with patch.object(emlis_cloud_transport,'_process_effect_task',capture):
                        got=await emlis_cloud_transport.process_effect(store,SimpleNamespace(is_set=lambda:False))
                    assert got=='queued' and calls[0]['owner_id']==str(A) and calls[0]['consent_revision']==6 and calls[0]['p_token']
            asyncio.run(real_transport())
            print('PASS revision SQL + real Python transport: stale lease denied after regrant, new revision accepted, effect owner/revision/token verified')
    finally:
        subprocess.run([str(bin_dir/'pg_ctl'),'-D',dat,'-m','fast','-w','stop'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
