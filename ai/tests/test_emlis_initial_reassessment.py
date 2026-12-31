"""A past decision to withhold an initial response is not a model receipt."""

import copy
from uuid import uuid4

import pytest
import emlis_ai_safety_triage as triage
import emlis_ai_evidence_ledger_service as ledger
from emlis_thread_store import ThreadStoreError
from test_emlis_receiving_news import run, _input, _replay
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions


def _old_record(qdb, natural_questions, monkeypatch, tier="free"):
    user, parent = _input(
        natural_questions,
        qdb,
        tier,
        "一緒に歌えてうれしかった。",
        "先輩も合唱の練習に緊急参加した。",
        ["趣味"],
        "喜び",
        "medium",
    )
    calls = []
    owner = _replay(
        monkeypatch,
        "先輩も合唱の練習に加わって、一緒に歌えたのがうれしかったんですね。",
        calls,
    )
    # Reproduce a real, unserved initial operation including both saved
    # receipts. Never mark an answered or delivered operation as failed.
    with monkeypatch.context() as old:

        def literal(pattern, text):
            return bool(pattern.search(text))

        old.setattr(triage, "has_risk_match", literal)
        old.setattr(ledger, "has_risk_match", literal)
        blocked = run(owner.start(user, parent))
        assert (
            blocked["failure_code"] == "separate_safety_owner_required"
            and blocked["revision"] == 2
        )
        assert not blocked["can_retry"] and not calls
    return user, parent, owner, calls, blocked


def _retry(owner, user, dto, key="resume-initial"):
    return run(
        owner.action(
            user,
            dto["thread_id"],
            action="retry_response",
            operation_id=dto["operation_id"],
            expected_revision=dto["revision"],
            idempotency_key=key,
        )
    )


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_one_explicit_retry_for_an_unsent_initial(
    qdb, natural_questions, monkeypatch, tier
):
    user, parent, owner, calls, before = _old_record(
        qdb, natural_questions, monkeypatch, tier
    )
    offer = run(owner.get(user, parent))
    assert (
        offer["can_retry"] and offer["can_write"] and not offer["current_observation"]
    )
    assert offer == dict(before, can_retry=True) and not calls
    assert run(owner.get(user, parent)) == offer and not calls
    with pytest.raises(ThreadStoreError):
        _retry(owner, str(uuid4()), offer)
    with pytest.raises(ThreadStoreError, match="retry_not_available"):
        _retry(owner, user, dict(offer, operation_id=str(uuid4())))
    assert not calls
    after = _retry(owner, user, offer)
    assert not after["failure_code"] and not after["can_retry"]
    assert after["current_observation"] or (
        tier != "free" and after["pending_question"]
    )
    assert len(calls) == int(bool(after["current_observation"]))
    assert after == run(owner.get(user, parent))
    assert after["original"] == before["original"]
    assert _retry(owner, user, offer)["revision"] == after["revision"]
    with pytest.raises(ThreadStoreError, match="thread_conflict"):
        _retry(owner, user, offer, "another-client")
    assert len(calls) == int(bool(after["current_observation"]))


def test_no_new_permission_for_mismatched_evidence(qdb, natural_questions, monkeypatch):
    user, parent, owner, calls, _ = _old_record(qdb, natural_questions, monkeypatch)
    source = run(owner._hydrate(user, run(owner.store.read(user, input_id=parent))))
    assert owner._dto(source)["can_retry"]
    for field in (
        "issued_count",
        "active_attempt_id",
        "last_observation_event_id",
        "latest_answer_event_id",
        "current_meaning_event_id",
        "source_prefix_ref",
        "processing_deadline_at",
        "revision",
    ):
        bad = copy.deepcopy(source)
        bad["thread"][field] = (
            1 if field == "issued_count" else 5 if field == "revision" else str(uuid4())
        )
        if field == "active_attempt_id":
            bad["thread"]["processing_deadline_at"] = "2099-01-02T00:00:00+00:00"
        assert not owner._dto(bad)["can_retry"]
    for field in ("operation_id", "attempt_id", "kind", "idempotency_key"):
        bad = copy.deepcopy(source)
        bad["events"][0][field] = str(uuid4())
        assert not owner._dto(bad)["can_retry"]
    for change in (
        {"started_tier": "premium"},
        {"body_state": "SAFETY"},
        {"failure_code": "safe_state_answer_owner_required"},
    ):
        bad = copy.deepcopy(source)
        bad["thread"]["data"].update(change)
        assert not owner._dto(bad)["can_retry"]
    owner.natural_reply_source = None
    assert not run(owner.get(user, parent))["can_retry"] and not calls


@pytest.mark.parametrize(
    "message",
    [
        "緊急対応が必要です。",
        "緊急参加した。今すぐ助けてほしい。",
        "自分なんていないほうがいい。",
    ],
)
def test_blocked_record_remains_closed(qdb, natural_questions, monkeypatch, message):
    user, parent = _input(
        natural_questions, qdb, "free", message, "", ["生活"], "不安", "strong"
    )
    calls = []
    owner = _replay(monkeypatch, "不要な本文。", calls)
    closed = run(owner.start(user, parent))
    assert (
        closed["state"] == "COMPLETED"
        and not closed["can_retry"]
        and not closed["current_observation"]
    )
    assert closed == run(owner.get(user, parent))
    with pytest.raises(ThreadStoreError, match="retry_not_available"):
        _retry(owner, user, closed)
    assert not calls


def test_refused_consent_never_reopens_a_previous_thread(
    qdb, natural_questions, monkeypatch
):
    user, parent, owner, calls, _ = _old_record(qdb, natural_questions, monkeypatch)
    offer = run(owner.get(user, parent))
    assert offer["can_retry"]
    monkeypatch.setattr("emlis_thread_service.withdrawal_limited", lambda: True)
    read = run(owner.get(user, parent))
    assert not read["can_write"] and not read["can_retry"] and not calls
    with pytest.raises(ThreadStoreError):
        _retry(owner, user, offer)
    assert not calls


def test_last_minute_participation_does_not_replace_another_source():
    import json
    from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput
    from cocolon_meaning_experience_engine.observation_focus import focus_messages

    current = dict(
        memo="一緒に踊れて嬉しかった。",
        memo_action="発表会に後輩も緊急参加した。",
        emotions=["喜び"],
        category=["趣味"],
        emotion_details=[dict(type="喜び", strength="medium")],
    )
    original = [{"role": "system", "content": "ordinary"}, {"role": "user", "content": "{}"}]

    def focused(**other):
        request = NaturalReplyInput(
            source_prefix_ref="synthetic",
            material_json=json.dumps(dict(current=current, **other)),
            writer_material_json="{}",
        )
        return focus_messages(copy.deepcopy(original), request)

    messages = focused()
    assert "急きょ" in messages[0]["content"]
    assert json.loads(messages[-1]["content"])["出来事・行動"] == current["memo_action"]
    for key in ("user_frame_feedback", "interpretation_corrections", "past_user_records",
                "prior_answers", "kokoro_comparison", "watashi_map_reception"):
        assert focused(**{key: [{}]}) == original
