"""Keep the listener, topic and answered consultation together across both lanes."""
import asyncio

import pytest

import analysis_cumulative_service as maps
import test_deep_insight_reply_changes as replies
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import (
    ANSWER_ID, STAMP, VERSION, ask, material, run, select_theme_angle, source, theme_run,
)


_FIRST = "先輩から発表時間について相談された。事情を知りたかったので、私は最後まで話を聞いた。"
_SECOND = "後輩から発表時間について相談された。私はじっくり話を聞いた。"
_QUESTION = "後輩から発表時間について相談されたとき、どうしてじっくり話を聞いたのですか？"
_OLD = "相手が話しやすいように、まず何をしますか？"


_LISTENING = "相手が話を聞いてほしそうなとき、その人が話しやすいように、あなたはまず何をしますか？"


def test_map_evidence_preserves_who_asked_and_who_listened(choice_sql_source, monkeypatch):
    monkeypatch.setattr(replies, "select_theme_angle", lambda scene, _: select_theme_angle(scene, "first_action"))
    premium, call, answers = replies._save_deep_answers(
        choice_sql_source, monkeypatch, quote="後輩から発表時間について相談され、私はじっくり話を聞いた",
        record_target=_QUESTION, scene="listening", theme_body=_OLD,
        answers_by_lane=[
            ("theme", _FIRST),
            ("records", "後輩から発表時間について相談された。都合を確認したかったので、私はじっくり話を聞いた。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (plus, premium):
        edge, = current["meta"]["edges"]
        assert {edge["from_ref"], edge["to_ref"]} == {n["node_ref"] for n in current["meta"]["nodes"]}
        expected = {_LISTENING: ("先輩", "事情を知りたかった"), _QUESTION: ("後輩", "都合を確認したかった")}
        remaining = answers.copy()
        for node in current["meta"]["nodes"]:
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            question, answer = remaining.pop(item["id"])
            assert item["deep_insight"] == dict(question_text=question, answer_text=answer)
            person, why = expected.pop(question)
            assert answer == node["explanation"] and answer.startswith(person)
            assert node["title"] == f"発表時間について{person}の話を聞いた"
            assert why in answer and why in current["content_text"] and why in edge["explanation"]
            assert question not in current["content_text"]
            assert (why in "".join(node["context"])) == (current is premium)
        assert not remaining and not expected


@pytest.mark.parametrize("scene,angle,old,new", [
    ("listening", "first_action", _OLD, _LISTENING),
    ("advice", "cue", "相手の希望を知るために、どんなことを聞いてみたいですか？",
     "親しい人から悩みを打ち明けられたとき、あなたに何をしてほしいかを知るために、相手にどんなことを尋ねますか？"),
])
def test_theme_question_distinguishes_listener_from_speaker(scene, angle, old, new):
    result, _ = theme_run("人間関係", old, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == new


def test_same_subject_different_speakers_keep_their_own_reason_and_citation():
    text = _FIRST + _SECOND
    for quote in ("私はじっくり話を聞いた", "じっくり話を聞いた"):
        result, calls = run(material(source(text)), ask(quote=quote), "じっくり話を聞いたのは、どんな理由からですか？")
        review = calls[-1][1]
        assert result.candidate.text == review["question"] == _QUESTION
        receipt = result.candidate.receipt
        assert text[receipt["start"]:receipt["end"]] == review["citation"] == "私はじっくり話を聞いた"
        first, = review["other_consultations"]
        second = review["consultation"]
        assert first["相手"] == "先輩" and "事情" in first["reasons"][0]
        assert second["相手"] == "後輩" and not second["reasons"]
    known, calls = run(material(source(text)), ask(quote="私は最後まで話を聞いた"))
    assert known.plan_rejection_reason == "known_reason" and len(calls) == 1
    other, _ = run(material(source(text)), ask(quote="後輩から発表時間について相談された"))
    assert other.plan_rejection_reason == "foreign_actor"


def test_previously_answered_stays_visible_to_the_independent_reader():
    prior = [{"id": ANSWER_ID, "source_version": VERSION, "question_text": "そのとき、何が気になりましたか？",
              "answer_text": "後輩の都合を確認したかったので、じっくり話を聞きました。", "answered_at": STAMP}]
    result, calls = run(material(source(_FIRST + _SECOND), prior=prior), ask(quote="私はじっくり話を聞いた"),
                        reading={"verdict": "reject", "reason": "already_answered"})
    assert not result.candidate and result.rejection_stage == "reader"
    assert calls[-1][1]["material"]["previous_questions"][0]["answer_source"] == "a1"


def test_own_consultation_keeps_separate_reasons_in_both_record_fields():
    actions = "私は姉に進路について相談した。私は兄に進路について相談した。"
    why = "姉に進路について相談したのは、経験を聞きたかったからだ。"
    for row, key in [(source(actions + why), "r1.thought"), (source(actions, action=why), "r1.thought"),
                     (source(why, action=actions), "r1.action")]:
        known, _ = run(material(row), ask(quote="私は姉に進路について相談した", source=key))
        assert known.plan_rejection_reason == "known_reason"
        unknown, _ = run(material(row), ask(quote="私は兄に進路について相談した", source=key))
        assert unknown.candidate.text == "進路について、どうして兄に相談したのですか？"


@pytest.mark.parametrize("again", ["", "もう一度"])
def test_return_to_an_earlier_subject_does_not_invent_a_count(again):
    first = "私は姉に進路について相談した。私は兄に住居について相談した。"
    last = f"進路の話に戻って、私は姉に{again}相談した"
    result, _ = run(material(source(first + last + "。")), ask(quote=last))
    assert result.candidate.text == f"進路の話に戻ったとき、どうして姉に{again}相談したのですか？"
    reason = last.replace("私は", "私が") + "のは、経験を聞きたかったからだ。"
    known, _ = run(material(source(first + last + "。", action=reason)), ask(quote=last))
    assert known.plan_rejection_reason == "known_reason"


@pytest.mark.parametrize("context,quote", [
    ("先輩から発表時間について相談された。後輩から発表時間について相談された。", "発表時間の話に戻り、話を聞いた"),
    ("先輩から発表時間について相談された。後輩から発表時間について相談された。", "私は話を聞いた"),
    ("私は父に家賃について相談した。私は母に引越しについて相談した。", "家賃の話に戻り、もう一度相談した"),
    ("私は父に家賃について相談した。私は母に引越しについて相談した。家賃の話に戻った。", "もう一度相談した"),
    ("私は父に家賃について相談した。私は母に引越しについて相談した。", "家賃の話に戻って、私は母に相談した"),
    ("", "先輩から発表時間について相談され、弟が話を聞いた"),
])
def test_ambiguous_return_or_different_listener_is_not_a_personal_reason(context, quote):
    result, calls = run(material(source(context + quote + "。")), ask(quote=quote))
    assert not result.candidate and len(calls) == 1


@pytest.mark.parametrize("reason", [
    "後輩から発表時間について相談されたとき、じっくり話を聞いたのは、都合を確認したかったからだ。",
    "後輩から発表時間について相談された。私は都合を確認したかったので、じっくり話を聞いた。",
])
def test_matching_answer_in_the_sibling_field_only_applies_to_that_person(reason):
    quote = "私はじっくり話を聞いた"
    result, _ = run(material(source(_SECOND, action=reason)), ask(quote=quote))
    assert result.plan_rejection_reason == "known_reason"
    other, _ = run(material(source(_SECOND, action=reason.replace("後輩", "先輩"))), ask(quote=quote))
    assert other.candidate.text == _QUESTION


def test_wrong_listener_and_later_correction_do_not_become_a_grounded_question():
    plan = ask(quote="私はじっくり話を聞いた")
    wrong, _ = run(material(source(_FIRST + _SECOND)), plan, "先輩の話を聞いたのは、どんな理由からですか？")
    assert not wrong.candidate
    corrected, _ = run(material(source(_FIRST + _SECOND + "訂正。後輩ではなく同級生だった。")), plan)
    assert not corrected.candidate


@pytest.mark.parametrize("explanation", [
    "印刷の話に戻って、相談したのは日程を聞きたかったからだ。",
    "印刷の話に戻ると、日程を聞きたかったからだ。",
])
def test_resumed_reason_stays_with_an_unambiguous_earlier_topic(explanation):
    first = "私は先輩に印刷の相談をした"
    other = "私は後輩に製本の相談をした"
    result, _ = run(material(source(f"{first}。{other}。{explanation}")), ask(quote=first))
    assert result.plan_rejection_reason == "known_reason"
    remaining, _ = run(material(source(f"{first}。{other}。{explanation}")), ask(quote=other))
    assert remaining.candidate.text == "製本について、どうして後輩に相談したのですか？"
    same = other.replace("製本", "印刷")
    ambiguous, _ = run(material(source(f"{first}。{same}。{explanation}")), ask(quote=first))
    assert not ambiguous.candidate and ambiguous.plan_rejection_reason == "quote_unbound"


@pytest.mark.parametrize("quote,rest", [
    ("朝、私は叔父に三回電話した", "別件で兄にメールを送った。叔父への電話の話に戻ると、電話したのは部屋を確認したかったからだ。"),
    ("私は昼、父に4通メールを送った", "途中で原稿を整理した。メールの話に戻り、部数を確認したかったからだ。"),
    ("私は夕方、兄に電話を三回かけた", "途中で小包を受け取った。兄への電話の話に戻って、集合時間を聞きたかったからだ。"),
    ("夜、私は先輩にメールを四通送った", "途中で小包を受け取った。メールの話に戻って、原稿の締切を伝えたかったからだ。"),
    ("私は朝、友達にLINEを3回送った", "途中で小包を受け取った。LINEに話を戻すと、道を確認したかったからだ。"),
    ("私は朝、友達にLINEを二通送った", "途中で小包を受け取った。LINEに話を戻すと、道を確認したかったからだ。"),
])
def test_return_to_unnumbered_contact_reason_never_guesses_which_one(quote, rest):
    result, _ = run(material(source(quote + "。" + rest)), ask(quote=quote))
    assert not result.candidate and result.plan_rejection_reason == "quote_unbound"
