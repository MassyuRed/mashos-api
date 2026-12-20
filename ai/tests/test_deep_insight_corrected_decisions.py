"""Distinguish a change of mind from a correction and a switch of speaker."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


_CHANGED = ("私は姉に写真展について相談した。私は参加すると決めた。"
            "その後、私は姉に写真展についてもう一度相談した。私は参加を見送ることにした。")
_FIXED = ("私は姉に写真展について相談した。その後、私は姉に写真展についてもう一度相談した。"
          "「参加を見送ると決めた」と書いたのは誤りだった。私は最初から参加すると決めていた。")
_DECLINE = "私は参加を見送ることにした"
_ACCEPT = "私は最初から参加すると決めていた"
_QUESTION = "姉に相談した写真展に、最初から参加すると決めていたのはなぜですか？"
_FORMS = [
    ("自分の価値観", "change_mind", "change", "何が分かれば、考えを変えようと思いますか？",
     "以前の自分の意見を見直すきっかけがあったとき、どんなことが分かれば、その意見を変えようと思いますか？"),
    ("人間関係", "group", "cue", "参加する人たちの都合について、先に何を聞いておきたいですか？",
     "何人かで一緒にすることを決めるとき、案を絞る前に、一人ひとりの都合について何を聞いておきたいですか？"),
]


def test_map_keeps_an_actual_change_and_a_corrected_statement_separate(choice_sql_source, monkeypatch):
    theme, scene, angle, old, question = _FORMS[0]
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_ACCEPT, record_text=_FIXED, record_target=_QUESTION,
        theme_name=theme, scene=scene, theme_angle=angle, theme_body=old,
        answers_by_lane=[
            ("theme", _CHANGED.replace(_DECLINE, "日程が重なったので、" + _DECLINE)),
            ("records", _FIXED.replace(_ACCEPT, "仲間と出品したかったので、" + _ACCEPT)),
        ])
    _assert_evidence(choice_sql_source, premium, call, answers, {
        question: ("参加を見送る", "日程が重なった"),
        _QUESTION: ("最初から参加する", "仲間と出品したかった"),
    })


def _assert_evidence(choice_sql_source, premium, call, answers, expected):
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (plus, premium):
        edge, = current["meta"]["edges"]
        assert {edge["from_ref"], edge["to_ref"]} == {n["node_ref"] for n in current["meta"]["nodes"]}
        remaining = answers.copy()
        pending = expected.copy()
        for node in current["meta"]["nodes"]:
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            issued, answer = remaining.pop(item["id"])
            assert item["deep_insight"] == dict(question_text=issued, answer_text=answer)
            decision, reason = pending.pop(issued)
            assert decision in node["title"] and node["explanation"] == answer
            assert reason in answer and reason in current["content_text"] and issued not in current["content_text"]
            assert (reason in "".join(node["context"])) == (current is premium)
        assert not remaining and not pending


@pytest.mark.parametrize("theme,scene,angle,old,new", _FORMS)
def test_theme_edit_keeps_the_decision_and_addressee_clear(theme, scene, angle, old, new):
    result, _ = theme_run(theme, old, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == new


_ROOM = "展示場所の相談で「先輩：会議室がいい。後輩：中庭がいい。私：中庭を使うと決めた」"
_ROOM_QUESTION = "展示場所の相談で、あなたが中庭を使うと決めたのはなぜですか？"


def test_map_matches_a_decision_inside_a_single_quote_to_the_author(choice_sql_source, monkeypatch):
    theme = "いくつかの案が出たら、何を基準に一つに絞りますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="中庭を使うと決めた", record_text=_ROOM, record_target=_ROOM_QUESTION,
        scene="group", theme_body=theme,
        answers_by_lane=[
            ("theme", "展示場所の相談で「先輩：会議室がいい。私：雨を避けたかったので、玄関を使うと決めた。後輩：中庭がいい」"),
            ("records", _ROOM.replace("私：", "私：広さを確保したかったので、")),
        ])
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "何人かで一緒にすることを決めるとき、" + theme: ("玄関を使うと決めた", "雨を避けたかった"),
        _ROOM_QUESTION: ("中庭を使うと決めた", "広さを確保したかった"),
    })


@pytest.mark.parametrize("record,quote,requested", [
    (_FIXED, _ACCEPT, _QUESTION),
    (_FIXED, "最初から参加すると決めていた", _QUESTION),
    (_CHANGED, _DECLINE, "姉にもう一度相談したあと、写真展への参加を見送ることにしたのはなぜですか？"),
    (_CHANGED.replace("その後、私は姉に写真展についてもう一度", "もう一度、私は姉に写真展について"),
     _DECLINE, "姉にもう一度相談したあと、写真展への参加を見送ることにしたのはなぜですか？"),
    ("私は先輩に展示場所について相談した。会議室を使うと決めた。先輩に展示場所についてもう一度相談した。訂正。中庭を使うと決めた。",
     "中庭を使うと決めた", "先輩にもう一度相談したあと、展示場所について、中庭を使うと決めたのはなぜですか？"),
])
def test_current_choice_is_not_a_completed_action_or_the_revoked_note(record, quote, requested):
    for row, field in [(source(record), "r1.thought"), (source(None, action=record), "r1.action")]:
        result, calls = run(material(row), ask(quote=quote, source=field))
        assert result.candidate.text == requested == calls[-1][1]["question"]
        receipt = result.candidate.receipt
        assert record[receipt["start"]:receipt["end"]] == calls[-1][1]["citation"]
        assert calls[-1][1]["personal_decision"]["本人の判断"] == calls[-1][1]["citation"]
        assert calls[-1][1]["material"]["sources"][field]["text"] == record
        assert "参加しました" not in requested and "変えた" not in requested


@pytest.mark.parametrize("record,quote", [
    (_FIXED, "参加を見送ると決めた"),
    (_FIXED, "「参加を見送ると決めた」と書いたのは誤りだった"),
    (_FIXED.replace("私は最初から", "姉は最初から"), "姉は最初から参加すると決めていた"),
    (_FIXED.replace("その後、私は姉に", "その後、私は妹に"), _ACCEPT),
    (_CHANGED, "私は参加すると決めた"),
    (_CHANGED.replace("写真展についてもう一度", "作品展についてもう一度"), _DECLINE),
    (_CHANGED.replace(_DECLINE, "姉が参加を見送ることにした"), "参加を見送ることにした"),
    (_CHANGED + "やはり決めていない。", _DECLINE),
    (_FIXED + "この話は架空の例です。", _ACCEPT),
    (_ROOM, "会議室がいい"),
    ("宿泊先の相談で「姉：私は温泉がいい。弟：私は海辺がいい」と二人が話した。私は山小屋を選んだ。", "私は海辺がいい"),
    ("夕食の相談で、姉「私は寿司がいい」兄「私はカレーがいい」。私は弁当を選んだ。", "私はカレーがいい"),
    ("集合場所の相談で『父：私は駅がいい。母：私は公園がいい』と二人が話した。", "私は公園がいい"),
    (_ROOM.replace("私：", "誰か："), "中庭を使うと決めた"),
    (_ROOM.replace("私：", ""), "中庭を使うと決めた"),
    (_ROOM.replace("先輩：会議室がいい", "私：会議室を使うと決めた"), "中庭を使うと決めた"),
])
def test_ambiguous_actor_or_retracted_quote_is_never_reassigned(record, quote):
    result, calls = run(material(source(record)), ask(quote=quote))
    assert not result.candidate and len(calls) == 1


@pytest.mark.parametrize("record,quote,why", [
    (_FIXED, _ACCEPT, "仲間と出品したかったので、"),
    (_CHANGED, _DECLINE, "日程が重なったので、"),
    (_ROOM, "中庭を使うと決めた", "広さを確保したかったので、"),
])
def test_reason_is_not_requested_after_it_is_stated_or_the_reader_rejects(record, quote, why):
    answered = record.replace(quote, why + quote)
    result, calls = run(material(source(answered)), ask(quote=quote))
    assert not result.candidate and len(calls) == 1 and result.plan_rejection_reason == "known_reason"
    result, calls = run(material(source(record)), ask(quote=quote), reading={"verdict": "reject", "reason": "already_answered"})
    assert not result.candidate and result.rejection_stage == "reader"


@pytest.mark.parametrize("record,quote,requested", [
    (_ROOM, "中庭を使うと決めた", _ROOM_QUESTION),
    ("展示場所の相談で「先輩：会議室がいい。私：玄関を使うと決めた。後輩：中庭がいい」",
     "玄関を使うと決めた", "展示場所の相談で、あなたが玄関を使うと決めたのはなぜですか？"),
    ("宿泊先の相談で「姉：私は温泉がいい。弟：私は海辺がいい」と二人が話した。私は山小屋を選んだ。",
     "私は山小屋を選んだ", "宿泊先の相談で、あなたが山小屋を選んだのはなぜですか？"),
])
def test_speaker_labels_apply_only_until_the_next_speaker(record, quote, requested):
    result, calls = run(material(source(record)), ask(quote=quote))
    assert result.candidate.text == requested
    info = calls[-1][1]["personal_decision"]
    assert info["本人の判断"] == quote and len(info["ほかの話者の発言"]) == 2


@pytest.mark.parametrize("record,quote,other,expected", [
    (_FIXED, _ACCEPT, "仲間と出品したかったので、私は最初から参加すると決めていた。", "known_reason"),
    (_CHANGED, _DECLINE, "日程が重なったので、私は参加を見送ることにした。", "known_reason"),
    (_ROOM, "中庭を使うと決めた", "私は広さを確保したかったので、中庭を使うと決めた。", "known_reason"),
    (_FIXED, _ACCEPT, "初めから参加すると決めていたのは、友達と作品を並べたかったからだ。", "known_reason"),
    (_FIXED, _ACCEPT, "参加すると決めていたのは、家族を招待したかったからだ。", "known_reason"),
    (_FIXED, _ACCEPT, "訂正。写真展への参加は、まだ決めていない。", "quote_unbound"),
    (_CHANGED, _DECLINE, "理由は、時間が足りなかったからだ。", "quote_unbound"),
])
def test_reason_or_correction_in_the_other_field_prevents_reasking(record, quote, other, expected):
    for row, key in [(source(record, action=other), "r1.thought"), (source(other, action=record), "r1.action")]:
        result, calls = run(material(row), ask(quote=quote, source=key))
        assert not result.candidate and len(calls) == 1 and result.plan_rejection_reason == expected


@pytest.mark.parametrize("change", [
    {"動機": "友達と作品を並べたかったからだ。"}, {"判定": "重複"}, {"判定": "不明"},
    {"本人の判断": "私は最初から参加しないと決めていた"}, {"判定": "前提不一致"},
    {"本人の判断": "参加を見送ると決めた"}, {"動機": None}, {"動機": []}, {"追記": "出題"},
])
def test_reader_cannot_overrule_a_motive_or_reassign_an_old_decision(change):
    reading = {"本人の判断": _ACCEPT, "動機": "", "判定": "出題", **change}
    result, calls = run(material(source(_FIXED)), ask(quote=_ACCEPT), reading=reading)
    assert len(calls) == 3 and result.rejection_stage == "reader" and not result.candidate
