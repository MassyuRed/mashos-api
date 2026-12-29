"""A short answer belongs to the question and the moment that elicited it."""

import pytest
from cocolon_meaning_experience_engine import feeling_sequence as timing
from cocolon_meaning_experience_engine import purchase_outlook as buying
from test_emlis_receiving_news import _continue, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414

# The first ten entries introduce new contexts or time expressions.
# The others keep the earlier entry and shorten only its replies.
CASES = [
    (
        "打ち合わせに参加した。最初は緊張してたんだけど、後半は楽しかった。",
        "",
        "仕事",
        {"喜び": "strong", "不安": "weak"},
        [
            "みんなで話せた",
            "自分の考えを伝えられるか心配だった",
            "次は自分から話したい",
        ],
    ),
    (
        "初めはイライラしていたけど、後半から楽しくなった",
        "レッスンが終わった",
        "趣味",
        {"怒り": "weak", "喜び": "medium"},
        ["好きな曲が弾けた！", "同じところで何度も失敗した", "次は別の曲も弾きたい"],
    ),
    (
        "授業が終わった。始まる前は不安だったけど、終わってみたらほっとした。",
        "",
        "学習",
        {"不安": "strong", "平穏": "medium"},
        ["予定通り終わった", "時間が足りるか", "次は質問したい"],
    ),
    (
        "その時はほっとしたけど、帰宅してから悲しくなった。",
        "面談が終わった。",
        "仕事",
        {"平穏": "medium", "悲しみ": "strong"},
        ["話を聞いてもらえなかった", "時間内に終わった", "もう一度話したい"],
    ),
    (
        "説明会に参加した。行く前は不安だったんだけど、行ってみたら楽しかった",
        "",
        "仕事",
        {"不安": "weak", "喜び": "medium"},
        ["質問できた", "内容についていけるか", "また参加"],
    ),
    (
        "最初は緊張してたけど、途中でほっとした。",
        "練習会が終わった。",
        "趣味",
        {"平穏": "strong", "不安": "medium"},
        ["一緒に演奏できた", "最後まで弾けるか", "次は一人で演奏したい"],
    ),
    (
        "送別会に参加した。最初は楽しかったんだけど、帰りには寂しくなった。",
        "",
        "仕事",
        {"喜び": "medium", "悲しみ": "weak"},
        ["毎日会えなくなる", "みんなで話せた", "また会いたい"],
    ),
    (
        "はじめは腹が立ってたけど、途中からほっとした",
        "会議に参加した",
        "仕事",
        {"怒り": "strong", "平穏": "weak"},
        ["誤解が解けた", "途中で話を遮られた", "次は最後まで話す"],
    ),
    (
        "授業が終わった。最初は緊張したけど、後半は楽しくなった。",
        "",
        "学習",
        {"喜び": "strong", "不安": "medium"},
        ["まだわからない"],
    ),
    (
        "練習会に参加した。最初は緊張していたけど、後半はうれしかった。",
        "",
        "趣味",
        {"不安": "weak", "喜び": "strong"},
        ["練習していた曲を弾けた", "一人で弾けるか", "別の曲に挑戦したい"],
    ),
    (
        "最初はイライラしてたけど、途中から楽しくなった",
        "練習が終わった。",
        "趣味",
        {"喜び": "medium", "怒り": "weak"},
        ["曲が弾けた", "同じところで何度も失敗した", "次は新しい曲に挑戦したい"],
    ),
    (
        "会議が終わった\nその場ではほっとしたけど、後から腹が立った",
        "",
        "仕事",
        {"怒り": "strong", "平穏": "medium"},
        ["意見を聞いてもらえなかった", "予定通り終わった", "次は意見を聞いてほしい"],
    ),
    (
        "研修が終わった。始まる前は緊張していたけど、終わったらほっとした。",
        "",
        "仕事",
        {"平穏": "strong", "不安": "medium"},
        ["手順を覚えられた", "実演ができるか", "今度は一人で試したい"],
    ),
    (
        "交流会に参加した。行く前は不安だった。行ってみたら楽しかった！",
        "",
        "趣味",
        {"不安": "weak", "喜び": "strong"},
        ["みんなで話せた", "知っている人がいるか", "また参加"],
    ),
    (
        "最初は腹が立ったけど、今は悲しい。",
        "会議が終わった。",
        "仕事",
        {"怒り": "strong", "悲しみ": "medium"},
        [
            "話を聞いてもらえなかった",
            "発言の途中で話を遮られた",
            "次は最後まで話したい",
        ],
    ),
]


# For each entry the later reason is asked first. It should still be
# *read* after the earlier one. A skip or unclear answer stops the series.
DETAILS = [
    ("みんなで話せ", "考えを伝えられるか", "自分から話したい", "話す機会"),
    ("好きな曲が弾け", "何度も失敗", "別の曲も弾きたい", "何を弾いて"),
    ("予定通り", "時間が足りるか", "質問したい", "試してみたい"),
    ("聞いてもらえなかった", "時間内に", "もう一度話したい", "話す機会"),
    ("質問でき", "内容についていけるか", "また参加したい", "説明会"),
    ("一緒に演奏でき", "最後まで弾けるか", "一人で演奏したい", "演奏して"),
    ("毎日会えなくなる", "みんなで話せ", "また会いたい", "会えたら"),
    ("誤解が解け", "話を遮られ", "最後まで話そう", "話す機会"),
    ("はっきりしない", None, None, None),
    ("練習していた曲を弾けた", "一人で弾けるか", "別の曲に挑戦したい", "何を弾いて"),
    ("曲が弾け", "同じところ", "新しい曲に挑戦したい", "何を弾いて"),
    ("意見を聞いてもらえなかった", "予定通り", "意見を聞いてほしい", "相手に伝えたい"),
    ("手順を覚えられ", "実演ができるか", "一人で試", "試してみたい"),
    ("みんなで話せ", "知っている人", "また参加したい", "交流会"),
    ("話を聞いてもらえなかった", "途中で話を遮られた", "最後まで話したい", "話す機会"),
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
        if index == 3 and i == 1:
            assert "面談が終わったとき" in prompt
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
    setting = {"趣味": "趣味", "仕事": "お仕事", "学習": "授業"}[CASES[index][2]]
    assert setting in body
    if not replies:
        assert 1 <= body.count("。") <= 2
    for i, part in enumerate(topics[:3]):
        if part:
            assert (part in body) == (i < len(replies))
    if len(replies) == 3:
        assert body.index(topics[1]) < body.index(topics[0]) < body.index(topics[2])
        if index in (0, 1, 6, 9, 10):
            activity, wish = body.split("。", 1)
            assert topics[1] in activity and topics[0] in activity
            assert "けれど" in activity and topics[2] in wish
        if index == 2:
            assert "ほっとしたと聞いて、Emlisも安心しました。次は質問したい" in body
        if index == 3:
            assert "帰宅してから" in body.split("。")[0]
            assert "もう一度話したい" in body.split("。")[1]
        if index == 14:
            assert "発言の途中" in body.split("。")[0]
            assert "会議が終わった今は" in body.split("。")[1]


def scene(index):
    memo, action = CASES[index][:2]
    return timing.experience(memo.rstrip("。！"), action.rstrip("。"))


@pytest.mark.parametrize(
    "response",
    [
        "風船が弾けた",
        "僕の代わりに話せた",
        "友人が話せた",
        "友人が曲が弾けた",
        "みんなで話せたら",
        "みんなで話せたと言われた",
        "話せたかもしれない",
        "予定通りに終わったはず",
        "予定通りに終わったと聞いた",
        "曲が弾けたわけじゃない",
        "最後まで弾けるか？",
        "好きな曲が弾けた。やっぱり違う。",
    ],
)
def test_incomplete_or_other_speakers_reason_is_not_bound(response):
    assert not timing.rows(scene(1), [response])


def test_repair_is_local_and_never_changes_the_other_moment():
    context = scene(0)
    corrected = timing.rows(
        context, ["一人で話せた。訂正、みんなで話せた！", "時間が足りるか"]
    )
    assert corrected and corrected[0]["reason"] == "みんなで話せた"
    assert corrected[1]["focus"] == "時間が足りるか"
    assert not timing.rows(context, ["みんなで話せた", "みんなで話せたからです。"])
    assert not timing.rows(
        context, ["みんなで話せた", "まだ分からない", "次は自分から話したい"]
    )
    assert not timing.rows(context, ["時間が足りるか"])


@pytest.mark.parametrize(
    "part", ["朝焼けの写真を撮る", "星空を撮ること", "手元の写真を撮ることです"]
)
def test_purchase_plan_is_not_an_accomplishment(part):
    item = buying.parse("楽しみだけど少し不安", "カメラを買った")
    rows = buying.answers_for(
        item, ["一人で使えるか", part, "休みの日は先生と一緒に試す"]
    )
    result = buying._compose(item, rows, "趣味", "写真教室でカメラを試した")
    assert (
        "写真教室" in result
        and "一人で使えるか" in result
        and "先生と一緒に試してみよう" in result
    )
    assert "撮った" not in result and "先生と一緒に試した" not in result
    assert not buying.answers_for(item, ["一人で使えるか", "妹が写真を撮る"])
    assert not buying.answers_for(item, ["一人で使えるか", part, "先生が試す"])
