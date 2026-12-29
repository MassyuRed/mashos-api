"""Use the reason for the right moment, even when the answer was repaired."""

import json
from datetime import UTC, datetime, timedelta

import kokoro_weather_service as kokoro
import pytest
from cocolon_meaning_experience_engine import feeling_sequence as timing
from cocolon_meaning_experience_engine import purchase_outlook as buying
from test_emlis_kokoro_first_response import record
from test_emlis_natural_reply_application import insert_past
from test_emlis_receiving_news import _continue, _input, _replay, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414

CASES = [
    (
        "前半は緊張してたけど、後半は楽しかった！",
        "体験会に参加した。",
        "仕事",
        {"喜び": "strong", "不安": "weak"},
        ["同僚と話せたよ", "質問に答えられるか", "次は自分から話したい"],
    ),
    (
        "前半は緊張してたけど、後半は楽しかった！",
        "体験会に参加した。",
        "趣味",
        {"喜び": "strong", "不安": "weak"},
        ["一緒に演奏できたよ", "最後まで弾けるかどうか", "次は一人で演奏したい"],
    ),
    (
        "前半は緊張してたけど、後半は楽しかった！",
        "体験会に参加した。",
        "学習",
        {"喜び": "strong", "不安": "weak"},
        ["一緒に問題を解けた", "内容についていけるか", "次は別の問題にも挑戦したい"],
    ),
    (
        "最初は不安だったんだけど、最後はほっとした。",
        "説明会が終わった。",
        "仕事",
        {"平穏": "strong", "不安": "medium"},
        ["予定が決まった。いや、方針が決まった", "間に合うかどうか", "次は質問したい"],
    ),
    (
        "最初はイライラしてたけど、途中から楽しくなった。",
        "レッスンが終わった。",
        "趣味",
        {"怒り": "weak", "喜び": "strong"},
        [
            "質問できた。いや、好きな曲が弾けたよ",
            "同じところで失敗した",
            "次は違う曲も弾きたい",
        ],
    ),
    (
        "最初はイライラしてたけど、途中から楽しくなった。",
        "レッスンが終わった。",
        "趣味",
        {"怒り": "weak", "喜び": "strong"},
        [
            "一緒に演奏できたんだ",
            "同じところで失敗した。いや、時間が足りなかった",
            "次は一人で演奏したい",
        ],
    ),
    (
        "会議に参加した。はじめは緊張したけど、終わる頃にはほっとした。",
        "",
        "仕事",
        {"平穏": "medium", "不安": "strong"},
        ["方針が決まったよ", "説明ができるか", "今度は自分から話したい"],
    ),
    (
        "前半は楽しかったけど、帰り道は寂しかった。",
        "練習会に参加した。",
        "趣味",
        {"悲しみ": "strong", "喜び": "medium"},
        ["みんなに会えなくなる", "友達と話せたよ", "また集まりたい"],
    ),
    (
        "前半は緊張してたけど、後半は楽しかった！",
        "体験会に参加した。",
        "仕事",
        {"不安": "weak", "喜び": "strong"},
        ["まだ分かんない"],
    ),
    (
        "最初はほっとしたけど、帰ってからは腹が立った。",
        "面談が終わった。",
        "仕事",
        {"平穏": "weak", "怒り": "strong"},
        [
            "意見を聞いてもらえなかったんだ",
            "話を聞いてもらえた。訂正、時間内に終わった！",
            "次は意見を聞いてほしい",
        ],
    ),
]

DETAILS = [
    ("同僚と話せ", "質問に答えられるか", "自分から話したい", "話す機会"),
    ("一緒に演奏でき", "最後まで弾けるか", "一人で演奏したい", "演奏"),
    ("一緒に問題を解け", "内容についていけるか", "別の問題", "問題"),
    ("方針が決ま", "間に合うか", "質問したい", "方針"),
    ("好きな曲が弾け", "同じところで失敗", "違う曲も弾きたい", "何を弾いて"),
    ("一緒に演奏でき", "時間が足りなかった", "一人で演奏したい", "演奏"),
    ("方針が決ま", "説明ができるか", "自分から話", "方針"),
    ("みんなに会えなくなる", "友達と話せ", "また集まりたい", "会えたら"),
    ("はっきりしない", None, None, None),
    (
        "意見を聞いてもらえなかった",
        "時間内に終わ",
        "意見を聞いてほしい",
        "相手に伝えたい",
    ),
]


def current_at(index):
    memo, action, category, moods, _ = CASES[index]
    return {
        "memo": memo,
        "memo_action": action,
        "category": [category],
        "emotions": list(moods),
        "emotion_details": [{"type": k, "strength": v} for k, v in moods.items()],
    }


@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("index", range(len(CASES)))
def test_brief_turns_and_saved_observation(
    qdb, natural_questions, monkeypatch, tier, limit, index
):
    current = current_at(index)
    seq = timing.read(current)
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    replies = CASES[index][-1][:limit]
    topics = DETAILS[index]
    prompts = []
    for i, response in enumerate(replies):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key))
        assert dto["pending_question"] and not dto["current_observation"]
        prompt = dto["pending_question"]["text"]
        assert prompt.endswith("？") and prompt not in prompts
        if i == 2:
            assert topics[-1] in prompt

        if index < 3 and i < 2:
            assert ["体験会の後半", "体験会の前半"][i] in prompt
        if index == 7 and not i:
            assert "練習会の帰り道" in prompt
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, response, f"short-{i}"))
    assert dto == run(owner.get(user, key))
    assert dto["state"] == "COMPLETED" and dto["issued_count"] == len(replies)
    body = dto["current_observation"]["text"]
    assert body.index(seq.early.wording) < body.index(seq.late.level + seq.late.stem)
    assert not any(
        s in body
        for s in (
            "？",
            "引き受けた",
            "お話しくださって",
            "選択",
            "記録して",
            "嫌われた",
        )
    )
    setting = {"趣味": "趣味", "仕事": "お仕事", "学習": "勉強"}[CASES[index][2]]
    assert setting in body
    if not replies:
        assert 1 <= body.count("。") <= 2
    for i, part in enumerate(topics[:3]):
        if part:
            assert (part in body) == (i < len(replies))
    if len(replies) == 3:
        assert body.index(topics[1]) < body.index(topics[0]) < body.index(topics[2])

    for withdrawn in ("予定が決ま", "質問でき", "話を聞いてもらえた", "いや、", "訂正"):
        assert withdrawn not in body
    if index == 9:
        assert "少しほっとしたけれど、帰ってからは" in body
        assert body.count("意見を聞いてほしい") == int(len(replies) == 3)
    if index == 5:
        assert "失敗" not in body


@pytest.mark.parametrize(
    "value",
    [
        "同僚が話せたよ",
        "同僚と話せたら",
        "問題を解けたと聞いたんだ",
        "予定が決まった。いや、誰かが決めた",
        "方針が決まった。いや、方針が決まったよ",
        "質問できた。いや、できなかった。いや、できた",
        "一緒に演奏できたんだって",
        "「同僚と話せたよ」",
    ],
)
def test_reject_ambiguous_and_other_voices(value):
    context = timing.experience(CASES[0][0].rstrip("！"), CASES[0][1].rstrip("。"))
    assert context and not timing.rows(context, [value])


def test_unrelated_history_is_not_support_for_a_comparison():
    current = current_at(0)
    prior = {
        **current,
        "memo": "前半は緊張してたけど、後半は少し寂しかった",
        "emotions": ["悲しみ", "不安"],
        "emotion_details": [
            {"type": "悲しみ", "strength": "weak"},
            {"type": "不安", "strength": "weak"},
        ],
    }
    source = {"current": current, "past_user_records": [{"original": prior}]}
    assert "寂しかった" in timing.receive(source, "")
    prior["category"] = ["趣味"]
    assert timing.receive(source, "") is None
    prior["category"] = ["仕事"]
    prior["memo_action"] = "説明会に参加した。"
    assert timing.receive(source, "") is None


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_same_activity_has_two_separate_endings(
    qdb, natural_questions, monkeypatch, tier
):
    def with_history(**kwargs):
        created = natural_questions(**kwargs)
        previous = insert_past(
            qdb, created[0], "前半は緊張してたけど、後半は少し寂しかった"
        )
        assert "code" not in qdb.query(
            "update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4 where id=$1",
            [
                previous,
                CASES[0][1],
                ["不安", "悲しみ"],
                json.dumps(
                    [
                        {"type": "不安", "strength": "weak"},
                        {"type": "悲しみ", "strength": "weak"},
                    ]
                ),
            ],
        )
        return created

    user, key, owner, dto = _start(qdb, with_history, monkeypatch, tier, current_at(0))
    for i, response in enumerate(
        CASES[0][-1][: {"free": 0, "plus": 1, "premium": 3}[tier]]
    ):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f"past-{i}"))
    text = dto["current_observation"]["text"]
    assert dto == run(owner.get(user, key))
    assert text.count("体験会") == 1 and "後半は" in text
    assert ("寂しかった" in text) == (tier != "free")
    if tier != "free":
        assert (
            text.index("寂しかった")
            < text.index("今回は")
            < text.index("同僚と話せ")
            < text.index("楽しかった")
        )


def test_use_the_device_is_a_plan():
    scene = buying.parse("楽しみだけど少し不安", "プリンターを買った")
    answers = buying.answers_for(
        scene, ["設定ができるか", "描いた絵を印刷する", "まずは説明書を読む"]
    )
    assert answers
    body = buying._compose(scene, answers, "趣味", "学校でプリンターを試した")
    assert "印刷するのが楽しみ" in body and "説明書を読んでみよう" in body
    assert "印刷した" not in body and "読んだ" not in body
    assert not buying.answers_for(scene, ["設定ができるか", "友達が絵を印刷する"])


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_chart_reopens_without_the_hidden_previous_record(
    qdb, natural_questions, monkeypatch, tier
):
    current = current_at(0)
    now = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    user, key = _input(
        natural_questions,
        qdb,
        tier,
        current["memo"],
        current["memo_action"],
        current["category"],
        "喜び",
        "strong",
    )
    assert "code" not in qdb.query(
        "update public.emotions set emotions=$2,emotion_details=$3,created_at=$4 where id=$1",
        [
            key,
            current["emotions"],
            json.dumps(current["emotion_details"]),
            now.astimezone(UTC).replace(tzinfo=None).isoformat(),
        ],
    )
    today = {**record(user, now, CASES[0][3]), "id": key}
    before = record(user, now - timedelta(hours=2), {"不安": "strong", "喜び": "weak"})

    async def fetch(uid, start, end, clock, **kwargs):
        return [r for r in (today, before) if not r["is_secret"]]

    monkeypatch.setattr(kokoro, "_fetch_live_weather_rows", fetch)
    owner = _replay(monkeypatch, "先輩に怒られたんですね。", [])
    owner.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    dto = run(owner.start(user, key))
    for i, word in enumerate(CASES[0][-1][: (1 if tier == "plus" else 3)]):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, word, f"activity-{i}"))
    text = dto["current_observation"]["text"]
    assert "不安が小さく、喜びが大きかった" in text
    assert dto == run(owner.get(user, key))
    before["is_secret"] = True
    assert (
        run(owner.get(user, key))["current_observation"]["text"]
        == text.split("\n\n")[0]
    )
