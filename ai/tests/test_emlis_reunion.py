"""Keep a return to contact distinct from what the writer felt about it."""

import pytest

from cocolon_meaning_experience_engine import everyday_moment as moment
from test_emlis_everyday_moment import fields
from test_emlis_receiving_news import _continue, _input, _replay, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb

CASES = [
    (
        "うれしかった。",
        "半年ぶりに友達と会った。",
        "人間関係",
        "喜び",
        "medium",
        (
            "前と同じように話せたことです。",
            "話が続くか心配だったからです。",
            "一緒に旅行したときの話です。",
        ),
    ),
    (
        "うれしかった。",
        "半年ぶりに友達と会った。",
        "人間関係",
        "喜び",
        "medium",
        (
            "誕生日を覚えていてくれたことです。",
            "もう忘れていると思っていたからです。",
            "お礼を伝えたいです。",
        ),
    ),
    (
        "少し寂しかった。",
        "半年ぶりに友達と会った。",
        "人間関係",
        "悲しみ",
        "weak",
        (
            "すぐに別れる時間になったことです。",
            "もっと話したかったからです。",
            "最近の仕事の話です。",
        ),
    ),
    (
        "ほっとした。",
        "久しぶりに母と電話で話した。",
        "生活",
        "平穏",
        "medium",
        (
            "元気そうな声を聞けたからです。",
            "体調が気になっていたからです。",
            "食事のことです。",
        ),
    ),
    (
        "とてもうれしい。",
        "三年ぶりに先生に会えた。",
        "学習",
        "喜び",
        "strong",
        (
            "名前を覚えていてくれたことです。",
            "卒業してから時間が経っていたからです。",
            "近況を伝えたいです。",
        ),
    ),
    (
        "不安だった。",
        "一年ぶりに先輩と話した。",
        "仕事",
        "不安",
        "medium",
        (
            "何を話せばいいか迷いました。",
            "最後に話したときのことが気になっていました。",
            "意見が合わなかったことです。",
        ),
    ),
    (
        "不安だった。",
        "一年ぶりに先輩と話した。",
        "趣味",
        "不安",
        "medium",
        (
            "何を話せばいいか迷いました。",
            "共通の話題があるか心配でした。",
            "最近の練習のことです。",
        ),
    ),
    (
        "ほっとしました。",
        "久しぶりに父と話しました。",
        "生活",
        "平穏",
        "strong",
        (
            "いつも通りに話せたからです。",
            "気まずくなるか心配だったからです。",
            "引っ越しの話です。",
        ),
    ),
    (
        "寂しい。",
        "久々に姉と会った。",
        "生活",
        "悲しみ",
        "medium",
        ("次にいつ会えるかわからないからです。", "まだ予定が決まっていません。"),
    ),
    (
        "嬉しかった。",
        "２か月ぶりに同僚と話せた。",
        "仕事",
        "喜び",
        "medium",
        ("一緒に笑えたことです。", "久しぶりだったからです。", "また話したいです。"),
    ),
]

# Which facts should be present after each turn? The first two notes
# are identical before the answer, then require different follow-ups.
FACTS = (
    ("前と同じように", "話が続くか", "旅行したとき"),
    ("誕生日", "忘れていると思っていた", "お礼を伝え"),
    ("別れる時間", "もっと", "最近の仕事"),
    ("元気そうな声", "体調", "食事"),
    ("名前を覚えて", "卒業", "近況"),
    ("何を話せば", "最後に話したとき", "意見が合わなかった"),
    ("何を話せば", "共通の話題", "最近の練習"),
    ("いつも通り", "気まずくなるか", "引っ越し"),
    ("次にいつ会えるか",),
    ("一緒に笑えた", "久しぶりだった"),
)
DRAFT = "前と違って、対面での緊張を乗り越えたんですね。"


@pytest.mark.parametrize("case", range(len(CASES)))
@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
def test_answer_changes_the_point_and_saved_reply(
    natural_questions, qdb, monkeypatch, case, tier, limit
):
    memo, act, setting, mood, degree, answers = CASES[case]
    user, key = _input(natural_questions, qdb, tier, memo, act, [setting], mood, degree)
    calls, questions = [], []
    owner = _replay(monkeypatch, DRAFT, calls)
    result = run(owner.start(user, key))
    n = min(limit, len(FACTS[case]))
    for i, words in enumerate(answers[:n]):
        if i:
            assert result["can_continue"]
            result = _continue(owner, user, result)
        assert not calls and not result["current_observation"]
        assert result == run(owner.get(user, key))
        prompt = result["pending_question"]["text"]
        assert prompt.count("？") == 1 and prompt not in questions
        questions.append(prompt)
        result = run(answer(owner, user, result, words, f"rejoin-{i}"))
    assert not result["can_continue"] and result["issued_count"] == n
    assert result == run(owner.get(user, key)) and result["state"] == "COMPLETED"
    body = result["current_observation"]["text"]
    assert len(calls) == 1 and calls[0]["出来事"] == act[:-1]
    assert all((fact in body) == (i < n) for i, fact in enumerate(FACTS[case]))
    assert not any(
        piece in body
        for piece in (
            "対面",
            "緊張",
            "記録され",
            "？",
            "話を話し",
            "不安だったです",
            "伝えられました",
        )
    )
    if case in (0, 1):
        assert "半年ぶり" in body and (
            "誕生日" not in body if case == 0 else "前と同じ" not in body
        )
    if case in (5, 6):
        assert ("趣味" in body) == (case == 6)
        assert ("お仕事" in body) == (case == 5)
    if case == 3:
        assert "電話" in body and "お母さん" in body
    if not n:
        assert body.count("。") <= 2 and len(body) < 80


@pytest.mark.parametrize("count", [0, 1, 2])
def test_skip_does_not_assume_the_later_answers(
    natural_questions, qdb, monkeypatch, count
):
    memo, act, setting, mood, degree, answers = CASES[1]
    user, key = _input(
        natural_questions, qdb, "premium", memo, act, [setting], mood, degree
    )
    owner = _replay(monkeypatch, DRAFT, [])
    result = run(owner.start(user, key))
    for i, words in enumerate(answers[:count]):
        result = run(answer(owner, user, result, words, f"rejoin-{i}"))
        result = _continue(owner, user, result)
    result = run(
        owner.action(
            user,
            result["thread_id"],
            action="skip",
            question_id=result["pending_question"]["question_id"],
            expected_revision=result["revision"],
            idempotency_key="end-here",
        )
    )
    assert result["state"] == "COMPLETED" and result == run(owner.get(user, key))
    assert all(
        (fact in result["current_observation"]["text"]) == (i < count)
        for i, fact in enumerate(FACTS[1])
    )


@pytest.mark.parametrize(
    "other",
    [
        "妹が半年ぶりに友達と会った。",
        "「久しぶりに母と話した」と父が言った。",
        "久しぶりに父と話したい。",
        "久しぶりに父と会えなかった。",
        "半年ぶりに友達と会ったらしい。",
        "友達に電話するつもりだ。",
        "久しぶりに母と話した。父とも話した。",
    ],
)
def test_do_not_guess_speaker_or_actual_meeting(other):
    assert not moment.read(fields("うれしかった。", other))


@pytest.mark.parametrize(
    "answer_text",
    [
        "答えたくありません。",
        "違います。",
        "母が誕生日を覚えていてくれたことです。",
        "忘れたことです。",
        "友人が来たのは昨日ではありません。",
        "訂正します。",
    ],
)
def test_new_information_and_objections_use_full_reading(answer_text):
    current = fields(*CASES[0][:2])
    scene = moment.read(current)
    assert not moment.rows(scene, [answer_text])
    assert not moment.receive(
        {
            "current": current,
            "current_answers": [
                {"text": answer_text, "ai_question_context": scene.prompt}
            ],
        },
        DRAFT,
    )


def test_no_takeover_of_a_previous_question_or_a_different_strength():
    current = fields(*CASES[4][:2], "喜び", "strong")
    assert moment.read(current).task_verb == "reunion"
    old = "どんなところが、いちばんうれしかったですか？"
    assert moment.read(current, issued=old).task_verb == "joy"
    assert not moment.read(fields(*CASES[4][:2], "喜び", "weak"))
    for key in (
        "past_user_records",
        "kokoro_comparison",
        "watashi_map_reception",
        "interpretation_corrections",
        "prior_answers",
    ):
        assert not moment.messages({"current": current, key: [{}]})


@pytest.mark.parametrize("case,answer_text,focus", [
    (0, "転職してから毎朝早起きしている話を、笑わずに最後まで聞いてくれたことです。", "笑わずに最後まで"),
    (0, "仕事を辞めた話をせずに、昔のくだらない話で二人で笑えたことです。", "辞めた話をせずに"),
    (2, "帰り道に、今度はいつ会えるのかなと思ったからです。", "帰り道に"),
    (2, "家に帰ってから次はいつ話せるかなと思ったからです。", "家に帰ってから"),
    (3, "母がいつもの調子で私の朝ごはんのことを聞いてきたからです。", "朝ごはん"),
    (3, "母がいつものように僕の仕事のことを尋ねてくれたからです。", "仕事のことを尋ねてもらえて"),
])
def test_answer_can_change_the_time_and_the_focus(case, answer_text, focus):
    memo, action, _, mood, strength, _ = CASES[case]
    current = fields(memo, action, mood, strength)
    source = {"current": current, "current_answers": [
        {"ai_question_context": moment.read(current).prompt, "text": answer_text}]}
    draft = "会えた瞬間に、会えた喜びよりも別れへの不安を感じたんですね。二人とも気を遣っていたんですね。"
    reply = moment.receive(source, draft)
    assert reply and focus in reply
    assert all(extra not in reply for extra in ("会えた瞬間", "喜びよりも", "別れへの不安", "二人とも"))
    if case == 2:
        assert reply.index(focus) < reply.index("少し寂しかった")
    if case == 3:
        assert "電話" in reply and "お母さん" in reply and "ほっとした" in reply


@pytest.mark.parametrize("words", [
    "父がいつものように私の仕事のことを聞いてきたからです。",
    "母がいつものように友達の朝ごはんのことを聞いてきたからです。",
    "訂正、母がいつものように私の仕事のことを聞いてきたからです。",
    "妹が転職の話を最後まで聞いてくれたことです。",
])
def test_do_not_take_a_different_person_as_the_caller(words):
    memo, action, _, mood, strength, _ = CASES[3]
    assert not moment.rows(moment.read(fields(memo, action, mood, strength)), [words])
