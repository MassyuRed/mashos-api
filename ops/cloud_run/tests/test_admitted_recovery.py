"""Isolated Q3 + recovery_model experiment at mashos-api 840c2559.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_admitted_recovery.py

Tests one Free initial reply through a private service continuation. The app
has no such restart entry point. Session-token handoff is single-session only.
"""
import asyncio
import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import test_initial_reply_stop as api
from test_recovery_model import claim, expire, model, rows, state, use


def _cut_process(pipe, user, key, stage):
    """Reuse the real submit route and process harness; stop after SQL commit."""
    submit = api._submit

    async def intercept(patch, db, uid, input_id, stop):
        rpc = db.rpc

        async def cut(name, payload, **kwargs):
            if name == "emlis_thread_commit" and payload["p_expected_revision"] == 0:
                assert rows(db, "select public.emlis_initial_ready($1,$2) as ok", uid, input_id)[0]["ok"]
                use(db, claim(db, input_id))
            response = await rpc(name, payload, **kwargs)
            if name == "emlis_thread_commit" and response.status_code == 200 and any(
                    event["payload"].get("stage") == stage for event in payload["p_events"]):
                os._exit(api.STOPPED)  # no cancellation handler, no second commit
            return response

        db.rpc = cut
        await submit(patch, db, uid, input_id, stop=False)

    api._submit = intercept
    api._submit_process(pipe, user, key, stage)


def _stopped(db, patch, stage="INITIAL"):
    user, key = str(uuid4()), str(uuid4())
    rows(db, "insert into auth.users values ($1)", user)
    rows(db, "insert into public.profiles values ($1,'free')", user)
    with patch.context() as child:
        child.setattr(api, "_submit_process", _cut_process)
        api._run_api(db, user, key, stop=stage)
    job, = rows(db, "select token,active_attempt_id from recovery_model.jobs j "
                "join public.emlis_input_threads t on t.original_emotion_id=j.input_id "
                "where j.input_id=$1", key)
    return user, key, job["token"], job["active_attempt_id"]


def take(db, user, key, old, attempt):
    return rows(db, "select recovery_model.take_admitted($1,$2,$3,$4) as token",
                user, key, old, attempt)[0]["token"]


def _owner(db, patch):
    import emlis_thread_store
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_natural_reply_application import _active_application_owner

    async def reply(material):
        return NaturalReply(api.BODY, "synthetic-4b", material.source_prefix_ref)

    patch.setattr(emlis_thread_store, "sb_post_rpc", db.rpc)
    provider = AsyncMock(side_effect=reply)
    return _active_application_owner(patch, provider, None), provider


def test_same_attempt_after_admission(model, monkeypatch):
    db = model
    user, key, old, attempt = _stopped(db, monkeypatch)
    owner, provider = _owner(db, monkeypatch)
    initial = asyncio.run(owner.get(user, key))
    assert initial["state"] == "INITIALIZING" and not initial["can_retry"]
    assert asyncio.run(owner.start(user, key)) == initial  # start only reads an existing thread
    provider.assert_not_awaited()
    assert take(db, user, key, old, attempt) is None  # lease still live
    expire(db, key)
    assert claim(db, key) is None
    assert take(db, str(uuid4()), key, old, attempt) is None
    assert take(db, user, key, old, str(uuid4())) is None
    new = take(db, user, key, old, attempt)
    assert new and new != old and take(db, user, key, old, attempt) is None
    asyncio.run(_continue_once(db, owner, provider, user, key, old, new, initial))
    assert state(db, key) == [{"state": "done"}]
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))


async def _continue_once(db, owner, provider, user, key, old, new, initial):
    from emlis_thread_service import _check, _generation_current, _request, admit_emlis_thread
    from emlis_thread_store import ThreadStoreError

    snapshot = await owner._hydrate(user, await owner.store.read(user, input_id=key))
    thread = _check(snapshot)
    assert _generation_current(snapshot) and snapshot["tier"] == "free"
    assert admit_emlis_thread(_request(snapshot)).source_prefix_ref == thread["source_prefix_ref"]
    assert thread["id"] == initial["thread_id"] and thread["revision"] == 1
    assert thread["active_attempt_id"] == initial["attempt_id"]

    use(db, old)
    with pytest.raises(ThreadStoreError, match="save_result_unknown"):
        await owner._record_failure(user, snapshot, initial["attempt_id"], "worker_interrupted")
    with pytest.raises(ThreadStoreError, match="save_result_unknown"):
        await owner._process(user, snapshot)
    provider.assert_not_awaited()
    assert (await owner.store.read(user, input_id=key))["events"] == snapshot["events"]

    use(db, new)
    result = await owner._process(user, snapshot)
    assert result["state"] == "COMPLETED"
    for name in ("thread_id", "operation_id", "attempt_id"):
        assert result[name] == initial[name]
    with pytest.raises(ThreadStoreError, match="thread_conflict"):
        await owner._process(user, snapshot)  # duplicate stale revision cannot dispatch
    provider.assert_awaited_once()


@pytest.mark.parametrize("case", [
    "deadline", "changed-input", "changed-tier", "deleted", "unexpected-receipt", "call-started"
])
def test_no_blind_restart(model, monkeypatch, case):
    db = model
    stage = "NATURAL_REPLY_CALL_STARTED" if case == "call-started" else "INITIAL"
    user, key, old, attempt = _stopped(db, monkeypatch, stage)
    owner, provider = _owner(db, monkeypatch)
    if case in ("deadline", "call-started"):
        from emlis_thread_store import ThreadStoreError

        snapshot = asyncio.run(owner.store.read(user, input_id=key))
        rows(db, "update public.emlis_input_threads set processing_deadline_at=now()-interval '1 hour' "
                 "where original_emotion_id=$1", key)
        failed = asyncio.run(owner.get(user, key))
        assert failed["state"] == "RESPONSE_FAILED" and failed["failure_code"] == "save_result_unknown"
        assert not failed["can_retry"]
        with pytest.raises(ThreadStoreError, match="retry_not_available"):
            asyncio.run(owner.action(user, failed["thread_id"], action="retry_response",
                expected_revision=failed["revision"], operation_id=failed["operation_id"],
                idempotency_key="no-blind-retry"))
        with pytest.raises(ThreadStoreError, match="thread_conflict"):
            asyncio.run(owner.store.commit(user, snapshot, snapshot["thread"], [],
                                           finishing_attempt=attempt))
    elif case == "unexpected-receipt":
        # Contradictory evidence: reject even with a lease still marked admitted.
        # An unbound receipt now fails at insertion. A receipt with a real
        # attempt but no dispatch must still prevent a blind restart.
        receipt = """insert into public.emlis_thread_events
            (id,thread_id,seq,kind,round_index,payload,attempt_id)
            select gen_random_uuid(),id,2,'OPERATION',0,'{"stage":"NATURAL_REPLY_RECEIVED"}',$2
            from public.emlis_input_threads where original_emotion_id=$1"""
        assert db.query(receipt, [key, None]).get("code") == "23502"
        rows(db, receipt, key, attempt)
    elif case == "changed-input":
        rows(db, "update public.emotions set memo='変更後' where id=$1", key)
    elif case == "changed-tier":
        rows(db, "update public.profiles set subscription_tier='plus' where id=$1", user)
    elif case == "deleted":
        rows(db, "delete from public.emotions where id=$1", key)
    expire(db, key)
    assert take(db, user, key, old, attempt) is None and claim(db, key) is None
    expected = "call_started" if case == "call-started" else "quarantined"
    assert state(db, key) == ([] if case == "deleted" else [{"state": expected}])
    assert not rows(db, "select e.id from public.emlis_thread_events e join public.emlis_input_threads t "
                    "on t.id=e.thread_id where t.original_emotion_id=$1 and e.kind='OBSERVATION'", key)
    provider.assert_not_awaited()
