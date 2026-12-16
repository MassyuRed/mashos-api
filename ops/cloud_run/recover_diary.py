"""Recovery rehearsal, using independent processes and a disposable PostgreSQL fixture.

The caller terminates the enclosing job after each completed phase. No process
or database connection is reused across those phase boundaries. All records
are private, notifications disabled, and no delivery operator is started.
"""
import asyncio
from collections import Counter
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx

import link_diary as diary
from test_dispatch import install, take
from test_notification_jobs import follow
from test_post_save import POST_RPC, TAKE, sql, statuses
from test_recovery_model import rows, state


def _check(db, metas):
    diary._isolated(db)
    assert len(metas) == len(diary.TIERS) and {m["tier"] for m in metas} == set(diary.TIERS)
    ids = set()
    for m in metas:
        assert set(m) == {*diary.IDS, "tier", "notify"} and m["notify"] is False
        for name in diary.IDS:
            value = m[name]
            assert str(UUID(value)) == value and UUID(value).version == 4 and value not in ids
            ids.add(value)
        assert diary._record(db, m) == m["key"]
        assert rows(db, """select input_id from recovery_model.receipts
            where owner_id=$1 and submission_id=$2""", m["user"], m["receipt"]) == [{"input_id": m["key"]}]
        links = rows(db, """select l.viewer_user_id, s.is_enabled is false as muted
            from public.myprofile_links l left join public.friend_notification_settings s
              using(viewer_user_id,owner_user_id) where l.owner_user_id=$1""", m["user"])
        assert {entry["viewer_user_id"]: entry["muted"] for entry in links} == {
            m["viewer"]: False, m["muted"]: True}
    assert not rows(db, "select 1 from public.friend_emotion_feed limit 1")
    assert not rows(db, "select 1 from public.web_push_events limit 1")
    assert not rows(db, "select 1 from recovery_model.notification_links limit 1")


def _history(db):
    # No event body leaves SQL. Compare the same events and contents after
    # another worker starts, not simply the number of completed responses.
    return rows(db, """select t.user_id,t.original_emotion_id as input_id,t.id as thread_id,
        t.state,t.revision,t.last_observation_event_id as latest,
        count(*) filter (where e.kind='OBSERVATION')::int as replies,
        count(*) filter (where e.payload->>'stage'='NATURAL_REPLY_CALL_STARTED')::int as calls,
        bool_or(e.id=t.last_observation_event_id and e.kind='OBSERVATION') as linked,
        encode(sha256(convert_to(jsonb_agg(jsonb_build_array(e.seq,e.id,e.kind,e.payload)
            order by e.seq)::text,'UTF8')),'hex') as events
        from public.emlis_input_threads t join public.emlis_thread_events e on e.thread_id=t.id
        group by t.id order by t.original_emotion_id""")


def _committed(db, metas):
    history = _history(db)
    assert len(history) == len(metas) and len({r["latest"] for r in history}) == len(history)
    assert {(r["user_id"], r["input_id"]) for r in history} == {(m["user"], m["key"]) for m in metas}
    assert all(r["state"] == "COMPLETED" and r["replies"] == r["calls"] == 1 and r["linked"]
               for r in history)
    assert not rows(db, "select 1 from recovery_model.jobs where state<>'done' or attempts<>1")
    return history


def checkpoint(db, metas):
    """An order-independent comparison for the next process, before any cutover."""
    _check(db, metas)
    evidence = [
        sorted(metas, key=lambda m: m["tier"]),
        rows(db, """select e.id,e.user_id,
          encode(sha256(convert_to(to_jsonb(e)::text,'UTF8')),'hex') as source,
          j.state,j.approved_tier,j.attempts from public.emotions e
          join recovery_model.jobs j on j.input_id=e.id order by e.id"""),
        _history(db),
        rows(db, "select input_id,kind,state,attempts from recovery_model.effects order by input_id,kind"),
        rows(db, """select job_key,status,attempts,
            encode(sha256(convert_to(payload::text,'UTF8')),'hex') as payload_hash
            from public.astor_jobs order by job_key"""),
    ]
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()


def _pending(db, metas):
    assert not diary._jobs(db)
    for m in metas:
        assert statuses(db, m["key"]) == dict.fromkeys(diary._kinds(m), "pending")


def submit(db):
    """Accept three distinct requests and stop each offline API just after HTTP 200."""
    diary._isolated(db)
    assert not rows(db, "select 1 from public.emotions limit 1")
    metas = []
    for tier in diary.TIERS:
        user, receipt = str(uuid4()), str(uuid4())
        rows(db, "insert into auth.users values ($1)", user)
        rows(db, "insert into public.profiles values ($1,$2)", user, tier)
        viewer, muted = (follow(db, user)["viewer_user_id"] for _ in range(2))
        rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
                    values ($1,$2,false)""", muted, user)
        m = dict(user=user, receipt=receipt, viewer=viewer, muted=muted, tier=tier, notify=False)
        diary._run(db, m, "api", "submit")
        m["key"] = diary._record(db, m)
        assert state(db, m["key"]) == [{"state": "queued"}]
        metas.append(m)
    _check(db, metas)
    _pending(db, metas)
    assert not _history(db)
    return metas


def commit(db, metas):
    """Commit each reply through the normal worker claim. Exit before it receives the acknowledgement."""
    _check(db, metas)
    _pending(db, metas)
    assert not _history(db)
    pending = {m["key"]: m for m in metas}
    while pending:
        # Observe the order without claiming, rewriting, or deferring a job.
        ready = rows(db, """select input_id from recovery_model.jobs
            where state='queued' and ready_at is not null and attempts=0 order by ready_at,input_id""")
        assert len(ready) == len(pending) and {r["input_id"] for r in ready} == set(pending)
        key = ready[0]["input_id"]
        diary._run(db, pending.pop(key), "worker", "commit")
        assert state(db, key) == [{"state": "done"}]
    _committed(db, metas)
    _pending(db, metas)


def _resume_child(pipe, user, case, stop):
    diary.bridge._submit = _drain
    diary.bridge._submit_process(pipe, user, case, stop)


async def _drain(hooks, db, user, case, stop):
    hooks.setenv("ASTOR_WORKER_QUEUE_ENABLED", "true")
    hooks.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "development")
    import analysis_cumulative_service as maps
    import initial_worker
    import post_save
    import supabase_client

    assert Path(post_save.__file__).parent == Path(initial_worker.__file__).parent == case["source"]
    owner, provider, _ = install(db, hooks)
    assert await initial_worker.process_one(owner) == "idle"
    provider.assert_not_awaited()
    tiers = {m["user"]: m["tier"] for m in case["metas"]}
    expected = {(m["key"], kind) for m in case["metas"] for kind in diary._kinds(m)}
    claimed = set()
    active = None

    async def current(uid, **kwargs):
        return {"subscription_tier": tiers[uid], "items": []}

    async def dispatch(name, payload):
        nonlocal active
        assert name in POST_RPC
        if name != TAKE:
            assert payload["p_input_id"] == active
        response = sql(db, name, **payload)
        if name == TAKE and response is not None:
            active = response["p_input_id"]
            identity = (active, response["p_kind"])
            assert identity in expected and identity not in claimed
            claimed.add(identity)
        return response

    async def rpc(name, payload, **kwargs):
        assert name == "emlis_queue_aggregate"
        return httpx.Response(200, json=await dispatch(name, payload))

    hooks.setattr(maps, "read_maps", AsyncMock(side_effect=current))
    hooks.setattr(supabase_client, "sb_post_rpc", rpc)
    event = asyncio.Event()
    for _ in range(len(expected)):
        assert await post_save.process_effect(dispatch, event) in {"processed", "skipped", "queued"}
    assert claimed == expected
    assert await post_save.process_effect(dispatch, event) == "idle"


def _completed(db, metas):
    _check(db, metas)
    history = _committed(db, metas)
    for m in metas:
        diary._finished(db, m)
    assert not rows(db, "select 1 from recovery_model.effects where attempts<>1")
    jobs = list(diary._jobs(db).values())
    # Ranking and the daily global summary coalesce across users. A JST
    # midnight between requests may produce separate summary date buckets.
    dates = rows(db, """select distinct (requested_at at time zone 'Asia/Tokyo')::date::text as day
                         from recovery_model.effects where kind='global'""")
    assert dates
    expected = {"snapshot_generate_v1": 3, "refresh_account_status_v1": 3,
                "myprofile_latest_refresh_v1": 2, "refresh_ranking_board_v1": 1,
                "refresh_global_summary_v1": len(dates)}
    assert Counter(j["job_type"] for j in jobs) == expected
    assert all(j["status"] == "queued" and j["attempts"] == 0 for j in jobs)
    assert {j["user_id"] for j in jobs if j["job_type"] == "myprofile_latest_refresh_v1"} == {
        m["user"] for m in metas if m["tier"] != "free"}
    for kind in ("snapshot_generate_v1", "refresh_account_status_v1"):
        assert {j["user_id"] for j in jobs if j["job_type"] == kind} == {m["user"] for m in metas}
    assert all(text not in str(jobs) for text in (diary.THOUGHT, diary.ACTION, diary.REPLY))
    return history


def resume(db, metas):
    """A new worker must see the saved replies and process only remaining effects."""
    _check(db, metas)
    before = _committed(db, metas)
    _pending(db, metas)
    # Select the batch child at the harness boundary. It runs the same
    # candidate worker and SQL as the single-request rehearsal.
    with patch.object(diary, "_child", _resume_child):
        diary._run(db, dict(user=metas[0]["user"], metas=metas), "worker", "resume")
    assert _completed(db, metas) == before


def verify(db, metas):
    """Verify the normal and read-only owner paths, rejection of others and safe replay."""
    before = _completed(db, metas)
    snapshot = checkpoint(db, metas)
    for m in metas:
        diary._run(db, m, "api", "submit", "read")
    assert take(db) is None and sql(db, TAKE) is None
    assert _completed(db, metas) == before and checkpoint(db, metas) == snapshot
