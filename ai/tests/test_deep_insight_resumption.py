"""A preparation for returning to a task is not a reason for accepting a review."""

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
_OLD = "作業を中断するなら、あとで再開できるようにまず何をしておきますか？"
_OLD_LEAD = "作業中に別の人から急ぎの質問が来たとき、"
_CURRENT = "急ぎの質問に答えるために作業を中断するとしたら、あとで作業に戻りやすいよう、まず何をしておきますか？"
_RECORD = "同僚から資料のチェックを頼まれた。自分の締め切りを確認してから引き受けた。"
_QUESTION = "同僚から資料のチェックを頼まれ、自分の締め切りを確認したあと、引き受けたのはなぜですか？"
_REASON = "締め切りまで余裕があったからです。"
_ANSWER = "どこまで進めたかメモします。"


def test_reflection_and_resumption_stay_distinct_through_both_projections(
    choice_sql_source, monkeypatch
):
    db = choice_sql_source
    sql_script(db, "20261121194000_deep_insight_question_by_id.sql")
    saved, call, answers = _save_deep_answers(
        db,
        monkeypatch,
        quote="引き受けた",
        record_text=_RECORD,
        record_target=_QUESTION,
        scene="interrupt",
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
            == "自分の締め切りを確認したあと、資料のチェックを引き受けました。"
            + _REASON
        )
        assert (
            plan["description"]
            == "急ぎの質問に答えるために作業を中断するなら、まずどこまで進めたかをメモします。"
        )
        assert all(s["description"] in view["content_text"] for s in (reply, plan))
        assert (
            "再開できました" not in view["content_text"]
            and "締め切りに間に合った" not in view["content_text"]
        )
        (edge,) = view["meta"]["edges"]
        (ref,) = plan["node_refs"]
        assert edge["explanation"] == reply["description"]
        nodes = {n["node_ref"]: n for n in view["meta"]["nodes"]}
        assert (
            "メモ" in nodes[ref]["title"]
            and "メモ" not in nodes[edge["from_ref"]]["title"]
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


def test_question_about_resuming_a_task_remains_hypothetical():
    result, _ = theme_run(
        _THEME, _OLD, choose_theme=select_theme_angle("interrupt", "first_action")
    )
    assert result.candidate.text == _CURRENT
    old = _OLD_LEAD + _OLD
    saved = insight.Question.model_construct(
        theme=_THEME, lane="theme", question_text=old
    )
    assert saved.display_question_text(old) == _CURRENT
    for q in (_CURRENT, old):
        for answer, expected in (
            (_ANSWER, "どこまで進めたかメモする"),
            ("次にやることを書き留めます。", "次にやることを書き留める"),
        ):
            assert short._theme(_THEME, q, answer)[2] == expected
        for bad in (
            "兄が" + _ANSWER,
            "どこまで進めたかメモした。",
            "次にやることをメモしたい。",
            _REASON,
        ):
            assert not short._theme(_THEME, q, bad)


@pytest.mark.parametrize("join", ["た。", "た。\n", "、"])
@pytest.mark.parametrize("citation", ["引き受けた", "自分の締め切りを確認してから"])
def test_checking_ones_own_deadline_does_not_supply_the_reason(join, citation):
    source_text = _RECORD.replace("た。", join, 1)
    result, _ = run(
        material(source(source_text)), ask(quote=citation), "そうしたのはなぜですか？"
    )
    item = result.candidate
    assert item.text == _QUESTION
    start, end = item.receipt["start"], item.receipt["end"]
    assert short._decision(source_text, _QUESTION, start, end) == (
        "同僚",
        "資料のチェック",
        "引き受けた",
    )
    previous = _QUESTION.replace(
        "引き受けたのはなぜですか？", "引き受ける決め手になったのは何でしたか？"
    )
    assert short._decision(source_text, previous, start, end) == (
        "同僚",
        "資料のチェック",
        "引き受けた",
    )
    assert not task_replies(source_text.replace("引き受けた", "母が引き受けた"))
    assert not short._record_reasons(_QUESTION, "上司には" + _REASON)
