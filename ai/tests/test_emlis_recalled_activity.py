"""Replay the speaker's evidence in written order, even when the story starts at the end."""

import pytest
from cocolon_meaning_experience_engine import feeling_sequence as timing
from test_emlis_receiving_news import _continue, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414


def _fields(memo, action="", category="仕事"):
    return {
        "memo": memo,
        "memo_action": action,
        "category": [category],
        "emotions": ["喜び", "不安"],
        "emotion_details": [
            {"type": "喜び", "strength": "strong"},
            {"type": "不安", "strength": "weak"},
        ],
    }


@pytest.mark.parametrize(
    "current,context,answer_one,partner,language",
    [
        (
            _fields(
                "後半は楽しかった。でも前半はちょっと緊張してた。",
                "私は中国語の体験会に参加した。",
            ),
            "お仕事で参加した中国語の体験会",
            "私が同僚と中国語で話せた",
            "同僚の方",
            "中国語",
        ),
        (
            _fields(
                "後半は楽しかった！前半は緊張してた。僕は英語の体験会に参加した。",
                category="学習",
            ),
            "英語の勉強で参加した体験会",
            "僕は先生と英語で話せた",
            "先生",
            "英語",
        ),
        (
            _fields(
                "私は韓国語の体験会に参加しました。後半は楽しかったけど、前半は緊張していました。",
                category="趣味",
            ),
            "趣味で参加した韓国語の体験会",
            "わたしは友達と韓国語で話せたからです",
            "お友達",
            "韓国語",
        ),
    ],
)
@pytest.mark.parametrize("tier,count", [("free", 0), ("plus", 1), ("premium", 3)])
def test_recalled_activity_reopens_in_event_order(
    natural_questions,
    qdb,
    monkeypatch,
    current,
    context,
    answer_one,
    partner,
    language,
    tier,
    count,
):
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    turns = (answer_one, "質問に答えられるか", "次は自分から質問したい")
    for i, value in enumerate(turns[:count]):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not dto["current_observation"]
        question = dto["pending_question"]["text"]
        assert question.endswith("？")
        assert ("後半", "前半", partner)[i] in question
        if i == 2:
            assert language in question and "また" in question
        dto = run(answer(owner, user, dto, value, f"recalled-{i}"))
    assert dto == run(owner.get(user, key))
    assert dto["state"] == "COMPLETED" and dto["issued_count"] == count
    assert not dto["can_continue"]
    body = dto["current_observation"]["text"]
    assert (
        body.index(context)
        < body.index("少し緊張していた")
        < body.index("とても楽しかった")
    )
    assert ("話せ" in body) == (count > 0)
    assert ("質問に答えられるか" in body) == ("質問する側" in body) == (count == 3)
    if count:
        assert (
            body.index("少し緊張していた")
            < body.index("話せ")
            < body.index("とても楽しかった")
        )
    else:
        assert body.count("。") <= 2
    if count == 3:
        assert body.index("質問に答えられるか") < body.index("少し緊張していた")
        assert body.index("とても楽しかった") < body.index(turns[2])
    assert not any(
        word in body for word in ("？", "勇気", "嫌われた", "一番大きな", "克服")
    )


@pytest.mark.parametrize(
    "memo",
    [
        "後半は楽しかったけど、前半は緊張してた。友達が英会話の体験会に参加した。",
        "後半は楽しかった。前半は緊張した。私は英会話の体験会に参加しなかった。",
        "後半は楽しかった。前半は緊張した。私は英会話の体験会に参加したそうだ。",
        "後半は楽しかった。前半は緊張した。「僕は英会話の体験会に参加した」。",
        "後半は楽しかった。前半は緊張した。英会話の体験会に参加する。",
        "後半は楽しかった。前半は緊張した。英会話の体験会に参加した。研修が終わった。",
        "後半は楽しかった。その後、前半は緊張した。英会話の体験会に参加した。",
        "その後楽しかったけど、最初は緊張した。英会話の体験会に参加した。",
        "後半は楽しかったけど、その場では緊張した。英会話の体験会に参加した。",
        "後半は楽しいけど、前半は緊張した。英会話の体験会に参加した。",
        "後半は楽しかったけど、前半はとても緊張した。英会話の体験会に参加した。",
        "後半は楽しかったけど、前半は友達が緊張した。英会話の体験会に参加した。",
    ],
)
def test_only_two_explicit_moments_and_one_actual_event(memo):
    fields = _fields(memo)
    assert timing.read(fields) is None
    assert timing.receive({"current": fields}, "") is None


@pytest.mark.parametrize(
    "answer_text",
    [
        "私の友達が同僚と英語で話せた",
        "私は先生が英語で話せたと聞いた",
        "僕が同僚と英語で話せたら",
        "私は同僚と英語で話せなかった",
        "同僚が先生と英語で話せた",
        "娘が同僚と英語で話せたから",
        "友人の子が初めて英語で話せたからです",
        "息子が初めてお皿を作れたんです",
        "私は意見を聞いてもらえたそうだ",
    ],
)
def test_reject_borrowed_or_uncertain_speaker(answer_text):
    scene = timing.experience(
        "後半は楽しかったけど、前半は緊張した", "私は英会話の体験会に参加した"
    )
    assert scene and not timing.rows(scene, [answer_text])


def test_explicit_time_matches_history_but_not_another_environment():
    current = _fields(
        "後半は楽しかったけど、前半は緊張した。私は英会話の体験会に参加した。"
    )
    previous = {
        **current,
        "memo": "前半は緊張したけど、後半は寂しかった。",
        "memo_action": "英会話の体験会に参加した。",
        "emotions": ["悲しみ"],
        "emotion_details": [{"type": "悲しみ", "strength": "weak"}],
    }
    source = {"current": current, "past_user_records": [{"original": previous}]}
    body = timing.receive(source, "")
    assert (
        body.index("少し寂しかった")
        < body.index("今回は")
        < body.index("とても楽しかった")
    )
    assert body.count("英会話の体験会") == 1
    previous["category"] = ["学習"]
    assert timing.receive(source, "") is None


def test_the_same_words_can_describe_a_previous_worry_and_a_future_wish():
    from types import SimpleNamespace

    current = dict(
        memo="最後はほっとした。最初は不安だった",
        memo_action="私は安全研修に参加した",
        category=["仕事"],
        emotions=["平穏", "不安"],
        emotion_details=[dict(type="平穏", strength="strong"), dict(type="不安", strength="medium")],
    )
    pair = timing.read(current)
    memo, action = timing._parts(current["memo"], current["memo_action"])
    scene = SimpleNamespace(feeling=memo, subject=action)
    answers = timing.rows(scene, ["手順を覚えられた", "一人でできるか", "次は一人で試したい"])
    free, plus, premium = [timing._compose(pair, answers[:n]) for n in (0, 1, 3)]
    assert "手順" not in free and "一人で" not in free
    assert "手順を覚えられた" in plus and "一人で" not in plus
    assert premium.index("一人でできるか") < premium.index("とてもほっとした") < premium.index("次は一人で試したい")
    assert "一人でできた" not in premium and "克服" not in premium
    other = timing.rows(scene, ["手順を覚えられた", "質問に答えられるか", "次は一人で試したい"])
    assert other and "気がかりだった「一人で」" not in timing._compose(pair, other)
