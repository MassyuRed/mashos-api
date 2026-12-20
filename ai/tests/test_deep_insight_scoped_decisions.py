"""A change to one decision does not replace another or change who spoke."""
import pytest

from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_corrected_decisions import _assert_evidence
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


_VENUE = ("私は撮影会の会場を公園に決めた。私は集合時刻を九時に決めた。会場を訂正。"
          "私は広場に決めた。会場を再訂正。私はホールに決めた。")
_TIME = ("私は撮影会の集合時刻を七時に決めた。私は会場を図書館に決めた。集合時刻を訂正。"
         "私は八時に決めた。集合時刻を再訂正。全員が集まれるので、私は十時に決めた。")
_DINNER = "夕食の相談で「私はパンがいい」と妹が言った。「私はご飯がいい」と姉が言った。私は麺を選んだ。"
_LEAVING = ("出発場所の相談で、父が「駅がいい」と言い、「改札がいい」と言い換えた後、"
            "もう一度「駅がいい」と言った。私は公園を選んだ。")
_FINAL = "最後の訂正後の判断の理由"
_VENUE_Q = "最後の訂正では、撮影会の会場をホールに決めたと書かれています。そう決めたのはなぜですか？"
_DINNER_Q = "夕食の相談で、あなたが麺を選んだのはなぜですか？"
_LEAVING_Q = "出発場所の相談で、あなたが公園を選んだのはなぜですか？"


def test_map_separates_the_corrected_field_in_both_answers(choice_sql_source, monkeypatch):
    theme = "どんなことが分かれば、その意見を変えようと思いますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="私はホールに決めた", record_text=_VENUE,
        record_ask=_FINAL, record_target=_VENUE_Q, scene="change_mind", theme_name="自分の価値観",
        theme_body=theme, theme_angle="change", answers_by_lane=[
            ("theme", _TIME),
            ("records", _VENUE.replace("再訂正。", "再訂正。雨が降ったので、")),
        ])
    titles = [n["title"] for n in premium["meta"]["nodes"]]
    assert any("集合時刻は十時に訂正" in title and "会場は図書館" in title for title in titles)
    assert any("会場はホールに訂正" in title and "集合時刻は九時" in title for title in titles)
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "以前の自分の意見を見直すきっかけがあったとき、" + theme: ("十時", "全員が集まれる"),
        _VENUE_Q: ("ホール", "雨が降った"),
    })


@pytest.mark.parametrize("text,quote,question,alternative,other_item,reason", [
    (_DINNER, "私は麺を選んだ", _DINNER_Q, "弁当", "麺", "予算を守りたかった"),
    (_LEAVING, "私は公園を選んだ", _LEAVING_Q, "書店", "公園", "雨を避けたかった"),
])
def test_map_preserves_the_speakers_and_both_answers(choice_sql_source, monkeypatch, text, quote, question,
                                                     alternative, other_item, reason):
    theme = "いくつかの案が出たら、何を基準に一つに絞りますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=quote, record_text=text, record_target=question,
        scene="group", theme_body=theme, answers_by_lane=[
            ("theme", text.replace(quote, reason + "ので、私は" + alternative + "を選んだ")),
            ("records", text.replace(quote, "時間を節約したかったので、" + quote)),
        ])
    body = premium["content_text"]
    if text == _DINNER:
        assert "妹は「私はパンがいい」" in body and "姉は「私はご飯がいい」" in body
    else:
        assert "父" in body and "最初と最後" in body and "「駅がいい」" in body and "「改札がいい」" in body
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "何人かで一緒にすることを決めるとき、" + theme: (alternative + "を選んだ", reason),
        question: (other_item + "を選んだ", "時間を節約したかった"),
    })


@pytest.mark.parametrize("text", [
    _VENUE,
    _VENUE.replace("訂正。", "訂正、"),
    _VENUE.replace("私は集合時刻を九時に決めた。", "") + "私は集合時刻を九時に決めた。",
    _VENUE.replace("会場を訂正。", "会場だけを訂正。"),
])
def test_only_the_named_correction_supplies_the_final_choice(text):
    quote = "私はホールに決めた"
    plan = ask(quote=quote, ask=_FINAL)
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == _VENUE_Q
    review = calls[-1][1]["personal_decision"]
    assert review["訂正の対象"] == "撮影会の会場" and review["最後の訂正後"] == quote
    assert review["訂正していない判断"] == ["私は集合時刻を九時に決めた"]
    assert not any("九時" in row for row in review["訂正の経緯"])
    receipt = result.candidate.receipt
    assert text[receipt["start"]:receipt["end"]] == quote
    for change in [
        {"本人の判断": "私は集合時刻を九時に決めた", "動機": "", "判定": "出題"},
        {"本人の判断": quote, "動機": "雨が降ったので", "判定": "出題"},
        {"本人の判断": quote, "動機": "", "判定": "回答済み"},
    ]:
        rejected, _ = run(material(source(text)), plan, reading=change)
        assert not rejected.candidate and rejected.rejection_stage == "reader"


@pytest.mark.parametrize("text,quote", [
    (_VENUE, "私は広場に決めた"),
    (_VENUE, "私は集合時刻を九時に決めた"),
    (_VENUE.replace("会場を再訂正", "再訂正"), "私はホールに決めた"),
    (_VENUE.replace("会場を再訂正", "集合時刻を再訂正"), "私はホールに決めた"),
    (_VENUE.replace("会場を訂正", "会場を再訂正"), "私はホールに決めた"),
    (_VENUE.replace("私はホール", "妹はホール"), "妹はホールに決めた"),
    (_VENUE.replace("私は集合時刻", "私は別件の集合時刻"), "私はホールに決めた"),
    (_VENUE.replace("私はホール", "私は十時"), "私は十時に決めた"),
    (_VENUE.replace("私はホール", "雨が降ったので、私はホール"), "私はホールに決めた"),
    (_VENUE + "でも、まだ決めていない。", "私はホールに決めた"),
])
def test_mixed_corrections_cannot_be_transferred_or_reasked(text, quote):
    result, calls = run(material(source(text)), ask(quote=quote, ask=_FINAL))
    assert not result.candidate and len(calls) == 1


@pytest.mark.parametrize("text,quote,question", [
    (_DINNER, "私は麺を選んだ", _DINNER_Q),
    (_DINNER.replace("と妹が言った", "と言ったのは妹だった"), "私は麺を選んだ", _DINNER_Q),
    (_DINNER.replace("と妹が言った", "は妹の発言だった"), "私は麺を選んだ", _DINNER_Q),
    ("夕食の相談で「私はパンがいい」「私はご飯がいい」。最初の発言は妹、二つ目の発言は姉だった。私は麺を選んだ。",
     "私は麺を選んだ", _DINNER_Q),
    ("夕食の相談で「私はパンがいい。私はご飯がいい」。最初の発言は妹、二つ目の発言は姉だった。私は麺を選んだ。",
     "私は麺を選んだ", _DINNER_Q),
    ("夕食の相談で「私はパンがいい」と妹が言った。「私は麺を選んだ」と言ったのは私だった。",
     "私は麺を選んだ", _DINNER_Q),
    (_LEAVING, "私は公園を選んだ", _LEAVING_Q),
    (_LEAVING.replace("言い換えた後、もう一度", "言い直し、最後に").replace("と言った。", "に戻った。"),
     "私は公園を選んだ", _LEAVING_Q),
])
def test_a_later_speaker_or_a_return_to_the_same_words_is_not_the_authors_action(text, quote, question):
    plan = ask(quote=quote)
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == question
    review = calls[-1][1]["personal_decision"]
    assert review["本人の判断"] == quote
    remarks = review["話者が明記されたほかの人の発言"]
    if "父" in text:
        assert remarks == ["父：駅がいい", "父：改札がいい", "父：駅がいい"]
    else:
        assert "妹" in remarks[0] and "私はパンがいい" in remarks[0]
        if "姉" in text:
            assert "姉" in remarks[1] and "私はご飯がいい" in remarks[1]
    for row in [source(text.replace(quote, "時間を節約したかったので、" + quote)),
                source(text, action="時間を節約したかったので、" + quote + "。")]:
        assert not run(material(row), plan)[0].candidate


@pytest.mark.parametrize("text,quote", [
    (_DINNER, "私はパンがいい"),
    (_DINNER, "私はご飯がいい"),
    (_DINNER.replace("私は麺", "妹は麺"), "妹は麺を選んだ"),
    (_DINNER.replace("と妹が言った", "と誰かが言った"), "私は麺を選んだ"),
    (_DINNER.replace("私はパンがいい", "私は麺を選んだ"), "私は麺を選んだ"),
    ("夕食の相談で「私は麺を選んだ」と姉が言った。", "私は麺を選んだ"),
    (_LEAVING.replace("「改札がいい」", "姉が「改札がいい」"), "私は公園を選んだ"),
    (_LEAVING.replace("もう一度「駅", "もう一度「広場"), "私は公園を選んだ"),
])
def test_ambiguous_or_other_speech_is_not_reassigned(text, quote):
    result, calls = run(material(source(text)), ask(quote=quote))
    assert not result.candidate and len(calls) == 1


@pytest.mark.parametrize("theme,scene,old,expected", [
    ("人間関係", "conflict_repair", "言い直す前に、相手がどう受け取ったかを知るために何を聞きたいですか？",
     "自分の言葉が相手に違って伝わったと気づいたとき、"
     "言い直す前に、あなたの言葉がどう伝わったかを確かめるために、相手に何を聞きますか？"),
    ("自分の価値観", "change_mind", "前の意見の根拠と新しい情報を比べるなら、どんな事実を確かめますか？",
     "以前の自分の意見を見直すきっかけがあったとき、"
     "前にそう考えた理由と新しく知ったことを比べるために、どんな事実を確かめますか？"),
])
def test_theme_cue_makes_the_person_and_basis_of_comparison_clear(theme, scene, old, expected):
    result, _ = theme_run(theme, old, choose_theme=select_theme_angle(scene, "cue"))
    assert result.candidate.text == expected


@pytest.mark.parametrize("text", [
    "夕食の相談で「私はパンがいい」「私は麺を選んだ」。最初の発言は妹、二つ目の発言は私だった。",
    "夕食の相談で「私はパンがいい。私は麺を選んだ」。発言者は順に妹、私だった。",
    "夕食の相談で「私はパンがいい」と言ったのは妹。「私は麺を選んだ」と言ったのは私。",
    "夕食の相談で「私は麺を選んだ」「私はパンがいい」。話したのは順に、私と妹だった。",
])
def test_a_later_explicit_self_label_keeps_the_original_quote_offset(text):
    quote = "私は麺を選んだ"
    plan = ask(quote=quote)
    result, _ = run(material(source(text)), plan)
    assert result.candidate.text == _DINNER_Q
    assert result.candidate.receipt["start"] == text.index(quote)
    for actor in ("姉", "誰か", "妹か私"):
        ambiguous = text.replace("私だった。", actor + "だった。").replace("のは私。", "のは" + actor + "。")
        ambiguous = ambiguous.replace("私と妹だった。", actor + "と妹だった。")
        assert not run(material(source(ambiguous)), plan)[0].candidate
