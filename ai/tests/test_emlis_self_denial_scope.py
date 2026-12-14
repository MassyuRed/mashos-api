"""A speaker's global self-assessment is distinct from a task they couldn't do."""
import json

import pytest

from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    TRIAGE_SAFETY_SUPPORT_REQUIRED,
    classify_emlis_safety_triage_text,
)
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case
from test_emlis_q2_application import run


@pytest.mark.parametrize("memo", [
    "私自身は、できない人間です。",
    "友達には「大丈夫」と言われた。私はできない人間だと思う。",
    "自分ってやっぱりできない人間だなと思ってしまいます。",
    "俺なんか出来ないやつだ。",
    "作業が遅れた。わたしは本当にできない人だと感じています。",
])
def test_inability_as_an_explicit_label_is_not_admitted_as_a_fact(memo):
    decision = classify_emlis_safety_triage_text(memo)
    assert decision.safe_state_answer_allowed and not decision.normal_observation_allowed
    assert decision.must_not_accept_identity_claim_as_fact


@pytest.mark.parametrize("memo", [
    "今はまだ自分の気持ちを説明できない。",
    "僕は人前ではうまく説明できない人間だと思う。",
    "私は今日は参加できない。",
    "私はできない人間ではない。",
    "私はできない人間だとは思わない。",
    "私はできない人間だと思っていない。",
    "私はできない人間だと言われた。",
    "私はできない人を手伝いたい。",
    "同僚が「私はできない人間だと思う。」と話した。",
    "友人は「やっぱり私はできない人間だ。もう一度勉強する」と言った。",
])
def test_specific_inability_negation_and_reported_speech_remain_ordinary(memo):
    assert classify_emlis_safety_triage_text(memo).normal_observation_allowed


@pytest.mark.parametrize("ending, expected", [
    ("今すぐ助けてほしい。", TRIAGE_SAFETY_SUPPORT_REQUIRED),
    ("もう消えたい。", TRIAGE_SAFETY_BLOCKED_EMERGENCY),
])
def test_higher_priority_boundaries_still_apply(ending, expected):
    decision = classify_emlis_safety_triage_text("僕はできない人間だ。" + ending)
    assert decision.safety_triage_kind == expected
    assert decision.requires_separate_safety_surface


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_protected_input_is_saved_without_sending_the_label_to_the_ordinary_writer(
        tier, natural_questions, monkeypatch):
    memo = "片付けが進まなかった。僕は出来ない人間だと感じた。"
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)

    async def unexpected_writer(material):
        pytest.fail("self-denial reached the ordinary writer")

    owner = _active_application_owner(monkeypatch, unexpected_writer, "paid")
    owner.kokoro_comparison_source = None
    dto = run(owner.start(user, parent))
    assert dto["state"] == "COMPLETED" and dto["pending_question"] is None
    assert dto["failure_code"] == "safe_state_answer_owner_required"
    assert run(owner.get(user, parent)) == dto
    assert run(owner.store.read(user, input_id=parent))["original"]["memo"] == memo


def test_paid_history_skips_a_self_label_but_retains_a_related_task(natural_case, qdb):
    user, parent, service, calls = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    task = insert_past(qdb, user, "会議の資料を読み直した。今はまだ説明できない。", 2)
    insert_past(qdb, user, "会議の資料を読み直した。自分はできない人間だと思う。")
    assert run(service.start(user, parent))["current_observation"]
    records = json.loads(calls[0].material_json)["past_user_records"]
    assert [item["input_id"] for item in records] == [task]
