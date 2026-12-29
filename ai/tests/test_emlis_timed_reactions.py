"""Listen to time, intensity and separate answers with or without the action field."""

import json
from datetime import UTC, datetime, timedelta

import kokoro_weather_service as kokoro
import pytest
from cocolon_meaning_experience_engine import feeling_sequence as timing
from test_emlis_kokoro_first_response import record
from test_emlis_receiving_news import _continue, _input, _replay, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414

CASES = [
    (
        "研修が終わった。始まる前は緊張していたけど、終わったらほっとした。",
        "",
        "仕事",
        {"平穏": "strong", "不安": "medium"},
        [
            "手順を覚えられたからです。",
            "実演ができるか心配でした。",
            "今度は一人で試したいです。",
        ],
    ),
    (
        "交流会に参加した。行く前は不安だった。行ってみたら楽しかった！",
        "",
        "趣味",
        {"不安": "weak", "喜び": "strong"},
        [
            "作品の話ができたからです。",
            "知っている人がいるか心配でした。",
            "また参加したいです。",
        ],
    ),
    (
        "打ち合わせが終わった。最初は不安だったけど、今はほっとしている。",
        "",
        "仕事",
        {"不安": "strong", "平穏": "medium"},
        [
            "方針が決まったからです。",
            "日程を調整できるか心配でした。",
            "まずは日程を確認したいです。",
        ],
    ),
    (
        "勉強会に参加しました。最初は緊張しました。途中から楽しくなりました。",
        "",
        "学習",
        {"不安": "medium", "喜び": "medium"},
        [
            "一緒に問題を解けたからです。",
            "解き方を説明できるか心配でした。",
            "今度は別の問題にも挑戦したいです。",
        ],
    ),
    (
        "最初は腹が立ったけど、今は悲しい。",
        "会議が終わった。",
        "仕事",
        {"怒り": "strong", "悲しみ": "medium"},
        [
            "話を聞いてもらえなかったからです。",
            "発言の途中で話を遮られたからです。",
            "次は最後まで話したいです。",
        ],
    ),
    (
        "その場ではほっとした。でも帰ってからイライラした。",
        "面談が終わった。",
        "仕事",
        {"怒り": "medium", "平穏": "weak"},
        [
            "何も決まらなかったからです。",
            "話を聞いてもらえたからです。",
            "もう一度話したいです。",
        ],
    ),
    (
        "最初はイライラしてたけど、途中から楽しくなった",
        "練習が終わった。",
        "趣味",
        {"喜び": "medium", "怒り": "weak"},
        [
            "初めて音が出たからです。",
            "何度も同じところで失敗したからです。",
            "次は曲を弾きたいです。",
        ],
    ),
    (
        "そのときはうれしかった。今は腹が立つ。",
        "リーダーを任された。",
        "学習",
        {"喜び": "medium", "怒り": "strong"},
        ["まだ分かりません。"],
    ),
    (
        "最初は腹が立ったけど、今はほっとしている。",
        "面談が終わった",
        "学習",
        {"怒り": "weak", "平穏": "strong"},
        [
            "誤解が解けたからです。",
            "何も聞かれなかったからです。",
            "またゆっくり話したいです。",
        ],
    ),
    (
        "会議が終わった\nその場ではほっとしたけど、後から腹が立った",
        "",
        "仕事",
        {"怒り": "strong", "平穏": "medium"},
        [
            "意見が無視されたからです。",
            "予定通りに終わったからです。",
            "次は意見を聞いてほしいです。",
        ],
    ),
    (
        "その場ではうれしかった。けど、今は腹が立っている。",
        "代表を任された。",
        "仕事",
        {"怒り": "strong", "喜び": "medium"},
        [
            "作業が全部回ってきたからです。",
            "努力を認めてもらえたからです。",
            "チームで分担したいです。",
        ],
    ),
    (
        "そのときはイライラしたけど、今は寂しい。",
        "合宿が終わった。",
        "趣味",
        {"怒り": "medium", "悲しみ": "weak"},
        [
            "毎日会えなくなるからです。",
            "時間が足りなかったからです。",
            "また集まりたいです。",
        ],
    ),
]

WORDS = [
    ("手順を覚えられ", "実演ができるか", "一人で試"),
    ("作品の話", "知っている人", "また参加したい"),
    ("方針", "日程を調整", "日程を確認"),
    ("一緒に問題", "解き方", "別の問題"),
    ("聞いてもらえなかった", "途中で話を遮られ", "次は最後まで話"),
    ("何も決まらなかった", "聞いてもらえ", "もう一度話"),
    ("音が出", "同じところで失敗", "曲を弾"),
    ("はっきりしない",),
    ("誤解", "何も聞かれなかった", "ゆっくり話"),
    ("意見が無視", "予定通り", "意見を聞いて"),
    ("作業", "努力", "チームで分担"),
    ("毎日会えなく", "時間が足りなかった", "また集ま"),
]


def fields(idx):
    memo, action, category, moods, _ = CASES[idx]
    return {
        "memo": memo,
        "memo_action": action,
        "category": [category],
        "emotions": list(moods),
        "emotion_details": [{"type": k, "strength": v} for k, v in moods.items()],
    }


@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("index", range(len(CASES)))
def test_timed_turns(natural_questions, qdb, monkeypatch, tier, limit, index):
    source = fields(index)
    event = timing.read(source)
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, source)
    prompts = []
    for i, response in enumerate(CASES[index][-1][:limit]):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert not dto["current_observation"] and dto == run(owner.get(user, key))
        prompt = dto["pending_question"]["text"]
        assert prompt not in prompts and prompt.count("？") == 1
        if i < 2:
            moment = (event.late, event.early)[i]
            if moment.mood == "怒り":
                assert moment.stem in prompt and moment.time in prompt
            else:
                assert "イライラ" not in prompt and "腹が立" not in prompt
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, response, f"timed-{i}"))
    assert dto["state"] == "COMPLETED" and dto["issued_count"] == len(prompts)
    assert dto == run(owner.get(user, key))
    original = run(owner.store.read(user, input_id=key))["original"]
    assert (source["memo"], source["memo_action"]) == (
        original["memo"],
        original["memo_action"] or "",
    )
    text = dto["current_observation"]["text"]
    linked = {
        2: "ほっとしていて、まずは日程を確認したい",
        3: "別の問題にも挑戦したいという言葉からも、その楽しさ",
        4: "悲しくて、次は最後まで話したい",
        5: "イライラして、今はそのことをもう一度話したい",
        10: "とても腹が立っていて、その作業をチームで分担したい",
        11: "少し寂しくて、また集まりたい",
    }
    if len(prompts) == 3 and index in linked:
        assert text.count(linked[index]) == 1 and "といいですね" not in text
        assert text.index(event.early.wording) < text.index(
            event.late.level + event.late.stem
        )
    else:
        assert text.index(event.early.wording) < text.index(event.late.wording)
    assert not any(x in text for x in ("嫌われた", "引き受け", "中程度", "選択", "？"))
    assert all(
        (key in text) == (i < len(prompts)) for i, key in enumerate(WORDS[index])
    )
    if not prompts:
        assert text.count("。") <= 2
    if len(prompts) == 3:
        later, early, wish = WORDS[index]
        assert text.index(early) < text.index(later) < text.index(wish)
        topic = {
            4: "話す機会",
            5: "決まらなかった",
            6: "練習",
            8: "誤解が解けた今",
            9: "相手に伝えたい",
            10: "回ってきた作業",
            11: "会えたら",
        }.get(index)
        if topic:
            assert topic in prompts[2]
    if index in (0, 1, 2, 6, 8, 11):
        assert {0: "お仕事", 1: "趣味", 2: "お仕事", 6: "趣味", 8: "勉強", 11: "趣味"}[
            index
        ] in text


@pytest.mark.parametrize(
    "memo,action",
    [
        ("先輩の会議が終わった。最初は腹が立ったけど今は悲しい。", ""),
        ("会議が終わったら、最初は腹が立ったけど、今は悲しい。", ""),
        (
            "会議が終わった。最初は腹が立ったけど、今は悲しい。",
            "打ち合わせが終わった。",
        ),
        ("会議が終わった。最初は腹が立ったけど、今は悲しい。話せなかったからだ。", ""),
        ("最初は腹が立たなかったけど、今は悲しい。", "会議が終わった。"),
        ("最初は少し腹が立ったけど、今は悲しい。", "会議が終わった。"),
        ("最初は腹が立ったけど、今は部長が悲しい。", "会議が終わった。"),
        ("最初は腹が立ったけど、今は悲しいと言われた。", "会議が終わった。"),
        ("最初は腹が立ったけど、今は悲しい。", "会議が終わる予定。"),
        ("最初は腹が立ちましたが、今は悲しい。", "部長が「会議が終わった」と言った。"),
    ],
)
def test_no_second_event_qualification_or_other_actor(memo, action):
    current = dict(fields(4), memo=memo, memo_action=action)
    assert not timing.read(current)
    assert not timing.receive({"current": current}, "不明です。")


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_chart_reopens_without_the_hidden_previous_record(
    qdb, natural_questions, monkeypatch, tier
):
    current = fields(4)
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
        "怒り",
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
    today = {**record(user, now, CASES[4][3]), "id": key}
    before = record(
        user, now - timedelta(hours=2), {"悲しみ": "strong", "怒り": "weak"}
    )

    async def fetch(uid, start, end, clock, **kwargs):
        return [r for r in (today, before) if not r["is_secret"]]

    monkeypatch.setattr(kokoro, "_fetch_live_weather_rows", fetch)
    owner = _replay(monkeypatch, "先輩に怒られたんですね。", [])
    owner.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    dto = run(owner.start(user, key))
    for i, word in enumerate(CASES[4][-1][: (1 if tier == "plus" else 3)]):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, word, f"anger-{i}"))
    text = dto["current_observation"]["text"]
    assert "今回のほうが怒りが強くて" in text and "悲しみが強かった" in text
    assert dto == run(owner.get(user, key))
    before["is_secret"] = True
    assert (
        run(owner.get(user, key))["current_observation"]["text"]
        == text.split("\n\n")[0]
    )


@pytest.mark.parametrize("sep", ["。", "\n", "。\n"])
@pytest.mark.parametrize(
    "memo",
    [
        "その場ではほっとした。その後、腹が立った。",
        "その場ではほっとした\n後から腹が立った。",
    ],
)
def test_only_named_time_is_used(qdb, natural_questions, monkeypatch, sep, memo):
    source = fields(9)
    source["memo"] = "会議が終わった" + sep + memo
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, "plus", source)
    assert "腹が立" in dto["pending_question"]["text"]
    dto = run(answer(owner, user, dto, "順番を変えられたからです。", "later-anger"))
    assert dto == run(owner.get(user, key))
    text = dto["current_observation"]["text"]
    assert text.index("ほっとした") < text.index("順番") < text.index("腹が立った")


def test_reason_does_not_change_which_event_was_completed():
    current = fields(9)
    scene = timing.experience(current["memo"], "")
    matches = timing.rows(
        scene, ["順番を変えられたからです。", "別の作業が終わったからです。"]
    )
    body = timing._compose(timing.read(current), matches)
    assert "会議が終わったとき" in body and "別の作業が終わって" in body


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_inline_event_history_stays_at_the_right_time(
    qdb, natural_questions, monkeypatch, tier
):
    from test_emlis_natural_reply_application import insert_past

    current = fields(0)

    def with_history(**kwargs):
        created = natural_questions(**kwargs)
        previous = insert_past(
            qdb, created[0], "始まる前は緊張していたけど、終わったら少し腹が立った。"
        )
        qdb.query(
            "update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4 where id=$1",
            [
                previous,
                "研修が終わった。",
                ["怒り", "不安"],
                json.dumps(
                    [
                        {"type": "怒り", "strength": "weak"},
                        {"type": "不安", "strength": "medium"},
                    ]
                ),
            ],
        )
        return created

    user, key, owner, dto = _start(qdb, with_history, monkeypatch, tier, current)
    for i, response in enumerate(
        CASES[0][-1][: {"free": 0, "plus": 1, "premium": 3}[tier]]
    ):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f"old-{i}"))
    assert dto == run(owner.get(user, key))
    text = dto["current_observation"]["text"]
    assert "とてもほっとした" in text
    if tier == "free":
        assert "怒" not in text and "腹が立" not in text
    else:
        assert text.index("少し腹が立った") < text.index("今回は") < text.index("手順")


@pytest.mark.parametrize(
    "index,earlier,later,wish,supported",
    [
        (
            4,
            "言葉を途中で遮られた",
            "意見を聞いてもらえなかった",
            "今度はきちんと伝えたい",
            True,
        ),
        (
            4,
            "電車が遅れた",
            "意見を聞いてもらえなかった",
            "今度はきちんと伝えたい",
            False,
        ),
        (4, "話を遮られた", "意見を聞いてもらえなかった", "退職の話をしたい", False),
        (
            2,
            "予算を調整できるか心配でした",
            "計画が決まった",
            "まずは予算を調べたい",
            True,
        ),
        (
            2,
            "予算を調整できるか心配でした",
            "計画が決まった",
            "まずは会場を調べたい",
            False,
        ),
        (3, "本番で歌えるか心配でした", "曲を作れた", "次は新しい曲に挑戦したい", True),
        (
            3,
            "本番で歌えるか心配でした",
            "曲を作れた",
            "次は新しい課題に挑戦したい",
            False,
        ),
        (10, "準備が評価された", "業務が回ってきた", "みんなで分担したい", True),
        (10, "準備が評価された", "業務が回ってきた", "家事をみんなで分担したい", False),
    ],
)
def test_linking_a_wish_requires_the_same_topic_as_the_answer(
    index, earlier, later, wish, supported
):
    current = fields(index)
    scene = timing.experience(
        current["memo"].rstrip("。"), current["memo_action"].rstrip("。")
    )
    if not earlier.endswith("心配でした"):
        earlier += "からです"
    rows = timing.rows(scene, [later + "からです", earlier, wish + "です"])
    seq = timing.read(current)
    assert rows and seq
    original = timing._compose(seq, rows)
    result = timing._wish_in_context(seq, rows, original)
    assert bool(result) == supported
    if supported:
        assert result.count(wish) == 1 and "といいですね" not in result


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_performance_explains_the_later_emotion(qdb, natural_questions, monkeypatch, tier):
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, fields(6))
    prompts = []
    for i, response in enumerate(
        [
            "曲を弾けたからです。",
            "同じところで何度も失敗したからです。",
            "次は新しい曲に挑戦したいです。",
        ]
    ):
        if dto.get("can_continue"):
            dto = _continue(owner, user, dto)
        if not dto.get("pending_question"):
            break
        prompts.append(dto["pending_question"]["text"])
        dto = run(answer(owner, user, dto, response, f"music-{i}"))
    assert dto == run(owner.get(user, key))
    text = (dto.get("current_observation") or {}).get("text", "")
    assert len(prompts) == {"free": 0, "plus": 1, "premium": 3}[tier]
    assert ("曲を弾けて" in text) == (tier != "free")
    if tier == "premium":
        assert (
            text.index("何度も失敗")
            < text.index("曲を弾けて")
            < text.index("次は新しい曲に挑戦したい")
        )
        assert "その楽しさ" in text


@pytest.mark.parametrize(
    "reason,known,topic",
    [
        ("初めて好きな曲を最後まで弾けた", True, True),
        ("課題曲を通して弾けた", True, True),
        ("やっと練習していた曲を弾けた", True, True),
        ("ピアノをうまく弾けた", True, False),
        ("ギターを弾けた", True, False),
        ("ウクレレを一人で弾けた", True, False),
        ("曲を弾けた", True, True),
        ("風船が弾けた", False, False),
        ("友人が曲を弾けた", False, False),
        ("母の弟が曲を弾けた", False, False),
        ("本人の代わりに曲を弾けた", False, False),
        ("曲を弾けたら", False, False),
        ("曲を弾けたと言われた", False, False),
        ("弾けた", False, False),
        ("クラス全員が曲を弾けた", False, False),
    ],
)
def test_musical_answers_preserve_the_actor_and_topic(reason, known, topic):
    current = fields(6)
    seq = timing.read(current)
    scene = timing.experience(current["memo"], current["memo_action"].rstrip("。"))
    answers = [
        reason + "からです。",
        "同じところで何度も失敗したからです。",
        "次は別の曲に挑戦したいです。",
    ]
    rows = timing.rows(scene, answers)
    assert bool(rows) == known
    if known:
        assert rows[0]["reason"] == reason
        assert bool(timing._wish_in_context(seq, rows, timing._compose(seq, rows))) == topic
