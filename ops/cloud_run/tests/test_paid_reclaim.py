"""Isolated 840c2559 paid admission handoff. No live accounts or model.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_paid_reclaim.py

Inject interruption just after the actual RPC commits, before the caller
sees its ACK. PGlite serializes these operations on one connection.
"""
import asyncio
from uuid import uuid4

import pytest

from test_dispatch import install, process_one, ready, seed, take
from test_initial_job_runtime import candidate, RPC
from test_recovery_model import expire, model, rows, state
from test_tier_dispatch import entitlement


class LostWorker(BaseException):
    """Simulate worker loss without a graceful interruption receipt."""


def _cut(db, patch, tier, *, question=False, stage="INITIAL"):
    import emlis_thread_store

    # Cached premium alone must not override the current paid entitlement.
    user, key = seed(db, "premium", question=question)
    entitlement(db, user, tier, "active", 1)
    history = str(uuid4())
    rows(db, """insert into public.emotions(id,user_id,created_at,memo,memo_action,category,
         emotions,emotion_details) select $1,user_id,created_at-interval '1 day',
         '会議の資料を読み直した。誘われた。','',category,emotions,emotion_details
         from public.emotions where id=$2""", history, key)
    assert ready(db, user, key)
    owner, provider, _ = install(db, patch)
    rpc = emlis_thread_store.sb_post_rpc

    async def interrupt(name, payload, **kwargs):
        response = await rpc(name, payload, **kwargs)
        if name == RPC and any((e["payload"].get("stage") == stage or e["kind"] == stage)
                               for e in payload["p_events"]):
            assert response.status_code == 200
            raise LostWorker
        return response

    with patch.context() as stopped:
        stopped.setattr(emlis_thread_store, "sb_post_rpc", interrupt)
        with pytest.raises(LostWorker):
            asyncio.run(process_one(owner))
    provider.assert_not_awaited()
    snapshot = asyncio.run(owner.store.read(user, input_id=key))
    data = snapshot["thread"]["data"]
    assert snapshot["tier"] == data["started_tier"] == tier
    assert [g[0] for g in data["context_guards"]] == [history]
    assert take(db) is None
    expire(db, key)
    return user, key, history, snapshot["thread"]


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("question", [False, True], ids=["immediate", "ask"])
def test_paid_reclaim_once(candidate, monkeypatch, tier, question):
    from test_emlis_q2_application import answer
    db = candidate
    user, key, _, original = _cut(db, monkeypatch, tier, question=question)
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == ("question" if question else "complete")
    assert asyncio.run(process_one(owner)) == "idle"
    dto = asyncio.run(owner.get(user, key))
    assert dto["thread_id"] == original["id"]
    assert dto["operation_id"] == original["active_operation_id"]
    assert dto["attempt_id"] == original["active_attempt_id"]
    assert dto["issued_count"] == int(question)
    if question:
        provider.assert_not_awaited()
        dto = asyncio.run(answer(owner, user, dto))
        if dto["state"] == "AWAITING_CONTINUE":
            dto = asyncio.run(owner.action(user, dto["thread_id"], action="stop",
                                          expected_revision=dto["revision"], idempotency_key="finish"))
    assert dto["state"] == "COMPLETED" and dto["current_observation"]
    assert asyncio.run(owner.get(user, key))["timeline"] == dto["timeline"]
    assert state(db, key) == [{"state": "done"}]
    provider.assert_awaited_once()


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("stage", ["QUESTION", "NATURAL_REPLY_CALL_STARTED"])
def test_already_issued_or_dispatched(candidate, monkeypatch, tier, stage):
    db = candidate
    question = stage == "QUESTION"
    user, key, _, original = _cut(db, monkeypatch, tier, question=question, stage=stage)
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "idle"
    saved = asyncio.run(owner.store.read(user, input_id=key))
    assert saved["thread"] == original
    assert state(db, key) == [{"state": "done" if question else "call_started"}]
    provider.assert_not_awaited()


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("change", ["entitlement", "input", "history", "deleted-history", "after-claim"])
def test_changed_material_is_not_reused(candidate, monkeypatch, tier, change):
    from emlis_thread_store import ThreadStoreError
    db = candidate
    user, key, history, _ = _cut(db, monkeypatch, tier)
    owner, provider, _ = install(db, monkeypatch)
    assignment = take(db) if change == "after-claim" else None
    if change == "entitlement":
        rows(db, "update public.subscription_entitlements set expires_at=now()-interval '1 day' "
                 "where user_id=$1", user)
    elif change == "deleted-history":
        rows(db, "delete from public.emotions where id=$1", history)
    else:
        rows(db, "update public.emotions set memo='訂正した。' where id=$1",
             key if change == "input" else history)
    if change == "after-claim":
        assert assignment
        with pytest.raises(ThreadStoreError, match="initial_resume_source_changed"):
            asyncio.run(owner.run_initial_job(**assignment))
        expire(db, key)
    assert asyncio.run(process_one(owner)) == "idle"
    assert state(db, key) == [{"state": "quarantined"}]
    provider.assert_not_awaited()


def test_premium_feedback_changed(candidate, monkeypatch):
    db = candidate
    user, key, history, _ = _cut(db, monkeypatch, "premium")
    rows(db, """insert into public.emlis_frame_feedback
        (user_id, source_emotion_id, frame_key, frame_ref, status)
        values ($1,$2,'synthetic','target','REJECTED')""", user, history)
    assert take(db) is None
    assert state(db, key) == [{"state": "quarantined"}]
