"""API-to-worker handoff using pinned code and the actual candidate SQL, no network."""
import asyncio
import json
from pathlib import Path
import runpy
from uuid import uuid4
from unittest.mock import AsyncMock

import httpx
import pytest

import test_initial_reply_stop as api
from test_admitted_recovery import _stopped
from test_initial_job_runtime import candidate, initial_rpc, RPC
from test_paid_initial import caller
from test_recovery_model import model, rows, state, expire, use

OPS = Path(__file__).resolve().parents[1]
process_one = runpy.run_path(str(OPS / "initial_worker.py"))["process_one"]


def ready(db, user, key):
    return rows(db, "select public.emlis_initial_ready($1,$2) as ok", user, key)[0]["ok"]


def take(db):
    result = db.query("select public.emlis_initial_take() as value", [], "service_role",
                      error_message=True)
    assert "code" not in result, result
    return result["rows"][0]["value"]


def _queued_child(pipe, user, key, stop):
    submit = api._submit

    async def with_rpc(patch, db, uid, input_id, stop):
        original = db.rpc

        async def rpc(name, payload, **kwargs):
            if name == "emlis_initial_ready":
                if stop == "reject":
                    return httpx.Response(503, json={"code": "injected"})
                result = db.query("select public.emlis_initial_ready($1,$2) as ok",
                                  [payload["p_user_id"], payload["p_input_id"]], "service_role")
                if stop == "lost-ack":
                    raise httpx.ReadTimeout("synthetic lost acknowledgement")
                return httpx.Response(200, json=result["rows"][0]["ok"])
            return await original(name, payload, **kwargs)

        db.rpc = rpc
        await submit(patch, db, uid, input_id, stop)

    api._submit = with_rpc
    api._submit_process(pipe, user, key, stop)


def seed(db, tier, *, question=False, only_user=False):
    from test_emlis_natural_question_application import THREE
    user, key = str(uuid4()), str(uuid4())
    rows(db, "insert into auth.users values ($1)", user)
    rows(db, "insert into public.profiles values ($1,$2)", user, tier)
    if not only_user:
        emotion = "不安" if question else "平穏"
        rows(db, "insert into public.emotions(id,user_id,created_at,memo,memo_action,category,"
             "emotions,emotion_details) values ($1,$2,(now()-interval '5 seconds') at time zone "
             "'UTC',$3,'',array['仕事'],array[$4::text],$5)", key, user,
             THREE if question else api.MEMO, emotion,
             json.dumps([{"type": emotion, "strength": "medium"}]))
    return user, key


def install(db, patch):
    import emlis_thread_store
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_natural_reply_application import _active_application_owner
    from test_emlis_natural_question_application import FINAL

    checked = set()
    leftover = str(uuid4())
    use(db, leftover)
    caller(db, leftover)

    async def rpc(name, payload, **kwargs):
        if name == "emlis_initial_take":
            assert payload == {}
            return httpx.Response(200, content=json.dumps(take(db)))
        if name == RPC:
            # Neither an authenticated user nor the previous worker may write.
            for role in ("anon", "authenticated"):
                rejected = await initial_rpc(db, name, payload, role=role)
                assert rejected.json()["code"] == "42501"
            for field in ("p_lease_token", "p_user_id", "p_input_id"):
                denied = await initial_rpc(db, name, {**payload, field: str(uuid4())})
                assert denied.json()["code"] == "P9901"
            result = await initial_rpc(db, name, payload)
            assert result.status_code == 200, result.text
            assert rows(db, "select current_setting('recovery_model.token',true) as t")[0]["t"] == leftover
            checked.add(payload["p_expected_revision"])
            return result
        if name == "emlis_interactive_job_commit":
            for role in ("anon", "authenticated"):
                rejected = await initial_rpc(db, name, payload, role=role)
                assert rejected.json()["code"] == "42501"
            denied = await initial_rpc(db, name, {**payload, "p_user_id": str(uuid4())})
            assert denied.json()["code"] == "P9902"
            result = await initial_rpc(db, name, payload)
            assert rows(db, "select current_setting('recovery_model.caller',true) as t")[0]["t"] == leftover
            checked.add("interactive")
            return result
        assert name != "emlis_thread_commit"
        return await db.rpc(name, payload, **kwargs)

    async def respond(material):
        answer = json.loads(material.material_json).get("current_answers")
        return NaturalReply(FINAL if answer else api.BODY, "synthetic", material.source_prefix_ref)

    patch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    provider = AsyncMock(side_effect=respond)
    owner = _active_application_owner(patch, provider, "paid")
    return owner, provider, checked


@pytest.mark.parametrize("mode", ["queued", "reject", "lost-ack"])
def test_accepted_submit_survives_exit_without_local_generation(candidate, monkeypatch, tmp_path, mode):
    db = candidate
    user, key = seed(db, "free", only_user=True)
    # Only the child API sees the new dispatch route.
    folder = tmp_path / "api"
    stage = runpy.run_path(str(OPS / "stage.py"))
    # Keep this as a regression test for the earlier two-step candidate.
    # test_atomic_save.py exercises the new single transaction.
    stage["stage"](OPS.parents[1], "api", folder)
    stage["apply_candidate"](folder, ["emlis_ai_reply_service.py"], "initial_job_dispatch.patch")
    with monkeypatch.context() as child:
        child.syspath_prepend(str(folder / stage["INFERENCE"]))
        child.setattr(api, "_submit_process", _queued_child)
        api._run_api(db, user, key, stop=mode)
    assert rows(db, "select ready_at is not null as ready from recovery_model.jobs where input_id=$1",
                key) == [{"ready": mode != "reject"}]
    if mode == "reject":
        assert take(db) is None
        assert rows(db, "select id from public.emotions where id=$1", key) == [{"id": key}]
        return
    assert not rows(db, "select id from public.emlis_input_threads where original_emotion_id=$1", key)
    owner, provider, checked = install(db, monkeypatch)
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "read_only")
    assert asyncio.run(process_one(owner)) == "paused"
    assert state(db, key) == [{"state": "queued"}]
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "active")
    assert asyncio.run(process_one(owner)) == "complete"
    assert asyncio.run(process_one(owner)) == "idle"
    provider.assert_awaited_once()
    assert 0 in checked and len(checked) >= 3
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))


@pytest.mark.parametrize("tier,question", [("plus", False), ("premium", False),
                                          ("plus", True), ("premium", True)])
def test_paid_handoff(candidate, monkeypatch, tier, question):
    from test_emlis_q2_application import answer
    db = candidate
    user, key = seed(db, tier, question=question)
    assert not ready(db, str(uuid4()), key) and take(db) is None
    assert ready(db, user, key) and ready(db, user, key)
    owner, provider, checked = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == ("question" if question else "complete")
    assert asyncio.run(process_one(owner)) == "idle"
    assert 0 in checked and state(db, key) == [{"state": "done"}]
    dto = asyncio.run(owner.get(user, key))
    if question:
        provider.assert_not_awaited()
        dto = asyncio.run(answer(owner, user, dto))
        assert "interactive" in checked
        if dto["state"] == "AWAITING_CONTINUE":
            dto = asyncio.run(owner.action(user, dto["thread_id"], action="stop",
                                          expected_revision=dto["revision"], idempotency_key="finish"))
    assert dto["state"] == "COMPLETED" and dto["current_observation"]
    assert asyncio.run(owner.get(user, key))["timeline"] == dto["timeline"]
    provider.assert_awaited_once()


@pytest.mark.parametrize("stage", ["INITIAL", "NATURAL_REPLY_CALL_STARTED"])
def test_reclaim_by_polling_without_prior_id(candidate, monkeypatch, stage):
    db = candidate
    user, key, _, attempt = _stopped(db, monkeypatch, stage)
    expire(db, key)
    owner, provider, checked = install(db, monkeypatch)
    if stage == "INITIAL":
        assert asyncio.run(process_one(owner)) == "complete"
        assert asyncio.run(owner.get(user, key))["attempt_id"] == attempt
        provider.assert_awaited_once()
    else:
        assert asyncio.run(process_one(owner)) == "idle"
        provider.assert_not_awaited()
    assert take(db) is None


@pytest.mark.parametrize("case", ["tier", "body", "deleted", "limit"])
def test_changed_or_exhausted_job_is_not_replayed(candidate, case):
    db = candidate
    user, key = seed(db, "free")
    assert ready(db, user, key)
    if case == "tier":
        rows(db, "update public.profiles set subscription_tier='premium' where id=$1", user)
    elif case == "body":
        rows(db, "update public.emotions set memo='記録を訂正した。' where id=$1", key)
    elif case == "deleted":
        rows(db, "delete from public.emotions where id=$1", key)
    else:
        leases = set()
        for _ in range(3):
            job = take(db)
            assert set(job) == {"user_id", "input_id", "lease_token", "expected_attempt_id"}
            assert job["input_id"] == key
            leases.add(job["lease_token"])
            assert take(db) is None
            expire(db, key)
        assert len(leases) == 3
    assert take(db) is None
    assert state(db, key) == ([] if case == "deleted" else [{"state": "quarantined"}])
    assert not ready(db, user, key)


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_customer_cannot_approve_or_take(candidate, role):
    db = candidate
    user, key = seed(db, "free")
    assert db.query("select public.emlis_initial_ready($1,$2)", [user, key], role)["code"] == "42501"
    assert db.query("select public.emlis_initial_take()", [], role)["code"] == "42501"
    assert take(db) is None


@pytest.mark.parametrize("field", ["memo", "subscription"])
def test_changed_after_pickup_before_first_commit(candidate, monkeypatch, field):
    from emlis_thread_store import ThreadStoreError
    import emlis_thread_store

    db = candidate
    user, key = seed(db, "free")
    assert ready(db, user, key)
    assignment = take(db)
    if field == "memo":
        rows(db, "update public.emotions set memo='後で直した。' where id=$1", key)
    else:
        rows(db, "update public.profiles set subscription_tier='plus' where id=$1", user)
    owner, provider, _ = install(db, monkeypatch)

    async def rpc(name, payload, **kwargs):
        return await initial_rpc(db, name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    with pytest.raises(ThreadStoreError):
        asyncio.run(owner.run_initial_job(**assignment))
    provider.assert_not_awaited()
    expire(db, key)
    assert take(db) is None and state(db, key) == [{"state": "quarantined"}]
