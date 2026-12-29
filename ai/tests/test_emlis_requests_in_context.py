"""A question the writer asks themselves is not the other person's answer."""

import pytest

from cocolon_meaning_experience_engine import asking_for_help as request
from test_emlis_asking_for_help import _record
from test_emlis_receiving_news import (
    _continue,
    _start,
    answer,
    run,
    natural_questions as natural_questions,
    qdb as qdb,
)


@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize(
    "event,memo,category,responses,expected",
    [
        (
            "後輩に資料の作成を頼んだ。",
            "頼めてほっとしたけど、負担になってないかな",
            "学習",
            ("後輩も試験が近かった", "時間が足りなかった", "無理なら断ってほしい"),
            ("勉強", "試験", "時間が足りなかった", "無理なら断ってほしい"),
        ),
        (
            "後輩に相談した。",
            "負担になっていないか心配。でも、相談できてほっとした。",
            "仕事",
            (
                "後輩も忙しそうだったから",
                "私だけでは決められなかった",
                "次は早めに相談したい",
            ),
            ("お仕事", "忙しそう", "ご自身だけ", "早めに相談"),
        ),
        (
            "友達に引っ越しを手伝ってもらった。",
            "手伝ってもらえて安心した。でも、無理をさせていないか心配",
            "生活",
            (
                "よく分からない。でも友達は疲れていた",
                "一人では難しかった",
                "次は私が手伝いたい",
            ),
            ("引っ越し", "疲れていた", "一人では難しかった", "ご自身が手伝いたい"),
        ),
    ],
)
def test_both_feelings_survive_and_only_the_answered_details_are_added(
    qdb,
    natural_questions,
    monkeypatch,
    tier,
    limit,
    event,
    memo,
    category,
    responses,
    expected,
):
    user, key, owner, dto = _start(
        qdb,
        natural_questions,
        monkeypatch,
        tier,
        _record(memo=memo, memo_action=event, category=[category]),
    )
    asked = []
    for n, words in enumerate(responses[:limit]):
        if n:
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not dto["current_observation"]
        prompt = dto["pending_question"]["text"]
        assert prompt.endswith("？") and prompt not in asked
        asked.append(prompt)
        dto = run(answer(owner, user, dto, words, f"context-{n}"))
    assert dto == run(owner.get(user, key)) and dto["state"] == "COMPLETED"
    assert dto["issued_count"] == limit and not dto["can_continue"]
    text = dto["current_observation"]["text"]
    assert "とても心配" in text and ("ほっと" in text or "安心" in text)
    assert all((word in text) == (i <= limit) for i, word in enumerate(expected))
    assert all(
        x not in text
        for x in (
            "嫌われた",
            "引き受けてくれた",
            "責任感",
            "練習したこと",
            "疲れさせた",
        )
    )
    if not limit:
        assert text.count("。") <= 2


@pytest.mark.parametrize(
    "memo",
    [
        "負担をかけてないか心配。頼めてほっとしたのも本当。",
        "お願いできて安心したけど、迷惑をかけちゃったかな",
        "心配だけど頼めて安心した",
        "少し心配。でも頼めてほっとした",
    ],
)
def test_a_cause_is_not_inferred_from_a_short_worry(memo):
    current = _record(memo=memo)
    current["emotion_details"][1]["strength"] = "weak"
    item = request.read(current)
    assert item
    scene = request.experience(*request._parts_for(current))
    if not item.focus:
        assert "何が気に" in scene.prompt and "負担" not in scene.prompt
    assert request.prompt(scene, request.rows(scene, ["まだ分かりません。"])) is None
    for other in (
        "まだ分からない。でも、上司は疲れていた",
        "同僚は忙しくなかった",
        "妹も忙しい",
        "まだ分からないけど、忙しそうだった",
        "同僚も忙しいと聞いた",
    ):
        assert request.rows(scene, [other]) is None


@pytest.mark.parametrize(
    "change",
    [
        {"memo": "頼めて安心したけど、先輩に迷惑だったかな"},
        {"memo": "ほっとした。でも、迷惑じゃなかったと言ってくれた。"},
        {"memo": "ほっとしたけど、無理をさせていないか心配じゃない。"},
        {"memo": "相談できてほっとしたけど、負担になってないかな"},
        {"memo_action": "先輩が同僚に資料の確認を頼んだ。"},
        {"memo_action": "同僚に資料の確認を頼まれた。"},
        {"memo_action": "同僚に資料の確認を頼む予定だ。"},
    ],
)
def test_different_speaker_or_future_event_does_not_match(change):
    current = _record(
        **dict({"memo": "頼めてほっとしたけど、負担になってないかな"}, **change)
    )
    assert not request.read(current)


def test_a_named_detail_does_not_settle_an_uncertain_cause():
    current = _record(memo="頼めてほっとしたけど、心配")
    item = request.read(current)
    scene = request.experience(*request._parts_for(current))
    rows = request.rows(scene, ["まだ分からないけど、同僚も用事があった"])
    text = request._compose(item, "仕事", rows, "")
    assert "同僚の方も用事があったんですね。" in text
    assert "まだ分からない" in text and "とても心配" in text
    assert "用事があったことが" not in text and "用事があったから" not in text
