"""Ask for one missing reason without overwriting known contacts."""
import asyncio
import hashlib

import pytest

import analysis_cumulative_service as maps
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers


def test_map_matches_both_answers_to_the_right_call_out_of_three(choice_sql_source, monkeypatch):
    question = "昼、3回目もいとこに電話したのは、どんな理由からですか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="昼の3回目もいとこに電話した",
        record_target=question, scene="contact_channel", theme_body="どちらにするかは、何を決め手にしますか？",
        answers_by_lane=[
            ("theme", "昼の1回目は、人数を確認したかったので、いとこに電話した。"),
            ("records", "昼の3回目は、会場を案内したかったので、いとこに電話した。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (plus, premium):
        text = current["content_text"]
        expected = {
            "昼の1回目、いとこに電話した": ("何を決め手にしますか？", "人数を確認したかった"),
            "昼の3回目、いとこに電話した": (question, "会場を案内したかった"),
        }
        assert {node["title"] for node in current["meta"]["nodes"]} == set(expected)
        edge, = current["meta"]["edges"]
        assert {edge["from_ref"], edge["to_ref"]} == {n["node_ref"] for n in current["meta"]["nodes"]}
        remaining = answers.copy()
        for node in current["meta"]["nodes"]:
            title = node["title"]
            suffix, reason = expected[title]
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            issued, answer = remaining.pop(item["id"])
            assert issued.endswith(suffix) and issued not in text
            assert item["deep_insight"] == dict(question_text=issued, answer_text=answer)
            assert answer.startswith(title.split("、")[0] + "は、" + reason)
            assert reason in text and reason in node["explanation"] and reason in edge["explanation"]
            assert node["context"] == (["選んだ理由", title.split("、")[0] + "は" + reason] if current is premium else [])
        assert not remaining


_DELIVERIES = (
    "昼の1通目は同級生に駅の地図をメールで送った",
    "昼の2通目は同級生に会場の写真をメールで送った",
    "昼の3通目は同級生に座席表をメールで送った",
)
_REASONS = ("1通目は、乗り換え先を伝えたかったからだ", "3通目は、席の番号を教えたかったからだ")


@pytest.mark.parametrize("reason1,reason3", [
    _REASONS,
    ("一通目は、集合場所を教えたかったからだ", "三通目は、席を確認したかったからだ"),
    ("１通目は、乗り換え先を伝えたかったからだ", "３通目は、席の番号を教えたかったからだ"),
])
def test_order_recipient_channel_and_item_remain_attached_to_the_same_reason(reason1, reason3):
    sent = "。".join(_DELIVERIES) + "。"
    reasons = f"{reason1}。{reason3}。"
    for row, key in [(source(sent + reasons), "r1.thought"), (source(sent, action=reasons), "r1.thought"),
                     (source(reasons, action=sent), "r1.action")]:
        for index in (0, 2):
            result, calls = run(material(row), ask(quote=_DELIVERIES[index], source=key))
            assert result.plan_rejection_reason == "known_reason" and len(calls) == 1
        for quote in (_DELIVERIES[1], "同級生に会場の写真をメールで送った"):
            result, calls = run(material(row), ask(quote=quote, source=key))
            question = "昼の2通目は、どうして同級生に会場の写真をメールで送ったのですか？"
            assert result.candidate.text == calls[-1][1]["question"] == question
            assert calls[-1][1]["citation"] == _DELIVERIES[1]
            receipt = result.candidate.receipt
            assert sent[receipt["start"]:receipt["end"]] == _DELIVERIES[1]
            assert receipt["literal_sha256"] == hashlib.sha256(_DELIVERIES[1].encode()).hexdigest()
            if row["action"] is None:
                assert calls[-1][1]["by_occurrence"] == {
                    "昼の1通目": {"actions": [_DELIVERIES[0]], "reasons": [reason1]},
                    "昼の2通目": {"actions": [_DELIVERIES[1]], "reasons": []},
                    "昼の3通目": {"actions": [_DELIVERIES[2]], "reasons": [reason3]},
                }


@pytest.mark.parametrize("quote,reasons,expected", [
    ("今夜、先生に3回電話した", "1回目は、音響を確認したかったからだ。3回目は、終了時刻を伝えたかったからだ。",
     "今夜、先生に2回目の電話をかけた"),
    ("夕方、弟に電話を４回かけた", "二度目は、雨を知らせたかったからだ。１回目は、道を確かめたかったからだ。",
     "夕方、弟に3回目の電話をかけた"),
    ("昼、叔母にメールを3通送った", "2通目は、乗り場を伝えたかったからだ。", "昼、叔母に1通目のメールを送った"),
    ("昼休みに祖母に五回電話した", "一度目は、迎えの時刻を確認したかったからだ。四回目は、持ち物について話した。",
     "昼休み、祖母と4回目の電話で持ち物について話した"),
    ("午後、同僚に3通メールを送った", "1通目は、集合時間を伝えたかったからだ。2通目は、招待状を送った。3通目は、地図を添えたかったからだ。",
     "午後、同僚に2通目のメールで招待状を送った"),
    ("朝、兄に四回LINEを送った", "１回目は、出発時刻を伝えたかったからだ。二度目は、集合場所を伝えたかったからだ。",
     "朝、兄に3回目のLINEを送った"),
])
def test_ask_one_missing_reason_preferring_an_explicit_subject(quote, reasons, expected):
    rows = material(source(quote + "。" + reasons))
    result, calls = run(rows, ask(quote=quote))
    assert result.candidate.text == expected + "のは、どんな理由からですか？"
    assert calls[-1][1]["citation"] == quote and calls[-1][1]["body"] == result.candidate.text
    rejected, _ = run(rows, ask(quote=quote), reading={"verdict": "reject", "reason": "already_answered"})
    assert not rejected.candidate


@pytest.mark.parametrize("rest", [
    "", "理由は、短く伝えたかったからだ。", "四通目は、予定を伝えたかったからだ。",
    "三回目は、予定を伝えたかったからだ。", "三通目は、たぶん指定席を知らせたかったからだ。",
    "三通目は、予定を伝えたかったからではない。",
    "1通目は、迎えを頼みたかったからだ。一通目は、駅の場所を聞きたかったからだ。",
    "1通目は、迎えを頼みたかったからだ。２通目は、駅の場所を聞きたかったからだ。三通目は、家を出る時間を伝えたかったからだ。",
    "一通目は、予定を伝えたかったからだ。三通目は、母が送った。",
    "一通目は、予定を伝えたかったからだ。三通目は、資料を送ったわけではない。",
    "一通目は、予定を伝えたかったからだ。その説明は違っていた。",
])
def test_invalid_or_complete_accounts_are_not_reassigned(rest):
    quote = "夜、姉に3通メールを送った"
    result, _ = run(material(source(quote + "。" + rest)), ask(quote=quote))
    assert not result.candidate


@pytest.mark.parametrize("text,quote", [
    ("午後の3通目は姉に電話した。", "午後の3通目は姉に電話した"),
    ("午後の3通目は妹が姉にメールで名簿を送った。", "午後の3通目は妹が姉にメールで名簿を送った"),
    ("午後の3通目は姉にメールで名簿を送ったと聞いた。", "午後の3通目は姉にメールで名簿を送った"),
    ("午後の3通目は姉にメールで名簿を送った。午後の三通目は姉にメールで地図を送った。", "午後の3通目は姉にメールで名簿を送った"),
])
def test_conflicting_contact_number_or_speaker_is_not_used(text, quote):
    result, _ = run(material(source(text)), ask(quote=quote))
    assert not result.candidate


def test_suggestion_keeps_only_a_unique_unexplained_delivery_and_respects_reader():
    text = "。".join((*_DELIVERIES, *_REASONS)) + "。"
    rows = material(source(text))
    result, calls = run(rows, ask(quote=_DELIVERIES[1]), reading={"verdict": "reject", "reason": "already_answered"})
    assert calls[0][1]["unexplained_contact"] == {"source": "r1.thought", "quote": _DELIVERIES[1]}
    assert "unexplained_contact" not in calls[-1][1]["material"]
    assert not result.candidate and result.rejection_stage == "reader"
    skipped, _ = run(rows, {"decision": "skip"})
    assert not skipped.candidate
    changed, _ = run(rows, ask(quote=_DELIVERIES[1]), _DELIVERIES[0] + "のは、どんな理由からですか？")
    assert not changed.candidate


@pytest.mark.parametrize("reasons", [
    (_REASONS[0],),
    (_REASONS[0], "一通目は、時刻を確認したかったからだ"),
    (*_REASONS, "2通目は、入口を知らせたかったからだ"),
    (_REASONS[0], "3通目は、たぶん席の番号を教えたかったからだ"),
    (_REASONS[0], "三回目は、席の番号を教えたかったからだ"),
])
def test_no_unique_suggestion_from_conflicting_or_incomplete_attribution(reasons):
    text = "。".join((*_DELIVERIES, *reasons)) + "。"
    result, calls = run(material(source(text)), {"decision": "skip"})
    assert not result.candidate and "unexplained_contact" not in calls[0][1]


@pytest.mark.parametrize("echo,acceptable", [
    ("昼の 2 通目に同級生に会場の写真をメールで送った", True),
    ("昼の2 通目は同級生に会場の写真をメールで送った", True),
    ("昼の 3 通目に同級生に会場の写真をメールで送った", False),
    ("昼の 2 回目に同級生に会場の写真をメールで送った", False),
    ("夜の 2 通目に同級生に会場の写真をメールで送った", False),
    ("昼の 2 通目に友人に会場の写真をメールで送った", False),
    ("昼の 2 通目に同級生に座席表をメールで送った", False),
    ("昼の 2 通目に同級生に会場の写真をLINEで送った", False),
])
def test_count_spacing_in_writer_never_changes_the_cited_delivery(echo, acceptable):
    text = "。".join((*_DELIVERIES, *_REASONS)) + "。"
    result, calls = run(material(source(text)), ask(quote=_DELIVERIES[1]), echo + "のは、どんな理由からですか？")
    if acceptable:
        assert result.candidate.text == "昼の2通目は、どうして同級生に会場の写真をメールで送ったのですか？"
        assert calls[-1][1]["citation"] == _DELIVERIES[1]
    else:
        assert not result.candidate and result.rejection_stage == "writer"


@pytest.mark.parametrize("second", [
    "昼の2通目は同級生に会場の写真をメールで送った",
    "昼の2通目は同級生にメールで会場の写真を送った",
])
def test_review_checks_five_literal_terms_in_one_delivery_and_can_reject(second):
    text = "。".join((_DELIVERIES[0], second, _DELIVERIES[2], *_REASONS)) + "。"
    result, calls = run(material(source(text)), ask(quote=second),
                        reading={"verdict": "reject", "reason": "unsupported_premise"})
    assert not result.candidate and result.rejection_stage == "reader"
    review = calls[-1][1]
    assert review["delivery"] == {
        "時点": "昼", "順番": "2通目", "相手": "同級生", "送ったもの": "会場の写真", "方法": "メール",
    }
    assert all(term in review["question"] and term in review["citation"] for term in review["delivery"].values())
    assert review["by_occurrence"]["昼の2通目"] == {"actions": [second], "reasons": []}


def test_known_second_reason_stops_before_writing_and_is_kept_separate_in_review():
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _contact_review_occurrences, _numbered_contact_citations,
    )

    supplied = "2通目は、入口の目印を伝えたかったからだ"
    text = "。".join((*_DELIVERIES, *_REASONS, supplied)) + "。"
    result, calls = run(material(source(text)), ask(quote=_DELIVERIES[1]))
    assert result.plan_rejection_reason == "known_reason" and len(calls) == 1
    rows = _contact_review_occurrences(_numbered_contact_citations(text))
    assert rows["昼の2通目"] == {"actions": [_DELIVERIES[1]], "reasons": [supplied]}
    assert rows["昼の1通目"]["reasons"] == [_REASONS[0]]
    assert rows["昼の3通目"]["reasons"] == [_REASONS[1]]


@pytest.mark.parametrize("supplied,accepted", [("", True), ("2通目は、入口の目印を伝えたかったからだ。", False)])
def test_an_accepting_reader_cannot_override_the_authors_explicit_reason(supplied, accepted):
    from cocolon_meaning_experience_engine.deep_insight_question import (
        _confirm_reading, _read_plan, prepare_question_material,
    )

    text = "。".join((*_DELIVERIES, *_REASONS)) + "。" + supplied
    _, sources = prepare_question_material(material(source(text)), lane="records", theme=None)
    plan = _read_plan(ask(quote=_DELIVERIES[1]), lane="records", sources=sources)
    response = '{"verdict":"accept","focus":"REASON","condition":"","premise_supported":true,"new_information":true}'
    assert _confirm_reading(response, plan) is accepted
