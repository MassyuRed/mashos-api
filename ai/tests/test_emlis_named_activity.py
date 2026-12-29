"""A named activity is still the writer's experience. Do not infer the reason from the name."""

import pytest
from cocolon_meaning_experience_engine import feeling_sequence as timing
from cocolon_meaning_experience_engine import purchase_outlook as buying
from test_emlis_receiving_news import _continue, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414

CASES = [
    (
        "前半は緊張してたけど後半は楽しかった！",
        "英会話の体験会に参加した。",
        "仕事",
        {"喜び": "strong", "不安": "weak"},
        ["同僚と英語で話せた", "質問に答えられるか", "次は自分から質問したい"],
    ),
    (
        "前半は緊張してたけど後半は楽しかった！",
        "英会話の体験会に参加した。",
        "趣味",
        {"喜び": "strong", "不安": "weak"},
        ["初めて英語で話せた", "発音が通じるか", "次は自己紹介もしたい"],
    ),
    (
        "前半は緊張してたけど後半は楽しかった！",
        "英会話の体験会に参加した。",
        "学習",
        {"喜び": "strong", "不安": "weak"},
        ["先生と英語で話せた", "ついていけるか", "次は英語で質問したい"],
    ),
    (
        "最初は不安だった。でも最後はほっとした",
        "防災研修に参加した。",
        "仕事",
        {"平穏": "strong", "不安": "medium"},
        ["手順を覚えられた", "一人でできるか", "次は一人で試したい"],
    ),
    (
        "最初はイライラしてたけど途中から楽しくなった",
        "陶芸の教室に参加した。",
        "趣味",
        {"怒り": "medium", "喜び": "strong"},
        ["初めてお皿が作れた", "何度も形が崩れた", "今度はお茶碗も作りたい"],
    ),
    (
        "ギターのレッスンが終わった。最初は不安だったけど、途中から嬉しくなった。",
        "",
        "趣味",
        {"不安": "strong", "喜び": "medium"},
        ["最後まで曲が弾けた", "一人で弾けるか", "次は一人で演奏したい"],
    ),
    (
        "最初は緊張してたけど、終わる頃にはほっとした。",
        "チームの会議に参加した。",
        "仕事",
        {"平穏": "medium", "不安": "strong"},
        ["みんなに意見を聞いてもらえた", "説明ができるか", "今度は自分から提案したい"],
    ),
    (
        "最初は楽しかったけど、帰り道は寂しかった。",
        "合唱の練習会に参加した。",
        "趣味",
        {"悲しみ": "strong", "喜び": "medium"},
        ["毎週会えなくなる", "仲間と歌えた", "またみんなで歌いたい"],
    ),
    (
        "前半は緊張してたけど、後半は楽しかった！",
        "数学の勉強会に参加した。",
        "学習",
        {"不安": "weak", "喜び": "strong"},
        ["まだ分からない"],
    ),
    (
        "最初はほっとしたけど、帰ってからは腹が立った。",
        "個人面談が終わった。",
        "仕事",
        {"平穏": "weak", "怒り": "strong"},
        ["意見を聞いてもらえなかった", "時間内に終わった", "次は意見を聞いてほしい"],
    ),
]

# Check what each person actually told us. The occasion alone should
# supply neither the missing reason nor the next step.
FACTS = [
    (
        "お仕事で参加した英会話",
        "同僚と英語で話せ",
        "質問に答えられるか",
        "自分から質問したい",
        "英語",
    ),
    ("趣味で参加した英会話", "初めて英語で話せ", "発音が通じるか", "自己紹介", "英語"),
    ("英会話の勉強", "先生と英語で話せ", "ついていけるか", "英語で質問したい", "英語"),
    ("防災研修", "手順を覚えられ", "一人でできるか", "一人で試", "手順"),
    ("陶芸の教室", "初めてお皿が作れ", "形が崩れ", "お茶碗", "作って"),
    ("ギターのレッスン", "最後まで曲が弾け", "一人で弾けるか", "一人で演奏", "演奏"),
    (
        "チームの会議",
        "みんなに意見を聞いてもらえ",
        "説明ができるか",
        "自分から提案",
        "話して",
    ),
    ("合唱の練習会", "毎週会えなくなる", "仲間と歌え", "みんなで歌いたい", "一緒に"),
    ("数学の勉強会", "はっきりしない", None, None, None),
    (
        "個人面談",
        "意見を聞いてもらえなかった",
        "時間内に終わ",
        "意見を聞いてほしい",
        "伝えたい",
    ),
]


def _input(idx):
    memo, action, category, selected, _ = CASES[idx]
    return {
        "memo": memo,
        "memo_action": action,
        "category": [category],
        "emotions": list(selected),
        "emotion_details": [{"type": k, "strength": v} for k, v in selected.items()],
    }


@pytest.mark.parametrize("idx", range(len(CASES)))
@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
def test_saved_replies_keep_both_moments(
    natural_questions, qdb, monkeypatch, tier, limit, idx
):
    fields = _input(idx)
    actor, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, fields)
    expected = FACTS[idx]
    answers = CASES[idx][-1][:limit]
    questions = []
    for i, value in enumerate(answers):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, actor, dto)
        assert not dto["current_observation"] and dto == run(owner.get(actor, key))
        prompt = dto["pending_question"]["text"]
        assert prompt.endswith("？") and prompt not in questions
        if i == 0 and idx < 9:
            assert any(
                t in prompt for t in ("後半", "途中", "最後", "終わる", "帰り道")
            )
        if i == 1:
            assert any(t in prompt for t in ("前半", "最初"))
        if i == 2:
            assert expected[-1] in prompt
        questions.append(prompt)
        dto = run(answer(owner, actor, dto, value, f"moment-{i}"))
    assert dto["state"] == "COMPLETED" and not dto["can_continue"]
    assert dto["issued_count"] == len(answers)
    assert dto == run(owner.get(actor, key))
    text = dto["current_observation"]["text"]
    pair = timing.read(fields)
    assert text.index(pair.early.wording) < text.index(pair.late.wording)
    assert expected[0] in text
    assert not any(
        t in text
        for t in ("心を開", "宝物", "記録ですね", "嫌われた", "？", "引き受け")
    )
    for i, detail in enumerate(expected[1:4]):
        if detail:
            assert (detail in text) == (i < len(answers))
    if limit == 0:
        assert 1 <= text.count("。") <= 2
    if len(answers) == 3:
        assert (
            text.index(expected[2]) < text.index(expected[1]) < text.index(expected[3])
        )
    if idx in (0, 1, 2, 4, 5):
        assert "と聞けて、Emlisもうれしいです" not in text
    if idx == 1 and limit == 1:
        # The first conversation belongs to the later joy. Keep its
        # position relative to the earlier worry, independent of greetings.
        assert text.index(pair.early.wording) < text.index("初めて英語で話せた") < text.index(pair.late.wording)
        assert text.count("初めて英語で話せた") == 1
    if idx == 4 and limit == 1:
        assert text.startswith("初めて")
    if idx in (0, 2) and limit == 1:
        assert text.index(expected[1]) < text.index(pair.late.wording)
    if idx == 0 and limit == 3:
        assert "質問する側" in text
    if idx == 4 and limit == 3:
        assert text.index("形が崩れ") < text.index("楽しくなった") < text.index("お皿")


@pytest.mark.parametrize(
    "action",
    [
        "友達が陶芸の教室に参加した",
        "もし陶芸の教室に参加したら",
        "陶芸の教室に参加しなかった",
        "陶芸の教室に参加したそうだ",
        "「陶芸の教室に参加した」",
        "英会話の体験会が終わる予定",
    ],
)
def test_other_voices_and_plans_do_not_bind(action):
    assert not timing.read(dict(_input(4), memo_action=action))


@pytest.mark.parametrize(
    "value",
    [
        "友人が初めて英語で話せた",
        "一人でお皿を作れたら",
        "歌えたと聞いた",
        "先生に英語で話せたそうだ",
    ],
)
def test_off_topic_answer_is_not_a_reason(value):
    assert not timing.rows(
        timing.experience(
            "前半は緊張してたけど後半は楽しかった", "英会話の体験会に参加した"
        ),
        [value],
    )


def test_only_the_same_session_and_environment_support_comparison():
    current = _input(0)
    earlier = dict(
        current,
        memo="前半は緊張したけど後半は寂しかった",
        emotions=["悲しみ"],
        emotion_details=[{"type": "悲しみ", "strength": "weak"}],
    )
    material = {"current": current, "past_user_records": [{"original": earlier}]}
    text = timing.receive(material, "")
    assert text.count("体験会") == 1
    assert text.index("寂しかった") < text.index("今回は") < text.index("楽しかった")
    earlier["category"] = ["趣味"]
    assert timing.receive(material, "") is None
    earlier.update(category=["仕事"], memo_action="韓国語の体験会に参加した")
    assert timing.receive(material, "") is None


def test_recording_is_a_plan_and_the_tool_is_already_bought():
    item = buying.parse("楽しみだけど少し不安", "録音機を買った")
    replies = [
        "きれいに録音できるか",
        "自分の歌を録音する",
        "まずは家で短く録音してみる",
    ]
    rows = buying.answers_for(item, replies)
    body = buying._compose(item, rows, "趣味", "職場で録音機を試した")
    assert "自分の歌を録音するのが楽しみ" in body and "家で短く録音してみる" in body
    assert "録音した" not in body and "録音できるか" in body
    assert not buying.answers_for(item, [replies[0], "友人が歌を録音する"])
    assert not buying.answers_for(item, [*replies[:2], "母が録音してみる"])
