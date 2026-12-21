"""A reason for asking for time does not settle the later reply."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import (
    ANSWER_ID, STAMP, VERSION, ask, material, run, select_theme_angle, source, theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers


_REQUEST = "上司から休日出勤を頼まれた。"
_WAIT = "返事を保留した"
_NEXT = "翌日、断った"
_CHECK = "予定を確認したかった"
_TALK = "家族に相談したかった"
_BUSY = "先約があった"
_FREE = "時間が空いた"
_OPEN = _REQUEST + _CHECK + "ので、" + _WAIT + "。" + _NEXT + "。"
_KNOWN = _OPEN.replace(_NEXT, "翌日、先約があったので、断った")
_OTHER = _REQUEST + _TALK + "ので、返事を保留した。翌日、" + _FREE + "ので、引き受けた。"
_HOLD_Q = "上司から休日出勤を頼まれたとき、返事を保留したのはなぜですか？"
_REPLY_Q = "上司から休日出勤を頼まれて返事を保留したあと、翌日に断ったのはなぜですか？"
_SHIFT_Q = "いつもと違う日に出勤を頼まれたとき、どんな事情があれば、出勤するかどうかの返事を待ってもらいますか？"


@pytest.mark.parametrize("pos,body", [
    (("仕事・学び", "shift", "change"), "どんな事情があれば、出勤するかどうかの返事を待ってもらいますか？"),
    (("仕事・学び", "shift", "cue"), "出勤するかどうかを答える前に、何を確かめておきたいですか？"),
    (("人間関係", "invitation", "change"), "どんな事情があれば、誘われた日とは別の日を提案しますか？"),
])
def test_theme_names_the_reply_or_alternative_date_and_retains_the_answer_target(pos, body):
    theme, scene, angle = pos
    prior = _PREVIOUS_CONDITIONAL_BODIES[pos]
    lead = THEME_SCENES[theme][scene] + "、"
    result, calls = theme_run(theme, prior, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == lead + body
    assert calls[-1][1]["answer_kind"] == angle and calls[-1][1]["body"] == body
    assert THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + prior] == result.candidate.text
    assert (theme, "例えば、" + lead + prior) not in THEME_DISPLAY_WORDING_CORRECTIONS


@pytest.mark.parametrize("row,clip,citation,question", [
    (_OPEN, "断った", _NEXT, _REPLY_Q),
    (_OPEN, _NEXT, _NEXT, _REPLY_Q),
    (_OPEN.replace("断った", "引き受けた"), "引き受けた", "翌日、引き受けた", _REPLY_Q.replace("断った", "引き受けた")),
    (_OPEN.replace("翌日、断った", "次の日に、私は断りました"), "断りました", "次の日に、私は断りました",
     _REPLY_Q.replace("翌日", "次の日")),
    (_KNOWN.replace(_CHECK + "ので、", ""), _WAIT, _WAIT, _HOLD_Q),
    (_OTHER.replace(_TALK + "ので、", "いったん"), _WAIT, "いったん" + _WAIT, _HOLD_Q),
    (_KNOWN.replace(_CHECK + "ので、", "").replace("上司", "店長"), _WAIT, _WAIT,
     _HOLD_Q.replace("上司", "店長")),
])
def test_ask_about_only_the_unexplained_reply_and_bind_the_original_clause(row, clip, citation, question):
    result, calls = run(material(source(row)), ask(quote=clip), "そうしたのはなぜですか？")
    assert result.candidate.text == question
    assert calls[0][1]["decision_candidate"]["quote"] == calls[-1][1]["citation"] == citation
    receipt = result.candidate.receipt
    assert row[receipt["start"]:receipt["end"]] == citation
    assert calls[-1][1]["question"] == question
    assert not run(material(source(row)), ask(quote=clip), reading={"verdict": "reject"})[0].candidate


@pytest.mark.parametrize("quote", ["断った", "翌日、先約があったので、断った", _WAIT])
def test_two_explanations_leave_no_reason_to_ask(quote):
    result, calls = run(material(source(_KNOWN)), ask(quote=quote))
    assert result.plan_rejection_reason == "known_reason" and len(calls) == 1


@pytest.mark.parametrize("note,clip", [
    ("翌日、同僚が引き受けた。", "翌日、同僚が引き受けた"),
    ("翌日、引き受けたと聞いた。", "翌日、引き受けた"),
    ("翌日、断ったわけではない。", "翌日、断った"),
    ("翌日、断った。訂正。後輩が断った。", "断った"),
])
def test_a_report_or_retraction_cannot_supply_the_writers_next_reply(note, clip):
    text = _REQUEST + _WAIT + "。" + note
    result, _ = run(material(source(text)), ask(quote=clip))
    assert not result.candidate


def test_same_record_explanation_does_not_move_between_the_two_replies():
    note = _REQUEST + _WAIT + "。" + _NEXT + "。"
    for event, reason, other, question in [
        (_WAIT, "返事を保留したのは、予定を確認したかったからです。", _NEXT, _REPLY_Q),
        (_NEXT, "翌日に断ったのは、先約があったからです。", _WAIT, _HOLD_Q),
    ]:
        rows = material(source(note, action=reason))
        assert run(rows, ask(quote=event))[0].plan_rejection_reason == "known_reason"
        assert run(rows, ask(quote=other))[0].candidate.text == question
    for extra in ("訂正。翌日は断っていない。", "理由は予定があったからです。"):
        assert not run(material(source(note, action=extra)), ask(quote=_NEXT))[0].candidate


def test_a_conjunction_keeps_separate_occurrences_for_the_earlier_and_later_reply():
    row = _REQUEST + _WAIT + "が、" + _NEXT + "。"
    data = material(source(row))
    first = run(data, ask(quote=_WAIT))[0].candidate
    last = run(data, ask(quote=_NEXT))[0].candidate
    assert first.text == _HOLD_Q and last.text == _REPLY_Q
    assert first.question_key != last.question_key
    assert run(data, ask(quote="断った"))[0].candidate.question_key == last.question_key
    supplied = row.replace(_WAIT, _CHECK + "ので、" + _WAIT)
    result, _ = run(material(source(supplied)), ask(quote=_NEXT))
    assert result.candidate.text == _REPLY_Q


@pytest.mark.parametrize("prior,done,remaining,question", [
    ("上司から休日出勤を頼まれて返事を保留したあと、翌日に断ったのはどうしてですか？", _NEXT, _WAIT, _HOLD_Q),
    ("上司から休日出勤を頼まれたとき、返事を保留したのはどうしてですか？", _WAIT, _NEXT, _REPLY_Q),
])
def test_a_question_on_the_home_screen_reserves_only_its_own_reply(prior, done, remaining, question):
    note = _REQUEST + _WAIT + "。" + _NEXT + "。"
    pair = {"id": ANSWER_ID, "source_version": VERSION, "answered_at": STAMP, "question": prior,
            "answer": "先約があったから。" if done == _NEXT else "予定を確認したかったから。"}
    for kwargs in ({"emlis_open_question": prior}, {"emlis_skipped_question": prior},
                   {"emlis_answered_questions": [pair]}):
        rows = material(source(note, **kwargs))
        assert run(rows, ask(quote=done))[0].rejection_stage == "duplicate"
        assert run(rows, ask(quote=remaining))[0].candidate.text == question


def test_a_later_answer_is_not_lost_behind_the_original_unexplained_reply(choice_sql_source, monkeypatch):
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_NEXT, record_text=_OPEN,
        theme_name="仕事・学び", scene="shift", theme_angle="change",
        theme_body="すぐに返事をせず、考える時間をもらうのはどんな場合ですか？",
        record_target=_REPLY_Q, answers_by_lane=[("records", _KNOWN), ("theme", _OTHER)])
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
        reasons = {_REPLY_Q: (_CHECK, _BUSY), _SHIFT_Q: (_TALK, _FREE)}
        for node in nodes:
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            issued, answer = remaining.pop(item["id"])
            assert item["deep_insight"] == dict(question_text=issued, answer_text=answer)
            assert node["explanation"] == answer and issued not in current["content_text"]
            waiting, final = reasons.pop(issued)
            for text in (current["content_text"], edge["explanation"], node["title"], node["summary"]):
                assert text.index(waiting) < text.index(final)
            if current is premium:
                assert waiting in "".join(node["context"]) and final in "".join(node["context"])
            else:
                assert not node["context"]
        assert not remaining and not reasons
