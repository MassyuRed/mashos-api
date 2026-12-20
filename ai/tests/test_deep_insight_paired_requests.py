"""A question and its answer follow the named task, not every reply that day."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


_REQUEST = "同僚から資料作りと発表を頼まれた。"
_FIRST = "私は資料作りを引き受けた。"
_REPLY = "発表は断った"
_RECORD = _REQUEST + _FIRST + _REPLY + "。"
_DECLINE = _REQUEST + _FIRST + "発表は準備する時間がなかったので断った。"
_ACCEPT = _REQUEST + _FIRST + "発表は一度やってみたかったので引き受けた。"
_TURN = "上司から受付と会場の片付けを頼まれた。私はどちらも引き受けた。翌日、会場の片付けだけ断った。"
_FIRST_Q = "同僚から資料作りと発表を頼まれたとき、資料作りを引き受ける決め手になったのは何でしたか？"
_RECORD_Q = "同僚から資料作りと発表を頼まれたとき、発表を断る決め手になったのは何でしたか？"
_TURN_Q = "受付と会場の片付けをいったん引き受けたあと、翌日に会場の片付けだけ断ったのはなぜですか？"
_PRIORITY = "それぞれの担当を決めるうえで、何を一番大切にしますか？"


@pytest.mark.parametrize("angle,body", [
    ("priority", _PRIORITY),
    ("change", "作業を始めたあと、どんな事情があれば、誰が何を担当するかを見直しますか？"),
])
def test_theme_explains_what_is_to_be_decided_or_reconsidered(angle, body):
    key = ("仕事・学び", "collaboration", angle)
    previous = _PREVIOUS_CONDITIONAL_BODIES[key]
    lead = THEME_SCENES[key[0]][key[1]] + "、"
    result, calls = theme_run(key[0], previous, choose_theme=select_theme_angle(*key[1:]))
    assert result.candidate.text == lead + body
    assert calls[-1][1]["body"] == body and calls[-1][1]["answer_kind"] == angle
    assert THEME_DISPLAY_WORDING_CORRECTIONS[key[0], lead + previous] == lead + body
    assert (key[0], "例えば、" + lead + previous) not in THEME_DISPLAY_WORDING_CORRECTIONS


@pytest.mark.parametrize("text,clip,citation,question", [
    (_RECORD, "引き受けた", _FIRST[:-1], _FIRST_Q),
    (_RECORD, "断った", _REPLY, _RECORD_Q),
    (_RECORD, _REPLY, _REPLY, _RECORD_Q),
    (_DECLINE, "資料作りを引き受けた", _FIRST[:-1], _FIRST_Q),
    (_ACCEPT, "資料作りを引き受けた", _FIRST[:-1], _FIRST_Q),
    (_TURN, "断った", "翌日、会場の片付けだけ断った", _TURN_Q),
    (_TURN, "会場の片付けだけ断った", "翌日、会場の片付けだけ断った", _TURN_Q),
    (_REQUEST + _FIRST + "発表も引き受けた。訂正、発表は断った。", "発表は断った", "訂正、発表は断った", _RECORD_Q),
    (_REQUEST + "私は発表を断った。資料作りは引き受けた。", "断った", "私は発表を断った", _RECORD_Q),
])
def test_citation_and_question_refer_to_the_same_task(text, clip, citation, question):
    result, calls = run(material(source(text)), ask(quote=clip), "そうしたのはなぜですか？")
    candidate = result.candidate
    assert candidate.text == question == calls[-1][1]["question"]
    receipt = candidate.receipt
    assert text[receipt["start"]:receipt["end"]] == citation == calls[-1][1]["citation"]
    assert not run(material(source(text)), ask(quote=clip), reading={"verdict": "reject"})[0].candidate


@pytest.mark.parametrize("text,clip", [
    (_DECLINE, "断った"),
    (_ACCEPT, "引き受けた"),
    (_TURN, "私はどちらも引き受けた"),
    (_TURN.replace("翌日、", "翌日、先約と重なったので、"), "断った"),
    (_RECORD.replace(_REPLY, "発表は後輩が断った"), "発表は後輩が断った"),
    (_RECORD.replace(_REPLY, "発表は断ったと聞いた"), _REPLY),
    (_RECORD.replace(_REPLY, "発表は断ったわけではない"), _REPLY),
    (_RECORD + "訂正、発表も引き受けた。", _REPLY),
    (_RECORD + "これは弟の話だった。", _REPLY),
    (_RECORD + "これは仮の話だ。", _REPLY),
])
def test_unbound_reason_or_other_actor_does_not_prompt(text, clip):
    result, _ = run(material(source(text)), ask(quote=clip), "そうしたのはなぜですか？")
    assert not result.candidate


def test_writer_can_echo_only_the_task_that_was_selected():
    rows = material(source(_RECORD))
    result, _ = run(rows, ask(quote=_REPLY), "発表を断ったのは、どんな理由からですか？")
    assert result.candidate.text == _RECORD_Q
    for wrong in ("資料作りを断った", "発表を引き受けた"):
        result, _ = run(rows, ask(quote=_REPLY), wrong + "のは、どんな理由からですか？")
        assert not result.candidate


def test_two_answers_do_not_share_reasons_or_skips():
    prior = "同僚から頼まれた二つの仕事のうち、発表を断ったのはどうしてですか？"
    for other in (dict(emlis_skipped_question=prior), dict(emlis_open_question=prior),
                  dict(action="発表を断ったのは、時間がなかったからです。")):
        rows = material(source(_RECORD, **other))
        assert not run(rows, ask(quote=_REPLY))[0].candidate
        result, calls = run(rows, ask(quote=_FIRST[:-1]))
        assert result.candidate.text == _FIRST_Q
        if "action" not in other:
            assert calls[0][1]["decision_candidate"]["quote"] == _FIRST[:-1]
    for action in ("訂正、発表も引き受けた。", "理由は先約があったからです。", "どちらもやめた。"):
        assert not run(material(source(_RECORD, action=action)), ask(quote=_REPLY))[0].candidate


def test_both_questions_preserve_their_answers_and_links_in_each_map(choice_sql_source, monkeypatch):
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_REPLY, record_text=_RECORD, record_target=_RECORD_Q,
        theme_name="仕事・学び", scene="collaboration", theme_angle="priority",
        theme_body="誰が何を担当するか、何を基準に決めますか？",
        answers_by_lane=[("records", _DECLINE), ("theme", _ACCEPT)])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (premium, plus):
        edge, = current["meta"]["edges"]
        remaining = answers.copy()
        for node in current["meta"]["nodes"]:
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            question, answer = remaining.pop(item["id"])
            assert item["deep_insight"] == dict(question_text=question, answer_text=answer)
            assert node["explanation"] == answer and question not in current["content_text"]
            why = "準備する時間がなかった" if question == _RECORD_Q else "一度やってみたかった"
            for display in (current["content_text"], edge["explanation"], node["title"], node["summary"]):
                assert "発表" in display and why in display
        assert not remaining
