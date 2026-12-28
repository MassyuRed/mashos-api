"""The second time named in the entry is the first question, not the first cause."""

from datetime import datetime, timedelta, timezone
import json

import pytest

import kokoro_weather_service as kokoro
from cocolon_meaning_experience_engine import feeling_sequence as timing
from cocolon_meaning_experience_engine import spoken_words
from test_emlis_kokoro_first_response import record
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions

CASES = [
    (
        "その場ではうれしかったけど、帰ってから少し寂しくなった。",
        "発表会が終わった。",
        "趣味",
        {"悲しみ": "weak", "喜び": "medium"},
        (
            "みんなで練習する時間がなくなるからです。",
            "最後まで演奏できたからです。",
            "またみんなで演奏したいです。",
        ),
    ),
    (
        "その場ではうれしかったけど、帰ってから少し寂しくなった。",
        "発表会が終わった。",
        "趣味",
        {"喜び": "medium", "悲しみ": "weak"},
        (
            "家に誰もいなかったからです。",
            "先生が拍手してくれたからです。",
            "友達に電話したいです。",
        ),
    ),
    (
        "最初は不安だったけど、今はほっとしている。",
        "発表が終わった。",
        "仕事",
        {"平穏": "medium", "不安": "strong"},
        (
            "時間内に説明できたからです。",
            "質問に答えられるか心配でした。",
            "次は質疑応答の練習をしたいです。",
        ),
    ),
    (
        "最初は不安だったけど、今はほっとしている。",
        "発表が終わった。",
        "学習",
        {"平穏": "medium", "不安": "strong"},
        (
            "内容が伝わったからです。",
            "最後まで話せるか心配でした。",
            "また発表したいです。",
        ),
    ),
    (
        "そのときはほっとした。でも、帰り道で不安になった。",
        "面接が終わった。",
        "仕事",
        {"平穏": "medium", "不安": "medium"},
        (
            "結果が気になったからです。",
            "言いたいことを伝えられたからです。",
            "今はゆっくり休みたいです。",
        ),
    ),
    (
        "その時は悲しかったけど、今はうれしい。",
        "卒業式が終わった。",
        "学習",
        {"喜び": "strong", "悲しみ": "medium"},
        (
            "みんなで撮った写真が届いたからです。",
            "毎日会えなくなるからです。",
            "また集まりたいです。",
        ),
    ),
    (
        "最初は緊張したけど、途中から楽しくなった。",
        "初めて一人で演奏した。",
        "趣味",
        {"不安": "medium", "喜び": "medium"},
        (
            "客席の人が手拍子をしてくれたからです。",
            "間違えそうだったからです。",
            "次は別の曲を弾きたいです。",
        ),
    ),
    (
        "その場では安心したけれど、家に帰ってから寂しくなりました。",
        "送別会が終わりました。",
        "仕事",
        {"悲しみ": "strong", "平穏": "weak"},
        (
            "先輩ともう一緒に働けないからです。",
            "お礼を伝えられたからです。",
            "先輩に手紙を書きたいです。",
        ),
    ),
    (
        "初めは不安でした。今は楽しいです。",
        "新しい仕事を始めました。",
        "仕事",
        {"喜び": "strong", "不安": "weak"},
        (
            "一人でできることが増えたからです。",
            "仕事を覚えられるか心配でした。",
            "もっといろいろな仕事を覚えたいです。",
        ),
    ),
    (
        "そのときはうれしかった。でも今は不安です。",
        "リーダーを任された。",
        "趣味",
        {"喜び": "medium", "不安": "medium"},
        (
            "みんなをまとめられるか心配です。",
            "努力を認めてもらえたからです。",
            "まずみんなの話を聞きたいです。",
        ),
    ),
    (
        "その場ではうれしかったけど、帰ってから少し寂しくなった。",
        "友達と食事をした。",
        "人間関係",
        {"悲しみ": "weak", "喜び": "medium"},
        (
            "次に会える日が決まっていないからです。",
            "ゆっくり話せたからです。",
            "来月また会いたいです。",
        ),
    ),
    (
        "最初は不安だったけど、今はほっとしている。",
        "試験が終わった。",
        "学習",
        {"平穏": "medium", "不安": "medium"},
        ("最後まで解けたからです。", "まだわかりません。"),
    ),
]


def _fields(case):
    memo, event, category, details, _ = CASES[case]
    return dict(
        memo=memo,
        memo_action=event,
        category=[category],
        emotions=list(details),
        emotion_details=[dict(type=m, strength=l) for m, l in details.items()],
    )


FOCUS = (
    ("練習する時間", "演奏できた", "またみんなで演奏"),
    ("誰もいなくて", "先生が拍手", "電話できる"),
    ("時間内に説明", "質問に答えられるか", "質疑応答"),
    ("内容が伝わ", "最後まで話せるか", "また発表"),
    ("結果が気に", "言いたいこと", "休める"),
    ("写真が届いた", "毎日会えなく", "また集ま"),
    ("手拍子", "間違えそう", "別の曲"),
    ("一緒に働けない", "お礼を伝えられ", "手紙"),
    ("一人でできる", "仕事を覚えられる", "いろいろな仕事"),
    ("まとめられる", "努力を認めて", "話を聞きたい"),
    ("次に会える日", "ゆっくり話せた", "来月"),
    ("最後まで解け", "はっきりしない"),
)
WRONG = "その場で感じた喜びはもうなくなって、今も別れが怖いのですね。"


@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("case", range(len(CASES)))
def test_two_moments_keep_reasons_apart(
    natural_questions, qdb, monkeypatch, tier, limit, case
):
    current = _fields(case)
    seq = timing.read(current)
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    asked = []
    for i, response in enumerate(CASES[case][-1][:limit]):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert dto["state"] == "AWAITING_ANSWER" and not dto["current_observation"]
        prompt = dto["pending_question"]["text"]
        assert prompt.count("？") == 1 and prompt not in asked
        if i < 2:
            assert (seq.late if i == 0 else seq.early).time in prompt
        asked.append(prompt)
        dto = run(answer(owner, user, dto, response, f"phase-{i}"))
    assert dto["state"] == "COMPLETED" and not dto["can_continue"]
    assert dto["issued_count"] == min(limit, len(FOCUS[case]))
    assert run(owner.get(user, key)) == dto
    body = dto["current_observation"]["text"]
    assert body.index(seq.early.wording) < body.index(seq.late.wording)
    assert all((key in body) == (i < limit) for i, key in enumerate(FOCUS[case]))
    if limit == 0:
        assert body.count("。") <= 2
    elif limit >= 2 and case != 11:
        assert body.index(FOCUS[case][1]) < body.index(FOCUS[case][0])
    if case in (2, 3):
        assert ("お仕事" if case == 2 else "勉強") in body
    assert not any(
        word in body
        for word in ("電話せる", "いなかったくて", "とっても少し", "嫌われた", "？")
    )


@pytest.mark.parametrize(
    "change",
    [
        {"memo": "その場ではうれしかったけど、帰ってから寂しくはなかった。"},
        {"memo": "その場ではうれしかったけど、帰ってから母が寂しくなった。"},
        {"memo_action": "発表会が終わったそうだ。"},
        {"memo_action": "友人が発表した。"},
        {"memo_action": "来月、発表会が終わる。"},
        {
            "memo": "その場ではうれしかったけど、帰ってから少し寂しくなった。誰もいなかったから。"
        },
        {
            "emotion_details": [
                {"type": "悲しみ", "strength": "strong"},
                {"type": "喜び", "strength": "medium"},
            ]
        },
    ],
)
def test_do_not_invent_event_owner_or_overwrite_a_strength(change):
    assert not timing.read(dict(_fields(0), **change))


@pytest.mark.parametrize(
    "words",
    [
        "違います。",
        "話したくないです。",
        "母が不安だったからです。",
        "妹が会えなかったからです。",
        "訂正、写真が届いたからです。",
    ],
)
def test_unresolved_answers_do_not_start_a_new_question(words):
    current = _fields(0)
    scene = timing.experience(current["memo"][:-1], current["memo_action"][:-1])
    assert not spoken_words.rows(scene, [words])


@pytest.mark.parametrize("count", [0, 1, 2])
def test_skip_preserves_only_received_answers(
    qdb, natural_questions, monkeypatch, count
):
    user, key, owner, dto = _start(
        qdb, natural_questions, monkeypatch, "premium", _fields(0)
    )
    for i, response in enumerate(CASES[0][-1][:count]):
        dto = run(answer(owner, user, dto, response, f"phase-{i}"))
        dto = _continue(owner, user, dto)
    dto = run(
        owner.action(
            user,
            dto["thread_id"],
            action="skip",
            question_id=dto["pending_question"]["question_id"],
            expected_revision=dto["revision"],
            idempotency_key="stop-now",
        )
    )
    assert dto["state"] == "COMPLETED" and dto == run(owner.get(user, key))
    body = dto["current_observation"]["text"]
    assert all((key in body) == (i < count) for i, key in enumerate(FOCUS[0]))


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_chart_only_compares_the_two_verified_selections(
    qdb, natural_questions, monkeypatch, tier
):
    from test_emlis_receiving_news import _input, _replay

    current = _fields(2)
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
        "平穏",
        "medium",
    )
    qdb.query(
        "update public.emotions set emotions=$2,emotion_details=$3,created_at=$4 where id=$1",
        [
            key,
            current["emotions"],
            json.dumps(current["emotion_details"]),
            now.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
        ],
    )
    today = {**record(user, now, CASES[2][3]), "id": key}
    before = record(user, now - timedelta(hours=2), {"平穏": "strong", "不安": "weak"})

    async def fetch(uid, start, end, clock, **kwargs):
        return [r for r in (today, before) if not r["is_secret"]]

    monkeypatch.setattr(kokoro, "_fetch_live_weather_rows", fetch)
    owner = _replay(monkeypatch, WRONG, [])
    owner.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    dto = run(owner.start(user, key))
    for i, response in enumerate(CASES[2][-1][: (1 if tier == "plus" else 3)]):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f"answer-{i}"))
    body = dto["current_observation"]["text"]
    assert "先に書" in body and "不安" in body and "穏やか" in body
    assert dto == run(owner.get(user, key))
    before["is_secret"] = True
    assert (
        run(owner.get(user, key))["current_observation"]["text"]
        == body.split("\n\n")[0]
    )


@pytest.mark.parametrize(
    "case,expected",
    [
        (0, "一緒に過ごした時間"),
        (1, "電話できる"),
        (2, "最初に気がかりだった質疑応答"),
        (7, "お礼を伝えたあとも"),
        (8, "今のお気持ち"),
        (9, "不安な中で、まず"),
    ],
)
def test_last_answer_has_a_specific_link_or_stands_on_its_own(case, expected):
    current = _fields(case)
    scene = timing.experience(current["memo"][:-1], current["memo_action"][:-1])
    answers = timing.rows(scene, CASES[case][-1])
    seq = timing.read(current)
    out = timing._connected_close(seq, answers, timing._compose(seq, answers))
    assert expected in out


def test_same_wish_does_not_mean_same_context():
    current = _fields(2)
    scene = timing.experience(current["memo"][:-1], current["memo_action"][:-1])
    answers = timing.rows(
        scene,
        [
            "時間内に説明できたからです。",
            "最後まで話せるか心配でした。",
            "次は質疑応答の練習をしたいです。",
        ],
    )
    seq = timing.read(current)
    body = timing._compose(seq, answers)
    assert timing._connected_close(seq, answers, body) == body


@pytest.mark.parametrize("tier,limit", [("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("prefix", ["そのときは", "その時は"])
@pytest.mark.parametrize("role", ["班長", "リーダー", "司会"])
def test_assignment_in_one_contrast(
    natural_questions, qdb, monkeypatch, tier, limit, prefix, role
):
    current = dict(
        _fields(9),
        memo=prefix + "うれしかったけど、今は不安です。",
        memo_action=role + "を任された。",
        category=["学習"],
    )
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    answers = (
        "時間内に発表できるか心配です。",
        "準備をほめてもらえたからです。",
        "まず時間を計りたいです。",
    )
    for i, response in enumerate(answers[:limit]):
        if i:
            dto = _continue(owner, user, dto)
        assert dto["state"] == "AWAITING_ANSWER" and not dto["current_observation"]
        assert dto == run(owner.get(user, key))
        if not i:
            assert dto["pending_question"]["text"] == "今は、何が気がかりですか？"
        dto = run(answer(owner, user, dto, response, f"assignment-{i}"))
    assert dto["state"] == "COMPLETED" and dto["issued_count"] == limit
    assert dto == run(owner.get(user, key))
    text = dto["current_observation"]["text"]
    assert text.count(role + "を任され") == 1 and "時間内に発表できるか" in text
    assert ("ほめてもらえた" in text) == ("時間を計りたい" in text) == (limit == 3)
