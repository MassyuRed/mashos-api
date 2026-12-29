"""A disagreement may constrain a past reading but never supplies a motive."""
import json

import emlis_interpretation_updates as updates
import pytest
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput


@pytest.mark.parametrize("phrase", [
    "そうは言っていません。", "そういうことじゃないんだけど", "違うってば", "ちょっと違うんじゃないかな",
    "そんなことは書いていないです。", "そういうふうに言ってないよ！", "違うんですが。",
    "理解が違う", "その解釈は違います。", "そうじゃありません。",
    "そう決めつけてほしくないです。", "そこは違うんです。", "そういう意味ではありません。",
    "いや、その受け取り方は少し違うと思います。", "ここは違います。そう決めつけないでください。",
    "そこの理解が違っています。", "決めつけるのはやめてください。",
])
def test_only_the_disagreement_is_not_an_explanation(phrase):
    assert needs_explanation(phrase)
    assert not needs_explanation(phrase + "前回は残業と時間が重なったからです。")
    assert not needs_explanation("お願いしてきた人が違うんです。")
    assert not needs_explanation("「" + phrase + "」と同僚が言いました。")


@pytest.mark.parametrize("was_marked", [False, True])
def test_short_admitted_record_keeps_its_dispute_without_reusing_a_reason(was_marked):
    old = {"input_id": "one", "id": "old", "revision": 1, "explanation": "途中でやめたかったからです。"}
    obj = {"input_id": "one", "id": "current", "revision": 2, "disputed": was_marked,
               "explanation": None if was_marked else "そういう意味ではありません。"}
    current = {"memo": "またやった。"}
    history = [{"input_id": "one", "original": {"memo": "やった。"}}]
    material = NaturalReplyInput("ref", json.dumps({"past_user_records": history}))
    for entries in ([obj, old], [old, obj]):
        selected = updates.select_explanations(current, history, entries)
        assert updates.guards(selected) == [["current", 2]]
        assert selected[0]["explanation"] is None
        assert json.loads(updates.attach(material, selected).eius_context_json) == [
            {"record": 2, "interpretation_disputed": True}]
        assert updates.select_explanations(current, [], entries) == []
    assert obj["disputed"] == was_marked
