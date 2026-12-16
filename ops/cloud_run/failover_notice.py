"""Isolated failover of one-shot FCM and Web emotion notifications.

The mock transport has no deduplication. Its observations are inaccessible to
both workers. Interruptions before the dispatch grant, at the HTTP boundary
before acceptance and immediately after acceptance must stay distinguishable
to the verifier, even though the last two look identical to the successor.
"""
import asyncio
from hashlib import sha256
from pathlib import Path
import socket

import httpx
import pytest

import durable_emotion as trial
from durable_emotion import APP, WEB, HERE, ROOT, WORKER, _one, _rows
from recover_db import Db

INTERRUPTED = ("ready", "revoked", "hidden", "mute", "before", "after", "private")
AMBIGUOUS = ("before", "after", "timeout")
RPC = {
    "emlis_begin_native": "job_key worker_id updated_at owner viewer token_hash",
    "emlis_prepare_web": "event owner subscription key_id worker_id updated_at",
    "emlis_begin_web": "event owner subscription key_id worker_id updated_at target_hash",
}


def _install(db):
    original = db.script

    def install(sql):
        # Only rebind the disposable fixture's database guard, never a runtime query.
        original(sql.replace("'emlis_disposable_emotion'", "'emlis_disposable_notice'"))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "script", install)
        trial._install(db)
    db.script((HERE / "failover_push.sql").read_text())
    # Use the pinned application feed reader and its existing visibility view.
    # Limit reads in the candidate to unchanged, authorized reservations.
    source = (ROOT / "supabase/migrations/20261121111000_follow_author_content_visibility.sql").read_text()
    reader = source[source.index("CREATE FUNCTION public.emotion_log_feed_for_viewer"):
                    source.index("CREATE OR REPLACE FUNCTION public.piece_read_public_feed_v2")]
    check = "WHERE f.viewer_user_id=p_viewer_user_id AND v.can_receive_emotion_notifications"
    assert reader.count(check) == 1
    db.script("begin;\n" + reader.replace(check, check + """
        AND recovery_model.notice_visible(f.owner_user_id,f.viewer_user_id,f.created_at,f.items)""") + """
        revoke all on function public.emotion_log_feed_for_viewer(uuid,integer) from public,anon,authenticated;
        grant execute on function public.emotion_log_feed_for_viewer(uuid,integer) to service_role;
        commit;""")
    for role in ("anon", "authenticated"):
        for call in ("emlis_prepare_web(null,null,null,null,null,null)",
                     "emlis_begin_web(null,null,null,null,null,null,null)",
                     "emlis_begin_native(null,null,null,null,null,null)",
                     "emotion_log_feed_for_viewer(null,1)"):
            assert db.query("select public." + call, role=role).get("code") == "42501"
    assert db.query("select recovery_model.take_notices('x','y')", role="service_role").get("code") == "42501"


def _reserve(db, scenario, key_id):
    if scenario != "private":
        return trial._reserve(db, scenario, key_id)
    # Existing explicit opt-in on a private input shares emotion and strength
    # only, without a Web event. It is distinct from a later privacy change.
    query = db.query

    def opt_in(sql, params=(), role=None, **kw):
        if sql.startswith("select public.emlis_save_with_initial("):
            assert params[2]["notify_followers"] is True
            params = (*params[:2], dict(params[2], is_secret=True))
        return query(sql, params, role, **kw)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "query", opt_in)
        trial._reserve(db, scenario, key_id)


class _Pause(BaseException):
    """Leave application state untouched at the interrupted await."""


class _Bridge(trial._Bridge):
    async def _invoke(self, name, body, **kw):
        reply = await super().rpc(name, body, **kw)
        # HTTPX json=None emits an empty body. PostgREST serializes SQL
        # NULL from a scalar function as the JSON literal null.
        return reply if reply.content else httpx.Response(200, content=b"null")

    async def rpc(self, name, body, **kw):
        if name in ("emlis_begin_web", "emlis_begin_native"):
            if self.actor == "primary" and self.scenario not in ("before", "after"):
                self.paused = name
                raise _Pause
            # Invalid device and worker revisions cannot consume a dispatch.
            for key in ("p_worker_id", "p_target_hash" if name == "emlis_begin_web" else "p_token_hash"):
                bogus = await self._invoke(name, {**body, key: "stale"})
                assert not bogus.json()
            result = await self._invoke(name, body, **kw)
            if result.json():
                duplicate = await self._invoke(name, body)
                assert not duplicate.json()
            return result
        return await self._invoke(name, body, **kw)

    async def transport(self, request):
        if self.actor == "primary":
            assert self.scenario in ("before", "after") and not self.arrived
            # One isolated bridge per channel. The old test's mock records
            # acceptance and waits for its peer, never touching a live device.
            task = asyncio.create_task(super().transport(request))
            await asyncio.sleep(0)
            assert len(self.arrived) == 1 and not task.done()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            self.paused = "http"
            raise _Pause
        return await super().transport(request)

    async def perform(self, job, actor):
        import astor_job_queue as queue
        import astor_worker as worker
        from emotion_notification import settle_once

        self.actor = actor
        self.resuming = actor != "primary"
        with pytest.MonkeyPatch.context() as patch:
            self.bind(patch)
            if job.status == "queued":
                assert actor in ("primary", "control")
                job = await queue.claim_job(job_key=job.job_key, worker_id=actor,
                                            attempts=job.attempts, candidate=job)
            assert job and job.worker_id == actor and job.attempts == 1
            try:
                if job.job_type == APP:
                    await settle_once(job, actor, worker._handle_send_fcm_push_v1,
                                      queue.mark_done_if_unchanged, queue.mark_failed)
                else:
                    await worker.deliver_web_push_job(job.user_id, job.payload, claim=job)
                    assert await queue.mark_done_if_unchanged(job_key=job.job_key, worker_id=actor,
                                                               expected_updated_at=job.updated_at, claim=job)
            except _Pause:
                assert actor == "primary"
                assert self.paused == ("http" if self.scenario in ("before", "after") else
                                       "emlis_begin_native" if job.job_type == APP else "emlis_begin_web")
                return
            assert actor != "primary"


def _jobs(db, status):
    import astor_job_queue as queue
    return [(r["scenario"], queue._row_to_job(r["job"])) for r in _rows(db, """
        select c.scenario,to_jsonb(j) as job from recovery_model.emo_cases c
        join public.astor_jobs j on (j.job_type=$1 and j.user_id=c.sender)
                               or (j.job_type=$2 and j.user_id=c.viewer)
        where j.status=$3 order by c.scenario,j.job_type""", APP, WEB, status)]


async def _dispatch(db, actor):
    jobs = _jobs(db, "running" if actor == "standby" else "queued")
    assert len(jobs) == {"primary":13, "standby":11, "control":4}[actor]
    for scenario, job in jobs:
        await _Bridge(db, scenario).perform(job, actor)


async def _resume(db):
    import astor_job_queue as queue

    old = _jobs(db, "running")
    assert len(old) == 13
    # A permission, a source and a mute change after preparation.
    _rows(db, """insert into public.user_blocks(blocker_user_id,blocked_user_id)
            select viewer,sender from recovery_model.emo_cases where scenario='revoked'""")
    _rows(db, """update public.emotions set is_secret=true where id=(
            select input from recovery_model.emo_cases where scenario='hidden')""")
    _rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
            select viewer,sender,false from recovery_model.emo_cases where scenario='mute'""")
    for expected in (13, 0):
        assert _one(db, "select recovery_model.take_notices('primary','standby')") == expected
    # A delayed response cannot finish a closed subscription. The delayed
    # queue owner's PATCH must fail even while the replacement is running.
    assert _one(db, """select count(*)=2 and bool_and(not public.web_push_finish_delivery(
            event_id,subscription_id,claim_id,'accepted')) from public.web_push_deliveries""", service=True)
    for scenario, job in old:
        bridge = _Bridge(db, scenario)
        with pytest.MonkeyPatch.context() as patch:
            bridge.bind(patch)
            assert not await queue.mark_done_if_unchanged(job_key=job.job_key, worker_id="primary",
                                                     expected_updated_at=job.updated_at, claim=job)
            if job.job_type == APP:
                from emotion_notification import _current
                assert not await _current(job, "primary")
            else:
                import web_push
                await web_push.deliver_web_push_job(job.user_id, job.payload, claim=job)
            assert not bridge.requests
    await _dispatch(db, "standby")


def _verify(db):
    assert not _jobs(db, "running") and not _jobs(db, "queued")
    jobs = _jobs(db, "failed") + _jobs(db, "done")
    assert len(jobs) == 17 and all(j.attempts == 1 for _, j in jobs)
    for scenario, job in jobs:
        assert job.status == ("done" if scenario in ("ready", "private", "control") else "failed")
        if scenario in AMBIGUOUS:
            assert job.last_error in ("emotion_delivery_unconfirmed", "emotion_delivery_partial")
    # Count every HTTP request, including a hypothetical duplicate to the same
    # endpoint. No test deduplication and no read of this table by the worker.
    calls = _rows(db, """select scenario,subscription is not null as web,accepted,
        count(*) over (partition by job_key,subscription) as n from recovery_model.emo_boundary""")
    assert all(r["n"] == 1 for r in calls)
    assert sorted((r["scenario"], r["web"], r["accepted"]) for r in calls) == sorted([
        (s, w, s != "before") for s in ("ready", "before", "after", "timeout", "control") for w in (False,True)
    ] + [("after",True,True),("private",False,True)])
    assert not _one(db, """select exists(select from public.web_push_events e
            join recovery_model.emo_cases c on e.owner_id=c.viewer where c.scenario='private')""")
    web = _rows(db, """select c.scenario,d.state,d.attempts from public.web_push_deliveries d
        join public.web_push_events e on e.id=d.event_id join recovery_model.emo_cases c on c.viewer=e.owner_id""")
    assert sorted((r["scenario"], r["state"], r["attempts"]) for r in web) == sorted(
        [(s, "unknown", 1) for s in AMBIGUOUS] + [(s,"accepted",1) for s in ("ready","control","after")])
    for row in _rows(db, "select * from recovery_model.emo_cases"):
        def read(uid):
            return _one(db, "select public.emotion_log_feed_for_viewer($1,200)", uid, service=True)
        assert read(row["sender"]) == []
        feed = read(row["viewer"])
        if row["scenario"] in ("hidden","revoked","mute"):
            assert feed == []
        else:
            item, = feed
            assert set(item) == {"id","viewer_user_id","owner_user_id","owner_name","items","created_at"}
            assert item["viewer_user_id"] == row["viewer"] and item["owner_user_id"] == row["sender"]
            assert item["items"] == [{"type":"平穏","strength":"medium"}] and item["owner_name"] == "架空"
    assert _one(db, "select recovery_model.take_notices('primary','standby')") == 0


def run(conn, phase, *, open_same=None):
    assert __debug__ and conn.info.dbname == "emlis_disposable_notice"
    assert phase in ("prepare", "primary", "standby", "verify")
    db = Db(conn)
    db.prepare(first=phase=="prepare")

    def denied(*args, **kwargs):
        raise AssertionError("No external I/O")

    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(WORKER))
        for op in ("connect", "connect_ex", "sendto"):
            patch.setattr(socket.socket, op, denied)
        patch.setattr(socket, "getaddrinfo", denied)
        for name, keys in RPC.items():
            patch.setitem(trial.RPC, name, keys)
        import web_push
        import astor_worker
        import emotion_notification
        assert all(Path(m.__file__).parent == WORKER for m in (web_push,astor_worker,emotion_notification))
        if phase == "prepare":
            _install(db)
        seed = _one(db, "select seed from recovery_model.emo_seed")
        patch.setenv("EMLIS_WEB_PUSH_ENABLED", "true")
        patch.setenv("EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY", trial._encode(sha256(seed.encode()).digest()))
        patch.setenv("EMLIS_WEB_PUSH_VAPID_SUBJECT", "mailto:test@example.invalid")
        web_push.web_push_config.cache_clear()
        key_id = web_push.web_push_config().key_id
        if phase == "prepare":
            for scenario in INTERRUPTED:
                _reserve(db, scenario, key_id)
        elif phase == "primary":
            asyncio.run(_dispatch(db, "primary"))
            assert len(_jobs(db, "running")) == 13
            assert _one(db, "select count(*) from public.web_push_deliveries") == 2
        elif phase == "standby":
            asyncio.run(_resume(db))
            for scenario in ("control", "timeout"):
                _reserve(db, scenario, key_id)
            asyncio.run(_dispatch(db, "control"))
        else:
            _verify(db)
