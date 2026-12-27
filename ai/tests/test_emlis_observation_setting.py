"""A category supplies a setting. Only the writer can tell us what happened."""

from dataclasses import replace

import pytest
from cocolon_meaning_experience_engine.emlis_question import standalone_feeling_match
from cocolon_meaning_experience_engine.observation_setting import (
    receive_difficulty_answer,
)
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414
from test_emlis_question_wording import bind, choose

REVIEWS = [
    (
        "原稿を仕上げたいのに、なかなか取りかかれない。",
        "さっき、資料を見直しました。",
        ["仕事"],
        "不安",
        "strong",
        ("書き出しが気になります。", "一行だけ書きたいです。", "わかりやすさです。"),
    ),
    (
        "原稿を仕上げたいのに、なかなか取りかかれない。",
        "さっき、資料を見直しました。",
        ["趣味"],
        "不安",
        "strong",
        ("書き出しが気になります。", "一行だけ書きたいです。", "自分のペースです。"),
    ),
    (
        "資料をまとめたいけど、まだ手をつけられない。",
        "ノートを読み返しました。",
        ["学習"],
        "悲しみ",
        "medium",
        ("構成が気になります。", "見出しを書きたいです。", "読みやすさです。"),
    ),
    (
        "資料をまとめたいけど、まだ手をつけられない。",
        "ノートを読み返しました。",
        ["仕事", "学習"],
        "悲しみ",
        "medium",
        ("構成が気になります。", "見出しを書きたいです。", "読みやすさです。"),
    ),
    (
        "今返事をするか明日にするか悩んでいます。",
        "返事の下書きを見直しました。",
        ["仕事"],
        "不安",
        "weak",
        ("文面が気になります。", "丁寧に返事をしたいです。", "正確さです。"),
    ),
    (
        "今返事をするか明日にするか悩んでいます。",
        "返事の下書きを見直しました。",
        ["恋愛"],
        "不安",
        "weak",
        ("文面が気になります。", "丁寧に返事をしたいです。", "相手の気持ちです。"),
    ),
]

DIFFICULTY = [
    (
        ["仕事"],
        "お仕事",
        "準備した資料を会議で使ってもらえませんでした。",
        "会議で使ってもらえ",
        "資料",
    ),
    (
        ["学習"],
        "勉強",
        "何度解いても答えが合いませんでした。",
        "何度解いても",
        "答えが合わ",
    ),
    (
        ["趣味"],
        "趣味",
        "何度練習しても曲の最後まで弾けませんでした。",
        "何度練習しても",
        "最後まで弾け",
    ),
    (
        ["人間関係"],
        "人との関わり",
        "友人と話がかみ合いませんでした。",
        "友人",
        "話がかみ合",
    ),
    (
        ["趣味", "仕事"],
        "",
        "予定が重なって休めませんでした。",
        "予定が重なって",
        "休めなかった",
    ),
    (["健康"], "健康", "検査の結果を待っていました。", "検査の結果", "待つ時間"),
]


@pytest.mark.parametrize("case", DIFFICULTY)
@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_source_then_answer(monkeypatch, natural_questions, qdb, case, tier):
    labels, context, response, detail, result = case
    health = labels == ["健康"]
    user, key = _input(
        natural_questions,
        qdb,
        tier,
        "今日はきつかった。",
        "",
        labels,
        "不安" if health else "悲しみ",
        "medium" if health else "strong",
    )
    calls = []
    service = _replay(monkeypatch, "上司に頼まれて残業したんですね。", calls)
    dto = run(service.start(user, key))
    if tier != "free":
        assert not dto["current_observation"] and not calls
        assert dto == run(service.get(user, key))
        prompt = dto["pending_question"]["text"]
        assert prompt.endswith("どんなことがきつかったですか？") and context in prompt
        if not context:
            assert "仕事" not in prompt and "趣味" not in prompt
        else:
            assert prompt.startswith("今日は、")
        dto = run(answer(service, user, dto, response, "first"))
    assert dto["state"] == "COMPLETED" and not dto["can_continue"] and len(calls) == 1
    assert dto["issued_count"] == int(tier != "free") and dto == run(
        service.get(user, key)
    )
    visible = dto["current_observation"]["text"]
    assert "きつ" in visible and ("不安" if health else "とても悲し") in visible
    assert all(x not in visible for x in ("上司", "残業", "中程度", "気持ちも", "？"))
    if not context:
        assert "仕事" not in visible and "趣味" not in visible
    if tier == "free":
        assert context in visible and detail not in visible and visible.count("。") <= 2
    else:
        assert dto["answer_assessment"] == "RESOLVED"
        assert detail in visible and result in visible


@pytest.mark.parametrize(
    "memo", ["つらかった。", "今日はきつかった。", "しんどいです。", "嬉しかったです。"]
)
def test_old_question_remains_bound_without_swapping_the_setting(memo):
    thread, plan, question = choose(memo, categories=["仕事"])
    assert "お仕事で" in question.prompt_private
    bind(thread, plan, question)
    if "きつ" not in memo:
        bind(
            thread,
            plan,
            replace(
                question, prompt_private=question.prompt_private.split("お仕事で")[1]
            ),
        )
    with pytest.raises(ValueError, match="noncanonical"):
        bind(
            thread,
            plan,
            replace(
                question,
                prompt_private=question.prompt_private.replace("お仕事", "趣味"),
            ),
        )


@pytest.mark.parametrize(
    "message,action",
    [
        ("靴がきつかった。", ""),
        ("「きつかった」と友人が言った。", ""),
        ("きつかった。", "買い物をした。"),
        ("山道がきついかもしれない。", ""),
        ("きつくなかったです。", ""),
        ("今日はきつかったらしい。", ""),
    ],
)
def test_not_a_bare_unexplained_reaction(message, action):
    assert standalone_feeling_match(message, action) is None


@pytest.mark.parametrize(
    "answer_text",
    [
        "友人が「準備した資料を使ってもらえませんでした」と言った。",
        "休めなかったのは友人です。",
        "発表資料を使ってもらえなかったらどうしよう。",
        "予定が重なって休めませんでした。というのは訂正です。",
        "何度解いても答えが合いませんでしたと聞きました。",
        "やっぱり検査の結果を待ったのではありません。",
    ],
)
def test_not_an_answered_outcome(answer_text):
    current = {"memo": "きつかった。", "memo_action": "", "emotions": ["悲しみ"]}
    assert (
        receive_difficulty_answer(current, answer_text, "とても", resolved=True) is None
    )


@pytest.mark.parametrize("case", REVIEWS)
@pytest.mark.parametrize("tier,limit", [("free", 0), ("plus", 1), ("premium", 3)])
def test_reception_uses_only_issued_answers(
    natural_questions, qdb, monkeypatch, case, tier, limit
):
    memo, action, categories, mood, strength, responses = case
    user, key = _input(
        natural_questions, qdb, tier, memo, action, categories, mood, strength
    )
    calls = []
    owner = _replay(monkeypatch, "すべて済ませましたね。", calls)
    dto = run(owner.start(user, key))
    prompts = []
    for index, response in enumerate(responses[:limit]):
        if index:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert (
            not calls
            and not dto["current_observation"]
            and dto == run(owner.get(user, key))
        )
        prompt = dto["pending_question"]["text"]
        assert prompt not in prompts and prompt.count("？") == 1
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, response, f"answer-{index}"))
    assert dto["state"] == "COMPLETED" and not dto["can_continue"] and len(calls) == 1
    assert dto["issued_count"] == limit and dto == run(owner.get(user, key))
    visible = dto["current_observation"]["text"]
    assert all(
        x not in visible for x in ("すべて済ませ", "送信した", "書き終わった", "？")
    )
    assert ("不安" if mood == "不安" else "悲し") in visible
    assert action.split("を")[0].split("、")[-1] in visible
    if len(categories) > 1:
        assert not any(x in visible for x in ("仕事", "勉強", "学習"))
    else:
        assert {"学習": "勉強"}.get(categories[0], categories[0]) in visible
    for index, response in enumerate(responses[:limit]):
        marker = response.split("が気に")[0].removesuffix("です。")
        assert marker.replace("自分のペース", "ご自身のペース") in visible
    if limit == 0:
        assert visible.count("。") <= 2


@pytest.mark.parametrize(
    "message, accepted",
    [
        ("用事が続いて眠れなかった", True),
        ("予定が重なって休めませんでした", True),
        ("締め切りが重なって休めなかった", True),
        ("友達が予定が重なって休めなかった", False),
        ("予定が重なって休めなかったらどうしよう", False),
        ("予定が重なって休めなかったと聞いた", False),
        ("予定が重なって休めなかったわけではない", False),
        ("「予定が重なって休めなかった」", False),
        ("予定が重なって休めないかもしれない", False),
        ("予定が重なって休めた", False),
    ],
)
def test_a_past_limit_requires_the_complete_authored_clause(message, accepted):
    from cocolon_meaning_experience_engine.observation_setting import is_rest_constraint

    assert is_rest_constraint(message) is accepted
