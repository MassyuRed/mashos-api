"""An explicit final correction and a recorded speaker determine what to ask."""
import pytest

from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_corrected_decisions import _assert_evidence
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


_CORRECTED = ("私は母に朗読会について相談した。私は参加すると決めた。"
              "その後、私は母に朗読会についてもう一度相談した。訂正。"
              "私は参加を見送ることにした。再訂正。私は参加すると決めた。")
_FINAL = "私は参加すると決めた"
_INTENT = "最後の訂正後の判断の理由"
_TARGET = "母に相談した朗読会について、最後の訂正では参加すると書かれています。そう決めたのはなぜですか？"
_SPEECH = ("記念品の相談で「先輩：花束がいい。私は時計がいい。後輩：お菓子がいい。先輩：花束がいい」。"
           "私は手紙を選んだ。")
_QUESTION = "記念品の相談で、あなたが手紙を選んだのはなぜですか？"


def test_map_keeps_the_effective_decision_in_each_answer(choice_sql_source, monkeypatch):
    theme = "どんなことが分かれば、その意見を変えようと思いますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_FINAL, record_ask=_INTENT, record_text=_CORRECTED,
        record_target=_TARGET, theme_name="自分の価値観", scene="change_mind", theme_angle="change", theme_body=theme,
        answers_by_lane=[
            ("theme", "私は母に朗読会について相談した。私は参加を見送ることにした。"
                      "その後、私は母に朗読会についてもう一度相談した。訂正。私は参加すると決めた。"
                      "再訂正。日程が重なったので、私は参加を見送ることにした。"),
            ("records", _CORRECTED.replace("再訂正。", "再訂正。仲間と参加したかったので、")),
        ])
    assert "日程が重なった" in premium["content_text"] and "仲間と参加したかった" in premium["content_text"]
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "以前の自分の意見を見直すきっかけがあったとき、" + theme: ("参加を見送る", "日程が重なった"),
        _TARGET: ("参加する", "仲間と参加したかった"),
    })


def test_map_keeps_the_unknown_speaker_apart_from_the_answer(choice_sql_source, monkeypatch):
    theme = "いくつかの案が出たら、何を基準に一つに絞りますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="私は手紙を選んだ", record_text=_SPEECH,
        record_target=_QUESTION, scene="group", theme_body=theme,
        answers_by_lane=[
            ("theme", _SPEECH.replace("私は手紙", "時間を節約したかったので、私は写真")),
            ("records", _SPEECH.replace("私は手紙", "予算を守りたかったので、私は手紙")),
        ])
    body = premium["content_text"]
    assert "誰が「私は時計がいい」と話したかは書かれていません。" in body
    assert "先輩はもう一度「花束がいい」" in body
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "何人かで一緒にすることを決めるとき、" + theme: ("写真を選んだ", "時間を節約したかった"),
        _QUESTION: ("手紙を選んだ", "予算を守りたかった"),
    })


def test_same_first_and_last_decision_uses_the_final_literal_and_an_independent_reread():
    plan = ask(quote=_FINAL, ask=_INTENT)
    result, calls = run(material(source(_CORRECTED)), plan)
    assert result.candidate.text == _TARGET
    receipt = result.candidate.receipt
    assert receipt["start"] == _CORRECTED.rindex(_FINAL) != _CORRECTED.index(_FINAL)
    assert _CORRECTED[receipt["start"]:receipt["end"]] == _FINAL
    review = calls[-1][1]
    assert review["personal_decision"]["最後の訂正後"] == _FINAL
    assert review["material"]["sources"]["r1.thought"]["text"] == _CORRECTED
    for wrong in [
        {"本人の判断": "私は参加を見送ることにした", "動機": "", "判定": "出題"},
        {"本人の判断": _FINAL, "動機": "友人と参加したかった", "判定": "出題"},
        {"本人の判断": _FINAL, "動機": "", "判定": "回答済み"},
    ]:
        rejected, _ = run(material(source(_CORRECTED)), plan, reading=wrong)
        assert not rejected.candidate and rejected.rejection_stage == "reader"


@pytest.mark.parametrize("text,quote,expected", [
    ("私は会場を講堂に決めた。訂正。私は体育館に決めた。再訂正。私は図書室に決めた。",
     "私は図書室に決めた", "会場を図書室に決めた"),
    ("私は会場を講堂に決めた。訂正。体育館に決めた。再訂正。講堂に決めた。",
     "講堂に決めた", "会場を講堂に決めた"),
    ("私は交流会に参加すると決めた。訂正。参加を見送ることにした。再訂正。参加すると決めた。",
     "参加すると決めた", "交流会に参加すると決めた"),
    ("私は集合時刻を九時に決めた。訂正。十時に決めた。再訂正。十一時に決めた。再々訂正。八時半に決めた。",
     "八時半に決めた", "集合時刻を八時半に決めた"),
])
def test_latest_explicit_amendment_to_place_time_or_attendance(text, quote, expected):
    result, _ = run(material(source(text)), ask(quote=quote, ask=_INTENT))
    assert result.candidate.text == f"最後の訂正では、{expected}と書かれています。そう決めたのはなぜですか？"
    assert result.candidate.receipt["start"] == text.rindex(quote)


@pytest.mark.parametrize("text,quote", [
    (_CORRECTED, "私は参加を見送ることにした"),
    (_CORRECTED.replace("再訂正。私は", "再訂正。母は"), "母は参加すると決めた"),
    (_CORRECTED.replace("私は母に朗読会についてもう一度", "私は父に朗読会についてもう一度"), _FINAL),
    (_CORRECTED.replace("朗読会についてもう一度", "交流会についてもう一度"), _FINAL),
    (_CORRECTED + "訂正。まだ決めていない。", _FINAL),
    (_CORRECTED + "すべて架空の話だった。", _FINAL),
    ("私は会場を講堂に決めた。訂正。体育館に決めた。再訂正。母は図書室に決めた。", "体育館に決めた"),
    ("私は会場を講堂に決めた。訂正。体育館に決めた。再訂正。図書室に決めた。", "私は会場を講堂に決めた"),
    (_SPEECH, "私は時計がいい"),
    (_SPEECH.replace("私は時計がいい", "私は写真を選んだ"), "私は写真を選んだ"),
    (_SPEECH.replace("私は手紙を選んだ", "先輩は手紙を選んだ"), "先輩は手紙を選んだ"),
    ("記念品の相談で「私は花束がいい。私は時計がいい。私は写真がいい」", "私は時計がいい"),
])
def test_do_not_ask_for_superseded_or_unattributed_words(text, quote):
    result, calls = run(material(source(text)), ask(quote=quote, ask=_INTENT))
    assert not result.candidate and len(calls) == 1


def test_repeating_an_identical_utterance_needs_a_verified_speaker_and_explicit_scope():
    text = "集合場所の相談で「姉：公園がいい。私：私は書店を選んだ。姉：公園がいい。兄：駅がいい。私：私は書店を選んだ」"
    quote = "私は書店を選んだ"
    plan = ask(quote=quote, ask="本人が繰り返し述べた判断の理由")
    result, _ = run(material(source(text)), plan)
    assert result.candidate.text == "集合場所の相談で、あなたが書店を選んだのはなぜですか？"
    assert result.candidate.receipt["start"] == text.rindex(quote)
    for variant in [text.replace("私：", "姉：", 1), text.replace("私：", "", 1)]:
        assert not run(material(source(variant)), plan)[0].candidate
    for ambiguous, repeated in [(text, quote), (_CORRECTED, _FINAL)]:
        assert not run(material(source(ambiguous)), ask(quote=repeated))[0].candidate


def test_unnamed_words_are_not_attached_to_the_writer_or_to_a_neighbour():
    plan = ask(quote="私は手紙を選んだ")
    result, calls = run(material(source(_SPEECH)), plan)
    assert result.candidate.text == _QUESTION
    review = calls[-1][1]["personal_decision"]
    assert review["話者が不明な発言"] == ["私は時計がいい"]
    assert review["話者が明記されたほかの人の発言"] == ["先輩：花束がいい", "後輩：お菓子がいい", "先輩：花束がいい"]
    assert not run(material(source(_SPEECH)), plan, reading={"verdict":"reject","reason":"already_answered"})[0].candidate


def test_latest_answer_and_its_reason_are_not_reasked():
    for t, action, intent, reason in [
        (_CORRECTED, _FINAL, _INTENT, "仲間と参加したかったので、"),
        (_SPEECH, "私は手紙を選んだ", "引用した内容の理由", "予算を守りたかったので、"),
    ]:
        index = t.rindex(action)
        plan = ask(quote=action, ask=intent)
        for row in (source(t[:index] + reason + t[index:]), source(t, action=reason + action + "。")):
            result, calls = run(material(row), plan)
            assert not result.candidate and len(calls) == 1


@pytest.mark.parametrize("theme,scene,old,new", [
    ("人間関係", "group", "みんなが意見を出しやすいように、まず何をしますか？",
     "何人かで一緒にすることを決めるとき、みんなが意見を出しやすいように、あなたはまず何をしますか？"),
    ("自分の価値観", "change_mind", "まず、自分の考えのどんな点を確かめ直しますか？",
     "以前の自分の意見を見直すきっかけがあったとき、その意見のどんな点を、最初に確かめ直しますか？"),
])
def test_theme_names_the_person_or_view_being_revisited(theme, scene, old, new):
    result, _ = theme_run(theme, old, choose_theme=select_theme_angle(scene, "first_action"))
    assert result.candidate.text == new


def test_individual_doubled_speech_can_only_ground_the_explicit_self_report():
    text = "移動手段の相談。伯母「私はバスがいい」。叔父「私は船がいい」。伯母「私はバスがいい」。私は電車を選んだ。"
    result, _ = run(material(source(text)), ask(quote="私は電車を選んだ"))
    assert result.candidate.text == "移動手段の相談で、あなたが電車を選んだのはなぜですか？"
    assert not run(material(source(text)), ask(quote="私は船がいい"))[0].candidate
    assert not run(material(source(text)), ask(quote="私はバスがいい"))[0].candidate


def test_echo_of_the_authors_exact_words_must_keep_the_same_decision():
    plan = ask(quote=_FINAL, ask=_INTENT)
    result, _ = run(material(source(_CORRECTED)), plan, f"「{_FINAL}」としたのは、どんな理由からですか？")
    assert result.candidate.text == _TARGET
    wrong, _ = run(material(source(_CORRECTED)), plan, "「私は参加を見送ることにした」としたのは、どんな理由からですか？")
    assert not wrong.candidate


@pytest.mark.parametrize("text", [
    "記念品の相談で「私は花束がいい。私は時計がいい。私は色紙がいい」。私は手紙に決めた。",
    "記念品の相談で「私は花束がいい」「私は時計がいい」「私は色紙がいい」。私は手紙に決めた。",
    "記念品の相談で「私は花束がいい。私は時計がいい。私は色紙がいい。私：私は手紙に決めた」",
    "記念品の相談で「不明：私は花束がいい。私は時計がいい。私は色紙がいい」。私は手紙に決めた。",
])
def test_unlabelled_turns_need_a_separate_author_statement_or_an_explicit_self_label(text):
    plan = ask(quote="私は手紙に決めた")
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == "記念品の相談で、あなたが手紙に決めたのはなぜですか？"
    review = calls[-1][1]["personal_decision"]
    assert review["話者が不明な発言"] == ["私は花束がいい", "私は時計がいい", "私は色紙がいい"]
    assert review["話者が明記されたほかの人の発言"] == []
    assert not run(material(source(text)), ask(quote="私は時計がいい"))[0].candidate
    reason = text.replace("私は手紙", "予算を守りたかったので、私は手紙")
    assert not run(material(source(reason)), plan)[0].candidate
    ambiguous = text.replace("私：私", "私").replace("」。私は手紙に決めた。", "。私は手紙に決めた」")
    assert not run(material(source(ambiguous)), plan)[0].candidate
