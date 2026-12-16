"""Disposable PostgreSQL 17 rehearsal. No live push service, credentials or devices.

Stop two in-flight operations in the SAME process, after both have reached
the transport boundary. The only provider evidence is synthetic; the worker
never reads it. A stopped attempt is not automatically safe to repeat.
"""
import asyncio
import base64
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
import httpx
import pytest

from recover_db import Db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORKER = ROOT / "stages/worker/ai/services/ai_inference"
APP, WEB = "send_fcm_push_v1", "send_web_push_v1"
RPC = {
    "emlis_notification_current": "job_key worker_id updated_at owner viewer",
    "emotion_notification_recipients_allowed": "owner_user_id viewer_user_ids",
    "emotion_notification_unique_tokens": "recipient_ids",
    "web_push_pending_subscriptions": "event owner key_id",
    "web_push_event_metadata": "event owner",
    "web_push_claim_delivery": "event owner subscription key_id",
    "web_push_finish_delivery": "event subscription claim state",
}


def _rows(db, sql, *args, service=False):
    result = db.query(sql, args, "service_role" if service else None)
    if "code" in result:
        raise RuntimeError("fixture SQL " + result["code"])
    return result["rows"]


def _one(db, sql, *args, service=False):
    row, = _rows(db, sql, *args, service=service)
    value, = row.values()
    return value


def _install(db):
    def migration(name, digest):
        raw = (ROOT / "supabase/migrations" / name).read_bytes()
        assert sha256(raw).hexdigest() == digest
        return raw.decode()

    db.script((HERE / "durable_emotion.sql").read_text())
    db.script(migration("20261130190000_emotion_notification_unique_token_owners.sql",
                        "f3098afb49a36324a142ae109ba896f1e13bc1bef8281038c051d55fdbb3b8dc"))
    source = migration("20261210133000_emlis_web_push.sql",
                       "56b5e283ab2144c6e55b485867901b21cd7335a10588c52b1007e7673617291e")
    # Preserve the full SQL bodies, including the unknown/claimed exclusion.
    db.script("begin;\n" + source[source.index("create function public.web_push_event_metadata"):
                                source.index("create function public.web_push_enqueue_event")]
              + source[source.index("create function public.web_push_pending_subscriptions"):
                       source.index("create function public.web_push_prune")] + """
        revoke all on function public.web_push_event_metadata(uuid,uuid),
           public.web_push_pending_subscriptions(uuid,uuid,text),
           public.web_push_claim_delivery(uuid,uuid,uuid,text),
           public.web_push_finish_delivery(uuid,uuid,uuid,text) from public,anon,authenticated;
        grant execute on function public.web_push_event_metadata(uuid,uuid),
           public.web_push_pending_subscriptions(uuid,uuid,text),
           public.web_push_claim_delivery(uuid,uuid,uuid,text),
           public.web_push_finish_delivery(uuid,uuid,uuid,text) to service_role;
        commit;
    """)
    db.script((HERE / "notification_reconcile.sql").read_text())
    for role in ("anon", "authenticated", "service_role"):
        assert db.query("select * from recovery_model.emo_boundary", role=role).get("code") == "42501"
        assert db.query("select recovery_model.notification_evidence('x')", role=role).get("code") == "42501"


def _encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _reserve(db, scenario, key_id):
    sender, viewer, key = (str(uuid4()) for _ in range(3))
    _rows(db, "insert into recovery_model.emo_cases values ($1,$2,$3,$4)", scenario, sender, viewer, key)
    _rows(db, "insert into auth.users values ($1),($2)", sender, viewer)
    _rows(db, """insert into public.profiles(id,subscription_tier,display_name,push_enabled,push_token)
        values ($1,'plus','架空',true,null),($2,'free','試験',true,$3)""", sender, viewer, "offline-" + viewer)
    _rows(db, "insert into public.myprofile_links values ($1,$2)", viewer, sender)
    # A second registration on the interrupted event has not been claimed
    # at all. Resume must reach it once without repeating the first one.
    for _ in range(2 if scenario == "after" else 1):
        public = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        _rows(db, """insert into public.web_push_subscriptions(owner_id,endpoint,p256dh,auth_secret,vapid_key_id)
            values ($1,$2,$3,$4,$5)""", viewer, "https://web.push.apple.com/offline-" + uuid4().hex,
              _encode(public), _encode(os.urandom(16)), key_id)

    record = dict(notify_followers=True, created_at=_one(db, "select now()"), is_secret=False,
                  receive_emlis_questions=False, memo="synthetic_private_739", category=["仕事"],
                  emotions=["平穏"], emotion_details=[{"type": "平穏", "strength": "medium"}])
    assert _one(db, "select public.emlis_save_with_initial($1,$2,$3)", sender, key, record, service=True)
    # This fixture runs only notification jobs. Keep other work pending.
    _rows(db, """update recovery_model.effects set available_at=now()+interval '1 day'
        where input_id=$1 and kind<>'notify'""", key)
    task = _one(db, "select public.emlis_effect_take()", service=True)
    assert task["p_input_id"] == key and task["p_kind"] == "notify"
    token = task["p_token"]
    assert _one(db, "select public.emlis_effect_begin_atomic($1,'notify',$2)", key, token, service=True)
    viewers = json.dumps([dict(viewer_user_id=viewer, push_enabled=True)])
    for outcome in (True, False):
        assert _one(db, "select public.emlis_queue_notification($1,$2,$3)",
                    key, token, viewers, service=True) is outcome
    if scenario == "muted":
        _rows(db, "insert into public.friend_notification_settings values ($1,$2,false)", viewer, sender)


class _Bridge:
    """Only the known HTTP reads, claim predicates, and settlement writes."""
    def __init__(self, db, scenario):
        self.db = db
        self.scenario = scenario
        state, = _rows(db, "select * from recovery_model.emo_cases where scenario=$1", scenario)
        self.viewer = state["viewer"]
        self.sender = state["sender"]
        self.arrived = set()
        self.requests = []
        self.encoded = {}

    async def rpc(self, name, body, **kwargs):
        names = ["p_" + key for key in RPC[name].split()]
        assert set(names) == set(body)
        sql = "select public." + name + "(" + ",".join("$" + str(i+1) for i in range(len(names))) + ")"
        value = _one(self.db, sql, *(body[k] for k in names), service=True)
        return httpx.Response(200, json=value)

    async def get(self, path, *, params, **kwargs):
        if path == "/rest/v1/emotion_notification_settings":
            uid = self.viewer
            assert params["is_enabled"] == "eq.false"
            assert json.loads("[" + params["viewer_user_id"][4:-1] + "]") == [uid]
            assert params["or"] == (f"(owner_user_id.eq.{self.sender},"
                                    f"and(viewer_user_id.eq.{uid},owner_user_id.eq.{uid}))")
            records = _rows(self.db, """select viewer_user_id from public.emotion_notification_settings
                where viewer_user_id=$1 and owner_user_id in ($1,$2) and is_enabled is false""",
                            uid, self.sender, service=True)
        else:
            assert path == "/rest/v1/astor_jobs" and params["status"] == "eq.running"
            assert params["job_type"] == f'in.("{APP}","{WEB}")'
            records = [r["j"] for r in _rows(self.db, """select to_jsonb(j) as j from public.astor_jobs j
                where status='running' and job_type in ($1,$2)
                order by started_at,updated_at limit $3""", APP, WEB, int(params["limit"]), service=True)]
        return httpx.Response(200, json=records)

    async def patch(self, path, *, params, json, prefer, **kwargs):
        # Preserve microseconds via to_jsonb, as in PostgREST. The ordinary
        # fixture's JS millisecond conversion would break the revision fence.
        assert path == "/rest/v1/astor_jobs" and prefer == "return=representation"
        assert set(json) <= {"status","attempts","worker_id","started_at","finished_at",
                             "updated_at","run_after","last_error"}
        assert set(params) <= {"job_key","status","attempts","worker_id","started_at",
                               "updated_at","user_id","job_type","max_attempts","select"}
        assert {"job_key","status"} <= set(params)
        args = list(json.values())
        updates = [f"{k}=${i}" for i,k in enumerate(json, 1)]
        where = []
        for k, v in params.items():
            if k == "select":
                assert v == "job_key"
                continue
            assert v.startswith("eq.")
            args.append(v[3:])
            where.append(f"{k}=${len(args)}")
        sql = "update public.astor_jobs j set " + ",".join(updates) + " where " + " and ".join(where)
        records = _rows(self.db, sql + " returning to_jsonb(j) as j", *args, service=True)
        return httpx.Response(200, json=[r["j"] for r in records])

    async def transport(self, request):
        self.requests.append(request.url.host)
        assert request.method == "POST"
        if request.url.host == "fcm.googleapis.com":
            kind = APP
            assert request.url.path == "/v1/projects/offline/messages:send"
            message = json.loads(request.content)["message"]
            assert message["token"] == "offline-" + self.viewer
            assert message["notification"] == {"title": "Emlis", "body": "架空さんが『平穏（中）』を入力しました"}
            assert message["data"] == {"type":"emotion_log","target":"emotion_log","user_id":self.viewer}
            binding = """select j.job_key,null::uuid,null::uuid,j.started_at from public.astor_jobs j
                where j.user_id=$3 and j.payload->'recipient_user_ids'=jsonb_build_array($4::uuid)
                  and j.job_type='send_fcm_push_v1' and j.status='running' and j.attempts=1"""
            args = (self.sender, self.viewer)
        else:
            kind = WEB
            assert request.url.host == "web.push.apple.com" and request.url.path.startswith("/offline-")
            assert request.headers["content-encoding"] == "aes128gcm" and len(request.content)>100
            assert self.encoded.pop(request.headers["topic"]) == request.content
            binding = """select j.job_key,s.id,d.claim_id,j.started_at from public.web_push_deliveries d
                join public.web_push_subscriptions s on s.id=d.subscription_id
                join public.astor_jobs j on j.job_key='web_push:'||d.event_id::text
                where j.status='running' and d.state='claimed' and s.endpoint=$3 and s.owner_id=$4
                  and replace(d.event_id::text,'-','')=$5"""
            args = (str(request.url), self.viewer, request.headers["topic"])
        stop = self.scenario in ("before","after") and not self.resuming
        accepted = not stop or self.scenario == "after"
        sql = """insert into recovery_model.emo_boundary(scenario,accepted,job_key,subscription,claim,started_at)
            select $1,$2,x.* from (""" + binding + ") x returning accepted"
        assert _one(self.db, sql, self.scenario, accepted, *args) is accepted
        if stop:
            assert kind not in self.arrived
            self.arrived.add(kind)
            if self.arrived == {APP, WEB}:
                assert self.db.conn.info.transaction_status.name == "IDLE"
                os._exit(82 if accepted else 81)
            await asyncio.Future()  # Both channels must be inside their HTTP calls at the stop.
        if self.scenario == "timeout":
            raise httpx.ReadTimeout("synthetic lost response", request=request)
        return httpx.Response(200 if kind == APP else 201)

    def bind(self, patch):
        import api_emotion_submit as api
        import astor_job_queue as queue
        import emotion_follower_visibility as visibility
        import supabase_client
        import web_push

        # Check the real plaintext before encryption, then compare that
        # encoded body to the one presented to the simulated transport.
        from pywebpush import WebPusher
        encode = WebPusher.encode

        def checked(pusher, payload, **kwargs):
            event = json.loads(payload)
            assert event == {"type":"emotion_log", "event_id":event["event_id"]}
            out = encode(pusher, payload, **kwargs)
            self.encoded[event["event_id"].replace("-", "")] = out["body"]
            return out

        patch.setattr(WebPusher, "encode", checked)
        for module in (api, visibility, supabase_client, web_push):
            patch.setattr(module, "sb_post_rpc", self.rpc)
        patch.setattr(api, "_ensure_supabase_config", lambda: None)
        patch.setattr(api, "_sb_get_shared", self.get)
        patch.setattr(queue, "ensure_supabase_config", lambda: None)
        patch.setattr(queue, "sb_patch", self.patch)
        patch.setattr(queue, "sb_get", self.get)
        patch.setattr(api, "FCM_PUSH_ENABLED", True)
        patch.setattr(api, "_has_fcm_v1_credentials", lambda: True)
        patch.setattr(api, "_get_fcm_oauth_access_token", lambda: ("offline", None, "offline", None))
        client = httpx.AsyncClient
        patch.setattr(httpx, "AsyncClient", lambda **kw: client(
            transport=httpx.MockTransport(self.transport),trust_env=False,**kw))
        patch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(self.transport))

    async def deliver(self, kind):
        import astor_job_queue as queue
        import astor_worker as worker
        from emotion_notification import settle_once

        actor = "resumed" if self.resuming else "initial"
        uid = self.sender if kind == APP else self.viewer
        raw = _one(self.db, """select to_jsonb(j) from public.astor_jobs j
            where job_type=$1 and user_id=$2 and status='queued'""", kind, uid, service=True)
        candidate = queue._row_to_job(raw)
        async def acquire():
            return await queue.claim_job(job_key=candidate.job_key, worker_id=actor,
                                         attempts=candidate.attempts, candidate=candidate)
        job = await acquire()
        assert await acquire() is None  # A second poll saw the same queued revision.
        if kind == APP and self.resuming:
            assert job is None and candidate.attempts == 1
            return
        assert job and job.attempts == (2 if self.resuming else 1)
        if kind == APP:
            await settle_once(job, actor, worker._handle_send_fcm_push_v1,
                              queue.mark_done_if_unchanged, queue.mark_failed)
        else:
            await worker.deliver_web_push_job(job.user_id, job.payload)
            assert await queue.mark_done_if_unchanged(job_key=job.job_key, worker_id=actor,
                                                       expected_updated_at=job.updated_at, claim=job)

    async def pair(self, *, resuming=False):
        self.resuming = resuming
        with pytest.MonkeyPatch.context() as patch:
            self.bind(patch)
            await asyncio.wait_for(asyncio.gather(self.deliver(APP), self.deliver(WEB)), timeout=30)
        expected = {"muted": [], "before": [], "after": ["web.push.apple.com"]}
        assert sorted(self.requests) == expected.get(self.scenario, ["fcm.googleapis.com","web.push.apple.com"])


async def _resume(db):
    import astor_job_queue as queue

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz) + timedelta(minutes=16)

    with pytest.MonkeyPatch.context() as patch:
        bridge = _Bridge(db, "before")
        patch.setattr(queue, "ensure_supabase_config", lambda: None)
        patch.setattr(queue, "sb_get", bridge.get)
        patch.setattr(queue, "sb_patch", bridge.patch)
        # Advance the stale scanner's clock. Leave persisted claim times intact.
        patch.setattr(queue, "datetime", Later)
        for count in (4,0):
            assert await queue.requeue_stale_running_jobs(job_types=[APP,WEB],
                stale_running_seconds=900, worker_id="resumed") == count
        for scenario in ("before","after"):
            await _Bridge(db, scenario).pair(resuming=True)


def _check(db):
    app = _rows(db, """select c.scenario,j.status,j.attempts,
            recovery_model.notification_evidence(j.job_key) as evidence
        from recovery_model.emo_cases c join public.astor_jobs j on j.user_id=c.sender
        where j.job_type='send_fcm_push_v1'""")
    assert len(app) == 5 and all(r["attempts"] == 1 for r in app)
    assert {r["scenario"]:(r["status"],r["evidence"]) for r in app} == {
        "before":("failed","hold_unknown"),"after":("failed","hold_unknown"),
        "timeout":("failed","hold_unknown"),"muted":("failed","hold_access"),
        "control":("done","settled_or_skipped")}
    web = _rows(db, """select c.scenario,j.status,j.attempts,d.attempts as tries,
            recovery_model.notification_evidence(j.job_key,s.id) as evidence
        from recovery_model.emo_cases c join public.web_push_events e on e.owner_id=c.viewer
        join public.astor_jobs j on j.job_key='web_push:'||e.id::text
        join public.web_push_subscriptions s on s.owner_id=e.owner_id
        left join public.web_push_deliveries d on d.event_id=e.id and d.subscription_id=s.id""")
    assert len(web) == 6 and all(r["status"] == "done" and
        r["attempts"] == (2 if r["scenario"] in ("before","after") else 1) for r in web)
    assert sorted((r["scenario"],r["evidence"],r["tries"]) for r in web) == sorted([
        ("before","hold_claimed",1), ("after","hold_claimed",1),
        ("after","provider_accepted",1), ("timeout","hold_unknown",1),
        ("muted","hold_pending",None), ("control","provider_accepted",1)])
    summary, = _rows(db, (HERE / "tests/web_push_state.sql").read_text())
    assert summary["blocked"] and [summary[k] for k in
        ("pending","claimed","unknown_results","accepted","settled_jobs")] == [1,2,1,2,5]
    # Missing Web delivery evidence must not be interpreted as permission.
    assert not _one(db, """select viewer=any(recovery_model.notification_viewers(sender))
        from recovery_model.emo_cases where scenario='muted'""")

    # The mock provider has no deduplication. A second attempt on even one
    # job/subscription, whether or not it succeeded, fails this audit.
    calls = _rows(db, """select b.scenario,b.subscription is not null as web,b.accepted,
           coalesce(d.claim_id=b.claim and d.attempts=1,
                    b.subscription is null and b.started_at=j.started_at and j.attempts=1) as matched,
           count(*) over(partition by b.job_key,b.subscription) as n
        from recovery_model.emo_boundary b join public.astor_jobs j using(job_key)
        left join public.web_push_deliveries d on d.subscription_id=b.subscription
           and b.job_key='web_push:'||d.event_id::text""")
    assert all(r["matched"] and r["n"]==1 for r in calls)
    assert sorted((r["scenario"],r["web"],r["accepted"]) for r in calls) == sorted([
        (scenario,web,scenario!="before") for scenario in ("before","after","timeout","control")
        for web in (True,False)] + [("after",True,True)])
    assert not _rows(db, """select 1 from public.astor_jobs
        where job_type in ($1,$2) and status in ('queued','running')""", APP, WEB)
    assert not _rows(db, """select 1 from public.web_push_events e join public.web_push_subscriptions s
        on s.owner_id=e.owner_id join public.web_push_deliveries d
        on d.event_id=e.id and d.subscription_id=s.id
        where public.web_push_pending_subscriptions(e.id,e.owner_id,s.vapid_key_id) ? s.id::text""")


def run(conn, phase):
    assert __debug__ and conn.info.dbname == "emlis_disposable_emotion"
    assert phase in ("prepare","before","after","verify")
    db = Db(conn)
    db.prepare(first=phase=="prepare")

    def denied(*args, **kwargs):
        raise AssertionError("no external I/O")

    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(WORKER))
        for op in ("connect","connect_ex","sendto"):
            patch.setattr(socket.socket, op, denied)
        patch.setattr(socket, "getaddrinfo", denied)
        import web_push
        assert Path(web_push.__file__).parent == WORKER
        if phase == "prepare":
            _install(db)
        # Derive a throwaway test-only signing key from this fixture's random
        # database identity. Neither a real subscription nor real VAPID is used.
        seed = _one(db, "select seed from recovery_model.emo_seed")
        patch.setenv("EMLIS_WEB_PUSH_ENABLED","true")
        patch.setenv("EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY",_encode(sha256(seed.encode()).digest()))
        patch.setenv("EMLIS_WEB_PUSH_VAPID_SUBJECT","mailto:test@example.invalid")
        web_push.web_push_config.cache_clear()
        key_id = web_push.web_push_config().key_id
        if phase == "prepare":
            _reserve(db, "muted", key_id)
            return
        import astor_worker
        import emotion_notification
        assert all(Path(m.__file__).parent == WORKER for m in (astor_worker, emotion_notification))
        if phase == "before":
            asyncio.run(_Bridge(db, "muted").pair())
            # Start the five-minute native authorization window here, not
            # during provisioning of the earlier container.
            _reserve(db, "before", key_id)
            asyncio.run(_Bridge(db, "before").pair())
        elif phase == "after":
            for scenario in ("timeout","after"):
                _reserve(db,scenario,key_id)
                asyncio.run(_Bridge(db,scenario).pair())
        else:
            asyncio.run(_resume(db))
            _reserve(db,"control",key_id)
            asyncio.run(_Bridge(db, "control").pair())
            _check(db)
            return
        raise AssertionError("expected a hard stop")
