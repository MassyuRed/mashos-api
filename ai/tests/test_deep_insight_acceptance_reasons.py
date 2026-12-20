"""The fact of saying yes does not identify the author's reason."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, _EARLIER_RESPONSIBILITIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import (
    ANSWER_ID, STAMP, VERSION, ask, material, run, select_theme_angle, source, theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers


_EVENT = "月曜、館長に頼まれて、私は展示の案内を引き受けた"
_ROLE = "部下ならすぐ応じるものだと思った"
_INTEREST = "一度やってみたかった仕事だった"
_RECORD = f"「{_EVENT}」と書いていましたが、そのとき、引き受けると決めたのはなぜですか？"
_THEME = "人から頼み事を受けたとき、引き受けるかどうかの決め手は何ですか？"


@pytest.mark.parametrize("clip", ["引き受けた", "展示の案内を引き受けた", _EVENT])
def test_keep_the_occasion_and_task_without_suggesting_a_reason(clip):
    data = material(source(_EVENT + "。"))
    result, calls = run(data, ask(quote=clip), "そうしたのはなぜですか？")
    assert result.candidate.text == _RECORD
    assert calls[-1][1]["citation"] == _EVENT
    assert result.candidate.receipt["start"] == 0 and result.candidate.receipt["end"] == len(_EVENT)
    assert not run(data, ask(quote=clip), reading={"verdict": "reject"})[0].candidate


def test_the_model_may_echo_the_request_but_may_not_change_the_person_or_task():
    plan = ask(quote="館長に頼まれて、私は展示の案内を引き受けた", ask="館長に頼まれた展示の案内を引き受けた理由")
    data = material(source(_EVENT + "。"))
    echo = "館長に頼まれて展示の案内を引き受けたのは、どんな理由からですか？"
    result, calls = run(data, plan, echo)
    assert result.candidate.text == _RECORD and calls[-1][1]["question"] == _RECORD
    for changed in (echo.replace("館長", "先輩"), echo.replace("展示", "受付"), "金曜、" + echo):
        result, calls = run(data, plan, changed)
        assert result.rejection_stage == "writer" and len(calls) == 2


@pytest.mark.parametrize("note,other", [
    (_EVENT + "。" + _ROLE + "。", None),
    (_EVENT + "。" + _INTEREST + "。", None),
    ("部下ならすぐ応じるものだと思って、展示の案内を引き受けた。", None),
    (_EVENT + "。引き受けたのは" + _ROLE + "から。", None),
    (_EVENT + "。", "月曜に展示の案内を引き受けたのは、" + _ROLE + "からです。"),
    (_EVENT + "。", "引き受けたのは" + _INTEREST + "からです。"),
])
def test_do_not_repeat_the_question_when_the_writer_has_explained(note, other):
    plan = ask(quote="展示の案内を引き受けた")
    result, calls = run(material(source(note, action=other)), plan)
    assert result.plan_rejection_reason == "known_reason" and len(calls) == 1


@pytest.mark.parametrize("other", [
    "金曜に展示の案内を引き受けたのは、" + _ROLE + "からです。",
    "金曜は展示の案内を引き受けた。" + _INTEREST + "。",
    "展示の案内を引き受けたのは、たぶん時間があったから。",
    "先輩が引き受けたのは" + _INTEREST + "から。",
    "引き受けたのは時間があったから。訂正。これは先輩の話です。",
])
def test_do_not_assign_a_different_or_qualified_reason_to_this_reply(other):
    result, _ = run(material(source(_EVENT + "。", action=other)), ask(quote=_EVENT))
    assert result.candidate.text == _RECORD


@pytest.mark.parametrize("text", [
    "昨日は私の代わりに他の人が展示の案内を引き受けた。",
    "館長が展示の案内を引き受けた。",
    "展示の案内を引き受けたと聞いた。",
])
def test_another_person_is_not_the_writer(text):
    result, _ = run(material(source(text)), ask(quote="展示の案内を引き受けた"))
    assert not result.candidate


@pytest.mark.parametrize("motive", [_ROLE, _INTEREST + "からです"])
def test_an_emlis_answer_only_resolves_its_record(motive):
    pair = {"id": ANSWER_ID, "source_version": VERSION, "answered_at": STAMP,
            "question": "展示の案内を引き受けたのはなぜですか？", "answer": motive + "。"}
    answered = source(_EVENT + "。", emlis_answered_questions=[pair])
    result, calls = run(material(answered), ask(quote=_EVENT))
    assert result.plan_rejection_reason == "known_reason" and len(calls) == 1
    different = dict(pair, question="金曜に展示の案内を引き受けたのはなぜですか？")
    result, _ = run(material(source(_EVENT + "。", emlis_answered_questions=[different])), ask(quote=_EVENT))
    assert result.candidate.text == _RECORD
    friday = _EVENT.replace("月曜", "金曜")
    result, _ = run(material(source(friday + "。", id=ANSWER_ID), answered), ask(quote=friday))
    assert result.candidate.text == _RECORD.replace("月曜", "金曜")


@pytest.mark.parametrize("pos,body", [
    (("人間関係", "favors", "priority"), "引き受けるかどうかの決め手は何ですか？"),
    (("これからのこと", "new_role", "priority"), "やってみたい役割がいくつかあれば、何を決め手に一つ選びますか？"),
    (("これからのこと", "new_role", "boundary"), "どんな仕事までなら、自分で責任を持って引き受けられそうですか？"),
])
def test_reviewed_theme_wording_and_exact_history_only(pos, body):
    theme, scene, angle = pos
    prior = _EARLIER_RESPONSIBILITIES[pos]
    lead = THEME_SCENES[theme][scene] + "、"
    result, calls = theme_run(theme, prior, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == lead + body and calls[-1][1]["body"] == body
    assert THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + prior] == lead + body
    assert (theme, "例えば、" + lead + prior) not in THEME_DISPLAY_WORDING_CORRECTIONS


def test_saved_answers_keep_their_own_reason_in_both_map_views(choice_sql_source, monkeypatch):
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="展示の案内を引き受けた", record_text=_EVENT + "。",
        scene="favors", theme_body="引き受けるかどうか、何を一番重視して決めますか？", record_target=_RECORD,
        answers_by_lane=[
            ("records", _ROLE + "ので、月曜は展示の案内を引き受けた。"),
            ("theme", _INTEREST + "ので、金曜は展示の案内を引き受けた。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (premium, plus):
        edge, = current["meta"]["edges"]
        assert edge["relation_kind"] == "CONTEXT_CONTRAST"
        nodes = current["meta"]["nodes"]
        assert {edge["from_ref"], edge["to_ref"]} == {n["node_ref"] for n in nodes}
        remaining = answers.copy()
        reasons = {_RECORD: _ROLE, _THEME: _INTEREST}
        for node in nodes:
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            issued, answer = remaining.pop(item["id"])
            assert item["deep_insight"] == dict(question_text=issued, answer_text=answer)
            reason = reasons.pop(issued)
            assert node["explanation"] == answer and reason in answer
            assert reason in current["content_text"] and reason in edge["explanation"]
            assert issued not in current["content_text"]
            assert node["title"] == reason
            if current is premium:
                day = "月曜" if issued == _RECORD else "金曜"
                assert node["summary"] == day + "は展示の案内を引き受けました。"
                assert node["context"] == ["引き受けた理由", reason]
            else:
                assert not node["context"]
        assert not remaining and not reasons
