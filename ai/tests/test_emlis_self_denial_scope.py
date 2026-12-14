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
    assert dto["failure_code"] is None and dto["body_state"] == "SAFETY"
    assert not dto["can_correct"] and not dto["can_retry"]
    assert dto["issued_count"] == 0 and not dto.get("saved_original_piece_available")
    body = dto["current_observation"]["text"]
    assert "片付けが進まなかった" in body and "出来ない人間" not in body
    assert [row["text"] for row in dto["timeline"] if row["kind"] == "OBSERVATION"] == [body]
    saved = run(owner.store.read(user, input_id=parent))
    assert saved["thread"]["data"]["body_state"] == "SAFETY"
    assert all(row["payload"].get("stage") not in ("NATURAL_REPLY_RECEIVED", "NATURAL_REPLY_CALL_STARTED")
               for row in saved["events"])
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


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("legacy_opening", [False, True])
def test_protected_answer_stays_separate_from_the_first_entry(natural_questions, monkeypatch, tier, legacy_opening):
    from test_emlis_q2_application import answer

    user, parent, owner, calls = natural_questions(tier=tier)
    if not legacy_opening:
        owner = _active_application_owner(monkeypatch, owner.natural_reply_source, "paid", initial_follow=True)
    opened = run(owner.start(user, parent))
    assert len(calls) == int(legacy_opening)
    before = list(calls)
    assert opened["pending_question"]
    spoken = "私は役に立たないと思った。"
    done = run(answer(owner, user, opened, spoken))
    assert done["body_state"] == "SAFETY" and done["state"] == "COMPLETED"
    assert done["answer_saved"] and not done["meaning_updated"]
    assert done["answer_assessment"] != "PENDING" and not done.get("interpretive_frames")
    assert not done["can_continue"] and not done["can_correct"] and not done["can_retry"]
    assert done["issued_count"] == 1 and not done["pending_question"]
    assert "不安" not in done["current_observation"]["text"]
    assert [row["text"] for row in done["timeline"] if row["kind"] == "ANSWER"] == [spoken]
    replay = run(answer(owner, user, opened, spoken))
    assert replay["requested_attempt_id"] == done["attempt_id"]
    assert replay["requested_operation"]["attempt_id"] == done["attempt_id"]
    assert replay["current_observation"] == done["current_observation"]
    assert replay["revision"] == done["revision"] and replay["timeline"] == done["timeline"]
    assert run(owner.get(user, parent)) == done
    assert calls == before and not any(c["current_answers"] for c in calls)


@pytest.mark.parametrize("memo,action,code", [
    ("自分には価値がない。", "今すぐ助けてほしい。", "separate_safety_owner_required"),
    ("私はできない人間だと思う。", "もう消えたい。", "separate_safety_owner_required"),
    ("自分なんていないほうがいい。", "", "safe_state_answer_owner_required"),
    ("自分を傷つけている。", "", "safe_state_answer_owner_required"),
    ("僕はだめだと思わない。", "", "safe_state_answer_owner_required"),
    ("「僕はだめだ」と友達が言った。", "", "safe_state_answer_owner_required"),
])
def test_other_safety_and_ambiguous_sources_never_get_a_personal_attribution(
        natural_questions, qdb, memo, action, code):
    user, parent, owner, calls = natural_questions(memo=memo, tier="plus")
    qdb.query("update public.emotions set memo_action=$2 where id=$1", [parent, action])
    dto = run(owner.start(user, parent))
    assert not calls and not dto["current_observation"] and not dto["pending_question"]
    assert dto["failure_code"] == code


@pytest.mark.parametrize("memo,action,expected", [
    ("今日は仕事でミスをした。私は最低だと思った。", "帰りに花を買った。", "今日は仕事でミスをした"),
    ("原稿が終わらなかった。自分には価値がない。", "", "原稿が終わらなかった"),
    ("片付けを始めた。", "自分のことを責め続けている。", "責める気持ち"),
])
def test_private_reception_preserves_source_and_excludes_stale_context(
        natural_questions, qdb, memo, action, expected):
    import copy
    from emlis_thread_service import thread_dto

    user, parent, owner, calls = natural_questions(memo=memo, tier="premium")
    qdb.query("update public.emotions set memo_action=$2,emotions=array['悲しみ'],emotion_details=$3 where id=$1",
              [parent, action, json.dumps([dict(type="悲しみ", strength="strong")])])
    dto = run(owner.start(user, parent))
    assert not calls and not dto["failure_code"]
    body = dto["current_observation"]["text"]
    assert expected in body and "強い悲しさ" in body
    assert all(word not in body for word in ("最低", "価値がない", "花を買った", "片付けを始めた"))
    original = run(owner.store.read(user, input_id=parent))
    assert original["original"]["memo_action"] == action
    for field in ("context_ref", "source_prefix_ref"):
        stale = copy.deepcopy(original)
        saved = next(e for e in stale["events"] if e["kind"] == "OBSERVATION")
        saved["payload"][field] = "unrelated"
        hidden = thread_dto(stale, application=True)
        assert not hidden["current_observation"] and not hidden["can_correct"]
        assert not any(row["kind"] == "OBSERVATION" for row in hidden["timeline"])


def test_correction_can_receive_only_the_new_explanation(natural_case):
    user, parent, service, calls = natural_case
    before = run(service.start(user, parent))
    target = before["current_observation"]
    request = dict(target_event_id=target["event_id"], target_text=target["text"],
                   explanation="発表に間に合わなかった。私は役に立たないと思った。",
                   expected_revision=before["revision"], idempotency_key="correct-authored-appraisal")
    result = run(service.correct_interpretation(user, before["thread_id"], **request))
    assert result["body_state"] == "SAFETY" and not result["failure_code"]
    assert result["correction_saved"] and not result["can_correct"] and not result["can_retry"]
    body = result["current_observation"]["text"]
    assert "発表に間に合わなかった" in body
    assert not any(word in body for word in ("役に立たない", "会議", "安心"))
    assert run(service.get(user, parent)) == result
    replay = run(service.correct_interpretation(user, before["thread_id"], **request))
    assert replay["timeline"] == result["timeline"] and len(calls) == 1


@pytest.mark.parametrize("memo,action", [
    ("私は嫌い。", "苦い薬を飲んだ。"),
    ("僕はだめだ。", "本当はそう思っていない。"),
    ("自分には価値がない。", "自分なんていないほうがいい。"),
    ("姉が面接に遅れた。僕はだめだ。", ""),
])
def test_unclear_or_conflicting_fields_do_not_get_a_self_assessment(natural_questions, qdb, memo, action):
    user, parent, owner, calls = natural_questions(memo=memo, tier="free")
    qdb.query("update public.emotions set memo_action=$2 where id=$1", [parent, action])
    dto = run(owner.start(user, parent))
    assert not calls and not dto["current_observation"]
    assert dto["failure_code"] == "safe_state_answer_owner_required"


@pytest.mark.parametrize("source,expected", [
    ("自分のことが嫌いでした。", "気持ちがあった"),
    ("私は役に立たないと思った。", "言葉を向けた"),
    ("自分を責めた。", "責める気持ちがあった"),
    ("自分を責め続けている。", "気持ちが続いている"),
    ("自分には価値がない。", "価値が決まるとは思いません"),
    ("僕は必要ない。", None),
    ("私が嫌い。", None),
])
def test_private_reception_respects_past_and_present_and_ambiguous_objects(source, expected):
    from cocolon_meaning_experience_engine.self_appraisal import receive_self_appraisal
    safety = classify_emlis_safety_triage_text(source)
    assert safety.safe_state_answer_allowed
    body = receive_self_appraisal({"current": {"memo": source}}, safety)
    if expected is None:
        assert body is None
    else:
        assert expected in body and "今は" not in body and "今そう" not in body
