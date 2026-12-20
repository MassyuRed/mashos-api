"""Keep separate occasions, stated reasons and the saved answers aligned."""
import asyncio
import hashlib

import pytest

import analysis_cumulative_service as maps
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers


def test_map_distinguishes_two_answers_about_the_same_person_and_channel(choice_sql_source, monkeypatch):
    question = "夜も弟に電話したのは、どんな理由からですか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="夜も弟に電話した",
        record_target=question, scene="contact_channel", theme_body="どちらにするかは、何を決め手にしますか？",
        answers_by_lane=[
            ("theme", "朝は、集合場所を確認したかったので、弟に電話した。"),
            ("records", "夜は、到着を知らせたかったので、弟に電話した。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (plus, premium):
        text = current["content_text"]
        expected = {
            "朝、弟に電話した": ("何を決め手にしますか？", "集合場所を確認したかった"),
            "夜、弟に電話した": (question, "到着を知らせたかった"),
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
            assert answer.startswith(title[0] + "は、" + reason)
            assert reason in text and reason in node["explanation"] and reason in edge["explanation"]
            assert node["context"] == (["選んだ理由", title[0] + "は" + reason] if current is premium else [])
        assert not remaining


@pytest.mark.parametrize("text,quote,lead", [
    ("朝は姉に電話した。夕方も姉に電話した。", "朝は姉に電話した", "朝、姉に電話した"),
    ("昼に妹に電話をかけた。夜も妹に電話をかけた。", "夜も妹に電話をかけた", "夜も妹に電話をかけた"),
    ("1回目は部長にメールを送った。2回目も部長にメールを送った。", "2回目も部長にメールを送った", "2回目も部長にメールを送った"),
    ("8時に夫にLINEを送りました。10時にも夫にLINEを送りました。", "10時にも夫にLINEを送りました", "10時も夫にLINEを送った"),
    ("友人に電話した。もう一度友人に電話した。", "もう一度友人に電話した", "もう一度、友人に電話した"),
])
def test_time_person_and_action_appear_once_and_refer_to_the_same_event(text, quote, lead):
    result, calls = run(material(source(text)), ask(quote=quote), "そうしたのはなぜですか？")
    final = lead + "のは、どんな理由からですか？"
    assert result.candidate.text == final
    receipt = result.candidate.receipt
    assert text[receipt["start"]:receipt["end"]] == quote
    assert receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()
    assert calls[-1][1]["question"] == calls[-1][1]["body"] == final
    assert calls[-1][1]["citation"] == quote


@pytest.mark.parametrize("when,known,unknown,lead", [
    ("朝", "朝は姉に電話した", "夕方も姉に電話した", "夕方も姉に電話した"),
    ("夕方", "夕方も姉に電話した", "朝は姉に電話した", "朝、姉に電話した"),
])
def test_do_not_transfer_a_known_reason_between_occasions(when, known, unknown, lead):
    text = "朝は姉に電話した。夕方も姉に電話した。"
    reason = when + "に姉に電話したのは、新幹線の座席を確かめたかったからだ。"
    for row, key in [(source(text + reason), "r1.thought"), (source(reason, action=text), "r1.action"),
                     (source(text, action=reason), "r1.thought")]:
        skipped, calls = run(material(row), ask(source=key, quote=known))
        assert skipped.plan_rejection_reason == "known_reason" and len(calls) == 1
        result, _ = run(material(row), ask(source=key, quote=unknown))
        assert result.candidate.text == lead + "のは、どんな理由からですか？"


def test_restoring_a_pair_requires_an_explicit_target():
    text = "午前中に同僚にメールを送り、午後にも同僚にメールを送った"
    rows = material(source(text + "。"))
    for clip in [text, "午前中に同僚にメールを送り"]:
        result, _ = run(rows, ask(quote=clip))
        assert not result.candidate
    result, calls = run(rows, ask(quote="午後にも同僚にメールを送った"))
    assert result.candidate.text == "午後も同僚にメールを送ったのは、どんな理由からですか？"
    assert calls[-1][1]["citation"] == text


@pytest.mark.parametrize("text,quote", [
    ("朝は姉に電話した。夜も姉に電話したわけではない。", "夜も姉に電話した"),
    ("夜は兄が姉に電話した。", "夜は兄が姉に電話した"),
    ("夜は彼が姉に電話した。", "夜は彼が姉に電話した"),
    ("夜も姉に電話したと聞いた。", "夜も姉に電話した"),
    ("夜も姉に手紙を書いた？", "夜も姉に手紙を書いた"),
    ("夜も姉にLINEを送ったかもしれない。", "夜も姉にLINEを送った"),
    ("叔母が夜も姉に手紙を書いた。", "夜も姉に手紙を書いた"),
    ("姉に電話した。姉に電話した。", "姉に電話した"),
    ("朝は姉に電話した。朝も姉に電話した。", "朝も姉に電話した"),
])
def test_no_question_about_a_reported_denied_or_ambiguous_event(text, quote):
    result, _ = run(material(source(text)), ask(quote=quote))
    assert not result.candidate


def test_only_unexplained_contact_is_checked_by_writer_and_reader():
    text = "昼休みは先輩に電話した。夜も先輩に電話した。昼休みに先輩に電話したのは、会議室を確認したかったからだ。"
    plan = ask(quote="昼休みに先輩に電話したのは", ask="会議室を確認したかった理由")
    question = "夜も先輩に電話したのは、どんな理由からですか？"
    result, calls = run(material(source(text)), plan, question)
    assert result.candidate.text == question
    assert calls[1][1]["quote"] == calls[-1][1]["citation"] == "夜も先輩に電話した"
    assert calls[-1][1]["question"] == question
    receipt = result.candidate.receipt
    assert text[receipt["start"]:receipt["end"]] == "夜も先輩に電話した"
    rejected, _ = run(material(source(text)), plan, question, reading={"verdict": "reject", "reason": "already_answered"})
    assert not rejected.candidate
    changed, _ = run(material(source(text)), plan, question.replace("夜も", "昼休みは"))
    assert not changed.candidate


@pytest.mark.parametrize("other", [
    "夜も上司に電話した。",
    "夜も先輩にメールを送った。",
    "夜は同僚が先輩に電話した。",
    "夜も先輩に電話したらしい。",
    "夜も先輩に電話した。翌日も先輩に電話した。",
    "夜も先輩に電話した。夜に先輩に電話したのは、忘れ物を知らせたかったからだ。",
])
def test_no_automatic_change_of_recipient_method_or_uncertain_event(other):
    text = "昼休みは先輩に電話した。" + other + "昼休みに先輩に電話したのは、会議室を確認したかったからだ。"
    result, calls = run(material(source(text)), ask(quote="昼休みに先輩に電話したのは"))
    assert not result.candidate and len(calls) == 1
