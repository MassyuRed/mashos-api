"""Keep the exact occurrence when time, person and channel are repeated."""
import asyncio
import hashlib

import pytest

import analysis_cumulative_service as maps
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers


def test_map_distinguishes_numbered_answers_for_the_same_time_person_and_method(choice_sql_source, monkeypatch):
    question = "夕方、2回目も父に電話したのは、どんな理由からですか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="夕方の2回目も父に電話した",
        record_target=question, scene="contact_channel", theme_body="どちらにするかは、何を決め手にしますか？",
        answers_by_lane=[
            ("theme", "夕方の1回目は、入場口を確認したかったので、父に電話した。"),
            ("records", "夕方の2回目は、落とし物を知らせたかったので、父に電話した。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (plus, premium):
        text = current["content_text"]
        expected = {
            "夕方の1回目、父に電話した": ("何を決め手にしますか？", "入場口を確認したかった"),
            "夕方の2回目、父に電話した": (question, "落とし物を知らせたかった"),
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


@pytest.mark.parametrize("text,quote,asked,lead", [
    ("午後の一度目は友人にメールを送った。午後の二度目も友人にメールを送った。",
     "午後の二度目も友人にメールを送った", "二度目も友人にメールを送った", "午後、二度目も友人にメールを送った"),
    ("夕方の1回目は父に電話した。夕方の2回目も父に電話した。",
     "夕方の2回目も父に電話した", "2回目も父に電話した", "夕方、2回目も父に電話した"),
    ("朝、１回目は兄にLINEを送りました。朝、２回目も兄にLINEを送りました。",
     "朝、２回目も兄にLINEを送りました", "２回目も兄にLINEを送りました", "朝、２回目も兄にLINEを送った"),
    ("夜に一度目は姉に電話した。夜に二度目も姉に電話した。",
     "夜に二度目も姉に電話した", "二度目も姉に電話した", "夜、二度目も姉に電話した"),
    ("夕方に父に電話した。夕方にもう一度父に電話した。",
     "夕方にもう一度父に電話した", "もう一度父に電話した", "夕方、もう一度父に電話した"),
    ("16時の1回目は先生にメールを送りました。16時の2回目も先生にメールを送りました。",
     "16時の2回目も先生にメールを送りました", "2回目も先生にメールを送りました", "16時、2回目も先生にメールを送った"),
])
def test_retain_period_and_repeat_in_review_receipt_and_question(text, quote, asked, lead):
    for clip in (quote, asked):
        result, calls = run(material(source(text)), ask(quote=clip))
        question = lead + "のは、どんな理由からですか？"
        assert result.candidate.text == calls[-1][1]["question"] == question
        assert calls[-1][1]["citation"] == quote
        receipt = result.candidate.receipt
        assert text[receipt["start"]:receipt["end"]] == quote
        assert receipt["literal_sha256"] == hashlib.sha256(quote.encode()).hexdigest()


@pytest.mark.parametrize("reason", [
    "昼休みの1回目に祖父に電話したのは、映画の開始時刻を聞きたかったからだ。",
    "昼休み、一度目に祖父に電話したのは、映画の開始時刻を聞きたかったからだ。",
    "一度目に祖父に電話したのは、映画の開始時刻を聞きたかったからだ。",
    "１回目は、映画の開始時刻を聞きたかったからだ。",
    "一度目の理由は、映画の開始時刻を聞きたかったからだ。",
    "昼休みの一度目に祖父に電話をかけたのは、映画の開始時刻を聞きたかったからだ。",
    "1回目は、映画の開始時刻を知らせたかったからだ。",
])
def test_known_reason_belongs_only_to_the_right_numbered_contact(reason):
    first, second = "昼休みの1回目は祖父に電話した", "昼休みの2回目も祖父に電話した"
    text = first + "。" + second + "。"
    for row, key in [(source(text + reason), "r1.thought"), (source(text, action=reason), "r1.thought"),
                     (source(reason, action=text), "r1.action")]:
        skipped, calls = run(material(row), ask(quote=first, source=key))
        assert skipped.plan_rejection_reason == "known_reason" and len(calls) == 1
        result, _ = run(material(row), ask(quote=second, source=key))
        assert result.candidate.text == "昼休み、2回目も祖父に電話したのは、どんな理由からですか？"


@pytest.mark.parametrize("reason", [
    "朝の1回目に祖父に電話したのは、映画の開始時刻を聞きたかったからだ。",
    "昼休みの1回目に祖母に電話したのは、映画の開始時刻を聞きたかったからだ。",
    "昼休みの1回目に祖父にメールを送ったのは、映画の開始時刻を聞きたかったからだ。",
    "一度目は、たぶん映画の開始時刻を聞きたかったからだ。",
    "一度目は、映画の開始時刻を聞きたかったからではない。",
    "夕方の1回目に祖父に電話した。一度目は、映画の開始時刻を聞きたかったからだ。",
])
def test_do_not_assign_an_uncertain_reason_or_a_reason_from_another_sequence(reason):
    first = "昼休みの1回目は祖父に電話した"
    text = first + "。昼休みの2回目も祖父に電話した。"
    result, _ = run(material(source(text + reason)), ask(quote=first))
    assert result.candidate.text == "昼休み、祖父に1回目の電話をかけたのは、どんな理由からですか？"


@pytest.mark.parametrize("text,clip", [
    ("夕方の1回目は父に電話した。夕方の１回目も父に電話した。", "夕方の１回目も父に電話した"),
    ("夕方の1回目は父に電話した。夕方の一度目も父に電話をかけました。", "夕方の一度目も父に電話をかけました"),
    ("夕方の2回目は父に電話した。夕方、二度目も父に電話した。", "夕方、二度目も父に電話した"),
    ("夕方の1回目は父に電話し、夕方の一度目も父に電話した。", "夕方の一度目も父に電話した"),
    ("夕方の2回目は姉が父に電話した。", "夕方の2回目は姉が父に電話した"),
    ("夕方の2回目も父に電話したわけではない。", "夕方の2回目も父に電話した"),
    ("夕方の2回目も父に電話したらしい。", "夕方の2回目も父に電話した"),
    ("夜も父に電話した。夜も父に電話した。", "夜も父に電話した"),
])
def test_do_not_invent_an_order_or_actor(text, clip):
    result, _ = run(material(source(text)), ask(quote=clip))
    assert not result.candidate


def test_recover_only_the_remaining_explicit_occurrence_and_keep_review_veto():
    text = "夕方の1回目は父に電話した。夕方の2回目も父に電話した。夕方の一度目に父に電話したのは、入場口を確認したかったからだ。"
    plan = ask(quote="夕方の一度目に父に電話したのは")
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == "夕方、2回目も父に電話したのは、どんな理由からですか？"
    assert calls[1][1]["quote"] == calls[-1][1]["citation"] == "夕方の2回目も父に電話した"
    rejected, _ = run(material(source(text)), plan, reading={"verdict": "reject", "reason": "already_answered"})
    assert not rejected.candidate
    changed, _ = run(material(source(text)), plan, "夕方の1回目は父に電話したのは、どんな理由からですか？")
    assert not changed.candidate


@pytest.mark.parametrize("quote,reason,expected", [
    ("夕方に母に2回電話した", "1回目は、待ち合わせの時間を確認したかったからだ。", "夕方、母に2回目の電話をかけた"),
    ("朝に上司に電話を２回かけた", "２回目は、列車の遅れを知らせたかったからです。", "朝、上司に1回目の電話をかけた"),
    ("朝、同僚にメールを二度送った", "一度目は、乗車する列車を伝えたかったからです。", "朝、同僚に2回目のメールを送った"),
    ("夜に兄に二回LINEを送った", "2回目は、座席を変更したかったからだ。", "夜、兄に1回目のLINEを送った"),
])
def test_only_unexplained_occurrence_in_an_explicit_count_of_two(quote, reason, expected):
    result, calls = run(material(source(quote + "。" + reason)), ask(quote=quote))
    assert result.candidate.text == expected + "のは、どんな理由からですか？"
    assert calls[-1][1]["citation"] == quote
    assert calls[-1][1]["body"] == calls[-1][1]["question"] == result.candidate.text


@pytest.mark.parametrize("rest", [
    "",
    "理由は、落とし物を届けたかったからだ。",
    "1回目は、多分落とし物を届けたかったからだ。",
    "1回目は、落とし物を届けたかったからではない。",
    "1回目は、落とし物を届けたかったからだ。2回目は、乗る電車を知らせたかったからだ。",
    "1回目は、落とし物を届けたかったからだ。その説明は違っていた。",
    "姉も母に2回電話した。1回目は、落とし物を届けたかったからだ。",
])
def test_ambiguous_or_already_explained_count_is_not_reassigned(rest):
    quote = "夕方に母に2回電話した"
    result, _ = run(material(source(quote + "。" + rest)), ask(quote=quote))
    assert not result.candidate


@pytest.mark.parametrize("ask_text,selected", [
    ("午後の二度目のメールを送った理由", True),
    ("午後の二度目に友人にメールを送った理由", True),
    ("午後の二度目に同僚にメールを送った理由", False),
    ("午後の一度目のメールを送った理由", False),
    ("午前中の二度目のメールを送った理由", False),
    ("午後の二度目の電話をかけた理由", False),
    ("引用した内容の理由", False),
])
def test_selector_quoting_explanation_must_name_the_other_exact_time_and_method(ask_text, selected):
    quote = "午後の一度目に友人にメールを送ったのは、持ち物を伝えたかったからだ"
    actual = "午後の二度目も友人にメールを送った"
    rows = material(source("午後の一度目は友人にメールを送った。" + actual + "。" + quote + "。"))
    result, calls = run(rows, ask(quote=quote, ask=ask_text))
    if selected:
        assert result.candidate.text == "午後、二度目も友人にメールを送ったのは、どんな理由からですか？"
        assert calls[1][1]["quote"] == calls[-1][1]["citation"] == actual
    else:
        assert result.plan_rejection_reason == "known_reason" and len(calls) == 1


@pytest.mark.parametrize("first,second,reason", [
    ("夜、祖母に１回目の電話をかけた", "夜、祖母に2回目の電話をかけた",
     "夜、祖母に一度目の電話をかけたのは、持ち物を確認したかったからだ。"),
    ("午後、同級生に一通目のメールを送った", "午後、同級生に二通目のメールを送った",
     "1通目は、持ち物を確認したかったからだ。"),
])
def test_occurrence_after_recipient_also_binds_only_the_right_reason(first, second, reason):
    text = first + "。" + second + "。" + reason
    earlier, _ = run(material(source(text)), ask(quote=first))
    assert earlier.plan_rejection_reason == "known_reason"
    later, calls = run(material(source(text)), ask(quote=second))
    assert later.candidate.text == second + "のは、どんな理由からですか？"
    assert calls[-1][1]["citation"] == second


@pytest.mark.parametrize("unit,order,expected", [
    ("通", "一通目", "2通目"), ("通", "２通目", "1通目"),
    ("通", "一回目", None), ("回", "1通目", None),
])
def test_number_of_messages_is_not_a_number_of_calls(unit, order, expected):
    quote = f"昼、後輩に2{unit}メールを送った"
    reason = order + "は、必要な書類を確認したかったからです。"
    result, _ = run(material(source(quote + "。" + reason)), ask(quote=quote))
    if expected:
        assert result.candidate.text == f"昼、後輩に{expected}のメールを送ったのは、どんな理由からですか？"
    else:
        assert not result.candidate


def test_independent_review_sees_each_literal_occurrence_and_original_material():
    first = "午後の一度目は友人にメールを送った"
    second = "午後の二度目も友人にメールを送った"
    reason = "午後の一度目に友人にメールを送ったのは、持ち物を伝えたかったからだ"
    text = "。".join((first, second, reason)) + "。"
    result, calls = run(material(source(text)), ask(quote=reason, ask="午後の二度目のメールを送った理由"),
                        reading={"verdict": "reject", "reason": "already_answered"})
    assert result.rejection_stage == "reader" and not result.candidate
    review = calls[-1][1]
    assert review["by_occurrence"] == {"午後の一度目": [first, reason], "午後の二度目": [second]}
    assert review["material"]["sources"]["r1.thought"]["text"] == text
