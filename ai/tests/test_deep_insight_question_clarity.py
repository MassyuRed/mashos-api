"""Exercise the actual DeepInsight writer, repair and read paths with synthetic model outputs."""
import pytest

from test_deep_insight_question_generation import ask, material, run, source, theme_run


@pytest.mark.parametrize("draft", [
    "あなたにはどんな意味として届きましたか？",
    "そのとき、ご自身にはどのような意味として伝わりましたか？",
    "あなたにとってどんな意味がありましたか？",
    "どんな意味でしたか？",
    "それは、どういう意味でしょうか？",
    "自分にとってどんな意味を持っていますか？",
])
def test_record_rewrites_the_question_about_a_specific_feeling_before_reading(draft):
    quote = "撮影会に誘われたのに少し寂しかった"
    original = material(source(quote + "。"))
    plan = ask(focus="MEANING", quote=quote, ask="撮影会に誘われたときに寂しさを感じたところ")
    repaired = "どんなところに少し寂しさを感じましたか？"
    result, calls = run(original, plan, draft, rewrite=repaired)
    assert result.disposition == "selected"
    assert result.candidate.text == f"「{quote}」と書いていましたが、{repaired}"
    assert len(calls) == 4
    assert calls[2][1]["ask"] == plan["ask"]
    assert calls[-1][1]["question"] == result.candidate.text

    # Never issue the unchanged vague question, even if the reader would accept it.
    refused, calls = run(original, plan, draft)
    assert refused.candidate is None and refused.rejection_stage == "writer"
    assert len(calls) == 3


@pytest.mark.parametrize("draft", [
    "家族と食卓を囲む時間には、あなたにとってどんな意味がありますか？",
    "毎週家族が集まることには、どのような意味がありましたか？",
])
def test_a_named_subject_can_still_be_explored_without_rewriting(draft):
    quote = "毎週家族が集まって夕食をとる"
    plan = ask(focus="MEANING", quote=quote, ask="毎週家族と食卓を囲む時間の意味")
    result, calls = run(material(source(quote + "。")), plan, draft)
    assert result.candidate.text.endswith(draft)
    assert len(calls) == 3 and calls[-1][1]["question"] == result.candidate.text


@pytest.mark.parametrize("draft", [
    "どんなときですか？", "どういうことですか？", "あなたにとってどんな意味がありますか？",
])
def test_theme_repair_retains_the_scene_and_asks_for_the_first_topic(draft):
    repaired = "最初にどんな話題を出しますか？"
    result, calls = theme_run("人間関係", draft, repair=repaired)
    assert result.candidate.text == f"初対面の人と話すとき、{repaired}"
    assert len(calls) == 3 and calls[-1][1]["body"] == repaired
    failed, calls = theme_run("人間関係", draft)
    assert failed.candidate is None and len(calls) == 2
