"""Only the user's answers can say which part mattered and what to try next."""

import pytest
from cocolon_meaning_experience_engine import practice_outcome as practice
from cocolon_meaning_experience_engine import feeling_sequence as timing
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions

CASES = [
    (
        "やっとできた！",
        "初めて一人で動画を編集した。",
        "趣味",
        {"喜び": "strong"},
        (
            "音と映像を合わせるところです。",
            "何度も音がずれたからです。",
            "友達に見せたいです。",
        ),
    ),
    (
        "やっとできた！",
        "初めて一人で動画を編集した。",
        "仕事",
        {"喜び": "medium"},
        (
            "字幕のタイミングを合わせるところです。",
            "確認を頼める人がいなかったからです。",
            "次も一人で編集したいです。",
        ),
    ),
    (
        "何度やってもうまくいかない。",
        "ピアノを練習した。",
        "趣味",
        {"悲しみ": "weak"},
        (
            "両手で弾くところです。",
            "左手のリズムがずれるからです。",
            "今日はもう休みたいです。",
        ),
    ),
    (
        "やっとできました。",
        "資料を一人で作りました。",
        "仕事",
        {"平穏": "strong"},
        (
            "グラフを作るところです。",
            "数字が合わなかったからです。",
            "今日は早く帰りたいです。",
        ),
    ),
    (
        "また失敗した。",
        "パンを焼いた。",
        "趣味",
        {"悲しみ": "medium"},
        (
            "生地が膨らまなかったことです。",
            "前と同じところで失敗したからです。",
            "もう一度焼きたいです。",
        ),
    ),
    (
        "何回やってもできない。",
        "発表の練習をした。",
        "学習",
        {"不安": "strong"},
        (
            "時間内に話すことです。",
            "本番が明日だからです。",
            "説明を少し短くしたいです。",
        ),
    ),
    (
        "初めてできた！",
        "逆上がりの練習をした。",
        "趣味",
        {"喜び": "strong"},
        (
            "自分で回れたことです。",
            "ずっとできなかったからです。",
            "もう一度やりたいです。",
        ),
    ),
    (
        "やっとできた。",
        "初めて一人で料理を作った。",
        "生活",
        {"喜び": "weak"},
        (
            "だしを取るところです。",
            "味が決まらなかったからです。",
            "家族に食べてほしいです。",
        ),
    ),
    (
        "最初は不安だったけど、今はほっとしている。",
        "発表が終わった。",
        "仕事",
        {"平穏": "medium", "不安": "strong"},
        (
            "時間内に終わったからです。訂正、質問に自分で答えられたからです。",
            "自分の言葉で説明できるか心配でした。",
            "次は実演もしたいです。",
        ),
    ),
    (
        "その場ではうれしかったけど、帰ってから少し寂しくなった。",
        "発表会が終わった。",
        "趣味",
        {"喜び": "medium", "悲しみ": "weak"},
        (
            "家に誰もいなかったからではなく、みんなで練習する時間がなくなるからです。",
            "最後まで演奏できたからです。",
            "またみんなで演奏したいです。",
        ),
    ),
    (
        "最初は不安だったけど、今はほっとしている。",
        "発表が終わった。",
        "学習",
        {"平穏": "medium", "不安": "medium"},
        (
            "最後まで話せたからです。",
            "質問に答えられるか心配でした。言い直すと、時間内に話せるか心配でした。",
            "次は時間を計って練習したいです。",
        ),
    ),
    (
        "そのときは安心したけど、今は不安です。",
        "面接が終わった。",
        "仕事",
        {"不安": "medium", "平穏": "medium"},
        (
            "結果が気になったからです。",
            "言いたいことを伝えられたからです。",
            "電話したいです。訂正、今はゆっくり休みたいです。",
        ),
    ),
    (
        "何度やってもうまくいかない。",
        "ギターを練習した。",
        "趣味",
        {"悲しみ": "medium"},
        (
            "コードを押さえるところです。",
            "指が届かなかったからです。",
            "少し休みたいです。",
        ),
    ),
    (
        "ようやくできた。",
        "一人で企画書を書いた。",
        "仕事",
        {"平穏": "medium"},
        (
            "予算をまとめるところです。",
            "数字が合わなかったからです。",
            "今夜はゆっくり休みたいです。",
        ),
    ),
    (
        "初めてできた！",
        "自分でクッキーを焼いた。",
        "生活",
        {"喜び": "strong"},
        (
            "丸く焼けたことです。",
            "形が崩れていたからです。",
            "家族に食べてほしいです。",
        ),
    ),
]
EVIDENCE = (
    ("音と映像", "何度も音が", "見てもらえる"),
    ("字幕", "確認を頼める人", "次も一人"),
    ("両手", "左手", "休める"),
    ("グラフ", "数字", "帰れる"),
    ("生地が膨らまなかった", "前と同じ", "ふっくら"),
    ("時間内", "本番が明日", "説明を少し短く"),
    ("自分で回れた", "ずっと", "もう一度"),
    ("だし", "味が", "家族"),
    ("質問に自分で", "自分の言葉で", "実演"),
    ("練習する時間", "最後まで演奏", "またみんなで"),
    ("最後まで話せ", "時間内", "計って"),
    ("結果が", "言いたいこと", "休める"),
    ("コード", "指が", "休める"),
    ("予算", "数字", "休める"),
    ("丸く", "形が", "家族"),
)


def fields(i):
    m, a, cat, detail, _ = CASES[i]
    return dict(
        memo=m,
        memo_action=a,
        category=[cat],
        emotions=list(detail),
        emotion_details=[dict(type=k, strength=v) for k, v in detail.items()],
    )


@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("case", range(len(CASES)))
def test_only_confirmed_details_are_present_after_reload(
    qdb, natural_questions, monkeypatch, tier, limit, case
):
    user, key, owner, dto = _start(
        qdb, natural_questions, monkeypatch, tier, fields(case)
    )
    asked = []
    for i, response in enumerate(CASES[case][-1][:limit]):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert dto["state"] == "AWAITING_ANSWER" and not dto["current_observation"]
        assert dto == run(owner.get(user, key))
        text = dto["pending_question"]["text"]
        assert text not in asked and text.count("？") == 1
        asked.append(text)
        dto = run(answer(owner, user, dto, response, f"follow-{i}"))
    assert dto["state"] == "COMPLETED" and not dto["can_continue"]
    assert dto["issued_count"] == limit and dto == run(owner.get(user, key))
    body = dto["current_observation"]["text"]
    assert all((token in body) == (i < limit) for i, token in enumerate(EVIDENCE[case]))
    if not limit:
        assert body.count("。") <= 2
    if case in (0, 1):
        assert ("趣味" if case == 0 else "仕事") in body
    if case in (8, 9, 10, 11):
        retracted = ("時間内に終", "家に誰も", "質問に答えられ", "電話したい")[case - 8]
        assert retracted not in body + "".join(asked)
    assert not any(
        term in body
        for term in (
            "だだけに",
            "を練習で",
            "うまくいかません",
            "？",
            "嫌われ",
            "弱々し",
            "パンの香り",
        )
    )


@pytest.mark.parametrize("count", [0, 1, 2])
def test_stop_before_answer_keeps_prior_details(
    qdb, natural_questions, monkeypatch, count
):
    user, key, owner, dto = _start(
        qdb, natural_questions, monkeypatch, "premium", fields(0)
    )
    for i, value in enumerate(CASES[0][-1][:count]):
        dto = run(answer(owner, user, dto, value, f"turn-{i}"))
        dto = _continue(owner, user, dto)
    dto = run(
        owner.action(
            user,
            dto["thread_id"],
            action="skip",
            question_id=dto["pending_question"]["question_id"],
            expected_revision=dto["revision"],
            idempotency_key="skip",
        )
    )
    assert dto["state"] == "COMPLETED" and dto == run(owner.get(user, key))
    assert all(
        (k in dto["current_observation"]["text"]) == (i < count)
        for i, k in enumerate(EVIDENCE[0])
    )


@pytest.mark.parametrize(
    "change",
    [
        {"memo": "やっとできたらいいな。"},
        {"memo_action": "母が料理を作った。"},
        {"memo_action": "今度は動画を編集したい。"},
        {"memo": "初めてできたかもしれない。"},
        {"memo": "また失敗した。"},
        {"memo_action": "先生が動画を編集したと聞いた。"},
    ],
)
def test_requires_same_actor_and_outcome(change):
    assert not practice.read(dict(fields(0), **change))


@pytest.mark.parametrize(
    "key",
    [
        "past_user_records",
        "watashi_map_reception",
        "interpretation_corrections",
        "prior_answers",
        "user_frame_feedback",
    ],
)
def test_do_not_replace_other_evidence_with_the_current_input(key):
    assert not practice.messages(
        {"current": fields(0), key: [{"text": "発表しました。"}]}
    )


@pytest.mark.parametrize(
    "invalid",
    [
        "友達が合わせたところです。",
        "まだ決めていないことです。",
        "本当はやめたいところです。",
        "みんなができたところです。",
        "あの人が話したからです。",
    ],
)
def test_cannot_assume_the_step(invalid):
    scene = practice.experience("やっとできた", "動画を編集した")
    assert not practice.rows(scene, [invalid])


@pytest.mark.parametrize(
    "answer",
    [
        "母が来たからです。訂正、みんなで話せたからです。",
        "自分でできたからです。訂正、休みたいです。",
        "自分でできたからです。訂正、友人が来たからです。",
        "最後まで話せたからです。訂正、質問に答えられたからです。訂正、花をもらったからです。",
    ],
)
def test_no_partial_correction_without_one_affirmed_reason(answer):
    assert not timing._current_response(answer.removesuffix("。"), timing._CAUSE, [])


def test_uncertainty_is_an_answer():
    scene = practice.experience("やっとできた", "動画を編集した")
    rows = practice.rows(scene, ["まだわかりません。"])
    assert rows and not practice.prompt(scene, rows)
    assert not practice.rows(scene, ["まだわかりません。", "わかったからです。"])


@pytest.mark.parametrize("how", ["何回", "何度", "何遍"])
@pytest.mark.parametrize("method", ["やっても", "試しても", "練習しても"])
@pytest.mark.parametrize(
    "polite,plain", [("うまくいきません", "うまくいかない"), ("できません", "できない")]
)
def test_polite_negative_keeps_the_verb(how, method, polite, plain):
    current = dict(
        fields(2), memo=how + method + polite + "。", memo_action="歌を練習しました。"
    )
    body = practice.receive({"current": current}, "歌がうまくいきないんですね。")
    assert (
        how + method + plain in body
        and "いきない" not in body
        and "趣味で歌を練習" in body
    )
