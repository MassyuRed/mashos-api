"""A time-slot preference does not explain a specific answer to an invitation."""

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

_THEME = "日々の過ごし方"
_OLD = "空いている時間帯が複数あるとしたら、何を手がかりに自分が動きやすい時間を選びますか？"
_BODY = "空いている時間帯がいくつかあれば、何を基準に選びますか？"
_PRIORITY = "ふだんの予定に運動を加えるとき、" + _BODY
_RECORD = "友人から散歩に誘われた。当日の気温と日没の時刻を確認してから断った。"
_QUESTION = (
    "友人から散歩に誘われ、当日の気温と日没の時刻を確認したあと、断ったのはなぜですか？"
)
_REASON = "暗くなる前に帰れそうになかったからです。"
_ANSWER = "天気と体調です。訂正、「天気」ではなく「家族の予定」です。"


def test_reflection_and_general_criterion_stay_distinct_through_both_projections(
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
        scene="move",
        theme_name=_THEME,
        theme_angle="priority",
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
            == "当日の気温と日没の時刻を確認したあと、散歩の誘いを断りました。"
            + _REASON
        )
        assert (
            plan["description"]
            == "運動する時間帯を選ぶときの決め手は「家族の予定と体調」です。"
        )
        assert all(s["description"] in view["content_text"] for s in (reply, plan))
        assert (
            "天気" not in view["content_text"]
            and "帰れなかった" not in view["content_text"]
        )
        (edge,) = view["meta"]["edges"]
        (ref,) = plan["node_refs"]
        assert edge["explanation"] == reply["description"]
        nodes = {n["node_ref"]: n for n in view["meta"]["nodes"]}
        assert (
            "体調" in nodes[ref]["title"]
            and "体調" not in nodes[edge["from_ref"]]["title"]
        )
        for node, qa in (
            (edge["from_ref"], (_QUESTION, _REASON)),
            (ref, (_PRIORITY, _ANSWER)),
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


def test_earlier_question_and_its_answers_still_have_the_same_intent():
    created, calls = theme_run(
        _THEME, _OLD, choose_theme=select_theme_angle("move", "priority")
    )
    assert (
        created.candidate.text == _PRIORITY
        and calls[-1][1]["answer_kind"] == "priority"
    )
    old = "体を動かそうと思って日常の予定に組み込むとき、" + _OLD
    past = insight.Question.model_construct(
        theme=_THEME, lane="theme", question_text=old
    )
    assert past.display_question_text(old) == _PRIORITY
    for q in (old, _PRIORITY):
        for value, expected in (
            (_ANSWER, "家族の予定と体調"),
            ("無理なく続けられるかどうかです。", "無理なく続けられるかどうか"),
            ("気温を基準にします。", "気温"),
        ):
            assert short._theme(_THEME, q, value)[2] == expected
        for value in (
            "一時間です。",
            "体調だと母が言った。",
            "体調と体調。",
            "天気だったからです。",
            _REASON,
            "天気。訂正、「気温」ではなく「家族の予定」です。",
        ):
            assert not short._theme(_THEME, q, value)


@pytest.mark.parametrize("join", ["。", "。\n", "、"])
@pytest.mark.parametrize(
    "details", ["日没の時刻", "当日の気温と日没の時刻", "日の入りの時間と歩く距離"]
)
def test_daylight_is_something_the_writer_checked_before_replying(join, details):
    text = (
        _RECORD.replace("た。", "、", 1)
        if join == "、"
        else _RECORD.replace("た。", "た" + join, 1)
    )
    text = text.replace("当日の気温と日没の時刻", details)
    result, _ = run(
        material(source(text)), ask(quote="断った"), "そうしたのはなぜですか？"
    )
    candidate = result.candidate
    assert candidate.text == _QUESTION.replace("当日の気温と日没の時刻", details)
    start, end = candidate.receipt["start"], candidate.receipt["end"]
    assert short._decision(text, candidate.text, start, end) == (
        "友人",
        "散歩",
        "断った",
    )
    assert short._record_reasons(candidate.text, _REASON) == (
        "暗くなる前に帰れそうになかった",
    )
    assert not short._record_reasons(candidate.text.replace("散歩", "食事"), _REASON)
    assert not short._record_reasons(candidate.text, "母が" + _REASON)
    assert not short._record_reasons(candidate.text, "日没の時刻を確認した。")
    assert not task_replies(text.replace("散歩", "食事"))
    assert not task_replies(text.replace("断った", "姉が断った"))


def test_partial_echo_must_include_the_exact_check_and_reply():
    text = _RECORD.replace("た。", "、", 1)
    echo = "当日の気温と日没の時刻を確認してから断った"
    plan = ask(quote=echo, ask="気温と日没を確認した結果、どう判断したか")
    body = echo + "のは、どんな理由からですか？"
    result, calls = run(material(source(text)), plan, body)
    assert result.candidate.text == _QUESTION
    assert calls[-1][1]["citation"] == text.removesuffix("。")
    for changed in (
        body.replace("気温", "天気"),
        body.replace("断った", "応じた"),
        body.replace("から断った", "から母が断った"),
        body.replace("から断った", "から"),
    ):
        refused, _ = run(material(source(text)), plan, changed)
        assert not refused.candidate
