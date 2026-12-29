"""What the writer had to check and why they accepted are different facts."""

import asyncio

import analysis_cumulative_service as maps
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
_OLD = "その日の出勤を引き受けるかどうか、何が決め手になりますか？"
_CURRENT = "いつもと違う日に出勤を頼まれたとき、引き受けるかどうかを決めるうえで、何をいちばん大切にしたいですか？"
_RECORD = "同僚から資料の確認を頼まれた。担当を確認してから引き受けた。"
_QUESTION = "同僚から資料の確認を頼まれ、担当を確認したあと、引き受けたのはなぜですか？"
_REASON = "自分の担当だったからです。"
_ANSWER = "自分の担当かどうかです。"


def test_reflection_and_duty_stay_distinct_through_both_projections(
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
        scene="shift",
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
            == "担当を確認したあと、資料の確認を引き受けました。" + _REASON
        )
        assert (
            plan["description"]
            == "出勤を頼まれたとき、大切にしたいのは「自分の担当かどうか」です。"
        )
        assert all(s["description"] in view["content_text"] for s in (reply, plan))
        assert (
            "出勤しました" not in view["content_text"]
            and "確認を終えました" not in view["content_text"]
        )
        (edge,) = view["meta"]["edges"]
        (ref,) = plan["node_refs"]
        assert edge["explanation"] == reply["description"]
        nodes = {n["node_ref"]: n for n in view["meta"]["nodes"]}
        assert (
            "どうか" in nodes[ref]["title"]
            and "どうか" not in nodes[edge["from_ref"]]["title"]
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


@pytest.mark.parametrize("join", ["た。", "、", "た。\n"])
@pytest.mark.parametrize("quote", ["担当を確認してから", "引き受けた"])
def test_duty_check_does_not_establish_a_decision_or_a_reason(join, quote):
    text = _RECORD.replace("た。", join, 1)
    result, _ = run(
        material(source(text)), ask(quote=quote), "そうしたのはなぜですか？"
    )
    item = result.candidate
    assert item.text == _QUESTION
    assert short._decision(
        text, _QUESTION, item.receipt["start"], item.receipt["end"]
    ) == ("同僚", "資料の確認", "引き受けた")
    assert not task_replies(text.replace("引き受けた", "姉が引き受けた"))
    assert not short._record_reasons(_QUESTION, "姉の担当だったからです。")
    assert short._record_reasons(_QUESTION, "自分の担当ではなかったからです。") == (
        "自分の担当ではなかった",
    )


def test_own_duty_is_a_preference_not_a_past_shift():
    result, _ = theme_run(
        _THEME, _OLD, choose_theme=select_theme_angle("shift", "priority")
    )
    assert result.candidate.text == _CURRENT
    for q in (_CURRENT, _CURRENT.split("、")[0] + "、" + _OLD):
        assert short._theme(_THEME, q, _ANSWER)[2] == "自分の担当かどうか"
        for bad in (_REASON, "同僚の担当かどうかです。", "自分は担当したくないです。"):
            assert not short._theme(_THEME, q, bad)
