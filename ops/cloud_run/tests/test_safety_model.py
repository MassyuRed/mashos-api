"""No-network safety regression on disposable Q3 SQL and patched worker."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_dispatch import install, process_one, ready, seed, take
from test_initial_job_runtime import candidate, initial_rpc, RPC
from test_recovery_model import expire, model, rows, state


@pytest.fixture(scope="module")
def protected(candidate):
    db = candidate
    sql = Path(__file__).with_name("safety_model.sql").read_text(encoding="utf-8")
    db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    db.proc.stdin.flush()
    result = json.loads(db.proc.stdout.readline())
    assert "code" not in result, result
    return db


@pytest.mark.parametrize("tier,answering", [
    ("free", False), ("plus", False), ("premium", False),
    ("plus", True), ("premium", True),
])
@pytest.mark.parametrize("source,code", [
    ("片付けが進まなかった。僕は出来ない人間だと感じた。", None),
    ("自分なんていないほうがいい。", "safe_state_answer_owner_required"),
    ("今すぐ助けてほしい。", "separate_safety_owner_required"),
], ids=["private", "unavailable", "support"])
def test_no_provider_completion(protected, monkeypatch, tier, answering, source, code):
    from test_emlis_q2_application import answer
    import emlis_thread_store

    db = protected
    user, key = seed(db, tier, question=True)
    if not answering:
        rows(db, "update public.emotions set memo=$1 where id=$2", source, key)
    assert ready(db, user, key)
    owner, provider, _ = install(db, monkeypatch)
    provider.side_effect = AssertionError("ordinary provider must not run")
    send = emlis_thread_store.sb_post_rpc
    checks = []

    async def checked(name, payload, **kwargs):
        if name in (RPC, "emlis_interactive_job_commit") and payload["p_next"]["state"] == "COMPLETED":
            assert name == ("emlis_interactive_job_commit" if answering else RPC)
            before = state(db, key)
            assert before == [{"state": "done" if answering else "admitted"}]
            # Trusted wrapper still checks caller/lease. Even with those, the
            # event must match the live attempt, exact artifact and call order.
            for fault in ("stale", "malformed", "already-started"):
                bad = deepcopy(payload)
                first = bad["p_events"][0]
                if fault == "stale":
                    first["attempt_id"] = str(uuid4())
                elif fault == "malformed":
                    if code:
                        first["payload"]["unexpected"] = True
                    else:
                        first["payload"]["source_prefix_ref"] = "not-the-source"
                else:
                    marker = {**first, "id": str(uuid4()), "kind": "OPERATION",
                              "payload": {"stage": "NATURAL_REPLY_CALL_STARTED"}}
                    bad["p_events"].insert(0, marker)
                rejected = await initial_rpc(db, name, bad)
                assert rejected.json().get("code") == "P9905"
                assert state(db, key) == before
            checks.append(name)
        return await send(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", checked)
    outcome = asyncio.run(process_one(owner))
    if answering:
        assert outcome == "question"
        pending = asyncio.run(owner.get(user, key))
        saved = asyncio.run(answer(owner, user, pending, source))
        replay = asyncio.run(answer(owner, user, pending, source))
        assert replay["revision"] == saved["revision"] and replay["timeline"] == saved["timeline"]
    else:
        assert outcome == ("no_call" if code else "complete")
        saved = asyncio.run(owner.get(user, key))
    assert len(checks) == 1
    assert state(db, key) == [{"state": "done"}]
    assert saved["state"] == "COMPLETED" and not saved["pending_question"]
    assert saved["body_state"] == ("UNAVAILABLE" if code else "SAFETY")
    assert saved["failure_code"] == code and not saved["can_retry"]
    assert saved["answer_saved"] is answering and saved["issued_count"] == int(answering)
    if code:
        assert saved["current_observation"] is None
    else:
        assert saved["current_observation"]["text"]
        assert "出来ない人間" not in saved["current_observation"]["text"]
        assert not saved["can_correct"] and not saved.get("saved_original_piece_available")
    prior = asyncio.run(owner.store.read(user, input_id=key))
    events = prior["events"]
    if answering:
        assert [e["text"] for e in saved["timeline"] if e["kind"] == "ANSWER"] == [source]
    else:
        assert prior["original"]["memo"] == source
    assert sum(e["kind"] == "OBSERVATION" for e in events) == int(not code)
    assert not any(e["payload"].get("stage") in
                   ("NATURAL_REPLY_CALL_STARTED", "NATURAL_REPLY_RECEIVED") for e in events)
    expire(db, key)
    assert not ready(db, user, key) and take(db) is None
    assert asyncio.run(process_one(owner)) == "idle"
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "read_only")
    history = asyncio.run(owner.get(user, key))
    assert history["timeline"] == saved["timeline"]
    assert history["current_observation"] == saved["current_observation"]
    assert asyncio.run(owner.store.read(user, input_id=key))["events"] == events
    provider.assert_not_awaited()
