"""Keep each contact, the reason for that contact and the author's answer together."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_SCENES, THEME_SCENE_WORDING, THEME_TARGET_FORMS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_question_generation import ask, material, read, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers


@pytest.mark.parametrize("quote,target", [
    ("先輩に電話をかけ、後輩にはメールを送った", "後輩にメールを送った"),
    ("叔父に手紙を出し、祖母には電話しました", "祖母に電話した"),
    ("弟にLINEを送り、母にも手紙を書きました", "母にも手紙を書いた"),
    ("祖母に手紙を書き、先生には電話をかけた", "先生に電話をかけた"),
    ("私は友達に電話し、姉にはメールを送りました", "姉にメールを送った"),
    ("伯母に手紙を出した", "伯母に手紙を出した"),
    ("私は祖父にLINEを送りました", "祖父にLINEを送った"),
])
def test_written_contact_preserves_recipient_and_citation(quote, target):
    for clip in {quote, quote.split("、")[-1]}:
        result, calls = run(material(source(quote + "。")), ask(quote=clip), "そうしたのはなぜですか？")
        body = target + "のは、どんな理由からですか？"
        assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
        assert calls[-1][1]["citation"] == quote and calls[-1][1]["body"] == body


@pytest.mark.parametrize("quote,echo,methods", [
    ("叔母に電話をかけ、叔父にはメールを送りました", "叔母に電話をかけ、叔父にはメールを送った", "電話とメール"),
    ("妹にLINEを送り、母に手紙を書きました", "妹にLINEを送り、母に手紙を書いた", "LINEと手紙"),
    ("姉に手紙を出してから、父に電話しました", "姉に手紙を出してから、父に電話した", "手紙と電話"),
])
def test_reason_for_different_methods_keeps_both_methods_and_review(quote, echo, methods):
    plan = ask(quote=quote, focus="PREFERENCE", ask=methods + "を使い分けた理由")
    rows = material(source(quote + "。"))
    draft = echo + "のは、どんな理由からですか？"
    result, calls = run(rows, plan, draft, reading=read(plan, record_reason=True, focus="REASON"))
    body = methods + "を使い分けたのは、どんな理由からですか？"
    assert result.candidate.text == f"「{quote}」と書いていましたが、{body}"
    assert calls[1][1]["focus"] == "REASON" and calls[-1][1]["body"] == body
    rejected, _ = run(rows, plan, draft, reading={"verdict": "reject", "reason": "already_answered"})
    assert rejected.candidate is None


def test_comparison_cannot_introduce_a_different_method_or_target():
    quote = "叔母に電話をかけ、叔父にはメールを送りました"
    plan = ask(quote=quote, focus="PREFERENCE", ask="電話とLINEを使い分けた理由")
    result, calls = run(material(source(quote + "。")), plan, "そうしたのはなぜですか？")
    assert not result.candidate and calls[1][1]["focus"] == "PREFERENCE"
    changed, _ = run(material(source(quote + "。")), ask(quote=quote),
                     "叔母に電話をかけ、叔母にはメールを送ったのは、どんな理由からですか？")
    assert not changed.candidate


@pytest.mark.parametrize("quote,clip", [
    ("弟にLINEを送り、母にも手紙を書きました", "弟にLINEを送り"),
    ("妹が弟にLINEを送り、母にも手紙を書きました", "母にも手紙を書きました"),
    ("祖母に手紙を書き、先生には電話をかけたらしい", "先生には電話をかけた"),
    ("祖母に手紙を書き、先生には電話をかけたわけではない", "先生には電話をかけた"),
    ("弟にLINEを送り、母にも手紙を書いたと聞いた", "母にも手紙を書いた"),
])
def test_do_not_select_another_contact_or_speaker(quote, clip):
    result, _ = run(material(source(quote + "。")), ask(quote=clip), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize("quote,reason", [
    ("祖母に電話をかけた", "祖母に電話をかけたのは、声が聞きたかったからです。"),
    ("上司にメールを送った", "上司にメールを送った理由は、文字として残したかったから。"),
    ("同僚にLINEを送った", "同僚にLINEを送ったのは、地図を添えたかったからです。"),
    ("妹に手紙を出した", "妹に手紙を出したのは、自分の字で書きたかったからだ。"),
    ("弟にLINEを送り、母にも手紙を書きました", "母に手紙を書いたのは、写真を同封したかったからだ。"),
    ("叔母に電話をかけ、叔父にはメールを送りました", "叔父にメールを送ったのは、案内図を見せたかったからです。"),
])
def test_same_record_already_names_recipient_and_method(quote, reason):
    for row, key in [(source(reason, action=quote + "。"), "r1.action"),
                     (source(quote + "。", action=reason), "r1.thought")]:
        result, calls = run(material(row), ask(source=key, quote=quote), "そうしたのはなぜですか？")
        assert result.plan_rejection_reason == "known_reason" and not result.candidate
        assert len(calls) == 1


@pytest.mark.parametrize("reason", [
    "母にメールを送ったのは、地図を添えたかったからだ。",
    "祖母に電話したのは、地図を送ったと伝えたかったからだ。",
    "祖母にメールを送ったのは、たぶん地図を添えたかったからだ。",
    "祖母にメールを送ったのは、地図を添えたかったからではない。",
    "祖母にメールを送ったのは、地図を添えたかったからだ。その説明は違っていた。",
    "祖母にメールを送ったのは、地図を添えたかったからだ。祖母にメールを送りました。",
    "兄が祖母にメールを送ったのは、地図を添えたかったからだ。",
    "メールを送ったのは、地図を添えたかったからだ。",
])
def test_sibling_field_cannot_explain_a_different_or_uncertain_contact(reason):
    quote = "祖母にメールを送った"
    result, _ = run(material(source(reason, action=quote + "。")),
                    ask(source="r1.action", quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text.endswith("メールを送ったのは、どんな理由からですか？")


def test_same_field_can_name_a_recipient_again_after_other_events():
    quote = "叔母に電話をかけ、叔父にはメールを送りました"
    result, _ = run(material(source(quote + "。家に戻った。洗濯をした。叔父にメールを送ったのは、地図を添えたかったからだ。")),
                    ask(quote=quote), "そうしたのはなぜですか？")
    assert result.plan_rejection_reason == "known_reason" and not result.candidate


def test_identical_method_in_another_record_does_not_answer_the_question():
    quote = "祖母にメールを送った"
    other = source("祖母にメールを送ったのは、地図を添えたかったからだ。", id=str(UUID(int=784)))
    rows = material(source(None, action=quote + "。"), other)
    result, _ = run(rows, ask(source="r1.action", quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text.endswith("メールを送ったのは、どんな理由からですか？")


@pytest.mark.parametrize("theme,scene,angle,body", [
    ("人間関係", "shared_news", "boundary", "その知らせについて、どこまで詳しく伝えたいですか？"),
    ("自分の価値観", "anonymous", "priority", "作品に添える名前を選ぶうえで、何を大切にしますか？"),
    ("仕事・学び", "routine", "change", "作業を続けるか、いったん区切るかを決める目安は何ですか？"),
    ("日々の過ごし方", "waiting", "change", "もし並んだとしたら、どんなときに途中で列を離れますか？"),
    ("これからのこと", "exhibit", "cue", "発表の場に申し込むとしたら、どんな条件を先に確かめたいですか？"),
])
def test_theme_asks_one_question_and_preserves_the_original_answer(theme, scene, angle, body):
    previous = THEME_TARGET_FORMS[theme, scene, angle]
    lead = THEME_SCENE_WORDING.get((theme, scene, angle), THEME_SCENES[theme][scene]) + "、"
    result, calls = theme_run(theme, previous, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == lead + body
    assert calls[-1][1]["body"] == body and calls[-1][1]["answer_kind"] == angle
    item = HistoryQuestion(id=UUID(int=78), lane="theme", theme=theme, question_text=lead + previous,
                           issued_on="2026-12-10", answered_at="2026-12-10T13:00:00+09:00", answer_text="状況によります。")
    assert item.model_dump()["question_text"] == lead + body and item.question_text == lead + previous
    assert item.model_dump()["answer_text"] == item.answer_text


def test_both_answer_ids_explain_only_the_correct_contact_in_map_and_diagram(choice_sql_source, monkeypatch):
    question = "叔父にメールを送ったのは、どんな理由からですか？"
    premium, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote="叔母に電話をかけ、叔父にはメールを送りました",
        record_target=question, scene="contact_channel", theme_body="どちらにするかは、何を決め手にしますか？",
        answers_by_lane=[
            ("theme", "出発時刻をすぐに確認したかったので、叔父に電話をかけた。"),
            ("records", "案内図を見せたかったので、叔父にメールを送った。"),
        ])
    assert "code" not in choice_sql_source.query(
        "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), "semantic.v3")
    assert plus["report_id"] == premium["report_id"]
    expected = {
        "叔父に電話をかけた": ("何を決め手にしますか？", "出発時刻をすぐに確認したかった"),
        "叔父にメールを送った": (question, "案内図を見せたかった"),
    }
    for current in (plus, premium):
        text = current["content_text"]
        assert "叔母" not in text and "叔父への連絡方法" in text
        assert len(current["meta"]["edges"]) == 1
        assert {node["title"] for node in current["meta"]["nodes"]} == set(expected)
        remaining = answers.copy()
        for node in current["meta"]["nodes"]:
            suffix, reason = expected[node["title"]]
            raw = call("analysis_cumulative_evidence", p_id=current["report_id"], p_node=node["node_ref"])
            item, = maps._project_evidence(OWNER, raw)
            issued, answer = remaining.pop(item["id"])
            assert issued.endswith(suffix) and issued not in text
            assert node["explanation"] == answer and item["deep_insight"] == dict(question_text=issued, answer_text=answer)
            assert reason in text and reason in answer
            assert node["context"] == (["選んだ理由", reason] if current is premium else [])
        assert not remaining
