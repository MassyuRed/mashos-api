"""Unenrolled threads before and after the disposable worker experiment."""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from test_dispatch import ready, seed, take
from test_initial_job_runtime import candidate, initial_rpc
from test_initial_reply_stop import BODY, _offline
from test_recovery_model import rows, state, use
from tier_fixture import install_tier


@pytest.fixture(scope="module")
def model():
    # Deliberately start on the original schema. The candidate fixture adds
    # only the patched Python owner, so we control when SQL changes appear.
    if not os.environ.get("Q2_PGLITE_MODULE"):
        pytest.skip("Set Q2_PGLITE_MODULE to the local PGlite 0.5.8 directory")
    with pytest.MonkeyPatch.context() as patch:
        _offline(patch)
        root = Path(__file__).resolve().parents[3]
        for directory in ("ai/tests", "ai/services/ai_inference"):
            patch.syspath_prepend(str(root / directory))
        from test_emlis_q3_application import Q3Database

        db = Q3Database()
        try:
            db.migrate()
            install_tier(db)
            yield db
        finally:
            db.proc.stdin.close()
            db.proc.wait(timeout=10)


def test_existing_and_excluded_threads(candidate, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_natural_reply_application import _active_application_owner
    from test_emlis_natural_question_application import FINAL
    from test_emlis_q2_application import answer
    from emlis_thread_store import ThreadStoreError
    import emlis_thread_store

    db = candidate
    run = asyncio.run
    calls = []

    async def rpc(name, payload, **kwargs):
        calls.append(name)
        if name == "emlis_interactive_job_commit":
            denied = await initial_rpc(db, name, {**payload, "p_user_id": str(uuid4())})
            assert denied.json()["code"] == "P9902"
        return await initial_rpc(db, name, payload, **kwargs)

    async def respond(material):
        text = FINAL if json.loads(material.material_json).get("current_answers") else BODY
        return NaturalReply(text, "synthetic", material.source_prefix_ref)

    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    provider = AsyncMock(side_effect=respond)
    owner = _active_application_owner(monkeypatch, provider, "paid")

    def open_thread(tier):
        user, key = seed(db, tier, question=tier == "plus")
        saved = run(owner.start(user, key))
        assert saved["state"] == ("COMPLETED" if tier == "free" else "AWAITING_ANSWER")
        return user, key, saved

    old = [open_thread(tier) for tier in ("free", "plus")]
    rows(db, "create temp table offline_recovery_fixture (dummy int)")
    for name in ("recovery_model.sql", "paid_model.sql", "admitted_model.sql",
                 "dispatch.sql", "initial_job_rpc.sql", "coexist.sql"):
        sql = Path(__file__).with_name(name).read_text(encoding="utf-8")
        db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
        db.proc.stdin.flush()
        result = json.loads(db.proc.stdout.readline())
        assert "code" not in result, result

    # Stop automatic enrollment. The already held input must remain protected.
    managed_user, managed_key = seed(db, "free")
    rows(db, "drop trigger fixture_enqueue on public.emotions")
    use(db, str(uuid4()))
    with pytest.raises(ThreadStoreError):
        run(owner.start(managed_user, managed_key))
    assert state(db, managed_key) == [{"state": "queued"}]
    assert not rows(db, "select id from public.emlis_input_threads where original_emotion_id=$1", managed_key)
    new = [open_thread(tier) for tier in ("free", "plus")]
    assert provider.await_count == 2
    for user, key, saved in old + new:
        assert state(db, key) == [] and not ready(db, user, key)
        assert take(db) is None
        current = run(owner.get(user, key))
        assert current["timeline"] == saved["timeline"]
        if current["state"] == "AWAITING_ANSWER":
            current = run(answer(owner, user, current))
            if current["state"] == "AWAITING_CONTINUE":
                current = run(owner.action(user, current["thread_id"], action="stop",
                                           expected_revision=current["revision"], idempotency_key="stop"))
        assert current["state"] == "COMPLETED"
        target = current["current_observation"]
        corrected = run(owner.correct_interpretation(
            user, current["thread_id"], target_event_id=target["event_id"],
            target_text=target["text"], explanation="違います。",
            expected_revision=current["revision"], idempotency_key="legacy-correction"))
        assert corrected["correction_saved"]
        assert run(owner.get(user, key))["timeline"] == corrected["timeline"]
        assert not state(db, key)
    assert "emlis_interactive_job_commit" in calls and "emlis_initial_job_commit" not in calls
    assert provider.await_count == 4
    assert ready(db, managed_user, managed_key)
    assert take(db)["input_id"] == managed_key and take(db) is None
