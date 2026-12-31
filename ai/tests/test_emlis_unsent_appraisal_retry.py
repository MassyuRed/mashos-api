"""Only a never-dispatched, still eligible first entry can be reopened by its owner."""

import copy
from uuid import uuid4

import pytest

import emlis_ai_safety_triage as triage
from emlis_thread_store import ThreadStoreError
from test_emlis_initial_reassessment import _retry
from test_emlis_receiving_news import _input, _replay, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb
from test_emlis_saved_reply_retry import _mock


def _held(qdb, natural_questions, monkeypatch, tier="free", *, protected=False):
    memo = ("片付けが進まなかった。僕は出来ない人間だと感じた。" if protected else
            "合唱の練習が終わった。まだ少し腹が立つ。自分が先に退席したのに、どうして許せないのか考えた。")
    user, parent = _input(natural_questions, qdb, tier, memo, "", ["趣味"], "怒り", "medium")
    owner = _replay(monkeypatch, "unused", [])
    # Persist the original two OPERATION events through the real SQL path.
    with monkeypatch.context() as old:
        if protected:
            old.setattr("emlis_thread_service.receive_self_appraisal", lambda *args: None)
        else:
            old.setattr(triage, "_is_self_denial_non_emergency", lambda text: "自分が" in text and "許せない" in text)
        held = run(owner.start(user, parent))
        assert held["state"] == "COMPLETED" and held["revision"] == 2
        assert held["failure_code"] == "safe_state_answer_owner_required"
        assert held["current_observation"] is None and not held["can_retry"]
    return user, parent, owner, held


_REPLY = "合唱の練習が終わったあとも、少し腹が立っていたんですね。"


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
@pytest.mark.parametrize("protected", [False, True])
def test_reopens_only_after_reassessment_and_an_explicit_owner_action(
        qdb, natural_questions, monkeypatch, tier, protected):
    calls = _mock(monkeypatch, _REPLY)
    user, parent, owner, held = _held(qdb, natural_questions, monkeypatch, tier, protected=protected)
    offer = run(owner.get(user, parent))
    assert offer == dict(held, can_retry=True) and run(owner.start(user, parent)) == offer
    with pytest.raises(ThreadStoreError):
        _retry(owner, str(uuid4()), offer)
    with pytest.raises(ThreadStoreError):
        _retry(owner, user, dict(offer, operation_id=str(uuid4())))
    assert not calls
    done = _retry(owner, user, offer)
    assert done["current_observation"] and not done["pending_question"] and not done["can_retry"]
    assert done["body_state"] == ("SAFETY" if protected else "FINAL")
    assert done["original"] == held["original"] and run(owner.get(user, parent)) == done
    assert _retry(owner, user, offer)["current_observation"] == done["current_observation"]
    with pytest.raises(ThreadStoreError, match="thread_conflict"):
        _retry(owner, user, offer, "stale-client")
    with pytest.raises(ThreadStoreError, match="retry_not_available"):
        _retry(owner, user, done, "already-delivered")
    assert len(calls) == int(not protected)
    saved = run(owner.store.read(user, input_id=parent))
    assert sum(e["kind"] == "OBSERVATION" for e in saved["events"]) == 1


def test_failed_dispatch_after_unsent_hold_can_be_retried(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, "busy", _REPLY)
    user, parent, owner, _ = _held(qdb, natural_questions, monkeypatch)
    failed = _retry(owner, user, run(owner.get(user, parent)))
    assert failed["state"] == "RESPONSE_FAILED" and failed["can_retry"] and len(calls) == 1
    done = _retry(owner, user, failed, "another-explicit-retry")
    assert done["current_observation"] and not done["can_retry"] and len(calls) == 2


def test_reassessment_rechecks_safety_and_never_reopens_partial_history(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, _REPLY)
    user, parent, owner, _ = _held(qdb, natural_questions, monkeypatch)
    offer = run(owner.get(user, parent))
    assert offer["can_retry"]
    source = run(owner._hydrate(user, run(owner.store.read(user, input_id=parent))))
    for field in ("last_observation_event_id", "latest_answer_event_id", "current_meaning_event_id",
                  "active_operation_id", "issued_count"):
        bad = copy.deepcopy(source)
        bad["thread"][field] = 1 if field == "issued_count" else str(uuid4())
        assert not owner._dto(bad)["can_retry"]
    for stage in ("NATURAL_REPLY_CALL_STARTED", "NATURAL_REPLY_RECEIVED"):
        bad = copy.deepcopy(source)
        bad["events"][0]["payload"]["stage"] = stage
        assert not owner._dto(bad)["can_retry"]
    with monkeypatch.context() as blocked:
        blocked.setattr(triage, "_is_self_denial_non_emergency", lambda text: "自分が" in text and "許せない" in text)
        assert not run(owner.get(user, parent))["can_retry"]
        with pytest.raises(ThreadStoreError, match="retry_not_available"):
            _retry(owner, user, offer)
    assert not calls


def test_second_device_cannot_restart_claimed_attempt(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, _REPLY)
    user, parent, owner, _ = _held(qdb, natural_questions, monkeypatch)
    offer = run(owner.get(user, parent))
    process = owner._process

    async def overlap(user_id, snapshot):
        active = await owner.get(user_id, parent)
        assert active["state"] == "INITIALIZING" and not active["can_retry"]
        for dto, expected in ((offer, "thread_conflict"), (active, "retry_not_available")):
            with pytest.raises(ThreadStoreError, match=expected):
                await owner.action(user_id, dto["thread_id"], action="retry_response",
                                   operation_id=dto["operation_id"], expected_revision=dto["revision"],
                                   idempotency_key="second-device")
        return await process(user_id, snapshot)

    monkeypatch.setattr(owner, "_process", overlap)
    done = _retry(owner, user, offer)
    assert done["current_observation"] and len(calls) == 1
