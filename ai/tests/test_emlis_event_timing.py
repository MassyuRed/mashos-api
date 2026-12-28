"""End-to-end checks of what was asked, heard, and read back."""

import pytest
from cocolon_meaning_experience_engine import feeling_sequence as timing
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb

CASES = [
    (
        "始まる前は緊張してたけど、終わったらほっとした",
        "発表が終わった",
        "仕事",
        {"不安": "strong", "平穏": "medium"},
        [
            "言いたかったことを話せたからです。",
            "質問に答えられるか心配でした。",
            "次は質疑応答の練習をしたいです。",
        ],
    ),
    (
        "行く前は不安だった。行ってみたら楽しかった！",
        "読書会に参加した。",
        "趣味",
        {"喜び": "strong", "不安": "weak"},
        [
            "好きな本の話ができたから。",
            "話に入れるか心配でした。",
            "また参加したいです。",
        ],
    ),
    (
        "始まるまでは心配だったけど、終わってみたら少し寂しくなった",
        "講座が終わった。",
        "学習",
        {"悲しみ": "weak", "不安": "medium"},
        [
            "一緒に勉強する時間がなくなるからです。",
            "授業についていけるか心配でした。",
            "一緒に勉強したいです。",
        ],
    ),
    (
        "会う前はすごく緊張してたけど、会ってみたら安心した",
        "久しぶりに友達に会った",
        "人間関係",
        {"不安": "strong", "平穏": "medium"},
        [
            "前と同じように話せたからです。",
            "何を話せばいいか心配でした。",
            "また会いたいです。",
        ],
    ),
    (
        "始まる前は不安だったけど、終わってほっとした。",
        "発表が終わった。",
        "学習",
        {"平穏": "strong", "不安": "weak"},
        [
            "時間を超えなかったからです。",
            "時間内に話せるか心配でした。",
            "次は時間を計って練習したいです。",
        ],
    ),
    (
        "行く前は楽しみだったけど、帰り道で寂しくなった。",
        "同窓会に参加した",
        "人間関係",
        {"喜び": "medium", "悲しみ": "strong"},
        [
            "次に会える日が分からないからです。",
            "久しぶりに会えるからです。",
            "また集まりたいです。",
        ],
    ),
    (
        "始まる前は不安だったけど、終わったらほっとした。",
        "発表が終わった。",
        "趣味",
        {"平穏": "medium", "不安": "medium"},
        ["まだよくわかりません。"],
    ),
    (
        "最初は不安だったけど、今はほっとしている。",
        "発表が終わった。",
        "仕事",
        {"平穏": "medium", "不安": "medium"},
        [
            "一度も止まらなかったからです。",
            "声が届くか心配でした。",
            "また発表したいです。",
        ],
    ),
    (
        "本当に行きたかった。でも、最後まで読めそうになかった。",
        "友人から読書会に誘われた。課題図書のページ数と開催日を確かめてから断った。",
        "趣味",
        {"悲しみ": "medium"},
        [
            "みんなと話したかったです。",
            "自分で最後まで読みたいです。",
            "次は参加したいです。",
        ],
    ),
]
TRACES = [
    ("終わったとき", "話せ", "質問に答えられるか", "質疑応答"),
    ("行ってみて", "好きな本の話", "話に入れるか", "また参加"),
    ("終わったとき", "時間がなくなる", "ついていける", "一緒に勉強したい"),
    ("会ってみて", "前と同じように", "何を話せばいいか", "また会え"),
    ("終わったとき", "時間を超えな", "時間内に話せるか", "計って"),
    ("帰り道で", "次に会える日", "久しぶりに", "また集ま"),
    ("終わったとき", "はっきりしない"),
    ("今は", "一度も止まらな", "声が届くか", "また発表"),
    ("",),
]


def fields(idx):
    memo, event, cat, moods, _ = CASES[idx]
    return dict(
        memo=memo,
        memo_action=event,
        category=[cat],
        emotions=list(moods),
        emotion_details=[dict(type=k, strength=v) for k, v in moods.items()],
    )


@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("idx", range(len(CASES)))
def test_progress_at_the_writers_pace(
    qdb, natural_questions, monkeypatch, tier, limit, idx
):
    current = fields(idx)
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    lead, *focus = TRACES[idx]
    prompts = []
    count = min(limit, len(focus))
    for i, response in enumerate(CASES[idx][-1][:count]):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert dto["state"] == "AWAITING_ANSWER" and not dto["current_observation"]
        question = dto["pending_question"]["text"]
        assert question.count("？") == 1 and question not in prompts
        assert i or lead in question
        if i == 1 and idx < 7:
            assert timing.read(current).early.time in question
        prompts.append(question)
        dto = run(answer(owner, user, dto, response, f"timed-{i}"))
    assert (
        dto["issued_count"] == count
        and dto["state"] == "COMPLETED"
        and not dto["can_continue"]
    )
    assert run(owner.get(user, key)) == dto
    body = dto["current_observation"]["text"]
    if not limit:
        assert body.count("。") <= 2
    if not focus:
        assert all(
            x in body
            for x in ("本当に行きたかった", "最後まで読めそうになかった", "残念")
        )
    else:
        seq = timing.read(current)
        assert body.index(seq.early.wording) < body.index(seq.late.wording)
        assert all((word in body) == (i < count) for i, word in enumerate(focus))
    assert not any(
        x in body
        for x in (
            "中程度",
            "断らざるを得",
            "なかって",
            "楽しみかった",
            "嫌われた",
            "？",
        )
    )
    if idx in (0, 4, 6):
        assert {0: "お仕事", 4: "勉強", 6: "趣味"}[idx] in body


@pytest.mark.parametrize(
    "idx,reason",
    [
        (1, "知り合いが多かった"),
        (3, "表情が明るかった"),
        (1, "雰囲気が良かった"),
        (3, "場所が分かった"),
    ],
)
def test_adjective_and_verb_endings(idx, reason):
    seq = timing.read(fields(idx))
    answer = timing._CAUSE.fullmatch(reason + "からです")
    assert reason + "ので" in timing._clause(seq.late, answer)


@pytest.mark.parametrize(
    "change",
    [
        dict(memo_action="来月、発表が終わる。"),
        dict(memo_action="妹の発表が終わった。"),
        dict(memo="始まる前は緊張してたけど、終わったら兄がほっとした"),
        dict(memo="始まる前は緊張してたけど、終わったらほっとしたい"),
        dict(memo="始まる前は緊張してたけど、会ってみたらほっとした"),
        dict(memo="始まる前は緊張してたけど、終わったらほっとしなかった"),
        dict(memo="始まる前は緊張してたけど、終わったらほっとしたらしい"),
    ],
)
def test_no_new_timing_when_actor_event_or_tense_disagree(change):
    assert timing.read(dict(fields(0), **change)) is None


def test_after_is_different_from_the_moment_of_finishing():
    seq = timing.read(
        dict(fields(2), memo="始まる前は心配だったけど、終わってから少し寂しくなった")
    )
    assert "終わってから" in timing._question(seq, seq.late)


def _previous():
    return dict(
        fields(0),
        memo="始まる前は緊張してたけど、終わったら少し寂しくなった",
        emotions=["不安", "悲しみ"],
        emotion_details=[
            dict(type="不安", strength="strong"),
            dict(type="悲しみ", strength="weak"),
        ],
    )


@pytest.mark.parametrize(
    "change",
    [
        dict(category=["趣味"]),
        dict(memo_action="面接が終わった"),
        dict(memo="始まる前は緊張してたけど、終わってから少し寂しくなった"),
    ],
)
def test_never_compare_different_settings_events_or_times(change):
    row = dict(original=dict(_previous(), **change))
    assert timing.receive(dict(current=fields(0), past_user_records=[row]), "") is None


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_previous_and_current_endings_are_independent(
    qdb, natural_questions, monkeypatch, tier
):
    import json
    from test_emlis_natural_reply_application import insert_past

    def with_history(**kwargs):
        created = natural_questions(**kwargs)
        old = _previous()
        previous = insert_past(qdb, created[0], old["memo"])
        assert "code" not in qdb.query(
            "update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4 where id=$1",
            [
                previous,
                old["memo_action"],
                old["emotions"],
                json.dumps(old["emotion_details"]),
            ],
        )
        return created

    user, key, owner, dto = _start(qdb, with_history, monkeypatch, tier, fields(0))
    for i, response in enumerate(
        CASES[0][-1][: {"free": 0, "plus": 1, "premium": 3}[tier]]
    ):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f"history-{i}"))
    assert dto == run(owner.get(user, key))
    body = dto["current_observation"]["text"]
    assert ("少し寂しくなった" in body) == (tier != "free"), body
    assert "ほっとした" in body
    if tier != "free":
        assert (
            body.index("寂しく")
            < body.index("今回は")
            < body.index("話せ")
            < body.index("ほっとした")
        )
