"""Ask about one identified decision, not a nearby event or a known reason."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


@pytest.mark.parametrize("quote,target", [
    ("母にメールを送ったが、父には手紙を出した", "父に手紙を出した"),
    ("先生にメールを送ってから、後輩に電話した", "後輩に電話した"),
    ("妹に手紙を出してから、母に電話をかけた", "母に電話をかけた"),
    ("母に電話をかけてから、弟にメールを送りました", "弟にメールを送った"),
    ("姉に電話した後、叔母に手紙を書きました", "叔母に手紙を書いた"),
    ("祖父に電話をしたあとで、祖母にも手紙を出した", "祖母にも手紙を出した"),
    ("姉にメールを送るつもりだったけれど、直接会って話した", "直接会って話した"),
])
def test_second_contact_keeps_recipient_and_method(quote, target):
    rows = material(source(None, action=quote + "。"))
    for part in (quote, quote.split("、")[1]):
        result, calls = run(rows, ask(source="r1.action", quote=part), "そうしたのはなぜですか？")
        assert result.candidate.text == f"「{quote}」と書いていましたが、{target}のは、どんな理由からですか？"
        assert calls[1][1]["quote"] == calls[-1][1]["citation"] == quote
        assert calls[-1][1]["body"] == f"{target}のは、どんな理由からですか？"


@pytest.mark.parametrize("quote,part", [
    ("母にメールを送ったが、父には手紙を出した", "母にメールを送った"),
    ("先輩が母にメールを送ったが、父には手紙を出した", "父には手紙を出した"),
    ("母にメールを送ったが、父には手紙を出したわけではない", "父には手紙を出した"),
    ("母にメールを送ったが、父には手紙を出したと聞いた", "母にメールを送ったが、父には手紙を出したと聞いた"),
    ("姉に電話した後、叔母に手紙を書いたらしい", "叔母に手紙を書いた"),
    ("母にメールを送ってから、妹が父に電話した", "父に電話した"),
])
def test_do_not_switch_target_or_attribute_a_report(quote, part):
    result, _ = run(material(source(quote + "。")), ask(quote=part), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize("quote,rest", [
    ("父にメールを送った", "雨が降り始めた。メールを送ったのは、時間を正確に伝えたかったからです。"),
    ("友人に手紙を出した", "お茶を飲んだ。手紙を出したのは、思いを残したかったからだ。"),
    ("友人に相談した", "犬と散歩した。相談したのは、自分一人では決められなかったからだ。"),
    ("駅から自宅までバスで帰った", "花を買った。バスで帰ったのは、荷物が重かったからだ。"),
    ("駅から職場まで電車で行った", "昼にスープを飲んだ。電車で行ったのは、雨が強かったからだ。"),
    ("駅から職場まで歩いて行った", "帰りに封筒を買った。歩いて行ったのは、天気が良かったからだ。"),
    ("自習室で数学を勉強した", "帰りにパンを買った。自習室で勉強したのは、静かな場所で集中したかったからだ。"),
    ("自宅で数学を勉強した", "午後に玄関を掃除した。自宅で勉強したのは、移動時間を省きたかったからだ。"),
    ("妹に電話をかけた", "買い物をした。公園に寄った。電話をかけた理由は、すぐに返事がほしかったからです。"),
])
def test_later_reason_that_names_the_same_action_is_not_asked_again(quote, rest):
    record = quote + "。" + rest
    for row, slot in [(source(record), "r1.thought"), (source(None, action=record), "r1.action")]:
        result, calls = run(material(row), ask(source=slot, quote=quote), "そうしたのはなぜですか？")
        assert not result.candidate and result.plan_rejection_reason == "known_reason"
        assert len(calls) == 1


@pytest.mark.parametrize("ending", [
    "時間を正確に伝えたかったからです。",
    "メールを送ったのは、妹がそう言ったかららしい。",
    "メールを送ったのは、時間を正確に伝えたかったからではない。",
    "メールを送ったのは、時間を正確に伝えたかったからだ。その理由は違っていた。",
    "母にメールを送ったのは、時間を正確に伝えたかったからだ。",
    "姉にもメールを送った。メールを送ったのは、時間を正確に伝えたかったからだ。",
    "メールを送ったのは、たぶん時間を正確に伝えたかったからだ。",
    "メールを送ったのは、朝の九時からです。",
])
def test_unrelated_ambiguous_or_withdrawn_motive_does_not_close_the_question(ending):
    quote = "父にメールを送った"
    result, _ = run(material(source(quote + "。雨が降り始めた。" + ending)), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text.endswith("メールを送ったのは、どんな理由からですか？")


@pytest.mark.parametrize("rest", [
    "夕方に掃除した。図書館で勉強したのは、家が暗かったからだ。",
    "自習室で英語を勉強した。自習室で勉強したのは、家が暗かったからだ。",
    "帰りにパンを買った。自習室で英語を勉強したのは、家が暗かったからだ。",
])
def test_a_different_place_subject_or_second_study_event_cannot_supply_the_reason(rest):
    quote = "自習室で数学を勉強した"
    result, _ = run(material(source(quote + "。" + rest)), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate is not None


@pytest.mark.parametrize("theme,scene,angle,question", [
    ("人間関係", "cancel", "change", "いつもと違う方法で相手に知らせるとしたら、どんなときですか？"),
    ("自分の価値観", "shortcut", "priority", "時間をかけてでも仕上がりを優先するかどうか、何を目安に決めますか？"),
    ("仕事・学び", "deadlines", "first_action", "作業の順番を決めるために、最初に何を整理しますか？"),
    ("日々の過ごし方", "free_morning", "priority", "先に休むか、やりたいことから始めるかを決める目安は何ですか？"),
    ("これからのこと", "exhibit", "change", "どんなきっかけがあれば、思い描いていた時期より早く発表してみたいですか？"),
])
def test_same_topic_history_and_new_question_use_one_clear_target(theme, scene, angle, question):
    original = _PREVIOUS_CONDITIONAL_BODIES[theme, scene, angle]
    lead = THEME_SCENES[theme][scene] + "、"
    result, calls = theme_run(theme, original, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == lead + question and calls[-1][1]["body"] == question
    item = HistoryQuestion(id=UUID(int=73), lane="theme", theme=theme, question_text=lead + original,
                           issued_on="2026-12-16", answered_at="2026-12-16T13:00:00+09:00",
                           answer_text="その日の状況によります。")
    assert item.model_dump()["question_text"] == lead + question and item.question_text == lead + original
    assert item.model_dump()["answer_text"] == item.answer_text


def test_two_contact_methods_keep_authored_reasons_in_the_map(choice_sql_source, monkeypatch):
    quote = "母に電話をかけてから、弟にメールを送った"
    question = "弟にメールを送ったのは、どんな理由からですか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=quote, record_target=question, scene="contact_channel",
        theme_body="どちらにするかは、何を決め手にしますか？",
        answers_by_lane=[
            ("theme", "直接声を聞きたかったので、弟に電話をかけた。"),
            ("records", "住所を正確に伝えたかったので、弟にメールを送った。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    for current in (plus, premium):
        text = current["content_text"]
        assert "母に電話" not in text and "弟への連絡方法" in text
        assert len(current["meta"]["edges"]) == 1
        seen = set()
        for node in current["meta"]["nodes"]:
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            issued, answer = answers[item["id"]]
            assert node["explanation"] == answer and item["deep_insight"] == dict(question_text=issued, answer_text=answer)
            if node["title"] == "弟にメールを送った":
                assert issued.endswith(question)
                reason = "住所を正確に伝えたかった"
            else:
                assert node["title"] == "弟に電話をかけた" and issued.endswith("何を決め手にしますか？")
                reason = "直接声を聞きたかった"
            assert reason in text and reason in answer
            assert node["context"] == (["選んだ理由", reason] if current is premium else [])
            seen.add(item["id"])
        assert seen == set(answers)
