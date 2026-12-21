"""One answer can explain a particular reply among three requests."""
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


_REQUEST = "同僚から資料作り、発表、受付を頼まれた。"
_FIRST = "私は資料作りを引き受けた。"
_SECOND = "受付も引き受けた。"
_REPLY = "発表は断った"
_RECORD = _REQUEST + _FIRST + _SECOND + _REPLY + "。"
_QUESTION = "同僚から資料作り、発表、受付を頼まれたとき、発表を断る決め手になったのは何でしたか？"
_BOUNDARY = "作業全体のうち、どこまでなら自分で無理なく引き受けられそうですか？"


@pytest.mark.parametrize("scene,angle,draft,body", [
    ("collaboration", "boundary", "どの作業なら、自分で無理なく担当できそうですか？", _BOUNDARY),
    ("stuck", "change", "自分で調べていて、どんなときに別の方法を試そうと思いますか？",
     "何をきっかけに、自分で調べるのをいったんやめて別の方法を試しますか？"),
])
def test_theme_asks_about_scope_or_what_triggers_switching(scene, angle, draft, body):
    theme = "仕事・学び"
    key = (theme, scene, angle)
    lead = THEME_SCENES[theme][scene] + "、"
    result, calls = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == lead + body
    assert calls[-1][1]["body"] == body and calls[-1][1]["answer_kind"] == angle
    previous = _PREVIOUS_CONDITIONAL_BODIES[key]
    assert THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + previous] == lead + body
    assert (theme, "例えば、" + lead + previous) not in THEME_DISPLAY_WORDING_CORRECTIONS


@pytest.mark.parametrize("text,clip,citation,question", [
    (_RECORD, "断った", _REPLY, _QUESTION),
    (_RECORD.replace("、", "と"), _REPLY, _REPLY, _QUESTION),
    (_RECORD.replace("発表、受付", "発表と受付"), "受付も引き受けた", "受付も引き受けた",
     _QUESTION.replace("発表を断る", "受付を引き受ける")),
    (_REQUEST + _FIRST + _REPLY + "。" + _SECOND, _REPLY, _REPLY, _QUESTION),
    (_RECORD + "訂正、発表は引き受けた。", "発表は引き受けた", "訂正、発表は引き受けた",
     _QUESTION.replace("発表を断る", "発表を引き受ける")),
    (_REQUEST + "私は三つとも引き受けた。翌日、発表だけ断った。", "断った", "翌日、発表だけ断った",
     "資料作り、発表、受付をいったん引き受けたあと、翌日に発表だけ断ったのはなぜですか？"),
])
def test_selected_reply_uses_its_original_clause(text, clip, citation, question):
    result, calls = run(material(source(text)), ask(quote=clip), "そうしたのはなぜですか？")
    candidate = result.candidate
    assert candidate.text == question == calls[-1][1]["question"]
    receipt = candidate.receipt
    assert text[receipt["start"]:receipt["end"]] == citation == calls[-1][1]["citation"]
    assert not run(material(source(text)), ask(quote=clip), reading={"verdict": "reject"})[0].candidate


@pytest.mark.parametrize("text,clip", [
    (_RECORD, "引き受けた"),
    (_RECORD.replace(_REPLY, "発表は時間がなかったので断った"), "断った"),
    (_RECORD.replace(_REPLY, "発表は後輩が断った"), _REPLY.replace("は", "は後輩が")),
    (_RECORD.replace(_REPLY, "発表は断ったと聞いた"), _REPLY),
    (_RECORD.replace("受付も", "資料作りも"), _REPLY),
    (_RECORD + "訂正、発表は引き受けた。", _REPLY),
    (_RECORD + "これは仮の話だ。", _REPLY),
])
def test_ambiguous_or_already_explained_reply_is_not_asked(text, clip):
    assert not run(material(source(text)), ask(quote=clip))[0].candidate


def test_open_skipped_and_explained_replies_do_not_cover_other_tasks():
    prior = "同僚からの三つの依頼のうち、発表を断ったのはどうしてですか？"
    for kw in (dict(emlis_open_question=prior), dict(emlis_skipped_question=prior),
               dict(action="発表を断ったのは、時間がなかったからです。")):
        rows = material(source(_RECORD, **kw))
        assert not run(rows, ask(quote=_REPLY))[0].candidate
        for selected in (_FIRST, _SECOND):
            assert run(rows, ask(quote=selected[:-1]))[0].candidate
    for other in ("資料作り", "受付"):
        rows = material(source(_RECORD, action=f"{other}を引き受けたのは、時間があったからです。"))
        assert run(rows, ask(quote=_REPLY))[0].candidate.text == _QUESTION


def test_both_answer_sources_name_the_decision_in_the_saved_map(choice_sql_source, monkeypatch):
    decline = _RECORD.replace(_REPLY, "発表は時間がなかったので断った")
    accept = _RECORD.replace(_REPLY, "発表は一度やってみたかったので引き受けた")
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_REPLY, record_text=_RECORD, record_target=_QUESTION,
        theme_name="仕事・学び", scene="collaboration", theme_angle="boundary",
        theme_body=_BOUNDARY, answers_by_lane=[("records", decline), ("theme", accept)])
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
            why = "時間がなかった" if question == _QUESTION else "一度やってみたかった"
            for display in (current["content_text"], edge["explanation"], node["summary"]):
                assert "発表" in display and why in display
                assert "受付は" + why not in display and "資料作りは" + why not in display
        assert not remaining


_SAME_JOB = "先輩から会場の設営を頼まれた。私は会場の設営を引き受けた。同僚からも会場の設営を頼まれた。会場の設営は断った。"


@pytest.mark.parametrize("clip,who,verb", [
    ("引き受けた", "先輩", "引き受ける"),
    ("断った", "同僚", "断る"),
])
def test_reflection_names_which_person_requested_the_work(clip, who, verb):
    result, calls = run(material(source(_SAME_JOB)), ask(quote=clip))
    assert result.candidate.text == f"{who}から会場の設営を頼まれたとき、{verb}決め手になったのは何でしたか？"
    assert calls[-1][1]["personal_decision"]["今回尋ねる作業"] == f"{who}から頼まれた会場の設営"
    receipt = result.candidate.receipt
    assert _SAME_JOB[receipt["start"]:receipt["end"]] == calls[-1][1]["citation"]


def test_same_work_does_not_transfer_an_explanation_or_skip_to_another_person():
    prior = "同僚から頼まれた会場の設営を断ったのはどうしてですか？"
    explained = _SAME_JOB.replace("会場の設営は断った", "先約があったので断った")
    for row in (source(_SAME_JOB, emlis_skipped_question=prior), source(explained)):
        assert not run(material(row), ask(quote="断った"))[0].candidate
        result, calls = run(material(row), ask(quote="引き受けた"))
        assert result.candidate.text.startswith("先輩から会場の設営")
        assert calls[0][1]["decision_candidate"]["quote"] == "私は会場の設営を引き受けた"
    ambiguous = _SAME_JOB.replace("会場の設営は断った", "私は会場の設営を引き受けた")
    assert not run(material(source(ambiguous)), ask(quote="引き受けた"))[0].candidate


@pytest.mark.parametrize("text", [
    _SAME_JOB + "訂正、会場の設営は引き受けた。",
    _SAME_JOB.replace("同僚からも", "先輩からも"),
    _SAME_JOB.replace("会場の設営は断った", "後輩は会場の設営を断った"),
])
def test_a_full_clause_cannot_bypass_an_unresolved_requester(text):
    reply = text.split("。")[3]
    assert not run(material(source(text)), ask(quote=reply))[0].candidate


@pytest.mark.parametrize("judgment,why,verdict", [
    ("受付も引き受けた", "", "出題"),
    ("後輩は発表を断った", "", "出題"),
    ("発表は断った", "急用ができた", "出題"),
    ("発表は断った", "", "前提不一致"),
    ("発表は断った", "", "重複"),
])
def test_explicit_reader_verdict_cannot_replace_the_author_or_reply(judgment, why, verdict):
    reading = {"本人の判断": judgment, "動機": why, "判定": verdict}
    result, calls = run(material(source(_RECORD)), ask(quote=_REPLY), reading=reading)
    assert calls[-1][1]["citation"] == _REPLY
    assert result.candidate is None and result.rejection_stage == "reader"
