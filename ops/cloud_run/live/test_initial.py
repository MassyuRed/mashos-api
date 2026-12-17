"""Only the repository's isolated local PostgreSQL 17 cluster and synthetic records."""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest

from ops.cloud_run.live.prepare import INFERENCE, OPS
from ops.cloud_run.live.combined import build
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401

HERE = Path(__file__).resolve().parent
ROOT = OPS.parents[1]


@pytest.fixture
def app(sessions, monkeypatch, tmp_path):
    """Use the catalog order of the live diary and the real Q3 migration chain."""
    monkeypatch.syspath_prepend(str(OPS / "tests"))
    monkeypatch.syspath_prepend(str(ROOT / "ai/tests"))
    from test_cutover_postgres import BOOT, SOURCES, MIGRATIONS, existing_sql, tier_sql
    from ops.cloud_run.recover_db import Db

    sessions.admin.execute("alter role service_role rename to placebo_role")
    sessions.admin.execute("create database handoff")
    admin, first, other = [sessions.connect("handoff") for _ in range(3)]
    db = Db(admin)
    db.script(BOOT)
    for filename in SOURCES:
        db.script((MIGRATIONS / filename).read_text())
    db.script(tier_sql())
    db.script(existing_sql(native=True))
    db.script("alter table public.myprofile_links add column created_at timestamptz default now()")
    for name in ("initial.sql","effects.sql","aggregate/install.sql","aggregate/queue.sql",
                 "ingest/queue.sql","notification.sql"):
        db.script((HERE / name).read_text())
    for conn in (first, other):
        conn.execute("set role service_role")
    return db, first, other


def person(db, tier="free"):
    uid = uuid4()
    db.conn.execute("insert into auth.users values (%s)", [uid])
    db.conn.execute("insert into public.profiles values (%s,%s)", [uid, tier])
    return uid


def draft():
    return dict(created_at=datetime.now(timezone.utc).isoformat(), emotions=["平穏"],
                memo="会議の資料を読み直した。終わって少し安心した。", category=["仕事"],
                is_secret=False, receive_emlis_questions=True,
                emotion_details=[dict(type="平穏", strength="medium")])


def save(conn, uid, key=None, input_id=None, read=False, digest="a"):
    return conn.execute("select public.emlis_cloud_save(%s,%s,%s,%s,%s,%s)",
                        (uid, input_id or uuid4(), None if read else json.dumps(draft()), key,
                         digest * 64 if key else None, read)).fetchone()[0]


def claim(conn, worker, request, recover=False):
    return conn.execute("select public.emlis_cloud_take(%s,%s,%s)", [worker, request, recover]).fetchone()[0]


def test_grants_replay_and_deletion(app):
    db, first, other = app
    roles = db.conn.execute("""
        select has_function_privilege('anon',oid,'execute'),
               has_function_privilege('authenticated',oid,'execute'),
               has_function_privilege('service_role',oid,'execute'),prosecdef
        from pg_proc where pronamespace='public'::regnamespace and proname like 'emlis_cloud_%'
    """).fetchall()
    assert roles == [(False, False, True, False)] * 10
    uid, key, input_id = person(db), uuid4(), uuid4()
    out = save(first, uid, key, input_id)
    assert out["queued"] and out["first_request"]
    assert save(other, uid, key, input_id, read=True) == out
    assert save(other, uid, key) == {**out, "first_request": False}
    assert save(other, uid, key, digest="b") == {"conflict": True}
    db.conn.execute("delete from public.emotions where id=%s", (input_id,))
    assert save(other, uid, key) == {"conflict": True}
    assert not db.conn.execute("select from emlis_delivery.initial").fetchall()
    assert not db.conn.execute("select from public.emotions").fetchall()


def test_recover_without_duplicate_or_extension(app):
    db, first, other = app
    worker, request, uid = uuid4(), uuid4(), person(db)
    record = save(first, uid)
    previous = claim(first, worker, request)
    lease = "select expires_at,claims from emlis_delivery.initial"
    before = first.execute(lease).fetchone()
    assert not claim(other, uuid4(), request, True)
    assert not claim(other, uuid4(), uuid4())
    after = claim(other, worker, request, True)
    assert after["input_id"] == record["inserted"]["id"]
    assert after["lease_token"] != previous["lease_token"]
    assert first.execute(lease).fetchone() == before
    db.conn.execute("update public.profiles set subscription_tier='premium' where id=%s", (uid,))
    assert not claim(first, worker, request, True)
    assert first.execute("select state from emlis_delivery.initial").fetchone() == ("inspect",)


@pytest.fixture
def staged(tmp_path, monkeypatch):
    root = tmp_path / "combined"
    build(root)
    target = root / INFERENCE
    monkeypatch.syspath_prepend(str(target))
    for name in ("emlis_thread_factory", "emlis_thread_service", "emlis_thread_store",
                 "emlis_cloud_transport", "initial_worker", "initial_submission",
                 "api_emotion_submit", "emotion_submit_service", "emlis_ai_reply_service"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    def deny_network(*args, **kwargs):
        raise AssertionError("unexpected external HTTP request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_network)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_network)
    return target


@pytest.mark.parametrize("tier,cut", [("free", "lost_ack"), ("free", "admitted"),
                                     ("free", "dispatched"), ("plus", "admitted"),
                                     ("premium", "lost_ack")])
def test_submit_and_worker(app, staged, monkeypatch, tier, cut):
    import api_emotion_submit
    import emotion_submit_service as service
    import emlis_thread_factory
    import emlis_thread_store
    import initial_worker
    import supabase_client
    from test_initial_reply_stop import BODY
    from test_emlis_natural_reply_application import _active_application_owner
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply

    db, first, other = app
    from test_emlis_q2_application import answer
    from test_emlis_natural_question_application import THREE, FINAL
    uid = str(person(db, tier))
    paid = tier != "free"
    interrupted = set()

    class StopProcess(BaseException):
        pass

    async def rpc(name, payload, **_):
        if name in {"emlis_thread_commit", "emlis_thread_history_read", "emlis_thread_read", "emlis_thread_context", "emlis_thread_related_context"}:
            return await db.rpc(name, payload)
        assert name in {"emlis_cloud_save", "emlis_cloud_take", "emlis_cloud_commit"}
        args = ",".join(f"{k} => ${i}" for i, k in enumerate(payload, 1))
        values = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in payload.values()]
        if name == "emlis_cloud_commit":
            stale = values.copy()
            stale[list(payload).index("p_lease_token")] = str(uuid4())
            denied = db.query(f"select public.{name}({args}) as val", stale, "service_role")
            assert denied["code"] == "40001"
        raw = db.query(f"select public.{name}({args}) as val", values, "service_role", error_message=True)
        assert "code" not in raw, raw
        result = raw["rows"][0]["val"]
        if cut == "lost_ack" and name in {"emlis_cloud_save", "emlis_cloud_take"} and name not in interrupted:
            interrupted.add(name)
            raise httpx.ReadTimeout("simulated response loss")
        if name == "emlis_cloud_commit" and not interrupted and cut != "lost_ack":
            stage = payload["p_events"][0]["payload"].get("stage")
            if stage == {"admitted": "INITIAL", "dispatched": "NATURAL_REPLY_CALL_STARTED"}[cut]:
                interrupted.add(stage)
                raise StopProcess
        return httpx.Response(200, content=json.dumps(result), headers={"content-type":"application/json"})

    async def respond(material):
        return NaturalReply(FINAL if paid else BODY, "synthetic", material.source_prefix_ref)

    provider = AsyncMock(side_effect=respond)
    owner = _active_application_owner(monkeypatch, provider, "paid")
    monkeypatch.setattr(emlis_thread_factory, "application_thread_service", lambda: owner)
    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    monkeypatch.setattr(supabase_client, "sb_post_rpc", rpc)
    monkeypatch.setattr(service, "invalidate_prefix", AsyncMock())
    background = Mock()
    monkeypatch.setattr(service, "_start_post_submit_background_tasks", background)
    monkeypatch.setattr(service, "get_subscription_tier_for_user", AsyncMock(return_value=service.SubscriptionTier(tier)))
    monkeypatch.setattr(api_emotion_submit, "_ensure_supabase_config", lambda: None)
    body = dict(user_id=uid, emotions=[api_emotion_submit.EmotionItem(type="不安" if paid else "平穏", strength="medium")],
                memo=THREE if paid else draft()["memo"], memo_action=None, category=["仕事"], notify_friends=False,
                submission_key=str(uuid4()))
    saved = asyncio.run(service.persist_emotion_submission(**body))["inserted"]
    assert asyncio.run(service.persist_emotion_submission(**body))["inserted"]["id"] == saved["id"]
    background.assert_not_called()
    assert first.execute("select count(*) from emlis_delivery.effects").fetchone() == (6,)
    assert (uid, saved["id"]) not in emlis_thread_factory._initial_tasks
    provider.assert_not_awaited()
    if cut != "lost_ack":
        with pytest.raises(StopProcess):
            asyncio.run(initial_worker.process_one(owner))
        db.conn.execute("update emlis_delivery.initial set expires_at=now()-interval '1 minute'")
    status = asyncio.run(initial_worker.process_one(owner))
    assert interrupted
    if cut == "dispatched":
        assert status == "idle"
        provider.assert_not_awaited()
        assert other.execute("select state from emlis_delivery.initial").fetchone() == ("inspect",)
    else:
        assert status == ("question" if paid else "complete")
        view = asyncio.run(owner.get(uid, saved["id"]))
        if paid:
            provider.assert_not_awaited()
            assert view["state"] == "AWAITING_ANSWER"
            view = asyncio.run(answer(owner, uid, view))
            if view["state"] == "AWAITING_CONTINUE":
                view = asyncio.run(owner.action(uid, view["thread_id"], action="stop",
                                               expected_revision=view["revision"], idempotency_key="finish"))
        assert view["current_observation"]["text"] == (FINAL if paid else BODY)
        assert asyncio.run(owner.get(uid, saved["id"]))["timeline"] == view["timeline"]
        provider.assert_awaited_once()
        assert other.execute("select state from emlis_delivery.initial").fetchone() == ("done",)
    assert not claim(first, uuid4(), uuid4())


def test_pause_and_resume(app):
    import psycopg
    db, first, other = app
    uid = person(db)
    key = uuid4()
    out = save(first, uid, key)
    with pytest.raises(psycopg.Error) as exc:
        db.script((HERE / "pause_initial.sql").read_text())
    assert exc.value.sqlstate == "P9903"
    assert claim(first, uuid4(), uuid4())
    db.conn.execute("update emlis_delivery.initial set state='done',token=null,expires_at=null")
    db.conn.execute("update emlis_delivery.effects set state='done'")
    db.script((HERE / "pause_initial.sql").read_text())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        claim(other, uuid4(), uuid4())
    db.script((HERE / "resume_initial.sql").read_text())
    assert not claim(other, uuid4(), uuid4())
    assert save(other, uid, key) == {**out, "first_request": False}
