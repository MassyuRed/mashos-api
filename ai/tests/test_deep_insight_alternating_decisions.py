"""Track each corrected item and every named speaker independently."""
import pytest

from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_corrected_decisions import _assert_evidence
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


_VENUE = ("私は陶芸教室の会場を工房に決めた。開始時刻は十時に決めた。会場を訂正、研修室に決めた。"
          "開始時刻を訂正、十一時に決めた。会場を再訂正、実習室に決めた。"
          "開始時刻を再訂正、全員が集まれるので、午後一時に決めた。")
_TIME = ("私は陶芸教室の開始時刻を午後二時に決めた。会場は実習室に決めた。開始時刻を訂正、正午に決めた。"
         "会場を訂正、講堂に決めた。開始時刻を再訂正、準備が間に合うので、午後二時に決めた。"
         "会場を再訂正、窯が使えるので、工房に決めた。")
_LUNCH = ("昼食の相談で「私はそばがいい」と父が言った。「私はカレーがいい」と母が言った。"
          "訂正。最初の発言は父ではなく兄だった。私は弁当を選んだ。")
_COLOR = ("装飾の相談で、姉が「赤がいい」と言い、「桃色がいい」と言い換えた後、"
          "弟も「桃色がいい」と言った。姉がもう一度「赤がいい」と言った。私は白を選んだ。")
_FINAL = "最後の訂正後の判断の理由"
_VENUE_Q = "陶芸教室の会場について、訂正後の記録には実習室とあります。そう決めたのはなぜですか？"
_LUNCH_Q = "昼食の相談で、あなたが弁当を選んだのはなぜですか？"
_COLOR_Q = "装飾の相談で、あなたが白を選んだのはなぜですか？"


def test_map_tracks_both_the_final_time_and_the_final_venue(choice_sql_source, monkeypatch):
    theme = "どんなことが分かれば、その意見を変えようと思いますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="実習室に決めた", record_text=_VENUE,
        record_ask=_FINAL, record_target=_VENUE_Q, scene="change_mind", theme_name="自分の価値観",
        theme_body=theme, theme_angle="change", answers_by_lane=[
            ("theme", _TIME),
            ("records", _VENUE.replace("再訂正、実習室", "再訂正、水道があるので、実習室")),
        ])
    body = premium["content_text"]
    assert "開始時刻を午後一時に決めたのは、全員が集まれるから" in body
    assert "開始時刻を午後二時に決めたのは、準備が間に合うから" in body
    assert "会場を実習室に決めたのは、水道があるから" in body
    assert "会場を工房に決めたのは、窯が使えるから" in body
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "以前の自分の意見を見直すきっかけがあったとき、" + theme: ("工房", "窯が使える"),
        _VENUE_Q: ("実習室", "水道がある"),
    })


@pytest.mark.parametrize("text,quote,question,alternative,item", [
    (_LUNCH, "私は弁当を選んだ", _LUNCH_Q, "サンドイッチ", "弁当"),
    (_LUNCH, "私は弁当を選んだ", _LUNCH_Q, "おにぎり", "弁当"),
    (_COLOR, "私は白を選んだ", _COLOR_Q, "青", "白"),
])
def test_map_keeps_the_revised_speaker_and_each_occurrence(choice_sql_source, monkeypatch, text, quote, question,
                                                            alternative, item):
    theme = "いくつかの案が出たら、何を基準に一つに絞りますか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=quote, record_text=text, record_target=question,
        scene="group", theme_body=theme, answers_by_lane=[
            ("theme", text.replace(quote, "時間を節約したかったので、私は" + alternative + "を選んだ")),
            ("records", text.replace(quote, "予算を守りたかったので、" + quote)),
        ])
    body = premium["content_text"]
    if text == _LUNCH:
        assert "兄" in body and "母" in body and "訂正" in body and "父は「私はそばがいい」" not in body
    else:
        assert "姉" in body and "最初と最後" in body and "「赤がいい」" in body
        assert "弟も「桃色がいい」" in body
    _assert_evidence(choice_sql_source, premium, call, answers, {
        "何人かで一緒にすることを決めるとき、" + theme: (alternative + "を選んだ", "時間を節約したかった"),
        question: (item + "を選んだ", "予算を守りたかった"),
    })


@pytest.mark.parametrize("text", [
    _VENUE,
    _VENUE.replace("訂正、", "訂正。"),
    _VENUE.replace("開始時刻は", "私は開始時刻を"),
])
def test_a_later_correction_and_reason_on_another_item_do_not_mask_the_open_question(text):
    plan = ask(quote="実習室に決めた", ask=_FINAL)
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == _VENUE_Q
    review = calls[0][1]["personal_decision"]
    assert review["今回尋ねる項目"] == "陶芸教室の会場"
    assert review["最後の訂正後"] == "実習室に決めた"
    assert review["判断の理由"] == []
    assert review["別の項目の訂正"][-1] == "全員が集まれるので、午後一時に決めた"
    assert not any("時刻" in x for x in review["訂正の経緯"])
    receipt = result.candidate.receipt
    assert text[receipt["start"]:receipt["end"]] == plan["quote"]
    split = calls[-1][1]["personal_decision"]
    assert split["別の項目"] == {"項目": "開始時刻", "原文の順序": review["別の項目の訂正"]}
    assert split["質問の項目"] == {
        "項目": "陶芸教室の会場", "原文の順序": [*review["訂正の経緯"], "実習室に決めた"]}
    right = {"別の判断": "午後一時に決めた", "別の動機": "全員が集まれるので",
             "本人の判断": "実習室に決めた", "動機": "", "判定": "出題"}
    for wrong in [
        {**right, "本人の判断": "午後一時に決めた"},
        {**right, "動機": "水道がある"},
        {**right, "動機": "全員が集まれるので"},
        {**right, "判定": "回答済み"},
        {**right, "別の判断": "十一時に決めた"},
        {**right, "別の動機": "雨が降ったので"},
        {"本人の判断": "実習室に決めた", "動機": "", "判定": "出題"},
    ]:
        assert not run(material(source(text)), plan, reading=wrong)[0].candidate


def test_a_return_to_the_original_time_is_bound_to_the_final_correction_only():
    text = _TIME.replace("準備が間に合うので、", "")
    quote = "午後二時に決めた"
    candidate = run(material(source(text)), ask(quote=quote, ask=_FINAL))[0].candidate
    assert candidate.text == "陶芸教室の開始時刻について、訂正後の記録には午後二時とあります。そう決めたのはなぜですか？"
    assert candidate.receipt["start"] == text.rindex(quote) != text.index(quote)
    assert not run(material(source(text)), ask(quote=quote))[0].candidate


@pytest.mark.parametrize("text,quote", [
    (_VENUE, "研修室に決めた"),
    (_VENUE, "午後一時に決めた"),
    (_TIME, "工房に決めた"),
    (_VENUE.replace("会場を再訂正", "再訂正"), "実習室に決めた"),
    (_VENUE.replace("会場を再訂正", "開始時刻を再訂正"), "実習室に決めた"),
    (_VENUE.replace("会場を再訂正", "会場を再々訂正"), "実習室に決めた"),
    (_VENUE.replace("会場を再訂正", "別の会場を再訂正"), "実習室に決めた"),
    (_VENUE.replace("実習室に決めた", "私は九時に決めた"), "私は九時に決めた"),
    (_VENUE.replace("実習室に決めた", "妹は実習室に決めた"), "妹は実習室に決めた"),
    (_VENUE.replace("実習室に決めた", "水道があるので、実習室に決めた"), "実習室に決めた"),
    (_VENUE + "会場についてはまだ決めていない。", "実習室に決めた"),
])
def test_alternating_decisions_require_unique_scopes_and_unanswered_reasons(text, quote):
    result, calls = run(material(source(text)), ask(quote=quote, ask=_FINAL))
    assert not result.candidate and len(calls) == 1


def test_correction_is_of_the_speaker_not_the_chosen_lunch():
    plan = ask(quote="私は弁当を選んだ")
    result, calls = run(material(source(_LUNCH)), plan)
    assert result.candidate.text == _LUNCH_Q
    review = calls[-1][1]["personal_decision"]
    assert review["話者が明記されたほかの人の発言"] == ["兄：私はそばがいい", "母：私はカレーがいい"]
    assert review["発言者の訂正"] == ["訂正。最初の発言は父ではなく兄だった"]
    assert review["本人の判断"] == "私は弁当を選んだ"
    assert not run(material(source(_LUNCH)), plan, reading={"verdict": "reject", "reason": "already_answered"})[0].candidate


def test_corrected_first_person_keeps_the_words_in_their_original_position():
    text = _LUNCH.replace("私はそばがいい", "私は弁当を選んだ").replace("兄だった。私は弁当を選んだ。", "私だった。")
    quote = "私は弁当を選んだ"
    result, _ = run(material(source(text)), ask(quote=quote))
    assert result.candidate.text == _LUNCH_Q and result.candidate.receipt["start"] == text.index(quote)
    retracted = text.replace("父が言った", "私が言った").replace("父ではなく私", "私ではなく父")
    assert not run(material(source(retracted)), ask(quote=quote))[0].candidate


@pytest.mark.parametrize("text", [
    _COLOR,
    _COLOR.replace("言い換えた後、", "言い換えた。"),
    _COLOR.replace("弟も「桃色がいい」", "弟も「赤がいい」"),
])
def test_same_words_are_kept_for_both_speakers_in_order(text):
    plan = ask(quote="私は白を選んだ")
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == _COLOR_Q
    review = calls[-1][1]["personal_decision"]
    echoed = "桃色がいい" if "弟も「桃色がいい」" in text else "赤がいい"
    assert review["話者が明記されたほかの人の発言"] == ["姉：赤がいい", "姉：桃色がいい", "弟：" + echoed, "姉：赤がいい"]
    assert review["本人の判断"] == plan["quote"]


@pytest.mark.parametrize("text,quote", [
    (_LUNCH, "私はそばがいい"),
    (_LUNCH.replace("父ではなく兄", "母ではなく兄"), "私は弁当を選んだ"),
    (_LUNCH.replace("父ではなく兄", "父ではなく父"), "私は弁当を選んだ"),
    (_LUNCH.replace("最初の発言", "二つ目の発言"), "私は弁当を選んだ"),
    (_LUNCH.replace("兄だった", "兄か弟だった"), "私は弁当を選んだ"),
    (_LUNCH.replace("私は弁当", "予算を守りたかったので、私は弁当"), "私は弁当を選んだ"),
    (_COLOR.replace("姉がもう一度", "弟がもう一度"), "私は白を選んだ"),
    (_COLOR.replace("弟も", "誰かも"), "私は白を選んだ"),
    (_COLOR.replace("私は白", "姉は白"), "姉は白を選んだ"),
    (_COLOR.replace("私は白", "予算を守りたかったので、私は白"), "私は白を選んだ"),
])
def test_dont_invent_ownership_or_repeat_a_known_reason(text, quote):
    result, _ = run(material(source(text)), ask(quote=quote))
    assert not result.candidate


@pytest.mark.parametrize("scene,old,expected", [
    ("conflict_repair", "言い直したあと、どんなやり取りがあれば、今度は伝わったと思えますか？",
     "自分の言葉が相手に違って伝わったと気づいたとき、"
     "言い直したあと、相手とどんなやり取りができたら、誤解が解けたと思えますか？"),
    ("group", "みんなのどんな様子から、この決め方でよかったと感じますか？",
     "何人かで一緒にすることを決めるとき、"
     "みんなのどんな反応を見ると、案の決め方がよかったと思えますか？"),
])
def test_the_theme_question_makes_clear_what_to_look_for_in_the_response(scene, old, expected):
    result, _ = theme_run("人間関係", old, choose_theme=select_theme_angle(scene, "outcome"))
    assert result.candidate.text == expected


@pytest.mark.parametrize("pointer", ["最初の発言者", "「私はそばがいい」と言ったの", "「私はそばがいい」"])
def test_attribution_can_refer_to_a_unique_utterance_or_its_position(pointer):
    text = _LUNCH.replace("最初の発言", pointer)
    plan = ask(quote="私は弁当を選んだ")
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == _LUNCH_Q
    assert calls[-1][1]["personal_decision"]["話者が明記されたほかの人の発言"][0] == "兄：私はそばがいい"
    if "「" in pointer:
        assert not run(material(source(text.replace("カレー", "そば"))), plan)[0].candidate


def test_matching_words_can_precede_the_rewording_too():
    text = ("装飾の相談で、姉が「赤がいい」と言い、弟も「赤がいい」と話した。"
            "姉は「桃色がいい」と言い換えた後、再び「赤がいい」と言った。私は白を選んだ。")
    plan = ask(quote="私は白を選んだ")
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == _COLOR_Q
    assert calls[-1][1]["personal_decision"]["話者が明記されたほかの人の発言"] == [
        "姉：赤がいい", "弟：赤がいい", "姉：桃色がいい", "姉：赤がいい"]
    assert not run(material(source(text.replace("姉は「桃色", "弟は「桃色"))), plan)[0].candidate


@pytest.mark.parametrize("dish", ["おにぎり", "お弁当", "焼き魚", "うどん", "そば", "ご飯", "ごはん"])
def test_correction_keeps_the_meal_choice_with_the_writer(dish):
    text = _LUNCH.replace("弁当", dish)
    quote = "私は" + dish + "を選んだ"
    plan = ask(quote=quote)
    result, _ = run(material(source(text)), plan)
    assert result.candidate.text == _LUNCH_Q.replace("弁当", dish)
    assert not run(material(source(text.replace("昼食", "装飾"))), plan)[0].candidate
    assert not run(material(source(text.replace(quote, "予算を守りたかったので、" + quote))), plan)[0].candidate


def test_an_explicit_skip_with_empty_fields_stops_before_wording_and_readback():
    skipped = {"decision": "skip", "focus": "", "source": "", "quote": "", "condition": "", "ask": ""}
    result, calls = run(material(source(_LUNCH)), skipped)
    assert result.disposition == "no_merit" and not result.candidate and len(calls) == 1
    conflicting, calls = run(material(source(_LUNCH)), {**skipped, "quote": "私は弁当を選んだ"})
    assert not conflicting.candidate and conflicting.plan_rejection_reason == "invalid_shape" and len(calls) == 1


def test_a_numbered_amendment_is_applied_to_the_explicit_speaker_list():
    text = ("行き先の相談で「植物園がいい」「遊園地がいい」。最初の発言は妹、二つ目の発言は母だった。"
            "訂正。最初の発言は妹ではなく姉だった。私は美術館を選んだ。")
    plan = ask(quote="私は美術館を選んだ")
    result, calls = run(material(source(text)), plan)
    assert result.candidate.text == "行き先の相談で、あなたが美術館を選んだのはなぜですか？"
    assert calls[0][1]["personal_decision"]["話者が明記されたほかの人の発言"] == ["姉：植物園がいい", "母：遊園地がいい"]
    assert not run(material(source(text.replace("私は美術館", "雨を避けたかったので、私は美術館"))), plan)[0].candidate


@pytest.mark.parametrize("action", [
    "水道があるので、実習室に決めた。",
    "私は水道があるので、実習室に決めた。",
    "会場は水道があるので、実習室に決めた。",
])
def test_a_reason_may_already_be_in_the_other_field_of_the_same_record(action):
    plan = ask(quote="実習室に決めた", ask=_FINAL)
    result, calls = run(material(source(_VENUE, action=action)), plan)
    assert not result.candidate and result.plan_rejection_reason == "known_reason" and len(calls) == 1
    different = "開始時刻は全員が集まれるので、午後一時に決めた。"
    assert run(material(source(_VENUE, action=different)), plan)[0].candidate.text == _VENUE_Q


_COOKING = ("私は料理講座の会場を集会所に決めた。開始時刻は八時に決めた。会場を訂正、会議室に決めた。"
            "開始時刻を訂正、九時に決めた。会場を再訂正、調理室に決めた。"
            "開始時刻を再訂正、市場に寄れるので、十一時に決めた。")


@pytest.mark.parametrize("action,status", [
    ("会場を調理室に決めたのは、洗い場が広いからです。", "known_reason"),
    ("会場を調理室に決めた理由は、水道があるからだ。", "known_reason"),
    ("会場はみんなの希望で調理室に決めた。", "known_reason"),
    ("会場を調理室に決めたのは私ではない。", "quote_unbound"),
    ("会場を調理室に決めたのは先生でした。", "quote_unbound"),
])
def test_other_field_can_follow_the_choice_with_a_reason_or_a_different_author(action, status):
    plan = ask(quote="調理室に決めた", ask=_FINAL)
    rejected, calls = run(material(source(_COOKING, action=action)), plan)
    assert rejected.plan_rejection_reason == status and len(calls) == 1
    other = "開始時刻を十一時に決めたのは、市場に寄れるからです。"
    result, _ = run(material(source(_COOKING, action=other)), plan)
    assert result.candidate.text == "料理講座の会場について、訂正後の記録には調理室とあります。そう決めたのはなぜですか？"


def test_previously_issued_theme_questions_preserve_the_answer_and_the_exact_source():
    from uuid import UUID
    from api_deep_insight import HistoryQuestion
    from cocolon_meaning_experience_engine.deep_insight_theme import (
        THEME_EDITING_FORMS, THEME_SCENES, _EARLIER_GROUP_AND_SPEECH,
    )

    for position, previous in _EARLIER_GROUP_AND_SPEECH.items():
        theme, scene, _ = position
        lead = THEME_SCENES[theme][scene] + "、"
        for prefix in ("", "自分の場合、"):
            original = prefix + lead + previous
            record = HistoryQuestion(id=UUID(int=32), lane="theme", theme=theme, question_text=original,
                                     issued_on="2026-12-01", answered_at="2026-12-01T16:00:00+09:00",
                                     answer_text="その場での話し合いを大切にしています。")
            displayed = record.model_dump()
            assert displayed["question_text"] == (original if prefix else lead + THEME_EDITING_FORMS[position])
            assert displayed["id"] == record.id and displayed["answer_text"] == record.answer_text
            assert record.question_text == original
