"""Keep a routine for starting a task separate from the reason for declining a study group."""

import asyncio

import analysis_cumulative_service as maps
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_decisions import task_replies
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_if_routes import OWNER
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    source,
    theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = "仕事・学び"
_OLD = "まずどんな準備から始めますか？"
_OLD_LEAD = "集中が途切れやすい日に勉強や作業を始めるとき、"
_CURRENT = "集中が途切れやすい日は、勉強や作業の前にまずどんな準備をしますか？"
_RECORD = "友人から勉強会に誘われた。当日の持ち物と予習の範囲を確認してから断った。"
_QUESTION = "友人から勉強会に誘われ、当日の持ち物と予習の範囲を確認したあと、断ったのはなぜですか？"
_REASON = "予習する時間が取れそうになかったからです。"
_ANSWER = "スマホの通知を切ります。"


def test_reflection_and_first_preparation_stay_distinct_through_both_projections(
    choice_sql_source, monkeypatch
):
    db = choice_sql_source
    sql_script(db, "20261121194000_deep_insight_question_by_id.sql")
    saved, call, answers = _save_deep_answers(
        db,
        monkeypatch,
        quote="断った",
        record_text=_RECORD,
        record_target=_QUESTION,
        scene="routine",
        theme_name=_THEME,
        theme_angle="first_action",
        theme_body=_OLD,
        answers_by_lane=[("records", _REASON), ("theme", _ANSWER)],
    )
    for tier in ("plus", "premium"):
        _execute(
            db,
            "update public.profiles set subscription_tier=$2 where id=$1",
            OWNER,
            tier,
        )
        view = maps.map_response_for_renderer(
            asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3"
        )
        assert (
            view["map_subscription_tier"] == tier
            and view["report_id"] == saved["report_id"]
        )
        reply, plan = view["meta"]["overview"]["primary_structures"]
        assert reply["scope"] == "in_this_record" and plan["scope"] == "self_report"
        assert (
            reply["description"]
            == "当日の持ち物と予習の範囲を確認したあと、勉強会の誘いを断りました。"
            + _REASON
        )
        assert (
            plan["description"]
            == "集中が途切れやすい日、勉強や作業の前にまずするのは、スマホの通知を切ることです。"
        )
        assert all(s["description"] in view["content_text"] for s in (reply, plan))
        assert (
            "机に向かって" not in view["content_text"]
            and "取れなかった" not in view["content_text"]
        )
        (edge,) = view["meta"]["edges"]
        (ref,) = plan["node_refs"]
        assert edge["explanation"] == reply["description"]
        nodes = {n["node_ref"]: n for n in view["meta"]["nodes"]}
        assert (
            "通知" in nodes[ref]["title"]
            and "通知" not in nodes[edge["from_ref"]]["title"]
        )
        for node, qa in (
            (edge["from_ref"], (_QUESTION, _REASON)),
            (ref, (_CURRENT, _ANSWER)),
        ):
            raw = call(
                "analysis_cumulative_evidence", p_id=view["report_id"], p_node=node
            )
            (item,) = maps._project_evidence(OWNER, raw)
            assert answers[item["id"]] == qa
            assert item["deep_insight"] == {
                "question_text": qa[0],
                "answer_text": qa[1],
            }


@pytest.mark.parametrize(
    "draft", [_OLD, "作業に取りかかるために、最初にどんな準備をしますか？"]
)
def test_first_preparation_does_not_presume_a_desk_or_a_successful_result(draft):
    result, calls = theme_run(
        _THEME, draft, choose_theme=select_theme_angle("routine", "first_action")
    )
    assert result.candidate.text == _CURRENT
    assert "机に向かって" not in str(calls)
    old = _OLD_LEAD + draft
    saved = insight.Question.model_construct(
        theme=_THEME, lane="theme", question_text=old
    )
    assert saved.display_question_text(old) == _CURRENT
    for prompt in (old, _CURRENT):
        for value, expected in (
            (_ANSWER, "スマホの通知を切る"),
            ("まず、机の上を片付ける。", "机の上を片付ける"),
            ("今日のやることを書き出します。", "今日のやることを書き出す"),
        ):
            assert short._theme(_THEME, prompt, value)[2] == expected
        for invalid in (
            "通知を切りたい。",
            "机の上を片付けました。",
            "姉が" + _ANSWER,
            _ANSWER + "訂正、違います。",
            "家だと集中できない。",
            _REASON,
        ):
            assert not short._theme(_THEME, prompt, invalid)
    assert not short._theme(_THEME, _CURRENT.replace("準備", "勉強"), _ANSWER)


@pytest.mark.parametrize("join", ["た。", "た。\n", "、"])
@pytest.mark.parametrize(
    "check", ["当日の持ち物と予習の範囲", "事前資料の分量と当日の持ち物"]
)
def test_preparation_time_is_a_forecast_not_a_past_outcome(join, check):
    text = _RECORD.replace("た。", join, 1).replace("当日の持ち物と予習の範囲", check)
    result, _ = run(
        material(source(text)), ask(quote="断った"), "そうしたのはなぜですか？"
    )
    candidate = result.candidate
    assert candidate.text == _QUESTION.replace("当日の持ち物と予習の範囲", check)
    start, end = candidate.receipt["start"], candidate.receipt["end"]
    assert short._decision(text, candidate.text, start, end) == (
        "友人",
        "勉強会",
        "断った",
    )
    assert short._record_reasons(candidate.text, _REASON) == (
        "予習する時間が取れそうになかった",
    )
    assert not short._record_reasons(candidate.text.replace("勉強会", "食事"), _REASON)
    assert not short._record_reasons(candidate.text, "母が" + _REASON)
    assert not short._record_reasons(candidate.text, check + "を確認した。")
    assert not task_replies(text.replace("勉強会", "食事"))
    assert not task_replies(text.replace("断った", "姉が断った"))


def test_preserve_the_desk_condition_on_old_issued_questions_only():
    old = (
        _OLD_LEAD
        + "集中が途切れやすい日の作業で、机に向かって最初にどんな準備から始めますか？"
    )
    saved = insight.Question.model_construct(
        theme=_THEME, lane="theme", question_text=old
    )
    displayed = saved.display_question_text(old)
    assert (
        displayed
        == "集中が途切れやすい日、勉強や作業で机に向かったら、まずどんな準備をしますか？"
    )
    for prompt in (old, displayed):
        assert "机に向かって" in short._theme(_THEME, prompt, _ANSWER)[1]
    new = _CURRENT.replace("作業の前に", "作業を始める前に")
    assert short._theme(_THEME, new, _ANSWER) == short._theme(_THEME, _CURRENT, _ANSWER)


def test_colloquial_question_requires_an_exact_match_to_the_entire_reply():
    text = _RECORD.replace("た。", "、", 1)
    answer = "当日の持ち物と予習の範囲を確認してから断った"
    plan = ask(quote=answer, ask="持ち物と予習を確認した理由")
    draft = text.removesuffix("。") + "のは、どういう理由ですか？"
    result, calls = run(material(source(text)), plan, draft)
    assert result.candidate.text == _QUESTION
    for changed in ("姉が断った", "応じた", "確認した"):
        different, _ = run(material(source(text)), plan, draft.replace("断った", changed))
        assert not different.candidate
