import asyncio
import hashlib
import json
import random
from itertools import islice, product

import pytest

from cocolon_meaning_experience_engine import deep_insight_question
from cocolon_meaning_experience_engine.deep_insight_question import (
    ANSWER_READ_SYSTEM_MESSAGE, PLAN_SYSTEM_MESSAGE, READ_SYSTEM_MESSAGE,
    RECORD_REASON_READ_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE,
    _ANSWER_REASON_EVIDENCE_GUIDANCE, _ANSWER_REASON_PREMISE_GUIDANCE,
    _CORRECTION_REASON_EVIDENCE_GUIDANCE, _CORRECTION_REASON_PREMISE_GUIDANCE,
    _PRIOR_ANSWER_EVIDENCE_MESSAGE, _PRIOR_ANSWER_HISTORY_MESSAGE, _PRIOR_ANSWER_PAIR_MESSAGE,
    _PRIOR_ANSWER_PREMISE_MESSAGE,
    _RECORD_ALTERNATIVE_PLAN_MESSAGE, _RECORD_ALTERNATIVE_READ_MESSAGE,
    _RECORD_ALTERNATIVE_WRITE_MESSAGE,
    _THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE, _THEME_COMPARE_PAIR_SYSTEM_MESSAGE, _THEME_COMPARE_SYSTEM_MESSAGE,
    _THEME_PLAN_SYSTEM_MESSAGE, _THEME_READ_RETRY_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE,
    _THEME_FORM_REPAIR_SYSTEM_MESSAGE, _THEME_REPAIR_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE,
    _bind_anchor, _display_citation_matches, _review_theme_candidate, _theme_has_new_answer, _theme_position_key,
    generate_question, prepare_question_material,
)

from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_CLARIFIED_FORMS, THEME_DISTINCT_POSITIONS, THEME_EDITING_FORMS, THEME_EQUIVALENT_POSITIONS,
    THEME_SCENES, THEME_TARGET_FORMS, THEME_VERIFIED_BODIES,
)
from cocolon_meaning_experience_engine.deep_insight_theme_intents import THEME_SCENE_ANGLE_TARGETS


RECORD_ID = "00000000-0000-0000-0000-000000000123"
ANSWER_ID = "00000000-0000-0000-0000-000000000124"
VERSION = "b" * 64
STAMP = "2026-11-21T10:00:00Z"
QUOTE = "頼まれたことを先にした"
BODY = "どんな理由からですか？"
QUESTION = f"「{QUOTE}」と書いていましたが、{BODY}"
NO_ANSWER = {"source": None, "evidence": None}


def source(text=QUOTE + "。", **changes):
    return {
        "id": RECORD_ID, "source_version": VERSION, "thought": text,
        "action": None, "created_at": STAMP, "emlis_open_question": None, **changes,
    }


def material(*records, prior=(), map_reference=None):
    return {"records": records, "prior": prior, "map": map_reference}


def ask(**changes):
    return {"decision": "ask", "focus": "REASON", "source": "r1.thought",
            "quote": QUOTE, "condition": "", "ask": "引用した内容の理由", **changes}


def read(plan, *, record_reason=False, **changes):
    result = {"verdict": "accept", "focus": plan["focus"], "condition": plan["condition"],
              "premise_supported": True, "new_information": True}
    if not record_reason:
        result.update(source=plan["source"], quote=plan["quote"])
    return {**result, **changes}


def reason_premise(requested="どんな理由から", **changes):
    return {"verdict": "accept", "focus": "REASON", "condition": "", "requested": requested,
            "premise_supported": True, **changes}


def run(original, plan, question=BODY, *, reading=None, extraction=None, premise=None,
        comparison=None, alternative=None, rewrite=None):
    prepared, sources = prepare_question_material(original, lane="records", theme=None)
    calls = []

    async def generate(system, payload):
        calls.append((system, payload))
        if system.startswith((PLAN_SYSTEM_MESSAGE, deep_insight_question._SPEAKER_PLAN_MESSAGE)):
            response = plan
        elif system.startswith(_RECORD_ALTERNATIVE_PLAN_MESSAGE):
            assert alternative is not None
            response = alternative
        elif system in (WRITE_SYSTEM_MESSAGE, _RECORD_ALTERNATIVE_WRITE_MESSAGE,
                        WRITE_SYSTEM_MESSAGE + deep_insight_question._TWO_FIELD_OUTPUT):
            response = {"question": rewrite if "rewrite" in payload and rewrite is not None else question}
        elif system == deep_insight_question._ALTERNATING_READ_MESSAGE:
            other = payload["personal_decision"]["別の項目"]["原文の順序"][-1]
            reason, _, action = other.rpartition("、")
            response = reading if reading is not None else {
                "別の判断": action, "別の動機": reason, "本人の判断": payload["citation"], "動機": "", "判定": "出題"}
        elif system == deep_insight_question._CHECKED_REPLY_READ_MESSAGE:
            assert "返事を含む原文" in payload["出力形式"] and payload["personal_decision"]["返事の前にしたこと"]
            response = reading if reading is not None else {
                "返事を含む原文": payload["citation"], "動機": "", "判定": "出題"}
        elif system in (deep_insight_question._CORRECTION_READ_MESSAGE, deep_insight_question._TASK_READ_MESSAGE,
                        deep_insight_question._INVITATION_READ_MESSAGE):
            response = reading if reading is not None else {
                "本人の判断": payload["citation"], "動機": "", "判定": "出題"}
        elif system.startswith(_PRIOR_ANSWER_EVIDENCE_MESSAGE):
            response = extraction
        elif system.startswith(_PRIOR_ANSWER_PREMISE_MESSAGE):
            response = premise
        elif system in (_PRIOR_ANSWER_PAIR_MESSAGE, _PRIOR_ANSWER_HISTORY_MESSAGE):
            response = comparison
        else:
            assert system.startswith((
                READ_SYSTEM_MESSAGE, ANSWER_READ_SYSTEM_MESSAGE, RECORD_REASON_READ_SYSTEM_MESSAGE,
                _RECORD_ALTERNATIVE_READ_MESSAGE, deep_insight_question._PRESENT_COMPARISON_READ_MESSAGE,
            ))
            selected_plan = plan if alternative is None else {**ask(), **alternative}
            response = reading if reading is not None else read(
                selected_plan, record_reason=system.startswith((
                    RECORD_REASON_READ_SYSTEM_MESSAGE, _RECORD_ALTERNATIVE_READ_MESSAGE,
                )))
        return json.dumps(response, ensure_ascii=False)

    result = asyncio.run(generate_question(prepared, sources, material=original, generate=generate))
    return result, calls


def test_plan_write_read_are_separate_and_receipt_resolves_original():
    original_text = "  " + QUOTE + "。"
    result, calls = run(material(source(original_text)), ask())
    assert result.disposition == "selected"
    assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, RECORD_REASON_READ_SYSTEM_MESSAGE]
    assert "question" not in calls[0][1] and "sources" not in calls[1][1]
    assert calls[2][1] == {"question": QUESTION, "material": calls[0][1]}
    candidate = result.candidate
    receipt = candidate.receipt
    assert candidate.text == QUESTION
    assert receipt["policy_version"] == "deep-insight.v2"
    assert receipt["source_id"] == RECORD_ID and receipt["source_version"] == VERSION
    assert receipt["field"] == "thought"
    assert receipt["start"] == 2 and original_text[receipt["start"]: receipt["end"]] == QUOTE
    assert receipt["literal_sha256"] == hashlib.sha256(QUOTE.encode()).hexdigest()
    assert candidate.question_key == "deep-insight-target-" + receipt["target_key"]


@pytest.mark.parametrize("vague", [
    "どんなときですか？", "そのとき、どう思いましたか？", "その場合は、どういう状況ですか？",
    "どのような場面ですか？", "そのときは、何を変えますか？",
])
def test_record_question_rewrites_an_unbound_body_before_issue(vague):
    text = "発表前には話す順番を何度も確認した"
    plan = ask(focus="CONDITION", quote=text, ask="話す順番を一度確認するだけで進められる条件")
    specific = "話す順番を一度確認するだけで発表に進めるのは、どんなときですか？"
    original = material(source(text + "。"))

    result, calls = run(original, plan, vague, rewrite=specific)
    assert result.disposition == "selected"
    assert result.candidate.text == f"「{text}」と書いていましたが、{specific}"
    assert [prompt for prompt, _ in calls] == [
        PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, READ_SYSTEM_MESSAGE,
    ]
    assert calls[2][1]["ask"] == plan["ask"] and calls[3][1]["question"] == result.candidate.text

    result, calls = run(original, plan, vague)
    assert result.disposition == "rejected" and result.rejection_stage == "writer"
    assert [prompt for prompt, _ in calls] == [PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE]


def test_correction_plan_uses_its_own_source_key_and_exact_replacement_range():
    corrected = "私は不安だった"
    correction = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
                  "source_version": VERSION, "scalar_start": 13}
    original = material(source(), source(None, id="00000000-0000-0000-0000-000000000125",
                                          emlis_corrections=[correction]))
    plan = ask(source="r2.correction1", quote=corrected, ask="不安だった理由")
    result, calls = run(original, plan, premise=reason_premise(), extraction=NO_ANSWER)
    assert result.disposition == "selected"
    assert "r2.correction1" in calls[0][0] and "一つの出典に固有の原文" in calls[0][0]
    assert "一つの出典に固有の原文" not in calls[2][0]
    assert calls[2][1] == {"citation": corrected, "body": BODY, "texts": {"r2.correction1": corrected}}
    assert result.candidate.receipt["source_id"] == ANSWER_ID
    assert result.candidate.receipt["field"] == "correction" and result.candidate.receipt["start"] == 13
    assert result.candidate.receipt["end"] == 13 + len(corrected)
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(corrected.encode()).hexdigest()

    for change, reason in [({"source": "r2.correction1.text"}, "source_unbound"),
                           ({"quote": "私はつらかった"}, "quote_unbound"),
                           ({"ask": "なぜですか？"}, "invalid_ask"),
                           ({"condition": "会議中"}, "condition_unbound")]:
        rejected, calls = run(original, {**plan, **change})
        assert rejected.candidate is None and rejected.rejection_stage == "plan"
        assert rejected.plan_rejection_reason == reason and len(calls) == 1


@pytest.mark.parametrize("body", ["どうして嬉しかったのですか？", "嬉しかったのは、どんな理由からですか？"])
def test_unique_corrected_feeling_reason_is_read_from_the_finished_question(body):
    corrected = "私は嬉しかった"
    correction = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
                  "source_version": VERSION, "scalar_start": 15}
    original = material(source(None, emlis_corrections=[correction]))
    plan = ask(source="r1.correction1", quote=corrected, ask="嬉しかった理由")
    phrase = "どうして" if body.startswith("どうして") else "どんな理由から"
    premise = reason_premise(phrase)

    result, calls = run(original, plan, body, premise=premise, extraction=NO_ANSWER)

    assert result.disposition == "selected" and len(calls) == 4
    assert calls[2] == (_PRIOR_ANSWER_PREMISE_MESSAGE + _CORRECTION_REASON_PREMISE_GUIDANCE,
                        {"citation": corrected, "body": body, "texts": {"r1.correction1": corrected}})
    assert calls[3] == (_PRIOR_ANSWER_EVIDENCE_MESSAGE + _CORRECTION_REASON_EVIDENCE_GUIDANCE,
                        {"question": result.candidate.text, "texts": {"r1.correction1": corrected}})
    assert result.candidate.text == f"「{corrected}」と書いていましたが、{body}"
    assert result.candidate.receipt == {
        "policy_version": "deep-insight.v2", "lane": "records", "focus": "REASON",
        "source_id": ANSWER_ID, "source_version": VERSION, "field": "correction",
        "start": 15, "end": 22, "literal_sha256": hashlib.sha256(corrected.encode()).hexdigest(),
        "condition_key": None, "target_key": result.candidate.question_key.rsplit("-", 1)[1],
    }
    for rejected_premise in (
        {"verdict": "reject", "reason": "already_answered"},
        {"verdict": "reject", "reason": "unsupported_premise"},
        dict(premise, focus="MEANING"),
        dict(premise, condition="会議中"),
        dict(premise, premise_supported=False),
        dict(premise, requested="会議中"),
    ):
        rejected, calls = run(original, plan, body, premise=rejected_premise, extraction=NO_ANSWER)
        assert rejected.candidate is None and rejected.rejection_stage == "reader" and len(calls) == 3


@pytest.mark.parametrize(("original_thought", "body", "reason"), [
    (None, "会議で嬉しかったのは、どんな理由からですか？", "unsupported_premise"),
    ("工夫に気づいてもらえたので嬉しかった。", "嬉しかったのは、どんな理由からですか？", "already_answered"),
])
def test_corrected_feeling_reader_can_refuse_a_new_premise_or_known_answer(original_thought, body, reason):
    corrected = "私は嬉しかった"
    correction = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
                  "source_version": VERSION, "scalar_start": 15}
    original = material(source(original_thought, emlis_corrections=[correction]))
    plan = ask(source="r1.correction1", quote=corrected, ask="嬉しかった理由")

    premise = {"verdict": "reject", "reason": reason} if original_thought is None else reason_premise()
    evidence = {"source": "r1.thought", "evidence": original_thought} if original_thought else NO_ANSWER
    result, calls = run(original, plan, body, premise=premise, extraction=evidence)

    assert result.candidate is None and result.rejection_stage == "reader"
    assert len(calls) == (4 if original_thought else 3)
    texts = calls[2][1]["texts"]
    assert texts["r1.correction1"] == corrected
    if original_thought is not None:
        assert texts["r1.thought"] == original_thought
        assert calls[3][1]["texts"] == texts


def test_corrected_reason_uses_same_record_and_only_current_linked_deep_insight_answers():
    corrected = "私は嬉しかった"
    other_id = "00000000-0000-0000-0000-000000000125"
    correction = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
                  "source_version": VERSION, "scalar_start": 15}
    old_question = "あの日は、励まされましたか？"
    linked_reason = "話す時間を取ってもらったので嬉しかった。"
    prior = {"id": other_id, "source_version": VERSION, "question_text": old_question,
             "answer_text": linked_reason, "answered_at": STAMP,
             "grounding_receipt": {"source_id": ANSWER_ID, "source_version": VERSION}}
    unrelated = source("発表で褒められたので嬉しかった。", id=other_id)
    record = source(None, emlis_corrections=[correction])
    plan = ask(source="r1.correction1", quote=corrected, ask="嬉しかった理由")
    body = "嬉しかったのは、どんな理由からですか？"
    result, calls = run(material(record, unrelated, prior=[prior]), plan, body, premise=reason_premise(),
                        extraction={"source": "a1", "evidence": linked_reason})
    assert result.candidate is None and result.rejection_stage == "reader"
    assert calls[3][1]["texts"] == {"r1.correction1": corrected, "a1": linked_reason}

    prior["grounding_receipt"]["source_version"] = "a" * 64
    result, calls = run(material(record, unrelated, prior=[prior]), plan, body, premise=reason_premise(),
                        extraction=NO_ANSWER, comparison={"verdict": "distinct", "previous_asks": "励まされたか",
                                                          "current_asks": "嬉しかった理由"})
    assert result.disposition == "selected"
    assert calls[3][1]["texts"] == {"r1.correction1": corrected}
    assert calls[4] == (_PRIOR_ANSWER_PAIR_MESSAGE, {"previous": old_question, "current": result.candidate.text})


def test_corrected_reason_checks_retained_emlis_question_as_deny_only_history():
    corrected = "私は嬉しかった"
    correction = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
                  "source_version": VERSION, "scalar_start": 15}
    retained = {"id": "00000000-0000-0000-0000-000000000125", "source_version": VERSION,
                "question": None, "previous_question": "どうして嬉しかったのですか？",
                "answer": "まだ自分では分からない。", "answered_at": STAMP}
    original = material(source(None, emlis_corrections=[correction], emlis_answered_questions=[retained]))
    plan = ask(source="r1.correction1", quote=corrected, ask="嬉しかった理由")
    body = "嬉しかったのは、どんな理由からですか？"
    result, calls = run(original, plan, body, premise=reason_premise(), extraction=NO_ANSWER,
                        comparison={"verdict": "repeat", "previous_asks": "嬉しかった理由",
                                    "current_asks": "本人が嬉しかった理由"})
    assert result.candidate is None and result.rejection_stage == "reader"
    assert calls[3][1]["texts"] == {"r1.correction1": corrected, "r1.answer1": retained["answer"]}
    assert calls[4] == (_PRIOR_ANSWER_PAIR_MESSAGE,
                        {"previous": retained["previous_question"], "current": f"「{corrected}」と書いていましたが、{body}"})


@pytest.mark.parametrize("competing_field", ["thought", "action", "answer", "correction"])
def test_repeated_correction_citation_keeps_exact_source_reading(competing_field):
    corrected = "私は嬉しかった"
    other_id = "00000000-0000-0000-0000-000000000125"
    correction = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
                  "source_version": VERSION, "scalar_start": 15}
    target = source(None, emlis_corrections=[correction])
    if competing_field == "answer":
        original = material(target, prior=[{
            "id": other_id, "source_version": VERSION, "question_text": "どんな気持ちでしたか？",
            "answer_text": corrected + "。", "answered_at": STAMP,
        }])
    elif competing_field == "correction":
        original = material(target, source(id=other_id, emlis_corrections=[{
            **correction, "id": "00000000-0000-0000-0000-000000000126",
        }]))
    else:
        original = material(target, source(None, id=other_id, **{competing_field: corrected + "。"}))
    plan = ask(source="r1.correction1", quote=corrected, ask="嬉しかった理由")

    rejected, calls = run(original, plan, "どうして嬉しかったのですか？", reading=read(plan, record_reason=True))

    assert rejected.candidate is None and rejected.rejection_stage == "reader" and len(calls) == 3
    assert calls[2][0].startswith(READ_SYSTEM_MESSAGE)


def test_identical_standalone_corrections_cannot_bind_an_undated_question():
    corrected = "私は不安だった"
    earlier = {"id": ANSWER_ID, "recorded_at": STAMP, "text": corrected,
               "source_version": VERSION, "scalar_start": 13}
    later = {**earlier, "id": "00000000-0000-0000-0000-000000000126",
             "recorded_at": "2026-11-22T10:00:00Z", "scalar_start": 14}
    original = material(source(None, emlis_corrections=[earlier]),
                        source(None, id="00000000-0000-0000-0000-000000000125", emlis_corrections=[later]),
                        source(id="00000000-0000-0000-0000-000000000127"))
    for key in ("r1.correction1", "r2.correction1"):
        result, calls = run(original, ask(source=key, quote=corrected, ask="不安だった理由"))
        assert result.candidate is None and result.rejection_stage == "plan"
        assert result.plan_rejection_reason == "ambiguous_correction_quote" and len(calls) == 1
        assert {name: entry["text"] for name, entry in calls[0][1]["sources"].items() if ".correction" in name} == {
            "r1.correction1": corrected, "r2.correction1": corrected,
        }

    result, calls = run(original, ask(source="r3.thought"))
    assert result.disposition == "selected" and len(calls) == 3
    assert result.candidate.receipt["source_id"] == "00000000-0000-0000-0000-000000000127"


def test_dismissed_emlis_wording_is_deny_only_and_blocks_the_same_anchored_body():
    original = material(source(emlis_skipped_question=BODY))
    result, calls = run(original, ask())
    assert result.disposition == "rejected" and result.candidate is None
    assert len(calls) == 2
    planner, writing = calls
    assert "skipped_emlis_questions" in planner[0]
    assert planner[1]["skipped_emlis_questions"] == [{"question": BODY, "sources": ["r1.thought"]}]
    assert set(planner[1]["sources"]) == {"r1.thought"}
    assert planner[1]["open_emlis_questions"] == planner[1]["answered_emlis_questions"] == []
    assert "skipped_emlis_questions" not in writing[1]


@pytest.mark.parametrize("field", ("thought", "action"))
@pytest.mark.parametrize("status", ("open", "answered", "skipped"))
def test_home_question_with_same_body_is_only_blocked_for_its_record(field, status):
    other_id = "00000000-0000-0000-0000-000000000017"
    history = {
        "open": {"emlis_open_question": BODY},
        "answered": {"emlis_answered_questions": [{
            "id": ANSWER_ID, "source_version": VERSION, "question": BODY,
            "answer": "締め切りが早かったので先にしました。", "answered_at": STAMP,
        }]},
        "skipped": {"emlis_skipped_question": BODY},
    }[status]
    another_choice = "手が空くまで待ってもらった"
    original_record = source(None, **{field: QUOTE + "。"}, **history)
    other_record = source(another_choice + "。", id=other_id)
    original = material(original_record, other_record)
    repeated, calls = run(original, ask(source=f"r1.{field}"))
    assert repeated.disposition == "rejected" and repeated.candidate is None
    assert len(calls) == 2 and calls[0][0].startswith(PLAN_SYSTEM_MESSAGE)
    assert calls[1][0] == WRITE_SYSTEM_MESSAGE
    distinct, _ = run(original, ask(source="r2.thought", quote=another_choice))
    assert distinct.disposition == "selected"
    assert distinct.candidate.text.endswith(BODY)
    assert distinct.candidate.receipt["source_id"] == other_id


@pytest.mark.parametrize("status", ["open", "answered"])
def test_followup_about_an_earlier_home_answer_respects_a_later_question_on_the_same_record(status):
    quote = "引き継ぎのメモは自分で作りたい"
    question = "メモの下書きを誰かに見てもらいたいのは、どんなときですか？"
    answers = [{"id": ANSWER_ID, "source_version": VERSION, "answered_at": STAMP,
                "question": "引き継ぎで自分で用意したいものは何ですか？", "answer": quote + "です。"}]
    pending = question if status == "open" else None
    later = [] if pending else [{
        "id": "00000000-0000-0000-0000-000000000126", "source_version": VERSION,
        "answered_at": STAMP, "question": question, "answer": "初めての仕事を引き継ぐときです。",
    }]
    plan = ask(focus="CONDITION", source="r1.answer1", quote=quote, ask="下書きを見てもらう条件")
    same_record = source(emlis_answered_questions=answers + later, emlis_open_question=pending)
    repeated, _ = run(material(same_record), plan, question)
    assert repeated.rejection_stage == "duplicate" and repeated.candidate is None

    separate = source(id="00000000-0000-0000-0000-000000000127",
                      emlis_answered_questions=later, emlis_open_question=pending)
    distinct, _ = run(material(source(emlis_answered_questions=answers), separate), plan, question)
    assert distinct.candidate.text == f"「{quote}」と書いていましたが、{question}"


def test_dismissed_question_scope_reaches_reader_without_blocking_another_record():
    other = source("まだ残っていた資料を先に直した。", id="00000000-0000-0000-0000-000000000017")
    original = material(source(emlis_skipped_question=BODY), other)
    result, calls = run(original, ask(source="r2.thought", quote="残っていた資料を先に直した"))
    assert result.disposition == "selected"
    assert "skipped_emlis_questions" in calls[2][0]
    assert calls[2][1]["material"]["skipped_emlis_questions"] == [
        {"question": BODY, "sources": ["r1.thought"]},
    ]


def test_reader_can_refuse_a_paraphrase_of_a_dismissed_emlis_question():
    original = material(source(emlis_skipped_question=BODY))
    result, calls = run(original, ask(), "そうしたのはなぜですか？",
                        reading={"verdict": "reject", "new_information": False})
    assert result.disposition == "rejected" and result.candidate is None
    assert len(calls) == 3 and "skipped_emlis_questions" in calls[2][0]


@pytest.mark.parametrize("quote", ["話が途切れて、少し寂しかった", "少し寂しかった"])
def test_records_do_not_ask_again_for_the_trigger_of_a_written_feeling(quote):
    original = material(source("話が途切れて、少し寂しかった。"))
    result, calls = run(original, ask(quote=quote))
    assert result.candidate is None
    assert result.plan_rejection_reason == "known_reason"
    assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE]


@pytest.mark.parametrize(("record", "quote"), [
    ("話が途切れた。帰り道では少し寂しかった。", "帰り道では少し寂しかった"),
    ("あの話題について、少し寂しかった。", "あの話題について、少し寂しかった"),
])
def test_records_can_ask_about_a_feeling_when_its_trigger_is_unstated(record, quote):
    original = material(source(record))
    result, _ = run(original, ask(quote=quote))
    assert result.candidate.text == f"「{quote}」と書いていましたが、{BODY}"


def test_records_can_ask_about_a_new_condition_in_the_same_scene():
    original = material(source("話が途切れて、少し寂しかった。"))
    quote = "話が途切れて、少し寂しかった"
    question = "また話が途切れたとき、相手のどんな反応なら話を続けやすいですか？"
    plan = ask(focus="CONDITION", quote=quote, ask="話が途切れた後に話を続けやすい相手の反応")
    result, _ = run(original, plan, question)
    assert result.candidate.text == f"「{quote}」と書いていましたが、{question}"


@pytest.mark.parametrize("field,actor,opener,closing,tail", [
    ("thought", "私は、", "その理由は", "からです。", ""),
    ("action", "わたしは、", "その理由は", "ためです。", ""),
    ("thought", "私は、", "その理由は", "からです。", "帰宅後に借りた本を机に置きました。"),
    ("action", "わたしは、", "その理由は", "ためです", "\n会議の資料を片づけました。"),
    ("thought", "私は、", "なぜなら", "からです。", "帰宅後に借りた本を机に置きました。"),
    ("action", "わたしは、", "理由は", "ためです", "\n会議の資料を片づけました。"),
])
def test_records_do_not_ask_for_a_reason_written_immediately_after_the_authored_choice(field, actor, opener, closing, tail):
    choice = "植木鉢をひと回り大きいものに替えました"
    text = f"{actor}{choice}。{opener}、鉢底で根が詰まっていた{closing}{tail}"
    original = material(source(text) if field == "thought" else source(None, action=text))
    result, calls = run(original, ask(source=f"r1.{field}", quote=choice))
    assert result.plan_rejection_reason == "known_reason" and result.candidate is None
    assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE]


@pytest.mark.parametrize("case", ("thought_reason", "action_reason", "another_action",
                                  "previous_occurrence", "other_person", "another_record", "retracted"))
def test_record_reason_uses_only_a_matching_authored_choice_across_fields(case):
    choice = "受付で案内役を引き受けました"
    leading = f"私は、{choice}。"
    explained = leading + "その理由は、代役が来られなくなったからです。"
    target_field = "thought" if case == "action_reason" else "action"
    if case == "action_reason":
        original = material(source(leading, action=explained))
    elif case == "another_record":
        original = material(source(None, action=leading),
                            source(explained, id=ANSWER_ID))
    else:
        if case == "another_action":
            action = "私は、道具の点検を引き受けました。"
        elif case == "previous_occurrence":
            explained = f"前回、私は、{choice}。その理由は、代役が来られなくなったからです。"
            action = leading
        elif case == "other_person":
            explained = explained.replace("私は、", "友人は、", 1)
            action = leading
        else:
            action = leading
        if case == "retracted":
            explained += "その説明は取り消します。"
        original = material(source(explained, action=action))
    quote = "道具の点検を引き受けました" if case == "another_action" else choice
    result, calls = run(original, ask(source=f"r1.{target_field}", quote=quote))
    if case in {"thought_reason", "action_reason"}:
        assert result.plan_rejection_reason == "known_reason" and result.candidate is None
        assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE]
    else:
        assert result.candidate.text == f"「{quote}」と書いていましたが、{BODY}"
        assert result.candidate.receipt["field"] == target_field


@pytest.mark.parametrize("tail", [
    "「その理由は、鉢底で根が詰まっていたからです」と妹が話しました。",
    "その理由は、鉢底で根が詰まっていたからです。という説明は撤回しました。",
    "友人は別の鉢を調べました。その理由は、鉢底で根が詰まっていたからです。",
    "その理由は、根が詰まっていたかもしれないからです。",
    "その理由は、鉢底で根が詰まっていたからです。掃除をしました。その理由は違っていました。",
    "その理由は、鉢底で根が詰まっていたからです。実は根が詰まったからではありません。",
    "その理由は、鉢底で根が詰まっていたからですと兄が言いました。",
    "なぜなら、鉢底で根が詰まっていたからです。その説明は取り消します。",
    "理由は、鉢底で根が詰まっていたかもしれないからです。",
])
def test_records_leave_uncertain_or_unbound_explanations_open(tail):
    choice = "植木鉢をひと回り大きいものに替えました"
    original = material(source(f"私は、{choice}。{tail}"))
    result, _ = run(original, ask(quote=choice))
    assert result.candidate.text == f"「{choice}」と書いていましたが、{BODY}"


def test_records_can_confirm_a_new_condition_even_after_the_written_reason():
    choice = "植木鉢をひと回り大きいものに替えました"
    original = material(source(f"私は、{choice}。その理由は、鉢底で根が詰まっていたからです。"
                               "午後には図書館へ行きました。"))
    body = "根が詰まっていない鉢なら、どんなときに大きさを見直しますか？"
    result, _ = run(original, ask(focus="CONDITION", quote=choice, ask="別の条件で見直す基準"), body)
    assert result.candidate.text == f"「{choice}」と書いていましたが、{body}"


def test_record_is_not_retained_if_its_dismissal_cannot_fit(monkeypatch):
    plain, _ = prepare_question_material(material(source()), lane="records", theme=None)
    cap = len(json.dumps(plain, ensure_ascii=False, separators=(",", ":")).encode())
    monkeypatch.setattr(deep_insight_question, "_MAX_MATERIAL_BYTES", cap)

    original = material(source(emlis_skipped_question=BODY))
    prepared, sources = prepare_question_material(original, lane="records", theme=None)
    assert not sources and not prepared["sources"]
    assert "skipped_emlis_questions" not in prepared


@pytest.mark.parametrize("reason_quote", ["相手が困っていた", "相手が困っていたので", "相手が困っていたので、" + QUOTE])
def test_explicit_reason_is_replaced_only_by_a_supported_new_condition(reason_quote):
    causal_sentence = "相手が困っていたので、" + QUOTE
    original = material(source(causal_sentence + "。自分の仕事はまだ途中だった。"))
    invalid_plan = ask(quote=reason_quote, ask="相手が困っていた理由")
    condition = {"decision": "ask", "focus": "CONDITION", "ask": "自分の仕事を先にする条件"}

    question = "同じような場面で、自分の仕事を先にするのはどんなときですか？"
    result, calls = run(original, invalid_plan, question, alternative=condition)
    assert result.disposition == "selected"
    assert [system for system, _ in calls] == [
        PLAN_SYSTEM_MESSAGE, _RECORD_ALTERNATIVE_PLAN_MESSAGE,
        _RECORD_ALTERNATIVE_WRITE_MESSAGE, _RECORD_ALTERNATIVE_READ_MESSAGE,
    ]
    assert result.candidate.text == f"「{QUOTE}」と書いていましたが、{question}"
    assert calls[1][1] == {"action": QUOTE, "alternatives": ["自分の仕事はまだ途中だった"], "material": calls[0][1]}
    assert calls[2][1] == {
        "lane": "records", "theme": None, "focus": "CONDITION", "quote": QUOTE,
        "condition": "", "ask": condition["ask"], "alternatives": ["自分の仕事はまだ途中だった"],
    }
    assert calls[3][1] == {"citation": QUOTE, "body": question, "material": calls[0][1]}
    receipt = result.candidate.receipt
    assert original["records"][0]["thought"][receipt["start"]:receipt["end"]] == QUOTE

    result, calls = run(original, invalid_plan, "自分の仕事を先にしたとき、どんな条件がありましたか？",
                        reading={"verdict": "reject", "reason": "unsupported_premise"}, alternative=condition)
    assert result.disposition == "rejected" and len(calls) == 4


def test_alternative_writer_reversing_the_choice_is_still_rejected_by_the_reader():
    causal_sentence = "相手が困っていたので、" + QUOTE
    original = material(source(causal_sentence + "。自分の仕事はまだ途中だった。"))
    result, calls = run(
        original, ask(quote=causal_sentence, ask="相手が困っていた理由"),
        "頼まれたことを先にすることの条件は、どんなときですか？",
        alternative={"decision": "ask", "focus": "CONDITION", "ask": "同じような場面で自分の仕事を先にする条件"},
        reading={
            "verdict": "accept", "focus": "CONDITION", "source": "r1.thought", "quote": QUOTE,
            "condition": "相手が困っていた", "premise_supported": False, "new_information": True,
        },
    )
    assert result.disposition == "rejected" and result.candidate is None
    assert calls[-1][0] == _RECORD_ALTERNATIVE_READ_MESSAGE
    assert calls[-1][1] == {
        "citation": QUOTE,
        "body": "頼まれたことを先にすることの条件は、どんなときですか？",
        "material": calls[0][1],
    }


@pytest.mark.parametrize("overrides", [
    {
        # Raw fields returned by the general 4B reader for a correct alternate question.
        "quote": "相手が困っていたので、" + QUOTE, "condition": "相手が困っていたとき",
        "premise_supported": False, "new_information": False,
    },
    {"quote": "相手が困っていたので、" + QUOTE},
    {"source": "r2.thought"},
    {"condition": "相手が困っていたとき"},
    {"premise_supported": False},
    {"new_information": False},
    {"verdict": "reject", "reason": "already_answered"},
])
def test_alternative_reader_must_return_semantics_without_a_citation_override(overrides):
    original = material(source("相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。"))
    question = "同じような場面で、自分の仕事を先にするのはどんなときですか？"
    result, calls = run(
        original, ask(), question,
        alternative={"decision": "ask", "focus": "CONDITION", "ask": "同じような場面で自分の仕事を先にする条件"},
        reading=read(ask(focus="CONDITION"), record_reason=True, **overrides),
    )
    assert result.disposition == "rejected" and result.candidate is None and len(calls) == 4
    assert calls[-1] == (_RECORD_ALTERNATIVE_READ_MESSAGE, {
        "citation": QUOTE, "body": question, "material": calls[0][1],
    })


def test_alternative_planning_refuses_the_same_citation_in_another_field():
    original = material(source(
        "相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。",
        action=QUOTE + "。",
    ))
    result, calls = run(
        original, ask(),
        alternative={"decision": "ask", "focus": "CONDITION", "ask": "自分の仕事を先にする条件"},
    )
    assert result.disposition == "rejected" and result.candidate is None
    assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE, _RECORD_ALTERNATIVE_PLAN_MESSAGE]


def test_alternative_reader_can_reject_an_undocumented_action():
    original = material(source("相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。"))
    result, calls = run(
        original, ask(), "同じような場面で、翌日の献立を先に考えるのはどんなときですか？",
        alternative={"decision": "ask", "focus": "CONDITION", "ask": "同じような場面で自分の仕事を先にする条件"},
        reading={"verdict": "reject", "reason": "unsupported_premise"},
    )
    assert result.disposition == "rejected" and result.candidate is None and len(calls) == 4
    assert calls[-1][0] == _RECORD_ALTERNATIVE_READ_MESSAGE


def test_alternative_reader_still_rejects_an_answer_beyond_the_visible_citation():
    evidence = "自分の仕事の締切が当日なら、自分の仕事を先に進める"
    original = material(source("相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。"
                               + evidence + "。"))
    question = "同じような場面で、自分の仕事を先にするのはどんなときですか？"
    result, calls = run(
        original, ask(), question,
        alternative={"decision": "ask", "focus": "CONDITION", "ask": "同じような場面で自分の仕事を先にする条件"},
        reading={"verdict": "reject", "reason": "already_answered", "evidence": evidence},
    )
    assert result.disposition == "rejected" and result.candidate is None
    assert calls[-1] == (_RECORD_ALTERNATIVE_READ_MESSAGE, {
        "citation": QUOTE, "body": question, "material": calls[0][1],
    })
    assert evidence in calls[-1][1]["material"]["sources"]["r1.thought"]["text"]


@pytest.mark.parametrize("response,disposition", [
    ({"decision": "skip"}, "no_merit"),
    ({"decision": "ask", "focus": "REASON", "ask": "相手が困っていた理由"}, "rejected"),
    ({"decision": "ask", "focus": "CONDITION", "source": "a1", "ask": "仕事を先にする条件"}, "rejected"),
])
def test_alternative_planning_cannot_repeat_reason_or_choose_another_source(response, disposition):
    original = material(source("相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。"))
    result, calls = run(original, ask(), alternative=response)
    assert result.disposition == disposition and result.candidate is None and len(calls) == 2


def test_alternative_planning_still_blocks_a_dismissed_question_before_reading():
    question = "同じような場面で、自分の仕事を先にするのはどんなときですか？"
    original = material(source("相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。",
                               emlis_skipped_question=question))
    result, calls = run(original, ask(), question, alternative={
        "decision": "ask", "focus": "CONDITION", "ask": "自分の仕事を先にする条件",
    })
    assert result.disposition == "rejected" and result.candidate is None and len(calls) == 3
    assert "skipped_emlis_questions" in calls[1][0]


def test_explicit_reason_without_a_new_question_can_still_skip():
    original = material(source("相手が困っていたので、" + QUOTE + "。"))
    result, calls = run(original, {"decision": "skip"})
    assert result.disposition == "no_merit" and len(calls) == 1
    result, calls = run(original, ask(quote="相手が困っていたので", ask="相手が困っていた理由"))
    assert result.disposition == "rejected" and len(calls) == 1


@pytest.mark.parametrize(("original", "quote"), [
    ("相手が困っていたので、" + QUOTE + "。", "相手が困っていた"),
    ("朝、相手が一人で困っていた。", "一人で困っていた"),
])
def test_reason_about_the_other_person_stops_before_writing(original, quote):
    result, calls = run(material(source(original)), ask(quote=quote, ask="相手が困っていた理由"))
    assert result.disposition == "rejected"
    assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE]


def test_reason_can_still_cite_the_owners_action_after_another_persons_clause():
    quote = "作業を急いで終えた"
    original = material(source("相手が隣にいたとき、私は" + quote + "。"))
    result, _ = run(original, ask(quote=quote))
    assert result.disposition == "selected"
    assert result.candidate.text == f"「{quote}」と書いていましたが、{BODY}"


def test_invalid_reason_quote_cannot_trigger_alternative_planning():
    original = material(source("相手が困っていたので、" + QUOTE + "。自分の仕事はまだ途中だった。"))
    result, calls = run(original, ask(quote="原文にはない理由"))
    assert result.disposition == "rejected" and len(calls) == 1


@pytest.mark.parametrize("updates", [
    {"premise_supported": False},
    {"new_information": False},
    {"new_information": 1},
    {"focus": "CONDITION"},
    {"source": "r2.thought"},
    {"condition": "家庭"},
    {"verdict": "reject"},
])
def test_independent_reading_must_support_the_actual_candidate(updates):
    result, calls = run(material(source()), ask(), reading=read(ask(), record_reason=True, **updates))
    assert result.disposition == "rejected" and result.candidate is None
    assert len(calls) == 3


@pytest.mark.parametrize("plan,question", [
    (ask(), "家族のために仕事をやめたのはどうしてですか？"),
    (ask(focus="CONDITION"), BODY),
    (ask(), "どうしてですか？ほかにはどんなことがありますか？"),
    (ask(), QUESTION),
])
def test_unwarranted_premise_focus_change_and_multiple_questions_stop_before_reader(plan, question):
    result, calls = run(material(source()), plan, question)
    assert result.disposition == "rejected" and len(calls) == 2


@pytest.mark.parametrize("quote,new_action", [
    (QUOTE, "頼まれたことを先に引き受けた理由は何ですか？"),
    ("残っていた資料を先に直した", "残っていた資料を新しく作った理由は何ですか？"),
])
def test_record_reason_is_about_the_literal_event_even_if_the_planner_paraphrases(quote, new_action):
    plan = ask(quote=quote, ask="先に引き受けた理由")
    original = material(source(quote + "。"))
    result, calls = run(original, plan, new_action)
    assert result.disposition == "rejected" and len(calls) == 2
    assert calls[1][1]["quote"] == quote
    assert calls[1][1]["ask"] == "引用した内容の理由"

    result, calls = run(original, plan, "そうしたのは、なぜですか？")
    assert result.disposition == "selected" and calls[2][0] == RECORD_REASON_READ_SYSTEM_MESSAGE
    assert result.candidate.text == f"「{quote}」と書いていましたが、そうしたのは、なぜですか？"
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()


def test_display_citation_is_bound_to_the_selected_span_without_reader_copy():
    quote = "残っていた資料を先に直した"
    original = material(source(quote + "。お礼の連絡を後から送った。"))
    _, sources = prepare_question_material(original, lane="records", theme=None)
    anchor = _bind_anchor(sources["r1.thought"], quote)
    assert _display_citation_matches(f"「{quote}」と書いていましたが、{BODY}", anchor)
    assert not _display_citation_matches(f"「{quote}{BODY}」と書いていましたが、{BODY}", anchor)
    assert not _display_citation_matches(f"「お礼の連絡を後から送った」と書いていましたが、{BODY}", anchor)
    result, calls = run(original, ask(quote=quote), reading=read(ask(quote=quote), record_reason=True))
    assert result.disposition == "selected" and len(calls) == 3
    assert calls[2][1]["question"].startswith(f"「{quote}」")


def test_plan_boundary_removes_only_a_source_literal_terminal_mark():
    plan = ask(quote=QUOTE + "。", ask="頼まれたことを先にした理由")
    accepted, calls = run(material(source()), plan)
    assert accepted.disposition == "selected"
    assert calls[1][1]["quote"] == QUOTE
    assert calls[2][1]["question"] == QUESTION
    assert accepted.candidate.receipt["end"] == len(QUOTE)
    assert accepted.candidate.receipt["literal_sha256"] == hashlib.sha256(QUOTE.encode()).hexdigest()

    for text in (QUOTE + "よ。", QUOTE + "。" + QUOTE + "よ。"):
        rejected, calls = run(material(source(text)), plan)
        assert rejected.disposition == "rejected" and len(calls) == 1

    known = "相手が困っていたので、" + QUOTE + "。"
    reason_already_written, calls = run(material(source(known)), ask(quote=known, ask="相手が困っていた理由"))
    assert reason_already_written.disposition == "rejected" and len(calls) == 1


def test_writer_can_repeat_the_exact_displayed_event_once_with_no_extra_premise():
    quote = "残っていた資料を先に直した"
    original = material(source(quote + "。"))
    plan = ask(quote=quote, ask="先に引き受けた理由")
    recorded_write = quote + "のは、" + BODY
    accepted, calls = run(original, plan, recorded_write)
    final = f"「{quote}」と書いていましたが、{BODY}"
    assert accepted.disposition == "selected" and accepted.candidate.text == final
    assert calls[2][1]["question"] == final and final.count(quote) == 1

    for wrong in ("残っていた資料を新しく作ったのは、" + BODY,
                  quote + "のは" + BODY,
                  quote + "のは、家族のために仕事をやめた理由は何ですか？",
                  quote + "のは、" + quote + "のは、" + BODY):
        rejected, calls = run(original, plan, wrong)
        assert rejected.disposition == "rejected" and len(calls) == 2


def test_record_reason_preserves_explicit_original_condition_and_action_field():
    plan = ask(source="r1.action", condition="仕事")
    original = material(source(None, action="仕事では頼まれたことを先にした。"))
    result, _ = run(original, plan, "仕事のときに、そうしたのはなぜですか？")
    assert result.disposition == "selected" and result.candidate.receipt["field"] == "action"
    rejected, _ = run(original, plan, "家庭のときに、そうしたのはなぜですか？")
    assert rejected.disposition == "rejected"


def test_answer_alone_has_private_provenance_and_can_supply_a_follow_up():
    answer = {
        "id": ANSWER_ID, "source_version": VERSION, "question_text": "どんなときに友達だと感じますか？",
        "answer_text": "意見が違っても本音を言えるときです。", "answered_at": STAMP,
    }
    quote = "意見が違っても本音を言える"
    plan = ask(focus="CONDITION", source="a1", quote=quote, ask="相手がどう聞くかの条件")
    text = "相手がどんなふうに話を聞いてくれると、本音を言いやすいですか？"
    result, calls = run(material(prior=[answer]), plan, text, reading=read(
        plan, quote="意見が違っても本音を言えるときです"))
    assert result.disposition == "selected"
    assert calls[0][1]["previous_questions"][0]["answer_source"] == "a1"
    assert calls[2][0] == ANSWER_READ_SYSTEM_MESSAGE
    assert result.candidate.receipt["field"] == "answer"
    assert result.candidate.receipt["source_id"] == ANSWER_ID
    assert result.candidate.receipt["end"] == len(quote)
    rejected, _ = run(material(prior=[answer]), plan, text, reading=read(
        plan, quote="意見が違っても本音を言えるはずです"))
    assert rejected.disposition == "rejected"


def test_unanswered_days_preserve_answered_conditions_for_a_different_reflection():
    quote = "音の手本を先に聴けるなら"
    old = {"id": ANSWER_ID, "source_version": VERSION, "question_text": "どんな条件なら聞き分け役を引き受けたいですか？",
           "answer_text": quote + "、鳥の声の聞き分け役を引き受けたいです。", "answered_at": STAMP}
    unanswered = [{"question_text": f"{day}日目の予定はどこから決めますか？",
                   "answer_text": None, "answered_at": None} for day in range(1, 9)]
    prior = [*unanswered, old]
    plan = ask(focus="PREFERENCE", source="a9", quote=quote, ask="どの声から自分で聞き分けてみたいか")
    body = "手本を聴いたあと、どの声から自分で聞き分けてみたいですか？"
    result, calls = run(material(prior=prior), plan, body)
    assert result.disposition == "selected"
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert result.candidate.receipt["source_id"] == ANSWER_ID
    assert [row["answer_source"] for row in calls[0][1]["previous_questions"]] == [None] * 8 + ["a9"]

    # The records lane can cite up to eight admitted answers, even with many more on file.
    older = [{**old, "id": f"00000000-0000-0000-0000-{index:012d}",
              "question_text": f"{index}回目の練習はどうでしたか？", "answer_text": "気楽でした。"}
             for index in range(1, 9)]
    prepared, sources = prepare_question_material(material(prior=[*prior, *older]), lane="records", theme=None)
    assert list(sources) == [f"a{i}" for i in range(9, 17)]
    assert prepared["previous_questions"][-1]["answer_source"] is None


@pytest.mark.parametrize(("reader_fields", "extracted", "premise_fields", "comparison_fields",
                          "expected", "calls_expected"), [
    ({"source": "a1", "evidence": "意見が違っても本音を言えるときです。"},
     {"source": None, "evidence": None}, {}, {}, "selected", 6),
    ({}, {"source": None, "evidence": None}, {"requested": "意見が違っても本音を言える"}, {}, "rejected", 5),
    ({}, {"source": None, "evidence": None}, {"focus": "RELATIONSHIP"}, {}, "rejected", 5),
    ({}, {"source": None, "evidence": None}, {"premise_supported": False}, {}, "rejected", 5),
    ({}, {"source": None, "evidence": None}, {}, {"verdict": "repeat"}, "rejected", 6),
    ({}, {"source": None, "evidence": None}, {}, {"verdict": "unclear"}, "rejected", 6),
    ({}, {"source": None, "evidence": None}, {}, {"previous_asks": "相手の具体的な反応"}, "rejected", 6),
    ({}, None, {}, {}, "rejected", 4),
    ({}, {"source": "a3", "evidence": None}, {}, {}, "rejected", 4),
    ({}, {"source": None, "evidence": None, "certainty": "unknown"}, {}, {}, "rejected", 4),
    ({}, {"source": "a1", "evidence": "相手が最後まで話を聞いてくれると本音を言いやすい"}, {}, {}, "rejected", 4),
    ({"reason": "unsupported_premise"}, None, {}, {}, "rejected", 3),
])
def test_answer_follow_up_distinguishes_the_new_reaction_from_the_cited_condition(
        reader_fields, extracted, premise_fields, comparison_fields, expected, calls_expected):
    answer_text = "意見が違っても本音を言えるときです。"
    if evidence := (extracted or {}).get("evidence"):
        answer_text += evidence + "です。"
    answer = {
        "id": ANSWER_ID, "source_version": VERSION, "question_text": "どんなときに、相手に本音を話しやすいですか？",
        "answer_text": answer_text, "answered_at": STAMP,
    }
    quote = "意見が違っても本音を言える"
    body = "本音を言いやすい相手の反応は、どんなものですか？"
    plan = ask(focus="CONDITION", source="a1", quote=quote, ask="本音を言いやすい相手の反応")
    reading = {"verdict": "reject", "reason": "already_answered", **reader_fields}
    premise = {"verdict": "accept", "focus": "CONDITION", "condition": "", "premise_supported": True,
               "requested": "本音を言いやすい相手の反応", **premise_fields}
    comparison = {"previous_asks": "本音を話しやすい状況", "current_asks": "相手の具体的な反応",
                  "verdict": "distinct", **comparison_fields}
    result, calls = run(material(prior=[answer]), plan, body, reading=reading, extraction=extracted,
                        premise=premise, comparison=comparison)
    reader, payload = calls[2]
    assert reader == ANSWER_READ_SYSTEM_MESSAGE
    assert "引用後の問いにそのまま答えられる記述をsourcesから探し" in reader
    assert payload["question"] == f"「{quote}」と書いていましたが、{body}"
    assert payload["material"]["sources"]["a1"]["text"] == answer_text
    assert len(calls) == calls_expected
    if calls_expected >= 4:
        assert calls[3] == (_PRIOR_ANSWER_EVIDENCE_MESSAGE, {"question": body, "texts": {"a1": answer_text}})
    if calls_expected >= 5:
        assert calls[4] == (_PRIOR_ANSWER_PREMISE_MESSAGE, {
            "citation": quote, "body": body, "texts": {"a1": answer_text},
        })
    if calls_expected == 6:
        assert calls[5] == (_PRIOR_ANSWER_PAIR_MESSAGE, {"previous": answer["question_text"], "current": body})
    assert result.disposition == expected
    if result.candidate is not None:
        assert result.candidate.text == payload["question"]
        assert result.candidate.receipt["source_id"] == ANSWER_ID


def test_saved_emlis_answer_does_not_take_the_prior_deep_insight_retry():
    quote = "意見が違っても本音を言える"
    record = source(emlis_answered_questions=[{
        "id": ANSWER_ID, "source_version": VERSION, "answered_at": STAMP,
        "question": "どんなときに、相手に本音を話しやすいですか？", "answer": quote + "ときです。",
    }])
    plan = ask(focus="CONDITION", source="r1.answer1", quote=quote, ask="本音を言いやすい相手の反応")
    result, calls = run(material(record), plan, "本音を言いやすい相手の反応は、どんなものですか？",
                        reading={"verdict": "reject", "reason": "already_answered"})
    assert result.disposition == "rejected"
    assert [system for system, _ in calls] == [PLAN_SYSTEM_MESSAGE, WRITE_SYSTEM_MESSAGE, ANSWER_READ_SYSTEM_MESSAGE]


def test_corrected_emlis_answer_keeps_its_verbatim_source_and_old_wording_is_deny_only():
    quote = "夕方に会議を終えた"
    previous = "どんな理由からですか？"
    record = source(None, emlis_answered_questions=[{
        "id": ANSWER_ID, "source_version": VERSION, "answered_at": STAMP,
        "question": None, "previous_question": previous, "answer": quote + "。",
    }])
    plan = ask(source="r1.answer1", quote=quote, ask="会議を終えた理由")
    duplicate, calls = run(material(record), plan, previous)
    assert len(calls) == 2 and duplicate.disposition == "rejected"
    assert calls[0][1]["sources"]["r1.answer1"]["text"] == quote + "。"
    assert not calls[0][1]["answered_emlis_questions"]
    assert all(previous not in json.dumps(payload, ensure_ascii=False) for _, payload in calls)
    different_plan = {**plan, "focus": "CONDITION", "ask": "準備を終えるための条件"}
    different, _ = run(material(record), different_plan, "どんな条件があれば準備を終えやすいですか？")
    assert different.disposition == "selected" and different.candidate.receipt["source_id"] == ANSWER_ID


@pytest.mark.parametrize(("evidence_override", "extraction", "premise_override", "prior_verdict", "selected", "steps"), [
    ({}, {"source": None, "evidence": None}, {}, None, True, 5),
    ({"evidence": "別の理由がここにある"}, None, {}, None, False, 3),
    ({"source": "r2.thought"}, None, {}, None, False, 3),
    ({}, {"source": "r2.thought", "evidence": "準備に必要な資料が届かなかった"}, {}, None, False, 4),
    ({}, {"source": None, "evidence": None}, {"requested": "書いていない答え"}, None, False, 5),
    ({}, {"source": None, "evidence": None}, {}, "repeat", False, 6),
    ({}, {"source": None, "evidence": None}, {}, "distinct", True, 6),
])
def test_corrected_emlis_answer_rechecks_outcome_copied_as_reason(
        evidence_override, extraction, premise_override, prior_verdict, selected, steps):
    quote = "会議がうまくできませんでした"
    previous = "なにがつらかったんですか？"
    active_question = ("次回の会議に向けて何を準備しますか？" if prior_verdict == "distinct"
                       else "会議がうまくいかなかったのはなぜですか？")
    record = source(None, emlis_answered_questions=[{
        "id": ANSWER_ID, "source_version": VERSION, "answered_at": STAMP, "question": None,
        "previous_question": previous, "answer": quote,
    }])
    records = [record]
    if extraction and extraction.get("evidence"):
        records.append(source(extraction["evidence"], id="00000000-0000-0000-0000-000000000125"))
    prior = [{"question_text": active_question, "answer_text": None, "answered_at": None}] if prior_verdict else []
    plan = ask(source="r1.answer1", quote=quote, ask="うまくできなかった理由")
    body = "会議がうまくできなかった理由は何ですか？"
    reading = {"verdict": "reject", "reason": "already_answered", "source": plan["source"],
               "evidence": quote, **evidence_override}
    premise = {"verdict": "accept", "focus": "REASON", "condition": "", "premise_supported": True,
               "requested": "会議がうまくできなかった理由", **premise_override}
    current_asks = "会議がうまくいかなかった理由"
    comparison = {"previous_asks": "次回の会議の準備" if prior_verdict == "distinct" else current_asks,
                  "current_asks": current_asks, "verdict": prior_verdict}
    result, calls = run(material(*records, prior=prior), plan, body, reading=reading,
                        extraction=extraction, premise=premise, comparison=comparison)

    assert len(calls) == steps
    assert (result.disposition == "selected") is selected
    assert all(previous not in json.dumps(payload, ensure_ascii=False) for _, payload in calls)
    if steps >= 4:
        assert calls[3][0] == _PRIOR_ANSWER_EVIDENCE_MESSAGE + _ANSWER_REASON_EVIDENCE_GUIDANCE
        assert calls[3][1]["question"] == body
        assert calls[3][1]["texts"]["r1.answer1"] == quote
    if steps >= 5:
        assert calls[4][0] == _PRIOR_ANSWER_PREMISE_MESSAGE + _ANSWER_REASON_PREMISE_GUIDANCE
        assert calls[4][1]["citation"] == quote
    if steps == 6:
        assert calls[5] == (_PRIOR_ANSWER_PAIR_MESSAGE, {"previous": active_question, "current": body})
    if selected:
        assert result.candidate.receipt["source_id"] == ANSWER_ID
        assert result.candidate.receipt["field"] == "answer"


@pytest.mark.parametrize(("last_id", "last_verdict", "expected"), [
    (3, "distinct", True), (2, "distinct", False), (3, "repeat", False), (3, "unclear", False),
])
def test_prior_question_retry_checks_all_questions_and_skips_in_one_call(last_id, last_verdict, expected):
    earlier = "どんなときに、本音を話しやすいですか？"
    open_question = "相手に相談しようと思ったのはなぜですか？"
    skipped = "相手のどんな反応だと安心して話せますか？"
    current = "本音を言いやすい相手の反応は、どんなものですか？"
    prepared = {"previous_questions": [{"question": earlier, "answer_source": "a1"}],
                "open_emlis_questions": [{"question": open_question, "sources": ["r1.thought"]}],
                "skipped_emlis_questions": [{"question": skipped, "sources": ["r1.thought"]}],
                "sources": {"a1": {"text": "本人の回答"}}}
    calls = []

    async def generate(system, body):
        calls.append((system, body))
        comparisons = [dict(id=i, previous_asks="以前の問いが求める別の内容",
                            current_asks="話しやすくなる相手の反応", verdict="distinct") for i in (1, 2)]
        comparisons.append(dict(id=last_id, previous_asks="安心して話せる条件",
                                current_asks="本音を言いやすい相手の反応", verdict=last_verdict))
        return json.dumps({"comparisons": comparisons}, ensure_ascii=False)

    assert asyncio.run(deep_insight_question._compare_prior_questions(current, prepared, generate)) is expected
    assert calls == [(_PRIOR_ANSWER_HISTORY_MESSAGE, {"current": current,
        "previous": [{"id": 1, "question": earlier}, {"id": 2, "question": open_question},
                     {"id": 3, "question": skipped}]})]


def select_theme_angle(scene, angle):
    return lambda values: next(value for value in values if value[0] in (scene, angle))


def theme_pair_result(verdict="distinct"):
    earlier = "以前の選択を決めた基準"
    return {"previous_answer": earlier,
            "question_answer": "今回の選択で最初に取る行動" if verdict == "distinct" else earlier,
            "verdict": verdict}


def theme_run(theme, question, *, questions=(), reading=None, comparison=None, extra=None,
              scene=None, target=None, repair=None, rereading=None, raw_write=False,
              choose_theme=lambda values: values[0]):
    original = {"questions": questions, **(extra or {})}
    prepared, sources = prepare_question_material(
        original, lane="theme", theme=theme, choose_theme=choose_theme,
    )
    calls = []

    async def generate(system, payload):
        calls.append((system, payload))
        if system == _THEME_PLAN_SYSTEM_MESSAGE:
            return json.dumps({"scene": scene, "target": target}, ensure_ascii=False)
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            return question if raw_write else json.dumps({"question": question}, ensure_ascii=False)
        if system.startswith((_THEME_REPAIR_SYSTEM_MESSAGE, _THEME_FORM_REPAIR_SYSTEM_MESSAGE)):
            return json.dumps({"question": repair or question}, ensure_ascii=False)
        if system.startswith(_THEME_READ_RETRY_SYSTEM_MESSAGE) and rereading is not None:
            return json.dumps(rereading, ensure_ascii=False)
        if system == _THEME_COMPARE_SYSTEM_MESSAGE:
            return json.dumps(comparison if comparison is not None else {"verdict": "distinct"})
        return json.dumps(reading if reading is not None
                          else {"verdict": "accept"})

    result = asyncio.run(generate_question(prepared, sources, material=original, generate=generate))
    return result, calls


def test_theme_needs_no_history_but_an_unrelated_meal_is_rejected():
    theme = "人間関係"
    question = "最初にどんな話題を出しますか？"
    result, calls = theme_run(theme, question)
    assert result.disposition == "selected"
    assert result.candidate.receipt["source_id"] is None
    assert result.candidate.text == f"初対面の人と話すとき、{question}"
    assert [system for system, _ in calls] == [_THEME_WRITE_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE]
    result, calls = theme_run(theme, "朝ごはんに何を食べたいですか？")
    assert result.disposition == "rejected" and len(calls) == 2


@pytest.mark.parametrize("raw", [
    "最初にどんな話題を出しますか？",
    "「最初にどんな話題を出しますか？」",
    "{'question': '最初にどんな話題を出しますか？'}",
])
def test_theme_reads_single_question_wrappers_but_still_checks_the_display(raw):
    selected, calls = theme_run("人間関係", raw, raw_write=True)
    assert selected.candidate.text == "初対面の人と話すとき、最初にどんな話題を出しますか？"
    assert calls[1][0] == _THEME_READ_SYSTEM_MESSAGE

    rejected, _ = theme_run("人間関係", raw, raw_write=True, reading={"verdict": "reject", "reason": "angle"})
    assert rejected.disposition == "rejected"


def test_theme_provider_sees_only_selected_direction_and_previous_question_wording():
    theme = "人間関係"
    previous = "人と距離を縮めたいと思うのはどんな場面ですか？"
    result, calls = theme_run(theme, "最初にどんな話題を出しますか？",
        questions=[{"question_key": "prior", "question_text": previous,
                    "answer_text": "回答は渡さない", "answered_at": STAMP}],
        extra={"records": [source("本人記録は渡さない")], "map": {"summary": "マップは渡さない"}})
    assert result.disposition == "selected"
    writer, reader, comparer = [payload for _, payload in calls]
    direction = {"target": "最初のひと言", "angle": "話し始めるために最初にすること"}
    assert writer == {**direction, "scene": "初対面の人と話すとき",
                      "form": "最初にどんなひと言をかけますか？"}
    assert reader == {
        **direction, "theme": theme, "scene": "初対面の人と話すとき",
        "body": "最初にどんな話題を出しますか？", "answer_kind": "first_action",
    }
    assert comparer == {
        **direction, "theme": theme, "scene": reader["scene"],
        "question": result.candidate.text, "history": [{"id": 1, "question": previous}],
    }
    assert calls[1][0] == _THEME_READ_SYSTEM_MESSAGE
    assert calls[2][0] == _THEME_COMPARE_SYSTEM_MESSAGE


@pytest.mark.parametrize("reason", ["surface", "angle", "premise"])
def test_theme_reader_must_accept_scene_and_angle(reason):
    reading = {"verdict": "reject", "reason": reason}
    result, calls = theme_run("人間関係", "最初にどんな話題を出しますか？",
                              reading=reading)
    assert result.disposition == "rejected"
    assert len(calls) == 4
    if reason == "surface":
        assert calls[2][0] == _THEME_FORM_REPAIR_SYSTEM_MESSAGE
        assert set(calls[2][1]) == {"form", "scene"}
    else:
        assert calls[2][1]["reason"] == reason


@pytest.mark.parametrize("corrected_read", [None, {"verdict": "accept"}])
def test_theme_retries_only_the_reader_when_it_echoes_the_scene_and_body(corrected_read):
    draft = "一度伝え方を決めた後、どんなときにもう一方の方法に切り替えますか？"
    result, calls = theme_run(
        "人間関係", draft, choose_theme=select_theme_angle("contact_channel", "change"),
        reading={"scene": "大切な話をメッセージにするか直接伝えるか迷ったとき", "body": draft},
        rereading=corrected_read,
    )
    assert [system for system, _ in calls] == [
        _THEME_WRITE_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE, _THEME_READ_RETRY_SYSTEM_MESSAGE,
    ]
    assert calls[1][1] == calls[2][1]
    if corrected_read is None:
        assert result.disposition == "rejected" and result.candidate is None
    else:
        assert result.candidate.text == f"{calls[1][1]['scene']}、{draft}"


def test_theme_replaces_two_independent_answers_with_one_before_the_reader():
    draft = "本格的に切り替える前に、どの程度の範囲で別の方法を試し、その結果をどう判断しますか？"
    revised = "本格的に切り替える前に、どこまで別の方法を試しますか？"
    selected, calls = theme_run(
        "仕事・学び", draft, repair=revised, choose_theme=select_theme_angle("experiment", "boundary"),
    )
    assert calls[1][0] == _THEME_FORM_REPAIR_SYSTEM_MESSAGE
    assert set(calls[1][1]) == {"form", "scene"}
    assert calls[2][1]["body"] == revised
    assert selected.candidate.text.endswith(revised)


@pytest.mark.parametrize(("theme", "scene", "angle", "draft", "revised"), [
    ("人間関係", "contact_channel", "priority",
     "どちらの伝え方を選び、いつ伝えますか？",
     "どんなことを決め手に、伝え方を選びますか？"),
    ("日々の過ごし方", "rest_day", "boundary",
     "用事を何件入れ、その予定をいつ見直しますか？",
     "休める時間を残すには、用事を何件くらいまで入れますか？"),
    ("人間関係", "contact_channel", "priority",
     "どちらの伝え方を選んで、いつ相手に伝えますか？",
     "どんなことを決め手に、伝え方を選びますか？"),
    ("日々の過ごし方", "rest_day", "boundary",
     "用事を何件入れて、休む時間はいつ確保しますか？",
     "休める時間を残すには、用事を何件くらいまで入れますか？"),
    ("自分の価値観", "money", "priority",
     "どの使い道を優先して、いくらまで使いますか？",
     "どの使い道を優先するか、何を目安に決めますか？"),
    ("仕事・学び", "feedback", "priority",
     "どこを先に直すか、その理由も教えていただけますか？",
     "先に直す箇所は、何を手がかりに選びますか？"),
    ("人間関係", "contact_channel", "priority",
     "どんな言葉で話を切り出し、何を相手に伝えますか？",
     "最初に伝えることは、何を目安に決めますか？"),
    ("人間関係", "contact_channel", "priority",
     "どう切り出して、相手の反応をいつ確かめますか？",
     "話を切り出す時機は、何を目安に決めますか？"),
    ("人間関係", "contact_channel", "priority",
     "誰に相談して、何を聞きますか？",
     "相談相手を選ぶとき、何を重視しますか？"),
    ("人間関係", "asking_help", "priority",
     "誰に、いつ相談しますか？",
     "人に相談するかどうかは、何を目安に決めますか？"),
    ("自分の価値観", "money", "priority",
     "何をどこで買いますか？",
     "買うものの優先順位は、何を目安に決めますか？"),
    ("人間関係", "contact_channel", "priority",
     "誰に最初に知らせるかと、何時までに知らせるかを教えてもらえますか？",
     "最初に知らせる相手は、何を基準に選びますか？"),
    ("仕事・学び", "feedback", "priority",
     "どこを書き直すか、何を参考にするかを聞かせていただけますか？",
     "先に書き直す箇所は、何を手がかりに選びますか？"),
    ("人間関係", "contact_channel", "priority",
     "誰にどの方法で伝えますか？",
     "伝え方を決めるとき、何を重視しますか？"),
    ("人間関係", "contact_channel", "priority",
     "誰にどんな方法で伝えますか？",
     "伝え方の決め手は何ですか？"),
    ("人間関係", "contact_channel", "priority",
     "どのような手段で、誰に伝えますか？",
     "伝え方の決め手は何ですか？"),
    ("人間関係", "contact_channel", "priority",
     "いつ、どの手段で伝えますか？",
     "伝え方を決めるとき、何を重視しますか？"),
    ("人間関係", "contact_channel", "priority",
     "いつまでに、どの手段で伝えますか？",
     "伝え方を決めるとき、何を重視しますか？"),
    ("人間関係", "asking_help", "priority",
     "誰に対して、いつ助けを求めますか？",
     "人に相談するかどうかは、何を目安に決めますか？"),
])
def test_theme_repairs_two_independent_answers_under_one_question_mark(theme, scene, angle, draft, revised):
    selected, calls = theme_run(theme, draft, repair=revised, choose_theme=select_theme_angle(scene, angle))
    assert calls[1][0] == _THEME_FORM_REPAIR_SYSTEM_MESSAGE
    assert calls[2][1]["body"] == revised
    assert selected.candidate.text.endswith(revised)


@pytest.mark.parametrize(("theme", "scene", "angle", "draft", "revised"), [
    ("人間関係", "contact_channel", "priority",
     "相手の状況の何を確かめ、誰に最初に伝えますか？",
     "伝え方を決めるとき、相手の状況のどんな点を重視しますか？"),
    ("自分の価値観", "money", "priority",
     "何を見直し、どの使い道を先に選びますか？",
     "どの使い道を優先するか、何を目安に決めますか？"),
    ("仕事・学び", "transfer", "cue",
     "作業のどの条件を確認し、何から試しますか？",
     "実際の作業のどんな条件を学んだ手順と照らし合わせますか？"),
    ("日々の過ごし方", "rest_day", "boundary",
     "用事をどこまで進め、いつ休みますか？",
     "休める時間を残すには、用事を何件くらいまで入れますか？"),
    ("これからのこと", "first_step", "cue",
     "今の状況の何を見直し、何から始めますか？",
     "最初の一歩を決める前に、今の状況のどんな点を確かめますか？"),
])
def test_theme_repairs_two_answers_about_checking_and_acting(theme, scene, angle, draft, revised):
    selected, calls = theme_run(theme, draft, repair=revised, choose_theme=select_theme_angle(scene, angle))
    assert len(calls) == 3
    assert calls[2][0].startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert calls[2][1]["body"] == revised
    assert selected.candidate.text.endswith(revised)
    assert selected.candidate.question_key == _theme_position_key(theme, scene, angle)


@pytest.mark.parametrize("body", [
    "どちらの方法で伝えるか、何を目安に決めますか？",
    "どちらの方法で伝えるかを考え、何を目安に決めますか？",
    "どちらの方法で伝えるかを考えて、何を目安に決めますか？",
    "どう伝えるかを考え、何を基準にしますか？",
    "誰かに声をかけて、何を確かめますか？",
    "何を伝えるか相談して、何を判断の手がかりにしますか？",
    "どうしても気になることだけを伝えて、いつ相手の反応を確かめますか？",
    "誰にいつ相談するかを決めるとき、何を重視しますか？",
    "誰といつも話しているかを思い浮かべて、最初に何を伝えますか？",
    "誰に伝えるかと、いつ伝えるかを決めるときの基準を教えてもらえますか？",
    "いつ伝えるか、誰に伝えるかを決める共通の基準を教えてもらえますか？",
    "誰に伝えるか、相談してもよいかを教えてもらえますか？",
    "誰にどの方法で伝えるかを決めるとき、何を重視しますか？",
    "誰にどんな方法で伝えるかを決めるとき、何を重視しますか？",
    "誰にどうやって伝えるかを決めるとき、何を重視しますか？",
    "どうやって伝えたらよいか、何を基準に考えますか？",
    "大切な話は、どの方法で伝えますか？",
    "大切な話は、どんな方法で伝えますか？",
    "いつまでに伝えるかを決めるとき、何を重視しますか？",
    "いつ話を切り出すかを考え、何を目安に決めますか？",
    "どこで相談するかを考え、何を目安に決めますか？",
    "いつまでに届くか確かめて、相手に何を伝えますか？",
    "どの条件が当てはまるか確認して、何から試しますか？",
    "どこまで進められるかを見直し、いつ休みますか？",
])
def test_theme_keeps_one_answer_when_the_first_clause_sets_up_the_question(body):
    selected, calls = theme_run("人間関係", body, choose_theme=select_theme_angle("contact_channel", "priority"))
    assert len(calls) == 2
    assert calls[1][1]["body"] == body
    assert selected.candidate.text.endswith(body)


def test_theme_keeps_the_single_criterion_for_choosing_which_feedback_to_address_first():
    body = "どこを先に直すか、何を基準に決めますか？"
    selected, calls = theme_run("仕事・学び", body, choose_theme=select_theme_angle("feedback", "priority"))
    assert len(calls) == 2
    assert calls[1][1]["body"] == body
    assert selected.candidate.text.endswith(body)


@pytest.mark.parametrize("quantity", ["何件か", "いくつか"])
def test_theme_keeps_a_single_question_after_an_unspecified_quantity(quantity):
    body = f"用事を{quantity}入れて、いつ休む時間を取りますか？"
    selected, calls = theme_run("日々の過ごし方", body, choose_theme=select_theme_angle("rest_day", "boundary"))
    assert len(calls) == 2
    assert calls[1][1]["body"] == body
    assert selected.candidate.text.endswith(body)


@pytest.mark.parametrize(("scene_id", "angle_id", "scene", "body"), [
    ("money", "priority", "使いたいことがいくつかあり、予算が限られているとき",
     "どの使い道を優先するか、何を目安に決めますか？"),
    ("unpopular_choice", "outcome", "少数派の意見を伝えても結論が変わらなかったとしたら",
     "そのあと、どんなことがあれば、意見を伝えてよかったと思いますか？"),
])
def test_values_theme_puts_the_condition_in_the_displayed_scene(scene_id, angle_id, scene, body):
    result, calls = theme_run("自分の価値観", body, choose_theme=select_theme_angle(scene_id, angle_id))

    assert len(calls) == 2
    (_, writer), (reader_system, reader) = calls
    assert writer["scene"] == reader["scene"] == scene
    assert writer["form"] == reader["form"] == reader["body"] == body
    assert reader_system.startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert result.candidate.text == f"{scene}、{body}"


@pytest.mark.parametrize(("scene", "angle", "body"), [
    ("error", "cue", "直し方を決める前に、誤りがほかの箇所にも影響したかどうか、何を確かめますか？"),
    ("routine", "outcome", "作業中のどんな変化から、選んだ始め方が自分に合っていたと感じますか？"),
    ("feedback", "change", "指摘のどんな内容が、今の作業手順を変えるきっかけになりますか？"),
    ("finish", "cue", "同じやり方を次にも使えそうか判断する前に、終えた作業について何を確かめますか？"),
])
def test_work_theme_gives_the_writer_and_independent_reader_the_same_reviewed_example(scene, angle, body):
    result, calls = theme_run("仕事・学び", body, choose_theme=select_theme_angle(scene, angle))
    (writer_system, writer), (reader_system, reader) = calls
    assert writer_system.startswith(_THEME_WRITE_SYSTEM_MESSAGE) and "今回はformを校正" in writer_system
    assert reader_system.startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert writer["form"] == reader["form"] == reader["body"] == body
    assert reader["answer_kind"] == angle
    assert result.candidate.text == f"{reader['scene']}、{body}"


def test_work_theme_distinguishes_reversibility_from_comparison_items():
    theme = "仕事・学び"
    previous = "仕事や勉強で新しいやり方を試す前に、慣れたやり方と何を比べておきますか？"
    history = [{"question_key": _theme_position_key(theme, "new_method", "cue"), "question_text": previous}]
    body = "切り替えたあとで元の手順に戻せるか、事前に何を確かめますか？"
    result, calls = theme_run(theme, body, questions=history, choose_theme=select_theme_angle("experiment", "cue"))
    (_, writer), (_, reader), (comparison_system, comparison) = calls
    assert writer["angle"] == reader["angle"] == comparison["angle"]
    assert writer["angle"] == "別の方法に切り替えても元の手順に戻せるか、事前に確認する作業条件"
    assert writer["form"] == reader["form"] == reader["body"] == body
    assert result.candidate.text == comparison["question"] == f"{reader['scene']}、{body}"
    assert comparison_system == _THEME_COMPARE_SYSTEM_MESSAGE
    assert comparison["history"] == [{"id": 1, "question": previous}]


@pytest.mark.parametrize("reading", [{"verdict": "accept"}, {"verdict": "reject", "reason": "angle"}])
def test_work_theme_recovers_the_comparison_item_omitted_by_the_writer(reading):
    raw = '{"question":"慣れたやり方と比べておきますか？"}\n'
    result, calls = theme_run(
        "仕事・学び", raw, raw_write=True, reading=reading,
        choose_theme=select_theme_angle("new_method", "cue"),
    )
    body = "慣れたやり方と何を比べておきますか？"
    assert "今回はformを校正" in calls[0][0] and calls[0][1]["form"] == body
    assert calls[1][0].startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert calls[1][1]["body"] == body
    assert calls[1][1]["answer_kind"] == "cue"
    if reading["verdict"] == "accept":
        assert len(calls) == 2
        assert result.candidate.text == "仕事や勉強で新しいやり方を試す前に、" + body
    else:
        assert result.candidate is None


def test_theme_repairs_the_observed_awkward_exercise_outcome_after_independent_review():
    theme = "日々の過ごし方"
    scene = "体を動かそうと思って日常の予定に組み込むとき"
    draft = "選んだ入れ方が日常に合っていたと続けてみて分かる変化は何ですか？"
    revised = "しばらく続けてみて、どんな変化があると、日常に無理なく取り入れられたと感じますか？"
    original = {"questions": []}
    prepared, sources = prepare_question_material(
        original, lane="theme", theme=theme, choose_theme=select_theme_angle("move", "outcome"),
    )
    calls = []
    responses = iter([
        f"「{scene}、{draft}」",
        '{"verdict":"reject","reason":"surface"}',
        json.dumps({"question": revised}, ensure_ascii=False),
        '{"verdict":"accept"}',
    ])

    async def generate(system, payload):
        calls.append((system, payload))
        return next(responses)

    result = asyncio.run(generate_question(prepared, sources, material=original, generate=generate))

    assert len(calls) == 4
    assert calls[0][1]["form"] == calls[2][1]["form"] == revised
    assert calls[1][0].startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert calls[1][1]["body"] == draft
    assert calls[3][0].startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert calls[3][1]["body"] == revised
    assert result.candidate.text == f"{scene}、{revised}"


@pytest.mark.parametrize(("theme", "scene_id", "angle_id", "scene", "received", "revised"), [
    ("人間関係", "personal_topic", "outcome", "個人的なことを誰かに話そうか迷ったとき",
     "話したとしたら、相手がどんな反応をしたときに打ち明けてよかったと思いますか？",
     "相手のどんな反応なら、打ち明けてよかったと思えますか？"),
    ("これからのこと", "new_role", "cue", "今後どんな役割を引き受けてみたいか考えるとき",
     "役割を引き受ける前に、どんな事実を確認しておきますか？",
     "実際に担うか決める前に、任される内容や条件のうち何を確かめますか？"),
    ("これからのこと", "new_role", "cue", "今後どんな役割を引き受けてみたいか考えるとき",
     "実際に担うか決める前に、どんな事実を確認しておきますか？",
     "実際に担うか決める前に、任される内容や条件のうち何を確かめますか？"),
])
def test_theme_replays_redundant_production_question_through_the_independent_reader(
        theme, scene_id, angle_id, scene, received, revised):
    result, calls = theme_run(theme, f"{scene}、{received}", choose_theme=select_theme_angle(scene_id, angle_id))

    (writer_system, writer), (reader_system, reader) = calls
    assert writer_system.startswith(_THEME_WRITE_SYSTEM_MESSAGE)
    assert reader_system.startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert writer["form"] == reader["form"] == reader["body"] == revised
    assert writer["scene"] == reader["scene"] == scene
    assert reader["answer_kind"] == angle_id
    assert result.disposition == "selected"
    assert result.candidate.text == f"{scene}、{revised}"
    assert result.candidate.question_key == _theme_position_key(theme, scene_id, angle_id)
    assert result.candidate.text.count("？") == 1


@pytest.mark.parametrize(("theme", "scene_id", "angle", "draft", "body"), [
    ("人間関係", "thanks", "boundary", "品物にどのくらいまでなら無理なくお金を使えますか？",
     "いくらまでなら無理なく使えますか？"),
    ("日々の過ごし方", "short_day", "priority", "やりたいことが重なったら、残すものを何を目安に選びますか？",
     "やりたいことが重なったら、残すものは何を目安に選びますか？"),
    ("日々の過ごし方", "meal", "priority", "短時間で作れそうな料理から、その日の献立を何を目安に選びますか？",
     "何を基準に献立を決めますか？"),
    ("日々の過ごし方", "move", "priority", "空いている時間帯が複数あるとしたら、自分が動きやすい時間を何を手がかりに選びますか？",
     "空いている時間帯がいくつかあれば、何を基準に選びますか？"),
])
def test_theme_edits_awkward_catalog_bodies_before_reading(theme, scene_id, angle, draft, body):
    result, calls = theme_run(theme, draft, choose_theme=select_theme_angle(scene_id, angle))
    (_, writer), (reader_system, reader) = calls
    assert reader_system.startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert writer["form"] == reader["body"] == body
    assert result.candidate.text == f"{reader['scene']}、{body}"
    assert result.candidate.question_key == _theme_position_key(theme, scene_id, angle)


@pytest.mark.parametrize(("theme", "scene_id", "angle", "scene", "body"), [
    ("仕事・学び", "sources", "change", "同じ課題について、異なる手順を勧める二つの資料を見つけたとき",
     "片方の手順で進めてみて、どんなことが起きたらもう片方に切り替えますか？"),
    ("これからのこと", "route_change", "first_action", "目標に向けた今の進め方を変えようか迷ったとき",
     "別の進め方を少し試すなら、最初にどんなことをしますか？"),
])
def test_theme_clarifies_scene_without_changing_the_position(theme, scene_id, angle, scene, body):
    result, calls = theme_run(theme, body, choose_theme=select_theme_angle(scene_id, angle))
    (_, writer), (_, reader) = calls
    assert writer["scene"] == reader["scene"] == scene
    assert writer["form"] == reader["body"] == body
    assert result.candidate.text == f"{scene}、{body}"
    assert result.candidate.question_key == _theme_position_key(theme, scene_id, angle)


def test_theme_does_not_erase_a_condition_from_a_similar_question():
    body = "役割を引き受ける前に、ほかに担当する人がいないとしたら、どんな事実を確認しておきますか？"
    result, calls = theme_run("これからのこと", body, choose_theme=select_theme_angle("new_role", "cue"))

    assert len(calls) == 2
    assert calls[1][1]["body"] == body
    assert result.candidate.text == f"{calls[1][1]['scene']}、{body}"


def test_theme_preserves_an_unmade_choice_in_the_independent_review():
    result, calls = theme_run(
        "仕事・学び", "新しいやり方に切り替えるために、まず何をしますか？",
        reading={"verdict": "reject", "reason": "premise"},
        choose_theme=select_theme_angle("experiment", "first_action"),
    )
    writer, reader, repair, _ = [payload for _, payload in calls]
    assert result.disposition == "rejected"
    assert writer["premise"] == reader["premise"] == repair["premise"]
    assert "二つの方法を試し比べ始める段階" in reader["premise"]
    assert "form" not in reader and "draft" not in repair
    assert "どの選択が未確定か" in calls[0][0] and "どの選択が未確定か" in calls[2][0]
    assert calls[1][0].startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert calls[1][0] != _THEME_READ_SYSTEM_MESSAGE


def test_theme_distinguishes_two_ordering_questions_by_their_answer_targets():
    theme = "これからのこと"
    history = [{
        "question_key": _theme_position_key(theme, "several_goals", "priority"),
        "question_text": "始めてみたいことがいくつかあるとき、どれから始めるか何を基準に決めますか？",
    }]
    result, calls = theme_run(
        theme, "新しい生活にも残す習慣は、何を基準に選びますか？",
        questions=history, choose_theme=select_theme_angle("change_habits", "priority"),
    )
    assert result.disposition == "selected"
    assert calls[-1][0] == _THEME_COMPARE_SYSTEM_MESSAGE
    assert calls[-1][1]["target"] == "暮らしを変えても残しておきたい習慣"
    assert calls[-1][1]["history"] == [{"id": 1, "question": history[0]["question_text"]}]


@pytest.mark.parametrize("recent_count", [0, 30])
def test_theme_uses_reviewed_distinction_for_recent_and_archived_displays(recent_count):
    theme = "自分の価値観"
    previous, _ = theme_run(theme, THEME_VERIFIED_BODIES[(theme, "ownership", "boundary")][-1],
                            choose_theme=select_theme_angle("ownership", "boundary"))
    old = {"question_key": previous.candidate.question_key, "text_key": previous.candidate.text_key}
    if not recent_count:
        old["question_text"] = previous.candidate.text
    recent = [{"question_key": f"recent-{i}", "question_text": f"{i}回目は何を選びますか？"}
              for i in range(recent_count)]
    body = THEME_VERIFIED_BODIES[(theme, "risk", "boundary")][0]
    result, calls = theme_run(theme, body, questions=recent + [old],
                              choose_theme=select_theme_angle("risk", "boundary"))
    assert result.disposition == "selected"
    assert calls[0][1]["form"] == body
    assert calls[1][1]["body"] == body
    assert calls[1][1]["answer_kind"] == "boundary"
    assert "form" not in calls[1][1]
    if recent_count:
        assert calls[2][0] == _THEME_COMPARE_SYSTEM_MESSAGE
        assert calls[2][1]["history"] == [{"id": i + 1, "question": row["question_text"]}
                                         for i, row in enumerate(recent)]
    else:
        assert len(calls) == 2


@pytest.mark.parametrize("changed", ["prior_key", "prior_wording", "current_wording"])
def test_theme_still_compares_displays_outside_reviewed_distinction(changed):
    theme = "自分の価値観"
    previous, _ = theme_run(theme, THEME_VERIFIED_BODIES[(theme, "ownership", "boundary")][0],
                            choose_theme=select_theme_angle("ownership", "boundary"))
    old = {"question_key": previous.candidate.question_key, "text_key": previous.candidate.text_key,
           "question_text": previous.candidate.text}
    body = THEME_VERIFIED_BODIES[(theme, "risk", "boundary")][0]
    if changed == "prior_key":
        old["text_key"] = "unknown"
    elif changed == "prior_wording":
        old["question_text"] = "うまくいかない場合に、どの程度の負担を引き受けますか？"
    else:
        body = "失敗したときは、どの範囲まで損を受け入れられますか？"
    result, calls = theme_run(theme, body, questions=[old], comparison={"verdict": "repeat", "id": 1},
                              choose_theme=select_theme_angle("risk", "boundary"))
    assert result.disposition == "rejected"
    assert calls[2][0] == _THEME_COMPARE_SYSTEM_MESSAGE
    assert calls[2][1]["history"][0]["question"] == old["question_text"]
    assert calls[3][0] == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE


@pytest.mark.parametrize(("theme", "previous_position", "current_position"), [
    ("自分の価値観", ("unpopular_choice", "change"), ("unpopular_choice", "priority")),
    ("仕事・学び", ("new_method", "cue"), ("experiment", "priority")),
    ("仕事・学び", ("teach", "cue"), ("teach", "first_action")),
])
def test_theme_clears_only_the_reviewed_different_answer_in_captured_history(theme, previous_position, current_position):
    previous_body = THEME_VERIFIED_BODIES[(theme, *previous_position)][0]
    previous, _ = theme_run(theme, previous_body, choose_theme=select_theme_angle(*previous_position))
    old = {"question_key": previous.candidate.question_key, "text_key": previous.candidate.text_key,
           "question_text": previous.candidate.text}
    other = {"question_key": "another-position", "question_text": "どのくらい時間がかかりましたか？"}
    visited = [
        {"question_key": _theme_position_key(theme, scene, next(iter(angles)))}
        for scene, angles in THEME_SCENE_ANGLE_TARGETS[theme].items() if scene != current_position[0]
    ]
    current_body = THEME_VERIFIED_BODIES[(theme, *current_position)][-1]
    selected, calls = theme_run(theme, current_body, questions=[old, other, *visited],
                                choose_theme=select_theme_angle(*current_position))
    assert selected.disposition == "selected"
    assert calls[-1][0] == _THEME_COMPARE_SYSTEM_MESSAGE
    histories = [row for system, payload in calls if system == _THEME_COMPARE_SYSTEM_MESSAGE
                 for row in payload["history"]]
    assert [row.get("question") for row in histories if "question" in row] == [other["question_text"]]

    mismatched = {**old, "question_text": selected.candidate.text}
    rejected, calls = theme_run(theme, current_body, questions=[mismatched, *visited],
                                choose_theme=select_theme_angle(*current_position))
    assert rejected.disposition == "rejected"
    assert not any(system == _THEME_COMPARE_SYSTEM_MESSAGE for system, _ in calls)


@pytest.mark.parametrize(("issued_scene", "next_scene"), [
    ("new_method", "experiment"), ("experiment", "new_method"),
])
@pytest.mark.parametrize("same_answer", ["outcome", "boundary"])
def test_theme_avoids_an_equivalent_trial_question_in_another_scene(issued_scene, next_scene, same_answer):
    theme = "仕事・学び"
    key = _theme_position_key(theme, issued_scene, same_answer)

    def choose(options):
        if len(options[0]) == 4:
            return next(option for option in options if option[0] == next_scene)
        assert same_answer not in {angle for angle, _ in options}
        return options[0]

    prepared, _ = prepare_question_material(
        {"questions": [{"question_key": key}]}, lane="theme", theme=theme, choose_theme=choose,
    )
    assert prepared["question_key"] != _theme_position_key(theme, next_scene, same_answer)


@pytest.mark.parametrize(("issued", "equivalent"), [("change", "boundary"), ("boundary", "change")])
def test_theme_avoids_asking_twice_when_to_stop_researching_alone(issued, equivalent):
    theme = "仕事・学び"
    recent = [{"question_key": f"recent-{i}"} for i in range(30)]
    old = {"question_key": _theme_position_key(theme, "stuck", issued)}

    def choose(options):
        if len(options[0]) == 4:
            # Every scene has one issued slot, so we can revisit this one.
            return next(option for option in options if option[0] == "stuck")
        assert equivalent not in {angle for angle, _ in options}
        return options[0]

    other_scenes = [{"question_key": _theme_position_key(theme, scene, "first_action")}
                    for scene in THEME_SCENES[theme] if scene != "stuck"]
    prepared, _ = prepare_question_material(
        {"questions": recent + [old] + other_scenes}, lane="theme", theme=theme, choose_theme=choose,
    )
    assert prepared["question_key"] != _theme_position_key(theme, "stuck", equivalent)


def test_theme_checks_cited_wording_then_rechecks_the_rest_of_the_history():
    question = {"question": "守りたい約束と目の前の都合がぶつかったとき、どこまで負担を引き受けますか？"}
    earlier = {"id": 1, "question": "人に勧められたことを試すとき、どこまで負担を引き受けますか？"}
    other = {"id": 2, "question": "自分のルールを見直そうと決めるのはどんなときですか？"}
    responses = iter([{"verdict": "repeat", "id": 1}, theme_pair_result(), {"verdict": "distinct"}])
    calls = []

    async def generate(system, payload):
        calls.append((system, payload))
        return json.dumps(next(responses))

    assert asyncio.run(_theme_has_new_answer(question, [earlier, other], generate))
    assert calls == [
        (_THEME_COMPARE_SYSTEM_MESSAGE, {**question, "history": [earlier, other]}),
        (_THEME_COMPARE_PAIR_SYSTEM_MESSAGE, {**question, "previous": earlier["question"]}),
        (_THEME_COMPARE_SYSTEM_MESSAGE, {**question, "history": [other]}),
    ]
    assert list(calls[1][1]) == ["previous", "question"]


@pytest.mark.parametrize(("previous_body", "repeats"), [
    ("ほかの予定と両立するには、どの程度の時間まで使えそうですか？", True),
    ("ほかの予定と両立するには、どれくらいの時間まで使えそうですか？", True),
    ("ほかの予定を動かせるなら、どの程度の時間まで使えそうですか？", False),
    ("ほかの予定と両立するには、どの程度の費用まで使えそうですか？", False),
    ("ほかの予定と両立するには、「どの程度」の時間まで使えそうですか？", False),
])
def test_theme_rejects_only_a_degree_wording_change_in_an_issued_question(previous_body, repeats):
    theme = "これからのこと"
    body = "ほかの予定と両立するには、どのくらいの時間まで使えそうですか？"
    choose = select_theme_angle("time_budget", "boundary")
    selected, _ = theme_run(theme, body, choose_theme=choose)
    previous_text = selected.candidate.text.removesuffix(body) + previous_body
    previous = {
        "question_key": _theme_position_key(theme, "generated:以前の場面", "boundary"),
        "text_key": deep_insight_question._text_key(deep_insight_question._normal(previous_text)),
        "question_text": previous_text,
    }

    result, calls = theme_run(theme, body, questions=[previous], choose_theme=choose,
                              comparison={"verdict": "distinct"})

    if repeats:
        assert result.candidate is None and result.rejection_stage == "duplicate"
        assert len(calls) == 1
    else:
        assert result.candidate.text == selected.candidate.text
        assert calls[-1][0] == _THEME_COMPARE_SYSTEM_MESSAGE


@pytest.mark.parametrize(("previous_body", "repeats"), [
    ("自分の考えも話そうと思うのは、どういう時ですか？", True),
    ("自分の考えも話そうと思うのは、どのようなときですか？", True),
    ("自分の考えは控えようと思うのは、どういう時ですか？", False),
    ("相手が話し終えてから自分の考えも話そうと思うのは、どういう時ですか？", False),
    ("自分の考えも話そうと思うのは、「どういう時」だと尋ねられたときですか？", False),
])
def test_theme_rejects_only_a_when_wording_change_in_an_issued_question(previous_body, repeats):
    theme = "人間関係"
    body = "自分の考えも話そうと思うのは、どんなときですか？"
    choose = select_theme_angle("listening", "change")
    selected, _ = theme_run(theme, body, choose_theme=choose)
    previous_text = selected.candidate.text.removesuffix(body) + previous_body
    previous = {
        "question_key": _theme_position_key(theme, "generated:以前の場面", "change"),
        "text_key": deep_insight_question._text_key(deep_insight_question._normal(previous_text)),
        "question_text": previous_text,
    }

    result, calls = theme_run(theme, body, questions=[previous], choose_theme=choose,
                              comparison={"verdict": "distinct"})

    if repeats:
        assert result.candidate is None and result.rejection_stage == "duplicate"
        assert len(calls) == 1
    else:
        assert result.candidate.text == selected.candidate.text
        assert calls[-1][0] == _THEME_COMPARE_SYSTEM_MESSAGE


@pytest.mark.parametrize(("previous_body", "repeats"), [
    ("何を決め手にしますか？", True),
    ("何を基準に決めますか？", True),
    ("何を基準に選びますか？", True),
    ("何を基準にしますか？", True),
    ("何を目安に決めますか？", True),
    ("何を目安にしますか？", True),
    ("決め手は何ですか？", True),
    ("相手と会える日が少ないなら、何を基準に決めますか？", False),
    ("相手と会える日が少ないなら、何を基準に選びますか？", False),
    ("相手と会える日が少ないなら、何を基準にしますか？", False),
    ("相手と会える日が少ないなら、何を目安にしますか？", False),
    ("「何を決め手にしますか？」という言い方を使いますか？", False),
])
def test_theme_requires_matching_context_for_an_equivalent_criterion_ending(previous_body, repeats):
    theme = "人間関係"
    body = "何が決め手になりますか？"
    choose = select_theme_angle("contact_channel", "priority")
    selected, _ = theme_run(theme, body, choose_theme=choose)
    previous_text = selected.candidate.text.removesuffix(body) + previous_body
    previous = {
        "question_key": _theme_position_key(theme, "generated:以前の場面", "priority"),
        "text_key": deep_insight_question._text_key(deep_insight_question._normal(previous_text)),
        "question_text": previous_text,
    }

    result, calls = theme_run(theme, body, questions=[previous], choose_theme=choose,
                              comparison={"verdict": "distinct"})

    if repeats:
        assert result.candidate is None and result.rejection_stage == "duplicate"
        assert len(calls) == 1
    else:
        assert result.candidate.text == selected.candidate.text
        assert calls[-1][0] == _THEME_COMPARE_SYSTEM_MESSAGE


@pytest.mark.parametrize(("previous_body", "repeats"), [
    ("返事までどれくらい待つことになるか分からない場合、何を目安に決めますか？", True),
    ("返事までどれくらい待てるか分かっている場合、何を目安に決めますか？", False),
])
def test_theme_compares_two_equivalent_wordings_in_the_same_criterion_question(previous_body, repeats):
    theme = "人間関係"
    body = "返事までどのくらい待つことになるか分からない場合、何が決め手になりますか？"
    choose = select_theme_angle("contact_channel", "priority")
    selected, _ = theme_run(theme, body, choose_theme=choose)
    assert selected.candidate is not None
    previous_text = selected.candidate.text.removesuffix(body) + previous_body
    previous_key = deep_insight_question._text_key(deep_insight_question._normal(previous_text))
    previous = {
        "question_key": _theme_position_key(theme, "generated:以前の場面", "priority"),
        "text_key": previous_key,
        "question_text": previous_text,
    }

    result, _ = theme_run(theme, body, questions=[previous], choose_theme=choose,
                          comparison={"verdict": "distinct"})
    if repeats:
        assert result.candidate is None and result.rejection_stage == "duplicate"
    else:
        assert result.candidate.text == selected.candidate.text
    scope, other_theme_lookup_keys = deep_insight_question.theme_question_aliases(selected.candidate.text)
    prior_scope, _ = deep_insight_question.theme_question_aliases(previous_text)
    assert (previous_key in other_theme_lookup_keys) is repeats
    assert (prior_scope == scope) is repeats


@pytest.mark.parametrize("pair", [
    {"verdict": "distinct"},
    {**theme_pair_result(), "question_answer": " "},
    {**theme_pair_result(), "question_answer": "、。？"},
    {**theme_pair_result(), "verdict": "uncertain"},
])
def test_theme_does_not_recheck_a_malformed_pair_verdict(pair):
    question = {"question": "何を最初に試しますか？"}
    history = [{"id": 1, "question": "前に何を試しましたか？"}]
    responses = iter([{"verdict": "repeat", "id": 1}, pair])

    async def generate(system, payload):
        return json.dumps(next(responses))

    assert asyncio.run(_theme_has_new_answer(question, history, generate)) is None


@pytest.mark.parametrize("confirm_difference", [True, False])
def test_theme_rechecks_distinct_verdict_with_identical_answer_labels(confirm_difference):
    previous = "相手が話を聞いてほしそうなとき、相手が話しやすいように、まず何をしますか？"
    current = "相手が話を聞いてほしそうなとき、その場で、どれくらいの時間なら無理なく話を聴けますか？"
    other = {"id": 2, "question": "どんな相手なら話を聞きやすいですか？"}
    history = [{"id": 1, "question": previous}, other]
    label = "相手の話を聞く意欲や話しやすさの状況"
    evidence = {"verdict": "distinct", "previous_excerpt": "まず何をしますか",
                "question_excerpt": "どれくらいの時間なら無理なく話を聴けますか",
                "difference": "初めにする行動では、無理なく聞ける時間が分からない。"}
    responses = iter([
        {"verdict": "repeat", "id": 1},
        {"verdict": "distinct", "previous_answer": label, "question_answer": label + "。"},
        evidence if confirm_difference else {"verdict": "repeat"},
        {"verdict": "distinct"},
    ])
    calls = []

    async def generate(system, payload):
        calls.append((system, payload))
        return json.dumps(next(responses))

    result = asyncio.run(_theme_has_new_answer({"question": current}, history, generate))
    assert result is (True if confirm_difference else None)
    assert calls[2] == (_THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE, {"previous": previous, "question": current})
    if confirm_difference:
        assert calls[3] == (_THEME_COMPARE_SYSTEM_MESSAGE, {"question": current, "history": [other]})
    else:
        assert len(calls) == 3


def test_theme_shares_one_evidence_review_between_repeat_and_contradictory_verdicts():
    question = {"question": "いつごろ始めますか？"}
    history = [{"id": 1, "question": "何から始めますか？"}, {"id": 2, "question": "いつ始めますか？"}]
    same_answer = {**theme_pair_result("repeat"), "verdict": "distinct"}
    responses = iter([
        {"verdict": "repeat", "id": 1}, theme_pair_result("repeat"),
        {"verdict": "distinct", "previous_excerpt": "何から始めますか", "question_excerpt": "いつごろ始めますか",
         "difference": "最初の行動を答えても、始める予定の時期は分からない。"},
        {"verdict": "repeat", "id": 2}, same_answer,
    ])

    async def generate(_system, _payload):
        return json.dumps(next(responses))

    assert not asyncio.run(_theme_has_new_answer(question, history, generate))


@pytest.mark.parametrize(("previous", "current", "previous_excerpt", "current_excerpt", "difference"), [
    (
        "その場で伝えようと思ったあと、どんなことがあれば別の機会に伝えますか？",
        "少数派の意見をその場で伝えるかどうかは、何を基準に決めますか？",
        "その場で伝えようと思ったあと", "伝えるかどうか",
        "予定を別の機会に変えるきっかけからは、まだ伝えると決めていない時の基準は分からない。",
    ),
    (
        "覚えたことを初めて人に教えるとき、説明の組み立てを決める前に、相手の理解について何を確かめますか？",
        "覚えたことを初めて人に教えるとき、説明に入る前にまず何をしますか？",
        "相手の理解について何を確かめますか", "説明に入る前にまず何をしますか",
        "図を描くという準備の行動を答えても、相手の理解について何を確認するかは分からない。",
    ),
    (
        "どんなときに自分で調べ続けるのをやめて別の方法を取りますか？",
        "手が止まった直後に、まず何を見直しますか？",
        "自分で調べ続けるのをやめて別の方法を取りますか", "まず何を見直しますか",
        "直前の手順を見直すと答えても、別の方法に切り替える条件は分からない。",
    ),
])
def test_theme_rechecks_a_repeat_verdict_against_both_original_questions(
    previous, current, previous_excerpt, current_excerpt, difference,
):
    question = {"question": current}
    past = {"id": 1, "question": previous}
    other = {"id": 2, "question": "どのくらいの時間を取りますか？"}
    responses = iter([
        {"verdict": "repeat", "id": 1},
        theme_pair_result("repeat"),
        {"verdict": "distinct", "previous_excerpt": previous_excerpt,
         "question_excerpt": current_excerpt, "difference": difference},
        {"verdict": "distinct"},
    ])
    calls = []

    async def generate(system, payload):
        calls.append((system, payload))
        return json.dumps(next(responses))

    assert asyncio.run(_theme_has_new_answer(question, [past, other], generate))
    assert calls[2] == (_THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE, {"previous": previous, "question": current})
    assert calls[3] == (_THEME_COMPARE_SYSTEM_MESSAGE, {**question, "history": [other]})


@pytest.mark.parametrize("evidence", [
    {"verdict": "repeat"},
    {"verdict": "distinct", "previous_excerpt": "どの程度", "question_excerpt": "どのくらい", "difference": "、。"},
    {"verdict": "distinct", "previous_excerpt": "今の仕事", "question_excerpt": "どのくらい", "difference": "量の違いです。"},
    {"verdict": "distinct", "previous_excerpt": "負担", "question_excerpt": "どのくらい", "difference": "量の違いです。"},
])
def test_theme_keeps_paraphrases_blocked_without_text_evidence(evidence):
    question = {"question": "どのくらいの負担まで受け入れられますか？"}
    history = [{"id": 1, "question": "どの程度の負担なら引き受けられますか？"}]
    responses = iter([{"verdict": "repeat", "id": 1}, theme_pair_result("repeat"), evidence])

    async def generate(system, payload):
        return json.dumps(next(responses))

    result = asyncio.run(_theme_has_new_answer(question, history, generate))
    assert result is (False if evidence == {"verdict": "repeat"} else None)


@pytest.mark.parametrize("final_verdict", [{"verdict": "distinct"}, {"verdict": "repeat", "id": 3}])
def test_theme_checks_two_cited_questions_before_the_remaining_history(final_verdict):
    question = {"question": "新しい方法を試すとしたら、どのくらいの負担を引き受けますか？"}
    history = [
        {"id": 1, "question": "約束を守るためにはどこまで負担を引き受けますか？"},
        {"id": 2, "question": "人からの勧めを試すとき、どこまで負担を引き受けますか？"},
        {"id": 3, "question": "慣れた手順を変える前に、試すことにどのくらい負担をかけますか？"},
    ]
    responses = iter([
        {"verdict": "repeat", "id": 1}, theme_pair_result(),
        {"verdict": "repeat", "id": 2}, theme_pair_result(),
        final_verdict, theme_pair_result("repeat"), {"verdict": "repeat"},
    ])
    calls = []

    async def generate(system, payload):
        calls.append((system, payload))
        return json.dumps(next(responses))

    result = asyncio.run(_theme_has_new_answer(question, history, generate))
    assert result is (True if final_verdict["verdict"] == "distinct" else None)
    assert [payload["history"] for system, payload in calls if system == _THEME_COMPARE_SYSTEM_MESSAGE] == [
        history, history[1:], history[2:],
    ]


def test_theme_checks_the_fifth_suspected_repeat_in_long_history():
    question = {"question": "久しぶりに連絡するとしたら、最初に何を伝えますか？"}
    history = [{"id": i, "question": f"{i}回目は何を選びますか？"} for i in range(1, 32)]
    suspects = {4, 7, 10, 12, 30}
    cleared = []
    scanned = []

    async def generate(system, payload):
        if system == _THEME_COMPARE_SYSTEM_MESSAGE:
            ids = [row["id"] for row in payload["history"]]
            scanned.append(ids)
            suspect = next((i for i in ids if i in suspects), None)
            if suspect is None:
                return '{"verdict":"distinct"}'
            suspects.remove(suspect)
            return json.dumps({"verdict": "repeat", "id": suspect})
        assert system == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE
        cleared.append(payload["previous"])
        return json.dumps(theme_pair_result())

    assert asyncio.run(_theme_has_new_answer(question, history, generate))
    assert cleared == [history[i - 1]["question"] for i in (4, 7, 10, 12, 30)]
    assert [len(batch) for batch in scanned[:2]] == [31, 30]
    assert all(len(batch) <= deep_insight_question._THEME_HISTORY_SUBBATCH_SIZE for batch in scanned[2:])
    assert set().union(*map(set, scanned[2:])) == set(range(1, 32)) - {4, 7}


def test_theme_retains_a_true_paraphrase_in_the_last_subbatch():
    question = {"question": "やり方を試した結果、どんな手応えがあれば今後も使おうと思いますか？"}
    earlier = "新しい手順をこの先も使い続ける決め手になる結果は何ですか？"
    history = [{"id": i, "question": f"{i}回目は何を選びますか？"} for i in range(1, 31)]
    history.append({"id": 31, "question": earlier})
    suspects = {1, 2, 31}
    checked_sizes = []

    async def generate(system, payload):
        if system == _THEME_COMPARE_SYSTEM_MESSAGE:
            ids = [row["id"] for row in payload["history"]]
            checked_sizes.append(len(ids))
            suspect = next((i for i in ids if i in suspects), None)
            if suspect:
                suspects.remove(suspect)
                return json.dumps({"verdict": "repeat", "id": suspect})
            return '{"verdict":"distinct"}'
        if system == _THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE:
            return '{"verdict":"repeat"}'
        assert system == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE
        return json.dumps(theme_pair_result("repeat" if payload["previous"] == earlier else "distinct"))

    assert not asyncio.run(_theme_has_new_answer(question, history, generate))
    assert checked_sizes == [31, 30, 8, 8, 8, 5]
    assert not suspects


def test_theme_rejects_an_unchecked_nomination_after_the_pair_budget():
    question = {"question": "何から新しい手順を試しますか？"}
    history = [{"id": i, "question": f"{i}回目は何を選びますか？"} for i in range(1, 11)]
    pairs = []

    async def generate(system, payload):
        if system == _THEME_COMPARE_SYSTEM_MESSAGE:
            return json.dumps({"verdict": "repeat", "id": payload["history"][0]["id"]})
        assert system == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE
        pairs.append(payload["previous"])
        return json.dumps(theme_pair_result())

    assert not asyncio.run(_theme_has_new_answer(question, history, generate))
    assert len(pairs) == 3


def test_theme_uses_an_archived_position_without_omitting_an_unresolved_match():
    question = {"question": "人に頼まれたことを引き受ける上限はどこまでですか？"}
    old = {"id": 31, "scene": "人に何かを勧められて、応じるか迷ったとき", "target": "負担", "angle": "負担の上限"}

    async def generate(system, payload):
        assert system == _THEME_COMPARE_SYSTEM_MESSAGE
        assert payload["history"] == [old]
        return '{"verdict":"repeat","id":31}'

    assert not asyncio.run(_theme_has_new_answer(question, [old], generate))


@pytest.mark.parametrize("control", ["distinct", "semantic_repeat", "exact_repeat"])
def test_theme_resolves_three_cited_questions_with_archived_history(control):
    theme = "自分の価値観"
    current_position = (theme, "risk", "boundary")
    archived_position = (theme, "ownership", "boundary")
    current_body = THEME_VERIFIED_BODIES[current_position][-1]
    previous_position = current_position if control == "exact_repeat" else archived_position
    previous, _ = theme_run(
        theme, THEME_VERIFIED_BODIES[previous_position][-1],
        choose_theme=select_theme_angle(*previous_position[1:]),
    )
    # An older issuance supplied by SQL has only its position and text keys.
    archived = {"question_key": previous.candidate.question_key, "text_key": previous.candidate.text_key}
    if control == "exact_repeat":
        # A historic wording collision should still block a different position.
        archived["question_key"] = _theme_position_key(theme, *archived_position[1:])
    scenes_and_questions = product(THEME_SCENES[theme].values(), (
        "何を基準に選びますか？", "最初に何をしますか？",
    ))
    recent = [
        {"question_key": f"recent-{i}", "question_text": f"{scene}、{body}"}
        for i, (scene, body) in enumerate(islice(scenes_and_questions, 30))
    ]
    original = {"questions": recent + [archived]}
    prepared, sources = prepare_question_material(
        original, lane="theme", theme=theme, choose_theme=select_theme_angle(*current_position[1:]),
    )
    # Match the order in which the actual 4B retest cited distinct history.
    cited_ids = [21, 30, 17]
    comparisons = []
    pairs = []
    calls = []

    async def generate(system, payload):
        calls.append(system)
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            return json.dumps({"question": current_body})
        if system.startswith(_THEME_READ_SYSTEM_MESSAGE):
            return '{"verdict":"accept"}'
        if system == _THEME_COMPARE_SYSTEM_MESSAGE:
            ids = [row["id"] for row in payload["history"]]
            comparisons.append(ids)
            cited = next((i for i in cited_ids if i in ids), None)
            if cited:
                cited_ids.remove(cited)
            return json.dumps({"verdict": "repeat", "id": cited} if cited else {"verdict": "distinct"})
        if system == _THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE:
            return '{"verdict":"repeat"}'
        assert system == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE
        pairs.append(payload["previous"])
        answer = "repeat" if len(pairs) == 3 and control == "semantic_repeat" else "distinct"
        return json.dumps(theme_pair_result(answer))

    result = asyncio.run(generate_question(prepared, sources, material=original, generate=generate))
    assert len(original["questions"]) == 31
    assert result.disposition == ("selected" if control == "distinct" else "rejected")
    if control == "exact_repeat":
        assert len(calls) == 1
        return
    assert pairs == [recent[i - 1]["question_text"] for i in (21, 30, 17)]
    after_split = [i for i in range(1, 31) if i not in (21, 30)]
    expected = [list(range(1, 31)), [i for i in range(1, 31) if i != 21],
                after_split[:8], after_split[8:16], after_split[16:24]]
    if control == "distinct":
        expected.extend([after_split[17:24], after_split[24:]])
    assert comparisons == expected


@pytest.mark.parametrize("control", ["distinct", "semantic_repeat", "exact_repeat"])
def test_theme_compares_older_legacy_wording_in_the_next_history_batch(control):
    theme = "自分の価値観"
    position = (theme, "risk", "boundary")
    body = THEME_VERIFIED_BODIES[position][-1]
    old_text = "うまくいかない場合、試したい選択でどの程度の損まで受け入れられますか？"
    older = {"question_key": "legacy-slot", "text_key": "legacy-text", "question_text": old_text}
    if control == "exact_repeat":
        # An older algorithm may not have stored the current text key.
        older["question_text"] = f"{THEME_SCENES[theme][position[1]]}、{body}"
    batch_size = deep_insight_question._THEME_HISTORY_BATCH_SIZE
    recent = [
        {"question_key": f"prior-{index}", "question_text": f"{index}回目は何を選びますか？"}
        for index in range(batch_size)
    ]
    original = {"questions": recent + [older]}
    prepared, sources = prepare_question_material(
        original, lane="theme", theme=theme, choose_theme=select_theme_angle(*position[1:]),
    )
    calls = []
    old_id = batch_size + 1

    async def generate(system, payload):
        calls.append((system, payload))
        if system.startswith(_THEME_WRITE_SYSTEM_MESSAGE):
            return json.dumps({"question": body})
        if system.startswith(_THEME_READ_SYSTEM_MESSAGE):
            return '{"verdict":"accept"}'
        if system == _THEME_COMPARE_SYSTEM_MESSAGE:
            if payload["history"][0]["id"] == old_id and control == "semantic_repeat":
                return json.dumps({"verdict": "repeat", "id": old_id})
            return '{"verdict":"distinct"}'
        if system == _THEME_COMPARE_EVIDENCE_SYSTEM_MESSAGE:
            return '{"verdict":"repeat"}'
        assert system == _THEME_COMPARE_PAIR_SYSTEM_MESSAGE
        assert payload["previous"] == old_text
        return json.dumps(theme_pair_result("repeat"))

    result = asyncio.run(generate_question(prepared, sources, material=original, generate=generate))
    assert result.disposition == ("selected" if control == "distinct" else "rejected")
    if control == "exact_repeat":
        assert len(calls) == 1
        return
    compared = [
        row for system, payload in calls if system == _THEME_COMPARE_SYSTEM_MESSAGE for row in payload["history"]
    ]
    assert [row["id"] for row in compared] == list(range(1, old_id + 1))
    assert compared[-1] == {"id": old_id, "question": old_text}


@pytest.mark.parametrize("theme", THEME_SCENES)
def test_theme_selection_does_not_reuse_an_issued_position_over_fifty_draws(theme):
    questions = []
    scenes, angles, keys = set(), set(), set()
    for index in range(50):
        prepared, sources = prepare_question_material(
            {"questions": questions}, lane="theme", theme=theme, choose_theme=random.Random(index).choice,
        )
        key = prepared["question_key"]
        assert not sources and key and key not in keys
        if index < len(THEME_SCENES[theme]):
            assert prepared["scene"] not in scenes
        scenes.add(prepared["scene"])
        angles.add(prepared["angle"])
        keys.add(key)
        questions.insert(0, {"question_key": key, "question_text": f"第{index}回は何を選びますか？"})
        if index >= 30:
            assert len(prepared["previous_questions"]) == 30
            questions[30].pop("question_text", None)
    assert len(scenes) >= len(THEME_SCENES[theme]) and len(angles) > 1


def test_theme_evaluation_selects_fifty_untried_positions_per_theme_after_rejections():
    from io import StringIO

    from ai.tools import deep_insight_theme_batch_eval as batch

    async def reject(*_):
        return "{}"

    selected = batch.cases()
    output = StringIO()
    asyncio.run(batch.evaluate(selected, output, generate=reject))
    manifest, *results, summary = map(json.loads, output.getvalue().splitlines())
    assert manifest["position_selection"] == "seeded_untried_positions"
    assert summary["issued_history_by_theme"] == dict.fromkeys(batch.THEMES, 0)
    assert [row["id"] for row in results] == [case.id for case in selected]
    for theme in batch.THEMES:
        rows = [row for row in results if row["theme"] == theme]
        keys = {row["prepared"]["question_key"] for row in rows}
        assert None not in keys and len(keys) == 50
        assert len({row["prepared_sha256"] for row in rows}) == 50
        assert all(row["disposition"] == "rejected" and row["calls"] for row in rows)
        assert all(row["material"] == {"questions": []} for row in rows)
        assert any("replaced_question_key" in row for row in rows)
        for positions in THEME_EQUIVALENT_POSITIONS.get(theme, ()):
            assert len(keys & {_theme_position_key(theme, *position) for position in positions}) <= 1


def test_theme_will_try_new_situations_after_all_catalog_positions():
    from cocolon_meaning_experience_engine.deep_insight_theme import THEME_ANGLES

    theme = "仕事・学び"
    issued = [{"question_key": _theme_position_key(theme, scene_id, angle_id)}
              for scene_id in THEME_SCENES[theme] for angle_id in THEME_ANGLES]
    result, calls = theme_run(theme, "最初に何を確認しますか？",
        questions=issued, scene="学んだ手順が通じない現場に出会ったとき", target="別の手順を選ぶかどうか")
    assert result.disposition == "selected"
    assert result.candidate.question_key not in {row["question_key"] for row in issued}
    assert [system for system, _ in calls[:3]] == [
        _THEME_PLAN_SYSTEM_MESSAGE, _THEME_WRITE_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE,
    ]
    assert all(system == _THEME_COMPARE_SYSTEM_MESSAGE for system, _ in calls[3:])
    assert sum(len(payload["history"]) for _, payload in calls[3:]) == len(issued)


def test_theme_rejects_old_exact_text_key_and_closed_question():
    theme = "仕事・学び"
    question = "最初に何をしますか？"
    prior, _ = theme_run(theme, question)
    assert prior.candidate is not None
    issued = {"question_key": "other-position", "text_key": prior.candidate.text_key}
    result, calls = theme_run(theme, question, questions=[issued])
    assert result.disposition == "rejected" and len(calls) == 1
    result, calls = theme_run(theme, "手が止まるときはありますか？")
    assert result.disposition == "rejected" and len(calls) == 2


def test_theme_repairs_a_closed_question_containing_its_usual_wording():
    draft = "感謝を伝える言葉をいつもと変えることはありますか？"
    revised = "いつもとは別の言葉を選ぶのは、どんなときですか？"
    result, calls = theme_run(
        "人間関係", draft, repair=revised, choose_theme=select_theme_angle("thanks", "change"),
    )
    assert [system for system, _ in calls] == [
        _THEME_WRITE_SYSTEM_MESSAGE + deep_insight_question._THEME_EDIT_WORDING,
        _THEME_FORM_REPAIR_SYSTEM_MESSAGE,
        _THEME_READ_SYSTEM_MESSAGE + deep_insight_question._THEME_REVIEW_EDITED_WORDING,
    ]
    form = THEME_EDITING_FORMS["人間関係", "thanks", "change"]
    assert all(payload["form"] == form for _, payload in calls)
    assert calls[-1][1]["body"] == revised
    assert result.candidate.text.endswith(revised)


@pytest.mark.parametrize(("theme", "scene", "angle", "draft", "revised"), [
    ("仕事・学び", "feedback", "cue",
     "指摘された改善点について、具体的に何を直す必要があるかを知っていますか？",
     "どこを直すか決める前に、相手の指摘について何を確かめますか？"),
    ("仕事・学び", "feedback", "cue",
     "どの部分について修正を求められているのかを確かめますか？",
     "直す部分を決める前に、指摘された内容のうち何を確かめますか？"),
    ("仕事・学び", "feedback", "change",
     "指摘された内容が、今の作業手順をどう変える必要があるかを示す具体的な条件はありますか？",
     "指摘のどんな内容が、今の作業手順を変えるきっかけになりますか？"),
    ("これからのこと", "leave_space", "boundary",
     "空き時間を保ちながら、用事をどれくらいまで入れるか、その目安はありますか？",
     "一日のうち、用事に使うのは何時間くらいまでにしたいですか？"),
    ("人間関係", "contact_channel", "priority",
     "どちらの方法で伝えるかは決めていますか？",
     "どちらの方法で伝えるか、何を目安に決めますか？"),
    ("人間関係", "contact_channel", "priority",
     "どちらの方法で伝えるか決めていますか？",
     "どちらの方法で伝えるか、何を目安に決めますか？"),
    ("日々の過ごし方", "rest_day", "boundary",
     "休める時間を残すために、用事を何件まで入れるかを決めておきますか？",
     "休める時間を残すには、用事を何件くらいまで入れますか？"),
    ("日々の過ごし方", "rest_day", "boundary",
     "休める時間を残すために、用事を何件まで入れるか、もう決めていますか？",
     "休める時間を残すには、用事を何件くらいまで入れますか？"),
    ("仕事・学び", "feedback", "cue",
     "具体的に何を直すかを決めておきますか？",
     "直す部分を決める前に、指摘された内容のうち何を確かめますか？"),
    ("これからのこと", "trial", "cue",
     "具体的にどんな環境を試すかを選んでいますか？",
     "試せる時間帯について、決める前に何を確かめますか？"),
    ("これからのこと", "trial", "cue",
     "具体的にどんな環境を試すか選んでおきますか？",
     "試せる時間帯について、決める前に何を確かめますか？"),
])
def test_theme_repairs_a_yes_no_main_clause_with_an_embedded_question(theme, scene, angle, draft, revised):
    result, calls = theme_run(theme, draft, repair=revised, choose_theme=select_theme_angle(scene, angle))
    assert len(calls) == 3
    assert calls[0][0].startswith(_THEME_WRITE_SYSTEM_MESSAGE)
    if angle == "cue" and "premise" not in calls[0][1]:
        assert calls[1][0].startswith(_THEME_REPAIR_SYSTEM_MESSAGE)
        assert "情報そのもの" in calls[1][0] and calls[1][1]["reason"] == "surface"
    else:
        assert calls[1][0] == _THEME_FORM_REPAIR_SYSTEM_MESSAGE
        assert calls[1][1] == {name: calls[0][1][name] for name in ("form", "scene", "premise") if name in calls[0][1]}
    assert calls[2][0].startswith(_THEME_READ_SYSTEM_MESSAGE)
    assert result.candidate.text.endswith(revised)


def test_theme_edit_keeps_the_delayed_outcome_in_the_independent_review():
    form = "しばらくたったあと、どんなことがあれば、考えを見直してよかったと思いますか？"
    draft = "どんなことがあれば、考えを見直してよかったと思いますか？"
    result, calls = theme_run(
        "自分の価値観", draft, repair=form, reading={"verdict": "reject", "reason": "premise"},
        choose_theme=select_theme_angle("change_mind", "outcome"),
    )
    assert "今回はformを校正" in calls[0][0]
    assert calls[0][1]["form"] == calls[1][1]["form"] == form
    assert calls[1][1]["body"] == draft
    assert calls[3][1]["body"] == form
    assert result.candidate is None


@pytest.mark.parametrize(("theme", "scene", "draft", "revised"), [
    ("自分の価値観", "risk",
     "失敗した場合にやり直せる余地があるかどうか、どのように確かめておきますか？",
     "試す前に、やり直しに使える時間や手段について何を確かめますか？"),
    ("自分の価値観", "risk",
     "失敗した場合にやり直せる余地があるかどうか、どのように判断しますか？",
     "うまくいかなかった場合にやり直せる条件のうち、何を確かめておきますか？"),
    ("仕事・学び", "teach",
     "説明の組み立てを決める前に、相手がどこまで分かっているかをどう確かめますか？",
     "説明の組み立てを決める前に、相手の理解について何を確かめますか？"),
    ("日々の過ごし方", "rest_day",
     "用事にかかる時間について、どれくらい見積もりますか？",
     "用事と休息の時間を決める前に、用事にかかる時間について何を確かめますか？"),
    ("日々の過ごし方", "between_tasks",
     "用事の合間に実際に使える時間を決める際、移動や準備に必要な時間をどう確認しますか？",
     "合間の使い道を決める前に、移動や準備にかかる時間について何を確かめますか？"),
])
def test_theme_repairs_a_question_about_the_way_to_check_instead_of_the_cue(theme, scene, draft, revised):
    result, calls = theme_run(theme, draft, repair=revised, choose_theme=select_theme_angle(scene, "cue"))
    assert len(calls) == 3
    assert calls[1][0].startswith(_THEME_REPAIR_SYSTEM_MESSAGE)
    assert "情報そのもの" in calls[1][0] and calls[1][1]["reason"] == "angle"
    assert calls[2][1]["body"] == revised
    assert result.candidate.text.endswith(revised)


def test_theme_does_not_release_a_rewrite_that_still_asks_how_to_judge():
    result, calls = theme_run(
        "自分の価値観", "失敗した場合にやり直せる余地があることはありますか？",
        repair="失敗した場合にやり直せる余地があるかどうか、どのように判断しますか？",
        choose_theme=select_theme_angle("risk", "cue"),
    )
    assert result.disposition == "rejected" and result.candidate is None
    assert len(calls) == 2
    assert "やり直せる条件" in calls[1][1]["form"]


def test_theme_questions_about_trying_an_environment_keep_the_choice_unmade():
    open_question = "試すかどうかを決めるには、その環境のどんな条件を確かめますか？"
    result, calls = theme_run(
        "これからのこと", "試すかどうかを決める前に確かめたい具体的な条件はありますか？", repair=open_question,
        choose_theme=select_theme_angle("trial", "cue"),
    )
    writer, repair, reader = [payload for _, payload in calls]
    assert writer["scene"] == reader["scene"] == "新しい環境を少し試すか迷ったとき"
    assert writer["target"] == reader["target"] == "試すかどうかを決める前に知りたい環境の情報"
    assert "試すかどうかは未確定" in writer["premise"] == reader["premise"]
    assert calls[1][0] == _THEME_FORM_REPAIR_SYSTEM_MESSAGE
    assert repair == {field: writer[field] for field in ("form", "scene", "premise")}
    assert result.candidate.text == f"{writer['scene']}、{open_question}"


@pytest.mark.parametrize("draft", [
    "どれくらいの間隔なら相手も心地よく会えるか、決める前に何を確かめますか？",
    "今のやり方が合っているか考える前に、どんな手がかりがありますか？",
    "相手が心地よく会える間隔を判断するには、どんな手がかりを確かめますか？",
    "どれくらいの間隔で会うかを決められるように、相手の都合について何を確かめますか？",
    "相手の都合について何が分かれば、会う間隔をどれくらいにするかを決められますか？",
])
def test_theme_keeps_open_main_questions_about_facts(draft):
    result, calls = theme_run("人間関係", draft, choose_theme=select_theme_angle("distance", "cue"))
    assert len(calls) == 2 and result.candidate.text.endswith(draft)


def test_theme_allows_asking_for_a_start_time():
    draft = "話すと決めたら、いつから話し始めますか？"
    result, calls = theme_run("人間関係", draft)
    assert len(calls) == 2 and result.candidate.text.endswith(draft)


@pytest.mark.parametrize("body", [
    "最初に何をするか？",
    "どんなときに変えますか？",
    "何を基準に決めますか？",
    "Emlis、最初に何をしますか？",
    "仕事や勉強で新しいやり方を試すとき、何ですか？",
    "何か始めますか？",
])
def test_theme_rejects_non_polite_endings_and_unbound_questions(body):
    result, calls = theme_run("仕事・学び", body)
    assert result.disposition == "rejected" and len(calls) == 2


@pytest.mark.parametrize(("theme", "scene", "angle", "draft", "revised"), [
    ("人間関係", "cancel", "first_action",
     "約束の変更連絡を始める際、まず何をすべきでしょうか？",
     "約束を変えることを伝えるとき、まずどんな言葉をかけますか？"),
    ("人間関係", "group", "priority",
     "複数の案から一つを選ぶ基準は、何を基準に決めますか？",
     "複数の案から一つを選ぶ基準は何ですか？"),
    ("人間関係", "asking_help", "priority",
     "誰かに助けを求めるかどうかを決める際、どのような手がかりに決めますか？",
     "誰かに頼ろうと思う決め手は何ですか？"),
    ("人間関係", "thanks", "priority",
     "どの助けについて感謝の言葉を伝えるべきか、どのような基準で選ぶのが適切でしょうか？",
     "どの助けについてお礼を伝えるか、何を目安に選びますか？"),
    ("人間関係", "listening", "change",
     "相手の話を聞いていて、自分の考えを伝えるべきタイミングはどんなときですか？",
     "相手のどんな様子を見て、自分の考えも伝えようと思いますか？"),
    ("人間関係", "contact_channel", "priority",
     "二つの伝え方から選ぶ基準は何を手がかりにしますか？",
     "メッセージにするか直接話すか、どんなことを手がかりに決めますか？"),
    ("自分の価値観", "giving_credit", "priority",
     "誰のどんな働きを言葉にするかを選ぶ基準を、何を基準に決めますか？",
     "誰のどんな働きを言葉にするか、何を目安に決めますか？"),
    ("自分の価値観", "public_private", "priority",
     "何を基準に自分のルールを守るべきですか？",
     "自分のルールを守るべきか、何を基準に決めますか？"),
    ("自分の価値観", "spare_time", "outcome",
     "その時間の使い方でよかったと思える手がかりは、どんなことがあればありますか？",
     "あとでどんな気持ちになったら、その時間の使い方でよかったと思いますか？"),
    ("日々の過ごし方", "rest_day", "boundary",
     "休みの日に用事を入れる際、休んだと感じられる余裕を残すために、用事は何件まで入れるのが適切ですか？",
     "休める時間を残すには、用事を何件くらいまで入れますか？"),
    ("日々の過ごし方", "weather", "priority",
     "その外出の目的が、予定を当日に行うか後日に回すかをどう決める基準になりますか？",
     "出かける目的を考えると、予定どおり行くか別の日にするかの決め手は何ですか？"),
])
def test_theme_repairs_advice_and_repeated_decision_criteria_before_reading(theme, scene, angle, draft, revised):
    result, calls = theme_run(theme, draft, repair=revised, choose_theme=select_theme_angle(scene, angle))

    prompts = (
        _THEME_WRITE_SYSTEM_MESSAGE, _THEME_FORM_REPAIR_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE,
    )
    assert all(system.startswith(prompt) for (system, _), prompt in zip(calls, prompts, strict=True))
    assert calls[1][1] == {name: calls[0][1][name] for name in ("form", "scene", "premise") if name in calls[0][1]}
    assert result.candidate.text == f"{calls[0][1]['scene']}、{revised}"
    assert calls[2][1]["body"] == revised


def test_theme_allows_asking_where_to_start_without_treating_it_as_a_yes_no_question():
    result, calls = theme_run(
        "日々の過ごし方", "自由時間になった直後に何から始めますか？",
        choose_theme=select_theme_angle("short_day", "first_action"),
    )
    assert result.candidate.text == "自由に使える時間が少ない日、自由時間になった直後に何から始めますか？"
    assert calls[1][0] == _THEME_READ_SYSTEM_MESSAGE


def test_theme_keeps_open_answer_after_a_concessive_clause():
    draft = "相手がどんな反応をしても、自分の考えを伝えたくなるのはどんなときですか？"
    result, calls = theme_run(
        "人間関係", draft, choose_theme=select_theme_angle("listening", "change"),
    )
    assert len(calls) == 2
    assert calls[1][1]["body"] == draft
    assert result.candidate.text == f"{calls[1][1]['scene']}、{draft}"


def test_relationship_feedback_asks_directly_what_prompts_a_change_in_wording():
    draft = "口頭で伝える言葉を変えてもよいと考える具体的な状況はどのようなものですか？"
    result, calls = theme_run("人間関係", draft, choose_theme=select_theme_angle("feedback", "change"))

    expected_body = "何をきっかけに言い方を変えようと思いますか？"
    assert calls[0][1]["form"] == expected_body
    assert calls[1][1]["body"] == expected_body
    assert result.candidate.text == f"人に改善してほしいことを口頭で伝えるとき、{expected_body}"
    assert result.candidate.question_key == _theme_position_key("人間関係", "feedback", "change")


def test_relationship_feedback_does_not_reissue_the_same_position_after_the_wording_fix():
    theme = "人間関係"
    stored_text = "人に改善してほしいことを伝えるとき、口頭で伝える言葉を変えてもよいと考える具体的な状況はどのようなものですか？"
    stored = {"question_key": _theme_position_key(theme, "feedback", "change"), "question_text": stored_text}
    visited = [{"question_key": _theme_position_key(theme, scene, next(iter(angles)))}
               for scene, angles in THEME_SCENE_ANGLE_TARGETS[theme].items() if scene != "feedback"]

    def choose(options):
        return next((option for option in options if option[0] in ("feedback", "change")), options[0])

    prior_target, _ = prepare_question_material({"questions": visited}, lane="theme", theme=theme, choose_theme=choose)
    remaining_target, _ = prepare_question_material({"questions": [stored, *visited]}, lane="theme", theme=theme,
                                                    choose_theme=choose)
    assert prior_target["question_key"] == stored["question_key"]
    assert remaining_target["question_key"] == _theme_position_key(theme, "feedback", "first_action")
    assert remaining_target["previous_questions"][0] == stored_text


def test_theme_reader_checks_the_corrected_particle_in_the_displayed_question():
    raw = "複数のことを取りかかるなら、いくつくらいまで無理なく始められますか？"
    result, calls = theme_run(
        "これからのこと", raw, choose_theme=select_theme_angle("several_goals", "boundary"),
    )
    _, reading = calls[1]
    assert reading["body"] == "複数のことに取りかかるなら、いくつくらいまで無理なく始められますか？"
    assert result.candidate.text == f"{reading['scene']}、{reading['body']}"


@pytest.mark.parametrize(("draft", "expected"), [
    ("無理なく贈り物に使える金額の上限は、いくらまでですか？", "無理なく贈り物に使える金額の上限はいくらですか？"),
    ("贈り物には、いくらまでなら無理なく使えますか？", "贈り物には、いくらまでなら無理なく使えますか？"),
])
def test_theme_reader_checks_the_amount_without_a_redundant_upper_limit(draft, expected):
    result, calls = theme_run(
        "自分の価値観", draft, choose_theme=select_theme_angle("useful_gift", "boundary"),
    )
    reading = calls[1][1]
    assert reading["body"] == expected
    assert result.candidate.text == f"{reading['scene']}、{expected}"


@pytest.mark.parametrize(("theme", "scene", "angle", "draft", "expected"), [
    ("人間関係", "asking_help", "priority",
     "誰かに助けを求めるかどうか、何を基準に決めますか？", "何を基準に決めますか？"),
    ("人間関係", "asking_help", "priority",
     "誰かに助けを求めるかどうかを決める際、どんなことを手がかりにしますか？",
     "どんなことを手がかりにしますか？"),
    ("人間関係", "disagreement", "priority",
     "意見が分かれたとき、お互いの意見をすり合わせるうえで何を大事にしますか？",
     "お互いの意見をすり合わせるうえで何を大事にしますか？"),
    ("人間関係", "feedback", "first_action",
     "改善してほしいことを伝えるとき、まず何を伝えますか？", "まず何を伝えますか？"),
    ("自分の価値観", "ownership", "priority",
     "勧めを断るか受けるか、何を基準に決めますか？", "何を基準に決めますか？"),
    ("自分の価値観", "giving_credit", "first_action",
     "感謝や評価を伝える際、まず何をしますか？", "まず何をしますか？"),
    ("仕事・学び", "finish", "change",
     "一区切りついた振り返りでは、次の作業の進め方を変えるのはどんなときですか？",
     "次の作業の進め方を変えるのはどんなときですか？"),
    ("仕事・学び", "finish", "change",
     "区切りまで進んだ仕事や勉強を振り返って、どんなことが分かったら次の作業では進め方を変えますか？",
     "どんなことが分かったら次の作業では進め方を変えますか？"),
    ("仕事・学び", "finish", "first_action",
     "振り返りを始めるときに、まず何を手元に書き留めますか？", "まず何を手元に書き留めますか？"),
    ("仕事・学び", "review", "first_action",
     "覚えたつもりの内容を復習する際、最初に取り掛かる作業は何ですか？", "最初に取り掛かる作業は何ですか？"),
    ("仕事・学び", "question", "priority",
     "分からない点が残ったとき、どの疑問を先に確かめるかを選ぶ基準は何ですか？",
     "どの疑問を先に確かめるかを選ぶ基準は何ですか？"),
    ("仕事・学び", "new_method", "first_action",
     "新しいやり方を試す際、作業のどの部分から始めますか？", "作業のどの部分から始めますか？"),
    ("仕事・学び", "scope", "first_action",
     "新しい依頼や情報が加わった直後、まず何に手をつけますか？", "まず何に手をつけますか？"),
    ("仕事・学び", "scope", "cue",
     "新しい依頼や情報が加わったとき、追加分を組み込む前にいまの作業への影響について何を確かめますか？",
     "追加分を組み込む前にいまの作業への影響について何を確かめますか？"),
    ("これからのこと", "route_change", "first_action",
     "目標の向かい方を変えようか迷ったとき、別の進め方を少し試すなら最初にどんなことをしますか？",
     "別の進め方を少し試すなら最初にどんなことをしますか？"),
    ("日々の過ごし方", "move", "first_action",
     "体を動かす時間を日常に組み込むために、まず何をしますか？", "まず何をしますか？"),
    ("日々の過ごし方", "move", "first_action",
     "体を動かそうと思って日常の予定に組み込むために、まず何をしますか？", "まず何をしますか？"),
    ("日々の過ごし方", "changed_plans", "first_action",
     "その日の予定が急に変わった直後に、最初に何をしますか？", "最初に何をしますか？"),
    ("日々の過ごし方", "between_tasks", "priority",
     "用事の合間に少しだけ空き時間ができたとき、短い休憩にするか小さな用事を済ませるかの決め手は何ですか？",
     "短い休憩にするか小さな用事を済ませるかの決め手は何ですか？"),
    ("仕事・学び", "experiment", "priority",
     "慣れた手順を別の方法に切り替えるかどうか、何を基準に決めますか？", "何を基準に決めますか？"),
    ("これからのこと", "route_change", "priority",
     "目標の向かい方を変えようか迷ったとき、同じ目標に向かう別の進め方を選ぶ決め手は何ですか？",
     "同じ目標に向かう別の進め方を選ぶ決め手は何ですか？"),
    ("これからのこと", "first_step", "priority",
     "いくつかある始め方から、最初の一歩を選ぶ基準は何ですか？",
     "最初の一歩を選ぶ基準は何ですか？"),
    ("これからのこと", "postpone", "priority",
     "今始めるか少し待つかは、一緒に取り組む人の予定が分からないとき、何を決め手にしますか？",
     "一緒に取り組む人の予定が分からないとき、何を決め手にしますか？"),
    ("これからのこと", "change_habits", "change",
     "新しい暮らしの中で、習慣を変えるのはどんなときですか？",
     "新しい暮らしの中で、習慣を変えるのはどんなときですか？"),
])
def test_theme_removes_only_the_verified_opening_before_reading(theme, scene, angle, draft, expected):
    result, calls = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == f"{calls[1][1]['scene']}、{expected}"
    assert calls[1][1]["body"] == expected
    assert calls[1][1]["answer_kind"] == angle


@pytest.mark.parametrize(("angle", "scene", "body"), [
    ("first_action", "次に身につけることを考え始めたとき", "学びたいことの候補を探すために、まず何をしますか？"),
    ("priority", "次に学んでみたいことがいくつかあるとき",
     "どれから学ぶかを決めるうえで、何を一番重視しますか？"),
])
def test_theme_keeps_learning_candidate_discovery_and_selection_distinct(angle, scene, body):
    result, calls = theme_run("これからのこと", f"{scene}、{body}",
                              choose_theme=select_theme_angle("learning_goal", angle))
    assert calls[0][1]["form"] == body
    assert calls[1][1]["scene"] == scene
    assert calls[1][1]["body"] == body
    assert calls[1][1]["answer_kind"] == angle
    assert result.candidate.text == f"{scene}、{body}"


@pytest.mark.parametrize(("theme", "scene", "angle", "draft"), [
    ("日々の過ごし方", "move", "first_action",
     "朝に体を動かす時間を日常に組み込むために、まず何をしますか？"),
    ("これからのこと", "first_step", "priority",
     "一人で試せる始め方から、最初の一歩を選ぶ基準は何ですか？"),
    ("仕事・学び", "collaboration", "first_action",
     "役割分担を話し合う際に二人の希望が重なったら、最初に話題にするのは何ですか？"),
    ("仕事・学び", "new_method", "boundary",
     "使える時間が限られているとき、作業のどの範囲までそのやり方で進めますか？"),
    ("これからのこと", "postpone", "priority",
     "今日中に終えたい用事がある中で今始めるか少し待つかは、何を決め手にしますか？"),
])
def test_theme_preserves_a_qualifier_that_makes_a_repeated_opening_a_different_condition(theme, scene, angle, draft):
    result, calls = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == f"{calls[1][1]['scene']}、{draft}"


def test_theme_preserves_the_question_after_a_punctuation_only_echo_of_the_scene():
    expected = "どちらの扱いにするかは、何を決め手にしますか？"
    draft = "全員を同じように扱うか、事情に合わせるか迷ったとき、" + expected
    result, calls = theme_run(
        "自分の価値観", draft, choose_theme=select_theme_angle("fairness", "priority"),
    )
    assert [system for system, _ in calls] == [_THEME_WRITE_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE]
    assert calls[1][1]["body"] == expected
    assert result.candidate.text == f"{calls[1][1]['scene']}、{expected}"


def test_theme_preserves_a_new_scope_in_an_opening_about_asking_for_help():
    draft = "人にしかできない作業で誰かに助けを求めるかどうかを決める際、どんなことを手がかりにしますか？"
    result, calls = theme_run("人間関係", draft, choose_theme=select_theme_angle("asking_help", "priority"))
    assert result.candidate.text == f"{calls[1][1]['scene']}、{draft}"
    assert calls[1][1]["body"] == draft


@pytest.mark.parametrize("opening", [
    "",
    "大切な話をメッセージにするか、直接伝えるか迷うときに、",
    "大切な話をメッセージで伝えるか、直接話すか迷ったとき、",
])
def test_theme_does_not_repeat_the_choice_of_contact_channel(opening):
    choose = select_theme_angle("contact_channel", "priority")
    body = "何を決め手にしますか？"
    result, calls = theme_run("人間関係", f"{opening}どちらにするかは、{body}", choose_theme=choose)
    assert [prompt for prompt, _ in calls] == [_THEME_WRITE_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE]
    assert calls[0][1]["form"] == f"どちらにするかは、{body}"
    assert calls[1][1]["body"] == body
    assert result.candidate.text == f"大切な話をメッセージにするか直接伝えるか迷ったとき、{body}"


@pytest.mark.parametrize(("draft", "body"), [
    ("メッセージにするか直接伝えるかは、どちらにするかを何を決め手にしますか？",
     "何を決め手にしますか？"),
    ("メッセージで伝えるか、直接話すかは、どちらを選ぶかを、何を基準に決めますか？",
     "何を基準に決めますか？"),
    ("相手とすぐには会えないとき、どちらにするかは何を決め手にしますか？",
     "相手とすぐには会えないとき、どちらにするかは何を決め手にしますか？"),
])
def test_theme_reviews_the_choice_criterion_after_removing_a_repeated_pair(draft, body):
    result, calls = theme_run("人間関係", draft, choose_theme=select_theme_angle("contact_channel", "priority"))
    assert [prompt for prompt, _ in calls] == [_THEME_WRITE_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE]
    assert calls[1][1]["body"] == body
    scene = "大切な話をメッセージにするか直接伝えるか迷ったとき"
    assert result.candidate.text == f"{scene}、{body}"


def test_theme_checks_repeat_against_the_displayed_text_after_removing_an_opening():
    draft = "誰かに助けを求めるかどうか、何を基準に決めますか？"
    choose = select_theme_angle("asking_help", "priority")
    result, _ = theme_run("人間関係", draft, choose_theme=choose)
    prior = {"question_key": "old-slot", "text_key": result.candidate.text_key}
    repeated, calls = theme_run("人間関係", draft, questions=[prior], choose_theme=choose)
    assert repeated.disposition == "rejected" and len(calls) == 1


def test_theme_catalog_has_distinct_compatible_judgments_for_every_supported_scene():
    assert set(THEME_SCENE_ANGLE_TARGETS) == set(THEME_SCENES)
    for theme, scenes in THEME_SCENES.items():
        targets = THEME_SCENE_ANGLE_TARGETS[theme]
        assert set(targets) == set(scenes)
        assert sum(len(angles) for angles in targets.values()) >= (100 if theme in ("人間関係", "自分の価値観") else 115)
        for scene, angles in targets.items():
            assert len(angles) >= 4 and len(set(angles.values())) == len(angles)
            for angle in angles:
                position = (theme, scene, angle)
                ordinary = THEME_EDITING_FORMS.get(position) or THEME_TARGET_FORMS.get(position)
                bodies = THEME_VERIFIED_BODIES.get(position) or (ordinary,)
                assert all(bodies)
                assert all(body.endswith("？") and body.count("？") == 1 and "〜" not in body for body in bodies)
    assert "change" in THEME_SCENE_ANGLE_TARGETS["人間関係"]["thanks"]
    assert "伝え" in THEME_SCENE_ANGLE_TARGETS["人間関係"]["thanks"]["change"][0]
    for theme, pairs in THEME_DISTINCT_POSITIONS.items():
        for first, second in pairs:
            assert first != second
            assert all(not {first, second} <= set(group) for group in THEME_EQUIVALENT_POSITIONS.get(theme, ()))
            for scene, angle in (first, second):
                assert angle in THEME_SCENE_ANGLE_TARGETS[theme][scene]
                assert THEME_VERIFIED_BODIES[(theme, scene, angle)]


@pytest.mark.parametrize("older_wording", [None, "初対面の人と話すとき、会話の話題はどう選びますか？"])
def test_theme_reader_receives_older_same_scene_angles_with_available_wording(older_wording):
    theme = "人間関係"
    recent = [{"question_key": f"recent-{index}", "question_text": f"{index}回目は何を選びますか？"}
              for index in range(30)]
    archived = [{"question_key": _theme_position_key(theme, scene_id, "first_action")}
                for scene_id in THEME_SCENES[theme]]
    if older_wording is not None:
        archived[0]["question_text"] = older_wording
    result, calls = theme_run(
        theme, "会話の話題は何を基準に選びますか？", questions=recent + archived,
        comparison={"verdict": "repeat", "id": 31},
    )
    assert result.disposition == "rejected"
    assert len(calls) == (4 if older_wording else 3)
    assert "history" not in calls[1][1]
    history = calls[2][1]["history"]
    assert [item["question"] for item in history[:30]] == [row["question_text"] for row in recent]
    expected = {"id": 31, "scene": "初対面の人と話すとき",
                "target": "最初のひと言", "angle": "話し始めるために最初にすること"}
    if older_wording is not None:
        expected = {"id": 31, "question": older_wording}
        assert calls[-1][1]["previous"] == older_wording
    assert history[30] == expected


def test_theme_refuses_a_matching_older_answer_target_before_the_model_reads_it():
    async def unexpected_read(*args):
        pytest.fail("A known repeated angle should be declined before model review")

    candidate, reason = asyncio.run(_review_theme_candidate(
        '{"question":"取りかかる順番は何を基準に決めますか？"}',
        plan=None, direction={"angle": "始めたいことに取りかかる順番を決める基準"},
        scene="始めてみたいことがいくつかあるとき", key="new-slot", material={"questions": []},
        previous_angles=["始めたいことに取りかかる順番を決める基準"], angle_id="priority",
        generate=unexpected_read,
    ))
    assert candidate is None and reason == "repeat"


def test_theme_reviews_a_repaired_question_without_changing_its_issued_key():
    repaired = "夜の予定を切り上げるのは、どんなときですか？"
    direct, _ = theme_run("日々の過ごし方", repaired)
    result, calls = theme_run("日々の過ごし方", "どんなときに変えますか？", repair=repaired)
    assert result.candidate == direct.candidate
    assert [system for system, _ in calls] == [
        _THEME_WRITE_SYSTEM_MESSAGE, _THEME_FORM_REPAIR_SYSTEM_MESSAGE, _THEME_READ_SYSTEM_MESSAGE,
    ]
    assert set(calls[1][1]) == {"form", "scene"}
    assert calls[2][1]["body"] == repaired


def test_theme_allows_an_interrogative_condition_opening():
    result, _ = theme_run("日々の過ごし方", "どんなとき、予定を減らして早く休みますか？")
    assert result.disposition == "selected"


@pytest.mark.parametrize("mark", ["", "。"])
def test_theme_restores_only_the_question_mark_on_a_complete_polite_question(mark):
    result, _ = theme_run("人間関係", "最初にどんな話題を出しますか" + mark)
    assert result.candidate.text == "初対面の人と話すとき、最初にどんな話題を出しますか？"


def test_two_conditions_do_not_collapse_from_surface_similarity():
    original = material(source("仕事と家庭のそれぞれで頼まれたことを先にした。"))
    work = ask(focus="CONDITION", condition="仕事", ask="仕事で優先する条件")
    home = ask(focus="CONDITION", condition="家庭", ask="家庭で優先する条件")
    work_text = "仕事ではどんな条件なら順番を変えますか？"
    home_text = "家庭ではどんな条件なら順番を変えますか？"
    first, _ = run(original, work, work_text)
    prior = {"question_text": first.candidate.text, "question_key": first.candidate.question_key,
             "text_key": first.candidate.text_key, "answer_text": None, "answered_at": None}
    second, _ = run(material(*original["records"], prior=[prior]), home, home_text)
    assert second.disposition == "selected"
    assert first.candidate.question_key != second.candidate.question_key


def test_target_identity_does_not_change_with_quote_length():
    original = material(source("昨日、" + QUOTE + "。"))
    first, _ = run(original, ask())
    short = "頼まれたことを先に"
    shorter = ask(quote=short)
    second, _ = run(original, shorter, "どうしてそうしたのですか？")
    assert first.candidate.question_key == second.candidate.question_key
    prior = {"question_text": first.candidate.text, "question_key": first.candidate.question_key,
             "text_key": first.candidate.text_key, "answer_text": None, "answered_at": None}
    blocked, calls = run(material(*original["records"], prior=[prior]), shorter, "どうしてそうしたのですか？")
    assert blocked.disposition == "rejected" and len(calls) == 2


def test_map_or_unversioned_text_cannot_supply_a_record_anchor():
    result, calls = run(material(source(source_version=None),
                                 map_reference={"summary": QUOTE, "generated_at": STAMP}), ask())
    assert result.disposition == "no_merit" and not calls


def test_valid_skip_is_not_conflated_with_malformed_plan():
    original = material(source())
    result, calls = run(original, {"decision": "skip"})
    assert result.disposition == "no_merit" and len(calls) == 1
    result, calls = run(original, {"decision": "ask"})
    assert result.disposition == "rejected" and len(calls) == 1


@pytest.mark.parametrize('theme', THEME_SCENES)
def test_all_theme_positions_are_reachable_and_once_per_issued_key(theme):
    # Every scene has at least four different answer targets. Drive the
    # normal planner and review process, including pre-existing keys.
    assert len(THEME_SCENES[theme]) >= 25
    keys, questions = set(), set()
    for scene in THEME_SCENES[theme]:
        for angle in THEME_SCENE_ANGLE_TARGETS[theme][scene]:
            position = (theme, scene, angle)
            body = (THEME_EDITING_FORMS.get(position) or next(iter(THEME_VERIFIED_BODIES.get(position, ())), None)
                    or THEME_TARGET_FORMS[position])
            picks = iter([scene, angle])

            def select(options):
                target = next(picks)
                return next(option for option in options if option[0] == target)

            result, calls = theme_run(theme, body, choose_theme=select)
            key = _theme_position_key(*position)
            assert result.disposition == "selected" and result.candidate.question_key == key
            assert calls[-1][1]["answer_kind"] == angle
            text = result.candidate.text
            assert key not in keys and text not in questions and text.count("？") == 1
            keys.add(key)
            questions.add(text)
            previous = dict(question_key=key, question_text=text)
            prepared, _ = prepare_question_material(dict(questions=[previous]), lane="theme", theme=theme)
            assert prepared["question_key"] != key
    assert len(keys) == sum(map(len, THEME_SCENE_ANGLE_TARGETS[theme].values()))


def test_record_question_distinguishes_a_prediction_from_its_result():
    quote = '後輩が断りづらくなるかもしれないと思った'
    thought = quote + 'ので、返事を保留した。'
    material_rows = material(source(thought), source('後輩が休みやすくなると思ったので、休日出勤を引き受けた。', id=ANSWER_ID))
    plan = ask(quote=quote)
    result, calls = run(material_rows, plan, quote + '、その理由は何ですか？', reading=read(plan, record_reason=True))
    assert result.candidate.text == f'「{quote}」と書いていましたが、そう考えたきっかけは何でしたか？'
    assert calls[-1][1]['cited_source'] == plan['source'] and len(calls[-1][1]['material']['sources']) == 2
    assert not run(material_rows, plan, '後輩が断ったのはどうしてですか？')[0].candidate
    assert not run(material_rows, plan, BODY, reading={'verdict':'reject','reason':'already_answered'})[0].candidate


def test_a_specific_reply_reason_is_checked_even_if_planned_as_preference():
    quote = '同僚から追加の作業を頼まれ、引き受けた'
    plan = ask(quote=quote, focus='PREFERENCE', ask='同僚から頼まれた追加の作業を引き受ける判断をした理由')
    question = '同僚から追加の作業を頼まれたとき、引き受けたのはどんな理由からですか？'
    result, calls = run(material(source(quote+'。')), plan, question, reading=read(ask(), record_reason=True))
    assert result.candidate.text == f'「{quote}」と書いていましたが、そのとき、何が決め手になりましたか？'
    assert result.candidate.receipt['focus'] == 'REASON'
    result, _ = run(material(source('時間に余裕があったので、'+quote+'。')), plan, question)
    assert result.plan_rejection_reason == 'known_reason'


def test_present_comparison_keeps_both_options_and_asks_one_hypothetical_condition():
    quote = "家で本を読むほうが落ち着く"
    full = "今は朝の散歩より、" + quote
    records = material(source("以前は朝の散歩に行くのが楽しみだった。"),
                       source(full + "。", id=ANSWER_ID))
    plan = ask(source="r2.thought", quote=quote, focus="PREFERENCE", ask=quote + "と感じる具体的な状況")
    body = "もし今、朝の散歩を選ぶとしたら、どんなときですか？"
    draft = full + "と言っていますが、" + body
    result, calls = run(records, plan, draft, reading=read(ask(focus="CONDITION"), record_reason=True))
    assert result.candidate.text == f"「{full}」と書いていましたが、{body}"
    assert calls[-1][1]["citation"] == full and calls[-1][1]["body"] == body
    assert result.candidate.receipt["focus"] == "CONDITION"
    assert result.candidate.receipt["source_id"] == ANSWER_ID
    for reason in ("already_answered", "repeated_question", "unsupported_premise"):
        assert not run(records, plan, draft, reading={"verdict": "reject", "reason": reason})[0].candidate
    assert not run(records, plan, draft, reading=read(ask(focus="PREFERENCE"), record_reason=True))[0].candidate

@pytest.mark.parametrize("quote,question", [
    ("語学留学に行きたい", "そうしたいと思ったきっかけは何でしたか？"),
    ("自分でも試してみたかった", "そうしたいと思ったきっかけは何でしたか？"),
    ("朝の当番を休もうか迷った", "そのとき、どんな理由で迷いましたか？"),
    ("作品を展示に出すか迷っている", "どんな理由で迷っていますか？"),
    ("週末の当番を引き受けるかどうか、まだ迷っています", "どんな理由で迷っていますか？"),
    ("講座を続けるかどうか少し迷っていた", "そのとき、どんな理由で迷いましたか？"),
    ("新人研修を引き受けたことを後悔しています", "後悔したのは、どんな理由からですか？"),
    ("予定を確かめずに引き受けたことを後悔した", "後悔したのは、どんな理由からですか？"),
    ("予定を確認せずに返事をしたことを後悔しています", "そのとき、どんなことを考えて返事をしましたか？"),
    ("都合を確かめないで即答したのを後悔した", "そのとき、どんなことを考えて返事をしましたか？"),
    ("乗り換えの時間が足りるか心配だった", "そう感じたきっかけは何でしたか？"),
    ("試験に間に合うか不安です", "そう感じるようになったきっかけは何ですか？"),
    ("映画を見に行くつもりだった", "そうしようと考えたきっかけは何でしたか？"),
])
def test_record_question_keeps_wishes_uncertainty_and_plans_separate_from_completed_actions(quote, question):
    original = material(source(quote + "。"))
    plan = ask(quote=quote)
    result, calls = run(original, plan, "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、{question}"
    assert calls[-1][1]["question"] == result.candidate.text
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    assert not run(original, plan, BODY, reading={"verdict": "reject", "reason": "already_answered"})[0].candidate
    seen = material(source(quote + "。", emlis_skipped_question=question))
    assert not run(seen, plan, BODY)[0].candidate
    assert not run(original, plan, "申し込んだのはなぜですか？")[0].candidate


@pytest.mark.parametrize("quote", [
    "週末の当番を引き受けるかどうか、まだ迷っています",
    "新人研修を引き受けたことを後悔しています",
    "予定を確認せずに返事をしたことを後悔しています",
])
def test_records_bind_the_question_to_the_authored_state_and_leave_stated_reasons_alone(quote):
    plan = ask(quote=quote)
    result, calls = run(material(source(quote + "。")), plan)
    reading = calls[-1][1]
    assert reading["cited_source"] == "r1.thought" and reading["citation"] == quote
    assert reading["body"] == result.candidate.text.partition("」と書いていましたが、")[2]
    for actor in ("同僚は", "同僚は、", "朝、相手が、"):
        foreign, _ = run(material(source(actor + quote + "。")), plan)
        assert not foreign.candidate and foreign.plan_rejection_reason == "foreign_actor"
    explained = quote + "。その理由は、家族との約束があったからです。"
    assert run(material(source(explained)), plan)[0].plan_rejection_reason == "known_reason"
    assert run(material(source(explained + "その説明は取り消します。")), plan)[0].candidate


@pytest.mark.parametrize("verb,tail,body", [
    ("週末の当番を引き受ける", "かどうか、まだ迷っています", "どんな理由で迷っていますか？"),
    ("新人研修を引き受けた", "ことを後悔しています", "後悔したのは、どんな理由からですか？"),
    ("予定を確認せずに返事をした", "ことを後悔しています", "そのとき、どんなことを考えて返事をしましたか？"),
])
def test_records_keep_the_state_attached_to_a_clipped_verb(verb, tail, body):
    quote = verb + tail
    rows = material(source("私は、" + quote + "。"))
    result, calls = run(rows, ask(quote=verb), "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert calls[1][1]["quote"] == calls[-1][1]["citation"] == quote
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    assert not run(rows, ask(quote=verb), reading={"verdict": "reject"})[0].candidate
    assert not run(material(source(quote + "。", emlis_skipped_question=body)), ask(quote=verb))[0].candidate


def test_record_planner_ending_at_the_options_keeps_the_uncertainty_in_the_display():
    options = "週末の当番を引き受けるかどうか"
    quote = options + "、まだ迷っています"
    plan = ask(quote=options, ask="引き受けるかどうか迷っている理由")
    draft = options + "迷っているのは、どんな理由からですか？"
    result, calls = run(material(source(quote + "。")), plan, draft)
    assert calls[1][1]["quote"] == calls[-1][1]["citation"] == quote
    assert result.candidate.text == f"「{quote}」と書いていましたが、どんな理由で迷っていますか？"
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    for wrong in (options + "、そう決めたのはどんな理由からですか？",
                  draft.replace("引き受ける", "断る"), draft.replace("迷っている", "迷っていた")):
        assert not run(material(source(quote + "。")), plan, wrong)[0].candidate
    # A different event, even within this sentence, does not extend the citation.
    action = "週末の当番を引き受けた"
    different = material(source(action + "あとで、朝の集まりに出るかどうか迷いました。"))
    result, _ = run(different, ask(quote=action))
    assert result.candidate.text == f"「{action}」と書いていましたが、{BODY}"


def test_unfinished_quote_does_not_assign_a_wish_or_feeling_to_the_writer():
    for quote, rest in (("仲間と走りたい", "とは言っていない。"), ("私も心配だった", "わけではない。"),
                        ("一人で行くつもりだ", "と兄が言った。"),
                        ("研修を引き受けたことを後悔した", "とは言っていない。"),
                        ("申し込むかどうかまだ迷っている", "と姉が話した。")):
        _, calls = run(material(source(quote + rest)), ask(quote=quote), BODY, reading={"verdict": "reject"})
        assert calls[-1][1]["question"] == f"「{quote}」と書いていましたが、{BODY}"


@pytest.mark.parametrize("theme,scene,angle,term", [
    ("人間関係", "invitation", "boundary", "どのくらいの時間なら、無理なく一緒に過ごせそう"),
    ("自分の価値観", "shared_cost", "cue", "一人分の金額"),
    ("仕事・学び", "mentor", "boundary", "どこまでなら無理なく手伝えそう"),
    ("日々の過ごし方", "messages", "boundary", "返信"),
    ("これからのこと", "long_trip", "cue", "行き先"),
])
def test_existing_ambiguous_theme_examples_are_clarified_before_review(theme, scene, angle, term):
    position = (theme, scene, angle)
    result, calls = theme_run(theme, THEME_TARGET_FORMS[position], choose_theme=select_theme_angle(scene, angle))
    assert calls[0][1]["form"] == calls[-1][1]["body"] == THEME_EDITING_FORMS[position]
    assert result.candidate.text.endswith(THEME_EDITING_FORMS[position])
    assert term in calls[-1][1]["body"]
    if scene == "invitation":
        assert calls[-1][1]["scene"] == "友達から食事に誘われたとき"
        assert result.candidate.text.count("食事") == 1
    if scene == "mentor":
        assert calls[-1][1]["scene"] == "後輩から作業を手伝ってほしいと言われたとき"
        assert result.candidate.text.count("後輩") == result.candidate.text.count("作業") == 1
    assert result.candidate.question_key == _theme_position_key(*position)


def test_theme_asks_for_the_users_own_cue_instead_of_advice_about_the_right_time():
    position = ("人間関係", "introduce", "change")
    draft = "二人の会話の進行から、自分が離れるのはどんな様子が見えたらいいですか？"
    result, calls = theme_run(position[0], draft, choose_theme=select_theme_angle(*position[1:]))
    assert result.candidate.text.endswith("どんな様子が見えたら、あとは二人に話を任せますか？")
    assert calls[-1][1]["body"] == THEME_EDITING_FORMS[position]
    advice = "いつ二人に会話を任せたらいいですか？"
    result, _ = theme_run(position[0], advice, choose_theme=select_theme_angle(*position[1:]))
    assert not result.candidate


@pytest.mark.parametrize("theme,scene,angle,draft", [
    ("仕事・学び", "interrupt", "cue", "その質問は、今すぐ答えが必要なものですか？"),
    ("仕事・学び", "interrupt", "cue", "どれくらい急いでいるのですか？"),
    ("日々の過ごし方", "library", "priority", "気になる本が何冊かあるとき、その中から一冊を選ぶ決め手は何ですか？"),
    ("日々の過ごし方", "library", "priority", "気になる本が何冊かあるとき、一冊を選ぶ決め手は何ですか？"),
    ("日々の過ごし方", "transition", "priority", "休むこととやりたいことが重なったとき、先にすることを選ぶ決め手はなんでしょうか？"),
])
def test_real_theme_drafts_clarify_the_question_without_repeating_the_scene(theme, scene, angle, draft):
    result, calls = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    body = THEME_EDITING_FORMS[theme, scene, angle]
    assert calls[-1][1]["body"] == body
    assert result.candidate.text == f"{THEME_SCENES[theme][scene]}、{body}"
    assert result.candidate.question_key == _theme_position_key(theme, scene, angle)


@pytest.mark.parametrize("quote,draft,body", [
    ("語学留学に行きたい", "語学留学に行きたいと思ったのは、どんな理由からですか？",
     "そうしたいと思ったきっかけは何でしたか？"),
    ("乗り換えの時間が足りるか心配だった", "乗り換えの時間が足りるか心配だった、その理由はどんなことですか？",
     "そう感じたきっかけは何でしたか？"),
    ("新人研修を引き受けたことを後悔しています", "新人研修を引き受けたことを後悔しているのは、どんな理由からですか？",
     "後悔したのは、どんな理由からですか？"),
    ("予定を確認せずに返事をしたことを後悔しています", "予定を確認せずに返事をしてしまったのは、どんな理由からですか？",
     "そのとき、どんなことを考えて返事をしましたか？"),
])
def test_real_reason_echoes_are_bound_to_the_original_state_only(quote, draft, body):
    rows = material(source(quote + "。"))
    result, calls = run(rows, ask(quote=quote), draft)
    assert result.candidate.text == calls[-1][1]["question"] == f"「{quote}」と書いていましたが、{body}"
    assert result.candidate.text.count(quote) == 1
    changed = draft.replace(quote[:4], "事故があった", 1)
    assert changed != draft and not run(rows, ask(quote=quote), changed)[0].candidate


@pytest.mark.parametrize("quote", [
    "予定を確認せずに返事をした",
    "予定を確認せずに返事をしたことを後悔していません",
    "予定を確認せずに引き受けたことを後悔しています",
    "予定を確認してから返事をしたことを後悔しています",
])
def test_regret_echo_requires_the_same_reply_and_an_explicit_regret(quote):
    draft = "予定を確認せずに返事をしてしまったのは、どんな理由からですか？"
    assert not run(material(source(quote + "。")), ask(quote=quote), draft)[0].candidate


def test_uncertain_record_cannot_use_an_unanchored_theme_plan():
    quote = "作品を展示に出すか迷っている"
    rows = material(source(quote + "。"))
    bad, calls = run(rows, ask(quote="", source="", focus="VALUE", ask="作品を展示に出すかどうかの基準"))
    assert not bad.candidate and bad.plan_rejection_reason == "source_unbound"
    assert "迷いまで含む原文を引用" in calls[0][0]
    draft = "作品を展示に出すか迷っているのは、どんな理由からですか？"
    result, calls = run(rows, ask(quote=quote), draft)
    assert result.candidate.receipt["source_id"] == RECORD_ID
    assert result.candidate.text.endswith("どんな理由で迷っていますか？")
    reading = calls[-1][1]
    assert reading["cited_source"] == "r1.thought" and reading["citation"] == quote
    assert reading["body"] == "どんな理由で迷っていますか？"
    assert not run(rows, ask(quote=quote), draft, reading={"verdict": "reject", "reason": "unsupported_premise"})[0].candidate


@pytest.mark.parametrize("quote", ["新しい喫茶店みたい", "今日は頭がいたい"])
def test_similitude_and_pain_are_not_treated_as_wishes(quote):
    rows = material(source(quote + "。"))
    _, sources = prepare_question_material(rows, lane="records", theme=None)
    assert deep_insight_question._state_reason_question(_bind_anchor(sources["r1.thought"], quote)) is None


@pytest.mark.parametrize("position,form", THEME_CLARIFIED_FORMS.items())
def test_existing_question_keeps_its_key_and_reviews_the_revised_text(position, form):
    theme, scene, angle = position
    from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS
    previous = THEME_TARGET_FORMS[position]
    form = THEME_EDITING_FORMS.get(position, form)
    assert form != previous
    result, calls = theme_run(theme, previous, choose_theme=select_theme_angle(scene, angle))
    assert len(calls) == 2 and calls[0][1]["form"] == form
    assert calls[-1][1]["body"] == form
    assert result.candidate.text == f'{calls[-1][1]["scene"]}、{form}'
    assert result.candidate.question_key == _theme_position_key(*position)


def test_a_spoken_explanation_does_not_assume_the_listener_has_it_in_writing():
    result, calls = theme_run("仕事・学び", "どんなときに、説明を読み返す以外の確かめ方に切り替えますか？",
                              choose_theme=select_theme_angle("question", "change"))
    assert "説明を聞いて" in result.candidate.text and "別の方法で確かめ" in result.candidate.text
    assert "読み返" not in json.dumps(calls, ensure_ascii=False)


@pytest.mark.parametrize("quote,body", [
    ("友達との旅行は今回は見送ることにした", "そう決めたのは、どんな理由からですか？"),
    ("今夜の誘いは断ることにしました", "そう決めたのは、どんな理由からですか？"),
    ("来月から朝に走ろうと決めた", "そのとき、何が決め手になりましたか？"),
    ("来週の当番は水曜日に決めました", "そのとき、何が決め手になりましたか？"),
    ("みんなの前で意見を言いたくなかった", "そう感じたのは、どんな理由からですか？"),
    ("今日はあまり人に会いたくないです", "そう感じたのは、どんな理由からですか？"),
    ("途中で家に帰りたくなった", "どんなことがきっかけで、そうしたくなりましたか？"),
    ("誰かに話したくなりました", "どんなことがきっかけで、そうしたくなりましたか？"),
    ("また絵を描きたくなってきた", "どんなことがきっかけで、そうしたくなりましたか？"),
    ("同窓会に行きたくなくなった", "気持ちが変わったきっかけは何でしたか？"),
    ("夜間の当番を断ってよかった", "どんな点で、よかったと感じましたか？"),
    ("あの日は休んで良かったです", "どんな点で、よかったと感じましたか？"),
    ("今回は参加しなくてよかった", "どんな点で、よかったと感じましたか？"),
    ("もう少し待てばよかった", "振り返ってそう思ったのは、どんな理由からですか？"),
    ("先に相談すればよかった", "振り返ってそう思ったのは、どんな理由からですか？"),
    ("本当は行かなければよかった", "振り返ってそう思ったのは、どんな理由からですか？"),
])
def test_record_reason_is_about_the_choice_or_feeling_without_implying_action(quote, body):
    rows, plan = material(source(quote + "。")), ask(quote=quote)
    result, calls = run(rows, plan, "そうしたのはなぜですか？")
    assert calls[-1][1]["question"] == result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    assert not run(rows, plan, "参加したのはなぜですか？")[0].candidate
    assert not run(rows, plan, reading={"verdict": "reject", "reason": "unsupported_premise"})[0].candidate
    explained = material(source("翌日は仕事だったので、" + quote + "。"))
    assert run(explained, plan)[0].plan_rejection_reason == "known_reason"
    skipped = material(source(quote + "。", emlis_skipped_question=body))
    assert not run(skipped, plan)[0].candidate


@pytest.mark.parametrize("clip,ending,body", [
    ("交流会に参加した", "くなった", "どんなことがきっかけで、そうしたくなりましたか？"),
    ("交流会に参加した", "くなくなった", "気持ちが変わったきっかけは何でしたか？"),
    ("夜間の当番を断って", "よかった", "どんな点で、よかったと感じましたか？"),
])
def test_record_reflection_restores_the_end_of_a_clipped_verb(clip, ending, body):
    quote = "昨日は" + clip + ending
    plan = ask(quote=clip, source="r1.action")
    result, calls = run(material(source(None, action=quote + "。")), plan, "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    assert calls[-1][1]["citation"] == quote and calls[-1][1]["body"] == body
    assert not run(material(source(None, action=quote + "とは言っていない。")), ask(quote=quote, source="r1.action"))[0].candidate
    for rest in ("とは言っていない。", "と友達が言った。"):
        assert not run(material(source(None, action=quote + rest)), plan, "そうしたのはなぜですか？")[0].candidate


@pytest.mark.parametrize("text,quote,reason", [
    ("先輩は、夜間の当番を断ってよかった。", "夜間の当番を断ってよかった", "foreign_actor"),
    ("昨日、山田さんが遠くへ行きたくなった。", "遠くへ行きたくなった", "foreign_actor"),
    ("楽しくて帰りたくなくなった。", "帰りたくなくなった", "known_reason"),
    ("途中で家に帰りたくなった。理由は眠かったからです。", "途中で家に帰りたくなった", "known_reason"),
])
def test_record_reflection_respects_the_speaker_and_existing_reasons(text, quote, reason):
    result, calls = run(material(source(text)), ask(quote=quote))
    assert not result.candidate and result.plan_rejection_reason == reason and len(calls) == 1


@pytest.mark.parametrize("quote,body", [
    ("木の本棚を買った", "買う決め手になったのは何でしたか？"),
    ("木の本棚を購入しました", "買う決め手になったのは何でしたか？"),
    ("木の本棚を買わなかった", "そのとき、どんな事情で買わなかったのですか？"),
    ("収納箱を買いませんでした", "そのとき、どんな事情で買わなかったのですか？"),
    ("今回は収納箱を購入しませんでした", "そのとき、どんな事情で購入しなかったのですか？"),
    ("木の本棚を買えなかった", "そのとき、どんな事情で買えなかったのですか？"),
    ("木の本棚を購入できませんでした", "そのとき、どんな事情で購入できなかったのですか？"),
    ("木の本棚を買っていません", "買っていないのは、どんな理由からですか？"),
    ("木の本棚を購入していない", "購入していないのは、どんな理由からですか？"),
    ("周囲の反感を買った", "そのとき、どんなことがありましたか？"),
])
def test_asking_about_a_purchase_keeps_the_actual_choice_and_difficulty_distinct(quote, body):
    plan = ask(quote=quote)
    result, calls = run(material(source(quote + "。")), plan, "そうしたのはなぜですか？")
    assert result.candidate.text == calls[-1][1]["question"] == f"「{quote}」と書いていましたが、{body}"
    assert not run(material(source("山田さんは" + quote + "。")), plan)[0].candidate
    if "反感" not in quote:
        assert run(material(source(quote + "。予算に余裕がなかったからです。")), plan)[0].plan_rejection_reason == "known_reason"


def test_a_purchase_clip_cannot_drop_a_known_reason_or_another_buyer():
    plan = ask(quote="木の本棚を買った")
    known, _ = run(material(source("私は木の本棚を買った。予算に余裕があったからです。")), plan)
    assert known.plan_rejection_reason == "known_reason"
    for ending in ("のは妹だった。", "と思ったが勘違いだった。"):
        assert not run(material(source(plan["quote"] + ending)), plan)[0].candidate


@pytest.mark.parametrize("tail,known", [
    ("予定が空いていたからです。", True),
    ("予定が空いていたためです。", True),
    ("開店は十時からです。", False),
    ("たぶん予定が空いていたからです。", False),
    ("妹は予定が空いていたからです。", False),
    ("予定が空いていたからです。前の説明を撤回します。", False),
])
def test_ask_for_a_decision_reason_only_if_the_next_sentence_leaves_it_open(tail, known):
    quote = "臨時の当番を引き受けた"
    result, _ = run(material(source(quote + "。" + tail)), ask(quote=quote))
    assert (result.plan_rejection_reason == "known_reason") is known
    assert bool(result.candidate) is not known


@pytest.mark.parametrize("quote,body", [
    ("町内会の受付をその場で引き受けた", "その場で引き受けたとき、何が決め手になりましたか？"),
    ("土曜の当番をすぐに断りました", "すぐに断ったとき、何が決め手になりましたか？"),
    ("参加の返事は保留中です", "返事を保留しているのは、どんな理由からですか？"),
    ("町内会の係への返答を保留している", "返答を保留しているのは、どんな理由からですか？"),
    ("係の依頼への返事がまだできていない", "返事ができずにいるのは、どんな事情からですか？"),
    ("手伝いの依頼にまだ返事をしていません", "返事をしていないのは、どんな事情からですか？"),
    ("旅行の誘いへの返信を待ってもらっている", "返信を待ってもらっているのは、どんな理由からですか？"),
    ("会食の誘いにすぐには返事ができなかった", "どんな事情で、すぐには返事ができなかったのですか？"),
    ("その場では誘いを断れなかった", "どんな事情で、その場では断れなかったのですか？"),
])
def test_reply_circumstances_and_timing_do_not_imply_a_later_decision(quote, body):
    plan = ask(quote=quote)
    result, calls = run(material(source(quote + "。")), plan, "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert calls[-1][1]["citation"] == quote and calls[-1][1]["body"] == body
    assert not run(material(source("先輩は" + quote + "。")), plan)[0].candidate
    assert not run(material(source(quote + "。先約があったからです。")), plan)[0].candidate
    assert not run(material(source(quote + "。")), plan, reading={"verdict": "reject"})[0].candidate


@pytest.mark.parametrize("clip,full", [
    ("誘いを断れなかった", "その場では誘いを断れなかった"),
    ("返事を保留している", "朝市の手伝いについて返事を保留している"),
    ("その場で断った", "朝市の手伝いをその場で断った"),
])
def test_a_reply_clip_keeps_the_named_request_and_timing(clip, full):
    result, _ = run(material(source(full + "。")), ask(quote=clip))
    assert result.candidate.text.startswith(f"「{full}」")
    assert not run(material(source(full + "とは言っていない。")), ask(quote=clip))[0].candidate


def test_a_partial_statement_is_not_a_decision_or_a_negative_wish():
    for quote, rest in (("参加することにした", "とはまだ言っていない。"),
                        ("もう家に帰りたくない", "と弟が言った。")):
        _, sources = prepare_question_material(material(source(quote + rest)), lane="records", theme=None)
        anchor = _bind_anchor(sources["r1.thought"], quote)
        assert deep_insight_question._state_reason_question(anchor) is None


def test_rephrased_decision_is_rewritten_once_and_never_substitutes_for_the_source():
    quote = "友達との旅行は今回は見送ることにした"
    rows, plan = material(source(quote + "。")), ask(quote=quote)
    draft = "友達との旅行を今回は見送ることにしたのは、どんな理由からですか？"
    result, calls = run(rows, plan, draft, rewrite="どんな理由から、そうされたのですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、そう決めたのは、どんな理由からですか？"
    assert calls[3][1]["citation"] == quote and calls[3][1]["body"] == "そう決めたのは、どんな理由からですか？"
    assert len(calls) == 4 and calls[1][1]["quote"] == quote
    assert calls[2][1]["quote"] == "" and "rewrite" in calls[2][1]
    assert calls[3][1]["question"] == result.candidate.text
    for bad in (draft, "旅行に行ってみたのはなぜですか？"):
        failed, calls = run(rows, plan, draft, rewrite=bad)
        assert not failed.candidate and failed.rejection_stage == "writer" and len(calls) == 3
    assert not run(rows, plan, draft, rewrite=BODY, reading={"verdict": "reject", "reason": "already_answered"})[0].candidate


def test_known_reason_cannot_be_requested_as_a_general_preference():
    reason = "母の通院に付き添う予定があったので"
    rows = material(source(reason + "、友達との旅行は今回は見送ることにした。"))
    plan = ask(focus="PREFERENCE", quote=reason, ask="母の通院に付き添う予定がある場合、旅行を見送る判断をする")
    result, _ = run(rows, plan, "母の通院に付き添う予定がある場合、旅行を見送る判断をするのは、どのような理由からですか？")
    assert not result.candidate


@pytest.mark.parametrize("quote,draft,expected", [
    ("急な頼みには、その場で返事をしないことにしています",
     "急な頼みには、その場で返事をしないことにしているのは、どんな理由からですか？",
     "そのように決めたきっかけは何でしたか？"),
    ("予定が重なっていても、上司からの頼みは断れませんでした",
     "予定が重なっていても、上司からの頼みは断れなかったのは、どんな理由からですか？",
     "そのとき、どんな事情で断れなかったのですか？"),
    ("大きな買い物は、一晩考えてから決めるようにしている",
     "そうしたのはなぜですか？", "そう心がけるようになったきっかけは何でしたか？"),
    ("みんながいるときは、質問できませんでした",
     "そうしたのはなぜですか？", "そのとき、どんな事情で質問できなかったのですか？"),
    ("同僚には相談できたのに、上司には相談できませんでした",
     "そうしたのはなぜですか？", "上司には、どんな事情で相談できなかったのですか？"),
    ("本当は意見を伝えたかったけれど、会議では言えませんでした",
     "そうしたのはなぜですか？", "会議では、どんな事情で言えなかったのですか？"),
    ("忙しそうな相手には、声をかけられなかった",
     "そうしたのはなぜですか？", "そのとき、どんな事情がありましたか？"),
    ("家では発表の練習ができたのに、教室では始められなかった",
     "そうしたのはなぜですか？", "教室では、どんな事情で始められなかったのですか？"),
    ("混んでいる電車では、本を読めませんでした",
     "そうしたのはなぜですか？", "そのとき、どんな事情で読めなかったのですか？"),
    ("電話では自分の気持ちをうまく伝えられなかった",
     "そうしたのはなぜですか？", "そのとき、どんな事情で伝えられなかったのですか？"),
    ("仕事が終わったら、持ち物を確認することにしていました",
     "仕事が終わったら、持ち物を確認することにしていたのは、どんな理由からですか？",
     "そのように決めたきっかけは何でしたか？"),
])
def test_record_reflection_recognizes_stated_rules_and_obstacles(quote, draft, expected):
    rows = material(source(quote + "。"))
    plan = ask(quote=quote)
    result, calls = run(rows, plan, draft)
    assert result.candidate.text == f"「{quote}」と書いていましたが、{expected}"
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    reading = calls[-1][1]
    assert reading["citation"] == quote and reading["body"] == expected
    assert reading["question"] == result.candidate.text and reading["cited_source"] == "r1.thought"
    assert not run(rows, plan, draft, reading={"verdict": "reject", "reason": "already_answered"})[0].candidate
    assert not run(material(source(quote + "。", emlis_skipped_question=expected)), plan, draft)[0].candidate


@pytest.mark.parametrize("prefix,part,suffix", [
    ("みんながいるときは、", "質問できませんでした", ""),
    ("同僚には相談できたのに、", "上司には相談でき", "ませんでした"),
    ("本当は意見を伝えたかったけれど、", "会議では言え", "なかった"),
    ("急な頼みには、", "その場で返事をしない", "ことにしています"),
    ("予定が重なっていても、", "上司からの頼みは断れ", "ませんでした"),
    ("余裕があれば、", "本人に確かめる", "ようにしている"),
])
def test_record_reflection_keeps_condition_and_rule_or_inability_in_the_same_citation(prefix, part, suffix):
    text = prefix + part + suffix
    rows = material(source(text + "。"))
    short, _ = run(rows, ask(quote=part))
    whole, _ = run(rows, ask(quote=text))
    assert short.candidate == whole.candidate and short.candidate.text.startswith(f"「{text}」")
    assert not run(rows, ask(quote=part), "休日出勤を引き受けたのは、どんな理由からですか？")[0].candidate


@pytest.mark.parametrize("prefix,statement,reason", [
    ("私は質問できたけど、", "後輩は質問できませんでした", "foreign_actor"),
    ("私は質問できたのに、", "同僚は質問できませんでした", "foreign_actor"),
    ("時間がなくて", "確認できませんでした", "known_reason"),
    ("緊張して、", "発言できなかった", "known_reason"),
    ("先輩は、", "上司からの頼みは断れなかった", "foreign_actor"),
    ("友達が", "週末には電話することにしている", "foreign_actor"),
    ("後輩からの頼みだから、", "その場では断れなかった", "known_reason"),
    ("後から困るので、", "その場で返事をしないことにしています", "known_reason"),
])
def test_record_reflection_avoids_another_speaker_and_known_reasons(prefix, statement, reason):
    rows = material(source(prefix + statement + "。"))
    for quote in (statement, prefix + statement):
        result, calls = run(rows, ask(quote=quote))
        assert not result.candidate and result.plan_rejection_reason == reason and len(calls) == 1


@pytest.mark.parametrize("statement,tail", [
    ("妹からの頼みは断れなかった", "と同僚が話した。"),
    ("予定を確認することにしています", "とは書いていません。"),
    ("私は参加できなかった", "わけではない。"),
])
def test_record_reflection_cannot_cut_off_reported_speech_or_denial(statement, tail):
    rows = material(source(statement + tail))
    assert not run(rows, ask(quote=statement))[0].candidate


def test_record_reflection_keeps_identical_stated_rule_and_reason_in_its_own_record():
    statement = "急な話は、一度考えることにしています"
    reason = "理由は慌てて失敗したことがあるからです。"
    plan = ask(quote=statement)
    other_field = material(source(statement + "。", action=statement + "。" + reason))
    assert run(other_field, plan)[0].plan_rejection_reason == "known_reason"
    another = material(source(statement + "。"), source("他の話です。", action=statement + "。" + reason, id=ANSWER_ID))
    assert run(another, plan)[0].candidate


def test_record_reflection_recovers_a_reason_for_the_same_personal_rule_only():
    statement = "急な頼みには、その場で返事をしないことにしています"
    rows = material(source(statement + "。"))
    plan = ask(quote=statement, focus="PREFERENCE", ask="急な頼みでその場で返事をしない理由")
    draft = "急な頼みでその場で返事をしないのは、どんな理由からですか？"
    result, calls = run(rows, plan, draft, reading=read({**plan, "focus": "REASON"}, record_reason=True))
    assert result.candidate.text == f"「{statement}」と書いていましたが、そのように決めたきっかけは何でしたか？"
    assert calls[1][1]["focus"] == "REASON"
    with_reason = material(source(statement + "。理由は勢いで引き受けて失敗したからです。"))
    assert run(with_reason, plan)[0].plan_rejection_reason == "known_reason"
    other = {**plan, "ask": "急な頼みでその場で返事をする理由"}
    assert not run(rows, other)[0].candidate


def test_record_reflection_preserves_condition_when_writer_echoes_the_problem():
    sentence = "予定が重なっていても、上司からの頼みは断れませんでした"
    rows = material(source(sentence + "。"))
    plan = ask(quote="上司からの頼みは断れませんでした")
    draft = "上司からの頼みは断れませんでした。どういう理由で、そうしたのですか？"
    result, _ = run(rows, plan, draft)
    assert result.candidate.text == f"「{sentence}」と書いていましたが、そのとき、どんな事情で断れなかったのですか？"
    assert not run(rows, plan, draft.replace("上司", "友達"))[0].candidate


def test_record_reflection_asks_about_inability_when_writer_repeats_the_full_citation():
    sentence = "みんながいるときは、質問できませんでした"
    rows = material(source(sentence + "。"))
    plan = ask(quote=sentence, ask="みんながいるときに質問できなかった理由")
    draft = sentence + "。どういう理由で、そうしたのですか？"
    result, calls = run(rows, plan, draft)
    expected = "そのとき、どんな事情で質問できなかったのですか？"
    assert result.candidate.text == f"「{sentence}」と書いていましたが、{expected}"
    assert calls[-1][1]["body"] == expected and calls[-1][1]["citation"] == sentence
    assert not run(rows, plan, draft.replace("みんな", "先生"))[0].candidate
    assert not run(rows, plan, draft.replace("できませんでした", "しました"))[0].candidate
    assert not run(rows, plan, draft, reading={"verdict": "reject", "reason": "already_answered"})[0].candidate


def test_theme_uses_the_exact_choice_question_when_the_writer_includes_the_target_label():
    draft = "確実な方と試したい方の選択のどちらを選ぶか、何が決め手になりますか？"
    result, calls = theme_run("自分の価値観", draft, choose_theme=select_theme_angle("risk", "priority"))
    assert calls[-1][1]["body"] == "どちらを選ぶか、何が決め手になりますか？"
    assert result.candidate.text == "確実な選択と自分が試したい選択の間で迷ったとき、どちらを選ぶか、何が決め手になりますか？"
    assert result.candidate.question_key == _theme_position_key("自分の価値観", "risk", "priority")


@pytest.mark.parametrize("quote,expected", [
    ("発表の帰りに寂しくなった", "どんなことに寂しさを感じましたか？"),
    ("久しぶりの再会なのに、少し寂しかった", "どんなことに寂しさを感じましたか？"),
    ("帰り道はなんだかうれしかったです", "どんなことにうれしさを感じましたか？"),
    ("今は少し悔しいです", "どんなことに悔しさを感じますか？"),
    ("みんなといる間はほっとした", "どんなことにほっとしましたか？"),
    ("発表の後は嬉しくなかった", "嬉しくなかったのは、どんな理由からですか？"),
    ("友人に会う前は緊張していた", "どんなことに緊張しましたか？"),
    ("明日の発表を思うと不安になった", "どんなことに不安を感じましたか？"),
    ("帰り道に心配になった", "何が心配になりましたか？"),
    ("約束の返事が心配になった", "どんな点が心配になりましたか？"),
    ("電話の後は安心できた", "どんなことが安心につながりましたか？"),
    ("友人からの返事に戸惑った", "どんなことに戸惑いましたか？"),
    ("週末の予定が気になった", "どんな点が気になりましたか？"),
    ("先月は売上が落ち込んだ", "どんなことがきっかけでしたか？"),
])
def test_records_ask_about_an_explicit_feeling_instead_of_an_action(quote, expected):
    draft = "どういう理由で、そうしたのですか？"
    rows = material(source(quote + "。"))
    result, calls = run(rows, ask(quote=quote), draft)
    assert result.candidate.text == f"「{quote}」と書いていましたが、{expected}"
    assert calls[-1][1]["question"] == result.candidate.text
    assert result.candidate.receipt["source_id"] == RECORD_ID
    assert not run(rows, ask(quote=quote), draft, reading={"verdict": "reject"})[0].candidate


def test_record_feeling_question_keeps_the_original_speaker_and_known_reason():
    text = "帰り道に少し寂しかった"
    draft = "そうしたのはなぜですか？"
    for note, action, reason in (
        ("先輩は、" + text + "。", None, "foreign_actor"),
        (text + "。理由は友達と別れたからです。", None, "known_reason"),
        (text + "。", text + "。理由は友達と別れたからです。", "known_reason"),
    ):
        result, calls = run(material(source(note, action=action)), ask(quote=text), draft)
        assert result.plan_rejection_reason == reason and len(calls) == 1

    # A partial citation must not turn a denial or a report into a feeling.
    for ending in ("とは言っていない。", "と友達が言った。"):
        result, calls = run(material(source(text + ending)), ask(quote=text), draft, reading={"verdict": "reject"})
        assert calls[-1][1]["question"].endswith(draft) and result.candidate is None


@pytest.mark.parametrize("event,feeling", [
    ("友人と参加できて、", "とても楽しかった"),
    ("昔の話を聞いて、", "少し寂しくなった"),
    ("話を聞いて、", "少しこわかった"),
    ("間に合って、", "とてもホッとした"),
    ("会いたかった人に会えて", "本当に嬉しかった"),
    ("家族と話せて、", "少し安心できた"),
    ("急に名前を呼ばれて、", "とても緊張した"),
    ("返事が来なくて、", "少し心配になった"),
])
def test_records_do_not_ask_for_a_trigger_already_linked_to_the_feeling(event, feeling):
    rows = material(source(event + feeling + "。"))
    for quote in (event + feeling, feeling):
        result, calls = run(rows, ask(quote=quote), "そうしたのはなぜですか？")
        assert result.plan_rejection_reason == "known_reason" and len(calls) == 1


@pytest.mark.parametrize("quote,body", [
    ("古本市の店番を引き受けた", "引き受ける決め手になったのは何でしたか？"),
    ("市民講座の司会を断った", "断る決め手になったのは何でしたか？"),
    ("日帰りのツアーを選びました", "そのとき、何を重視して選びましたか？"),
    ("町内会への参加を見送った", "どんな事情で見送りましたか？"),
    ("今回は返事を保留した", "そのとき、どんな事情で保留しましたか？"),
    ("土曜の研修を辞退しました", "どんな事情で辞退しましたか？"),
])
def test_records_name_the_choice_to_ask_about_without_suggesting_a_reason(quote, body):
    rows = material(source(None, action=quote + "。"))
    plan = ask(source="r1.action", quote=quote)
    result, calls = run(rows, plan)
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert calls[-1][1]["body"] == body and calls[-1][1]["citation"] == quote
    assert result.candidate.receipt["field"] == "action"
    assert not run(rows, plan, reading={"verdict": "reject"})[0].candidate


def test_record_decision_checks_the_person_and_the_explanation_for_the_selected_occasion():
    choice = "古本市の店番を断った"
    earlier = source("授業がなかったので、古本市の店番を引き受けた。", id=ANSWER_ID)
    plan = ask(quote=choice)
    result, calls = run(material(source(choice + "。"), earlier), plan)
    assert result.candidate.text == f"「{choice}」と書いていましたが、断る決め手になったのは何でしたか？"
    assert "授業" not in calls[-1][1]["body"]
    explained = choice + "。その理由は授業があったからです。"
    for text, sibling, reason in (
        ("時間がなくて、" + choice + "。", None, "known_reason"),
        ("授業があるので、" + choice + "。", None, "known_reason"),
        (explained, None, "known_reason"),
        (choice + "。", explained, "known_reason"),
        ("先輩が" + choice + "。", None, "foreign_actor"),
        ("田中さんは、" + choice + "。", None, "foreign_actor"),
    ):
        result, calls = run(material(source(text, action=sibling), earlier), plan)
        assert result.plan_rejection_reason == reason and len(calls) == 1


def test_record_choice_does_not_assume_a_deferred_decision_or_ignore_a_disclaimer():
    for quote, suffix in (("妹を空港で見送った", "。"), ("演奏会の司会を断った", "わけではない。")):
        result, calls = run(material(source(quote + suffix)), ask(quote=quote), reading={"verdict": "reject"})
        assert calls[-1][1]["question"] == f"「{quote}」と書いていましたが、{BODY}"
        assert result.candidate is None


@pytest.mark.parametrize('first,last,body', [
    ('今日は歩いて行くか、', 'バスに乗るか迷っている', 'どちらを選ぶか、どんな点で迷っていますか？'),
    ('発表を引き受けるか、', '今回は断るか、まだ迷っています', 'どちらを選ぶか、どんな点で迷っていますか？'),
    ('図書館で調べるか、', '先生に相談するか迷いました', 'どちらを選ぶか、どんな点で迷いましたか？'),
])
def test_recorded_options_retain_both_actual_alternatives_without_assuming_what_won(first, last, body):
    quote = first + last
    rows = material(source(quote + '。'))
    for excerpt in (quote, last):
        result, calls = run(rows, ask(quote=excerpt))
        assert result.candidate.text == f'「{quote}」と書いていましたが、{body}'
        assert calls[-1][1]['citation'] == quote and calls[-1][1]['body'] == body
        assert not run(rows, ask(quote=excerpt), reading={'verdict': 'reject'})[0].candidate


def test_recorded_options_do_not_take_a_colleagues_choice_or_supply_a_missing_alternative():
    last = '今回は断るか迷っている'
    foreign = '先輩は発表を引き受けるか、' + last
    assert run(material(source(foreign + '。')), ask(quote=last))[0].plan_rejection_reason == 'foreign_actor'
    single, _ = run(material(source('発表について相談した。' + last + '。')), ask(quote=last))
    assert single.candidate.text == f'「{last}」と書いていましたが、どんな理由で迷っていますか？'


@pytest.mark.parametrize("quote,predicate", [
    ("忘年会の幹事を引き受けなかった", "引き受けなかった"),
    ("読み聞かせの当番を引き受けませんでした", "引き受けなかった"),
    ("今回は高い方の道具は選ばなかった", "選ばなかった"),
    ("早い方の列車を選びませんでした", "選ばなかった"),
    ("取材の申し込みを断らなかった", "断らなかった"),
    ("手伝いを断りませんでした", "断らなかった"),
    ("公開講座に申し込みませんでした", "申し込まなかった"),
    ("市民講座には申し込まなかった", "申し込まなかった"),
    ("夏祭りに参加しなかった", "参加しなかった"),
    ("朗読会に応募しませんでした", "応募しなかった"),
    ("朗読会に参加できなかった", "参加できなかった"),
])
def test_reflection_keeps_non_action_separate_from_inability(quote, predicate):
    rows = material(source(None, action=quote + "。"))
    plan = ask(quote=quote, source="r1.action")
    result, calls = run(rows, plan, "そうしたのはなぜですか？")
    body = f"そのとき、どんな事情で{predicate}のですか？"
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert calls[-1][1]["citation"] == quote and calls[-1][1]["body"] == body
    assert result.candidate.receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    assert not run(rows, plan, reading={"verdict": "reject"})[0].candidate


def test_record_non_action_keeps_the_ending_without_borrowing_an_actor_or_repeating_a_cause():
    choice = "地域の夏祭りに参加しなかった"
    plan = ask(quote=choice)
    result, calls = run(material(source(choice + "。")), ask(quote="地域の夏祭りに参加"))
    assert calls[-1][1]["citation"] == choice
    assert result.candidate.text.endswith("そのとき、どんな事情で参加しなかったのですか？")
    full = "今回は、読み聞かせの当番を引き受けなかった"
    result, calls = run(material(source(full + "。")), ask(quote="当番を引き受けなかった"))
    assert calls[-1][1]["citation"] == full
    assert result.candidate.text.endswith("そのとき、どんな事情で引き受けなかったのですか？")
    explained = choice + "。その理由は用事があったからです。"
    for text, sibling, reason in (
        ("休みが取れなくて、" + choice + "。", None, "known_reason"),
        ("休みが取れなくて" + choice + "。", None, "known_reason"),
        (choice + "。", explained, "known_reason"),
        ("先輩が" + choice + "。", None, "foreign_actor"),
        ("昨日は先輩が" + choice + "。", None, "foreign_actor"),
        ("祖父は、" + choice + "。", None, "foreign_actor"),
        (choice + "とは言っていない。", None, "quote_unbound"),
        (choice + "と妹が言った。", None, "quote_unbound"),
    ):
        rejected, calls = run(material(source(text, action=sibling)), plan)
        assert rejected.plan_rejection_reason == reason and len(calls) == 1


@pytest.mark.parametrize('theme,scene,angle,old', [
    ('これからのこと', 'learning_goal', 'priority', '先に学ぶ内容を選ぶとき、候補のどんなところを一番重視しますか？'),
    ('これからのこと', 'milestone', 'outcome', '一区切りついたとき、どんな手応えがあれば、その区切りが役立ったと思いますか？'),
    ('自分の価値観', 'change_mind', 'change', 'どんなきっかけがあれば、これまでの意見を変えますか？'),
    ('人間関係', 'thanks', 'change', 'どんなときに、感謝を伝える言葉をいつもと変えますか？'),
    ('日々の過ごし方', 'sleep', 'change', 'その晩の予定を途中で切り上げるのは、どんなときですか？'),
])
def test_theme_does_not_repeat_the_condition_already_in_the_scene(theme, scene, angle, old):
    from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS

    result, calls = theme_run(theme, old, choose_theme=select_theme_angle(scene, angle))
    displayed = result.candidate.text
    prior = calls[-1][1]['scene'] + '、' + old
    assert displayed != prior and displayed == THEME_DISPLAY_WORDING_CORRECTIONS[theme, prior]
    assert displayed.count('とき') == 1 and displayed.count('きっかけ') <= 1
    assert result.candidate.question_key == _theme_position_key(theme, scene, angle)
