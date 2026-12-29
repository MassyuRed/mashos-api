"""Distinguish the choice, two feelings, and an intention to try something later."""

import json
import pytest
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb
from cocolon_meaning_experience_engine import purchase_outlook as view
from test_emlis_premium_watashi_map import (
    _mapped_thread,
    _active_application_owner,
    QWEN_9B_NATURAL_ALIAS,
    NaturalReply,
)
from test_emlis_premium_watashi_map import (
    _synthetic_consent as _synthetic_consent,
    choice_sql_source as choice_sql_source,
    sql_source as sql_source,
)

CASES = [
    (
        "うれしいけど、少し不安",
        "予算内だったので、私はミシンを買いました。",
        "趣味",
        {"喜び": "strong", "不安": "weak"},
        [
            "使いこなせるか心配です。",
            "自分で服を作ってみたかったからです。",
            "まずは小さな袋を作りたいです。",
        ],
    ),
    (
        "楽しみ。でも、ちょっと心配。",
        "置く場所があったので、私は電子ピアノを買った。",
        "生活",
        {"不安": "weak", "喜び": "medium"},
        [
            "練習する時間が取れるか心配です。",
            "好きな曲を弾けることです。",
            "休日に少しずつ練習したいです。",
        ],
    ),
    (
        "不安だけど、楽しみ",
        "一眼レフを買った",
        "趣味",
        {"不安": "medium", "喜び": "strong"},
        [
            "うまく撮れるか不安です。",
            "星空を撮ることです。",
            "まずは近くの公園で試したいです。",
        ],
    ),
    (
        "嬉しい。でも、不安もある",
        "予算に収まったので、私はパソコンを買いました。",
        "仕事",
        {"喜び": "medium", "不安": "medium"},
        [
            "設定ができるかどうかです。",
            "家でも編集したかったからです。",
            "説明書を読みたいです。",
        ],
    ),
    (
        "少し心配。でもうれしい",
        "カメラを買いました",
        "学習",
        {"喜び": "medium", "不安": "weak"},
        ["まだよくわかりません。"],
    ),
    (
        "楽しみだけど少し不安",
        "替え糸が店頭受取の対象だったので、私は織り機を買いました。",
        "生活",
        {"喜び": "medium", "不安": "weak"},
        [
            "一人で使えるか心配です。",
            "自分の好きな色で織ることです。",
            "最初は先生と一緒に試したいです。",
        ],
    ),
    (
        "うれしいけどちゃんと使えるか不安",
        "カメラを買った",
        "趣味",
        {"喜び": "medium", "不安": "medium"},
        [
            "前に失敗したからです。",
            "子どもの写真を撮りたかったからです。",
            "休みの日に撮影したいです。",
        ],
    ),
    (
        "うれしいけど、心配",
        "ギターを買った",
        "趣味",
        {"喜び": "strong", "不安": "medium"},
        [
            "続けられるか心配です。",
            "ずっと弾いてみたかったからです。",
            "毎日少しずつ弾きたいです。",
        ],
    ),
    (
        "楽しみだけど少し不安",
        "替え針が店頭受け取りの対象だったので、私はミシンを買いました。",
        "趣味",
        {"喜び": "medium", "不安": "weak"},
        [
            "一人で使えるか心配です。",
            "自分の好きな色の服を縫うことです。",
            "最初は先生と一緒に試したいです。",
        ],
    ),
]


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
@pytest.mark.parametrize("idx", range(len(CASES)))
def test_real_turns(natural_questions, qdb, monkeypatch, tier, idx):
    memo, event, cat, moods, answers = CASES[idx]
    current = dict(
        memo=memo,
        memo_action=event,
        category=[cat],
        emotions=list(moods),
        emotion_details=[dict(type=k, strength=v) for k, v in moods.items()],
    )
    user, key, svc, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    target = min(len(answers), {"free": 0, "plus": 1, "premium": 3}[tier])
    prompts = []
    for i, response in enumerate(answers[:target]):
        if i:
            dto = _continue(svc, user, dto)
        assert not dto["current_observation"]
        assert dto == run(svc.get(user, key))
        prompt = dto["pending_question"]["text"]
        assert prompt.endswith("？") and prompt not in prompts
        if i == 0:
            assert ("きっかけ" if idx == 6 else "気がかり") in prompt
        prompts.append(prompt)
        dto = run(answer(svc, user, dto, response, f"purchase-{i}"))
    assert dto == run(svc.get(user, key))
    assert (
        dto["state"] == "COMPLETED"
        and dto["issued_count"] == target
        and not dto["can_continue"]
    )
    text = dto["current_observation"]["text"]
    assert "とのこと" not in text
    assert "引き受けた" not in text and "嫌われた" not in text
    reading = view.read(current)
    assert all(word in text for word in (reading.tool, reading.worry, reading.joy))
    if not target:
        assert text.count("。") <= 2
        assert text.count("んですね。") <= 1
        assert "勉強でカメラ" not in text and "お仕事でパソコン" not in text
        if idx == 3:
            assert "予算に収まった" in text and "お仕事" in text
        elif idx == 4:
            assert "勉強用に" in text
    elif idx != 4:
        assert answers[0][:4] in text
    if target == 3:
        assert answers[1][:4] in text and answers[2][:4] in text
    elif idx != 4:
        assert answers[2][:4] not in text
    assert "使えたんですね" not in text and "もう自分で" not in text


@pytest.mark.parametrize(
    "other",
    [
        "娘も自分で撮ること",
        "子どもが撮ることです",
        "友人は撮りたい",
        "花子も明日使いたい",
        "私はやっぱり買わずに借りたい",
    ],
)
def test_unattributable_answer(other):
    item = view.parse("うれしいけど、不安", "カメラを買った")
    first = ["うまく撮れるか心配です"]
    assert not view.answers_for(item, first + [other])
    assert not view.answers_for(item, first + ["空の写真を撮ることです", other])


def test_separate_tense_and_subject():
    item = view.parse("うれしいけど、不安", "カメラを買った")
    for hope in ("空の写真を撮ることです", "ずっと夜景を撮りたかったからです"):
        answers = view.answers_for(item, ["うまく撮れるか心配です", hope])
        text = view._compose(item, answers, "趣味", "写真教室でカメラを使ってみた")
        assert text.index("写真教室") < text.index(hope[:3])
        assert "買ったことが空の写真" not in text
    assert not view.parse("うれしいけど、不安", "妹がカメラを買った")
    assert not view.parse("うれしいけど、不安", "カメラを買いたい")
    assert not view.parse(
        "うれしいけど、不安",
        "カメラを買った",
        dict(emotions=["不安"], emotion_details=[dict(type="不安", strength="medium")]),
    )


@pytest.mark.parametrize("tier", ["premium", "plus"])
@pytest.mark.parametrize(
    "pickup,brief",
    [("店頭受取", False), ("店頭受け取り", False), ("店頭受け取り", True)],
)
def test_history_strength_and_map_after_answer(
    choice_sql_source, monkeypatch, tier, pickup, brief
):
    history = "体験教室で織り機を使ってみました。"
    db, owner, current, earlier, later, report, insert, svc, calls, _ = _mapped_thread(
        choice_sql_source,
        monkeypatch,
        history,
        target="織り機",
        positive=f"替え糸が{pickup}の対象だった",
        negative=f"替え糸が{pickup}の対象ではなかった",
    )
    insert(
        current,
        "0 seconds",
        "楽しみだけど少し不安",
        f"替え糸が{pickup}の対象だったので、私は織り機を買いました。",
        "不安",
        "weak",
    )
    assert "code" not in db.query(
        "update public.emotions set emotions=array['喜び','不安'],emotion_details=$2 where id=$1",
        [
            current,
            json.dumps(
                [
                    dict(type="喜び", strength="medium"),
                    dict(type="不安", strength="weak"),
                ]
            ),
        ],
    )
    assert "code" not in db.query(
        "update public.profiles set subscription_tier=$2 where id=$1", [owner, tier]
    )

    async def provider(material):
        calls.append(json.loads(material.material_json))
        return NaturalReply(
            "もう自分で織れたんですね。",
            QWEN_9B_NATURAL_ALIAS,
            material.source_prefix_ref,
        )

    provider.model = QWEN_9B_NATURAL_ALIAS
    svc = _active_application_owner(monkeypatch, provider, "paid", initial_follow=True)
    dto = run(svc.start(owner, current))
    responses = (
        ["一人で使えるか", "自分の好きな色で織る", "最初は先生と一緒に試す"]
        if brief
        else [
            "一人で使えるか心配です。",
            "自分の好きな色で織ることです。",
            "最初は先生と一緒に試したいです。",
        ]
    )
    for i, response in enumerate(responses[: 3 if tier == "premium" else 1]):
        if i:
            dto = _continue(svc, owner, dto)
        assert dto["pending_question"], dto["state"]
        dto = run(answer(svc, owner, dto, response, f"R-{i}"))
    assert dto == run(svc.get(owner, current))

    text = dto["current_observation"]["text"]
    assert "もう自分で織れた" not in text
    assert "替え糸を店頭で受け取れる" in text and "受け取った" not in text
    assert all(
        x in text
        for x in (
            "体験教室",
            "一人で使えるか",
            "替え糸",
            "ひとつ前の記録",
            "今回の不安",
        )
    )
    for detail in ("自分の好きな色", "先生と一緒に", "対象外", "決め手"):
        assert (detail in text) == (tier == "premium")
    assert text.count("を店頭で受け取れる") == 1
    assert text.index("体験教室") < text.index("一人で使えるか") < text.index("今回の不安")
    if tier == "plus":
        assert text.index("今回の不安") < text.index("織る時間")
    if tier == "premium":
        assert text.index("対象外") < text.index("決め手") < text.index("自分の好きな色")
        assert text.index("今回の不安") < text.index("先生と一緒に")
        if brief:
            assert "先生と一緒に試してみよう" in text and "先生と一緒に試した" not in text
        assert "code" not in db.query(
            "update public.emotions set is_secret=true where id=$1", [earlier]
        )
        reopened = run(svc.get(owner, current))
        after = reopened["current_observation"]["text"]
        assert "決め手" not in after and "対象外" not in after
        assert "先生と一緒に" in after and "今回の不安" in after
    assert len(calls) == 1


@pytest.mark.parametrize(
    "detail",
    [
        "週に一度は使いたい",
        "週に2回は練習したい",
        "休日は、試したい",
        "月に３回は弾きたい",
        "毎朝は少しずつ練習したい",
        "休みの日は先生と一緒に試したい",
        "一週間に二日は使いたい",
    ],
)
def test_a_frequency_is_not_a_different_speaker(detail):
    item = view.parse("うれしい。でも、心配", "編み機を買った")
    first = ["続けられるかどうかです。", "家で小物を作りたかったからです。"]
    rows = view.answers_for(item, [*first, detail + "です。"])
    assert rows and len(rows) == 3
    body = view._compose(item, rows, "生活", "")
    assert detail.split("は")[0] + "は" in body
    assert "家で小物を作りたかった" in body and "続けられるか" in body
    for other in (
        "週に一度は妹が使いたい",
        "休日は、先生も使いたい",
        "友人は週に一度は使いたい",
        "休日は花子は練習したい",
        "週末は返品したい",
        "週末は、やっぱり買うのをやめたい",
    ):
        assert not view.answers_for(item, [*first, other])


def test_frequency_in_the_last_answer_survives_reread(
    natural_questions, qdb, monkeypatch
):
    current = dict(
        memo="うれしい。でも、心配。",
        memo_action="編み機を買った",
        category=["生活"],
        emotions=["喜び", "不安"],
        emotion_details=[
            dict(type="喜び", strength="medium"),
            dict(type="不安", strength="medium"),
        ],
    )
    user, key, svc, dto = _start(
        qdb, natural_questions, monkeypatch, "premium", current
    )
    for i, response in enumerate(
        [
            "続けられるかどうかです。",
            "家で小物を作りたかったからです。",
            "週に一度は使いたいです。",
        ]
    ):
        if i:
            dto = _continue(svc, user, dto)
        assert not dto["current_observation"] and dto["pending_question"]
        if i == 2:
            assert "どんなペース" in dto["pending_question"]["text"]
        dto = run(answer(svc, user, dto, response, f"pace-{i}"))
    assert dto == run(svc.get(user, key))
    assert dto["state"] == "COMPLETED" and dto["issued_count"] == 3
    assert all(
        v in dto["current_observation"]["text"]
        for v in ("週に一度は使いたい", "家で小物", "続けられるか", "心配")
    )


@pytest.mark.parametrize("count", [1, 3])
def test_trial_before_purchase_is_distinct_from_plans_for_the_new_recorder(count):
    item = view.parse(
        "楽しみだけど少し不安",
        "交換部品が店頭受取の対象だったので、私は録音機を買いました",
    )
    answers = ["きれいに録音できるか", "自分の歌を録音する", "まずは家で短く録音してみる"]
    rows = view.answers_for(item, answers[:count])
    text = view._compose(item, rows, "生活", "職場で録音機を試した")
    assert "職場で録音機を試して、今回は交換部品を店頭で受け取れるので買った" in text
    assert "きれいに録音できるか" in text and "少しの不安" in text
    assert text.count("んですね。") == 1
    assert ("自分の歌を録音するのが楽しみ" in text) == (count == 3)
    assert ("家で短く録音してみるとき" in text) == (count == 3)
    assert "録音できた" not in text and "録音した" not in text


@pytest.mark.parametrize("setting", ["暗い場所でも", "夜に", "屋外で", "夕方にも", "逆光でも", "曇りの日に"])
@pytest.mark.parametrize("count", [1, 3])
def test_shooting_conditions_do_not_turn_a_wish_into_a_finished_photo(setting, count):
    current = dict(
        memo="楽しみだけど少し不安",
        memo_action="交換レンズが店頭受取の対象だったので、私は一眼レフカメラを買いました。",
        emotions=["喜び", "不安"],
        emotion_details=[dict(type="喜び", strength="medium"), dict(type="不安", strength="weak")],
    )
    item = view.read(current)
    concern = setting + "うまく撮れるか"
    rows = view.answers_for(item, [concern, "夕暮れの街を撮る", "まずは近所の公園で撮ってみる"][:count])
    assert len(rows) == count
    plain = view._compose(item, rows, "生活", "写真教室で一眼レフカメラを試した")
    assert concern in plain and "少しの不安" in plain and "撮れた" not in plain
    assert ("夕暮れの街" in plain) == ("近所の公園" in plain) == (count == 3)
    assert "ひとつ前" not in plain and "対象外" not in plain
    comparison = dict(previous={"不安": "medium"}, current={"喜び": "medium", "不安": "weak"}, same_day=True)
    combined = view.chart(current, plain, comparison, dict(weak=1, medium=2, strong=3))
    assert combined.index(concern) < combined.index("ひとつ前") < combined.rindex("\n\n")
    context = "以前、一眼レフカメラを買わなかったときは、交換レンズが店頭受け取りの対象外でした。"
    with_map = view.with_choice_context(current, combined, context)
    assert with_map.index("写真教室") < with_map.index("対象外") < with_map.index(concern)
    assert not view.with_choice_context(current, combined, context.replace("一眼レフカメラ", "ミシン"))
    assert not view.answers_for(item, ["妹が" + concern])
    assert not view.answers_for(item._replace(tool="編み機"), [concern])


@pytest.mark.parametrize("place", ["家のベランダ", "自宅の庭", "公園", "近所の川沿い", "家のリビング"])
def test_a_place_answer_is_not_the_subject_or_a_finished_photo(place):
    current = dict(
        memo="楽しみだけど少し不安",
        memo_action="交換レンズが店頭受取の対象だったので、私はデジカメを買いました。",
        emotions=["喜び", "不安"],
        emotion_details=[dict(type="喜び", strength="medium"), dict(type="不安", strength="weak")],
    )
    item = view.read(current)
    concern = "逆光でもきれいに撮れるか"
    answers = [concern, "海辺の夕日を撮りたいです。", place + "です。"]
    rows = view.answers_for(item, answers)
    assert len(rows) == 3 and answers[2] == place + "です。"
    text = view._compose(item, rows, "生活", "体験教室でデジカメを試した")
    assert "海辺の夕日を撮るのが楽しみ" in text and concern in text
    assert place in text and place + "で海辺" not in text and "撮れた" not in text
    context = ("以前、デジカメを買わなかったときは、交換レンズが店頭受け取りの対象外でした。"
               "前に買ったときも今回も、店頭で受け取れることが決め手の一つだったんですね。")
    assembled = view.with_choice_context(current, text, context)
    assert assembled.index("体験教室") < assembled.index("対象外") < assembled.index("決め手") < assembled.index(concern)
    assert "受け取った" not in assembled and "以前" not in assembled
    assert view.with_choice_context(current, text, context + "別の条件です。").count(context + "別の条件です。") == 1
    one = view._compose(item, rows[:1], "生活", "体験教室でデジカメを試した")
    assert "逆光でも、思い描いた一枚" in one and "海辺の夕日" not in one and "決め手" not in one
    assert not view.answers_for(item, [concern, "妹が海辺の夕日を撮りたいです。"])
    assert not view.answers_for(item, [concern, "夕日を撮りたくないです。"])
    assert not view.answers_for(item, [concern, "夕日を撮った。"])
    assert not view.answers_for(item, [concern, "公園です。"])
    assert not view.answers_for(item, [concern, answers[1], "友人は公園です。"])
    assert not view.answers_for(item, [concern, answers[1], "公園ではありません。"])
    assert not view.answers_for(item, ["使いこなせるか", "夕日を撮る", "公園です。"])
    assert not view.answers_for(item._replace(tool="ミシン"), answers)
    scene = view.experience(current["memo"], current["memo_action"].rstrip("。"))
    assert view.prompt(scene, rows[:2])[1] == "まずはどんな場所で撮ってみたいですか？"
    answered = view.answers_for(item, [concern, "まずは公園で花を撮りたいです。"])
    assert answered and view.prompt(scene, answered) is None


@pytest.mark.parametrize("tool", ["録音機", "レコーダー", "マイク"])
@pytest.mark.parametrize("ending", ["したいです", "してみたい", "したい。"])
def test_current_recording_wish_keeps_the_concern_the_trial_and_purchase_history_separate(tool, ending):
    current = dict(
        memo="楽しみだけど少し不安", memo_action=f"交換部品が店頭受取の対象だったので、私は{tool}を買いました。",
        emotions=["喜び", "不安"],
        emotion_details=[dict(type="喜び", strength="medium"), dict(type="不安", strength="weak")],
    )
    item = view.read(current)
    scene = view.experience(current["memo"], current["memo_action"].rstrip("。"))
    concern = "きれいに録音できるか"
    answers = [concern, "自分の歌を録音" + ending, "まずは家で短く録音してみる"]
    rows = view.answers_for(item, answers)
    assert len(rows) == 3
    assert view.prompt(scene, rows[:2])[1] == "最初に録音するとき、どんなふうに試してみたいですか？"
    assert not view.prompt(scene, rows)
    assert not view.prompt(scene, view.answers_for(item, [concern, "まずは家で歌を録音したいです"]))
    for other in ("母が歌を録音したいです", "自分の歌を録音した", "歌を録音したくない", "歌を録音したいかも"):
        assert not view.answers_for(item, [concern, other])
    assert not view.answers_for(item._replace(tool="織り機"), answers)
    assert not view.answers_for(item, [concern, answers[1], "妹が家で録音する"])
    plain = view._compose(item, rows, "生活", f"職場で{tool}を試した")
    comparison = dict(previous={"不安": "medium"}, current={"喜び": "medium", "不安": "weak"}, same_day=True)
    chart = view.chart(current, plain, comparison, dict(weak=1, medium=2, strong=3))
    context = (f"以前、{tool}を買わなかったときは、交換部品が店頭受け取りの対象外でした。"
               "前に買ったときも今回も、店頭で受け取れることが決め手の一つだったんですね。")
    text = view.with_choice_context(current, chart, context)
    assert text.index("職場") < text.index("対象外") < text.index("決め手") < text.index("自分の歌")
    assert text.index(concern) < text.index("ひとつ前") < text.index("家で短く")
    assert "録音した" not in text and "受け取った" not in text
    assert "決め手" not in chart and "ひとつ前" not in plain


@pytest.mark.parametrize("tool", ["電子ピアノ", "ギター", "キーボード", "ピアノ", "バイオリン"])
@pytest.mark.parametrize("slot", ["週末に30分ずつ", "毎晩10分", "休日の朝に十五分", "一日５分くらい"])
def test_a_short_answer_about_time_is_a_wish_not_a_completed_practice(tool, slot):
    current = dict(
        memo="楽しみだけど少し不安", memo_action=f"消耗品が店頭受取の対象だったので、私は{tool}を買いました。",
        emotions=["喜び", "不安"],
        emotion_details=[dict(type="喜び", strength="medium"), dict(type="不安", strength="weak")],
    )
    item = view.read(current)
    scene = view.experience(current["memo"], current["memo_action"].rstrip("。"))
    concern = "練習する時間が取れるか"
    wish = "好きな曲を弾いてみたいです。"
    rows = view.answers_for(item, [concern, wish, slot + "です。"])
    assert len(rows) == 3
    assert view.prompt(scene, rows[:2])[1] == f"{tool}の練習には、いつ、どのくらいの時間を取りたいですか？"
    assert not view.prompt(scene, rows)
    assert not view.prompt(scene, view.answers_for(item,[concern, "週末に好きな曲を弾きたいです"]))
    prior = view.answers_for(item, [concern, "好きな曲を弾くことです"])
    assert view.prompt(scene, prior)[1] == "どんなペースで続けていけたらいいと思いますか？"
    plain = view._compose(item, rows, "生活", f"教室で{tool}を試した")
    comparison = dict(previous={"不安": "medium"}, current={"喜び": "medium", "不安": "weak"}, same_day=True)
    chart = view.chart(current, plain, comparison, dict(weak=1, medium=2, strong=3))
    context = (f"以前、{tool}を買わなかったときは、消耗品が店頭受け取りの対象外でした。"
               "前に買ったときも今回も、店頭で受け取れることが決め手の一つだったんですね。")
    text = view.with_choice_context(current, chart, context)
    assert text.index("教室") < text.index("対象外") < text.index("好きな曲")
    assert text.index(concern) < text.index("ひとつ前") < text.index(slot)
    assert "弾いた" not in text and "練習できた" not in text
    assert "決め手" not in chart and "ひとつ前" not in plain
    for other in ("母が好きな曲を弾きたいです", "母は好きな曲を弾きたいです", "好きな曲を弾きました",
                  "好きな曲を弾きたくない", "好きな曲を弾きたいかも"):
        assert not view.answers_for(item, [concern, other])
    assert not view.answers_for(item, [concern, wish, "母が" + slot])
    assert not view.answers_for(item._replace(tool="ミシン"), [concern, wish])


@pytest.mark.parametrize("tool,project", [
    ("ミシン", "自分の服を作る"), ("ギター", "好きな曲を弾く"),
    ("織り機", "好きな色で織る"), ("デジカメ", "景色を撮る"),
])
def test_solo_concern_after_a_trial_belongs_beside_the_comparison(tool, project):
    current = dict(
        memo="楽しみだけど少し不安",
        memo_action=f"消耗品が店頭受取の対象だったので、私は{tool}を買いました。",
        emotions=["喜び", "不安"],
        emotion_details=[dict(type="喜び", strength="medium"), dict(type="不安", strength="weak")],
    )
    item = view.read(current)
    answers = ["一人で使えるか", project, "まず先生と一緒に試す"]
    rows = view.answers_for(item, answers)
    assert len(rows) == 3
    trial = f"体験教室で{tool}を試した"
    text = view._compose(item, rows, "生活", trial)
    assert "決め手" not in text and "対象外" not in text and "一緒に試した" not in text
    comparison = dict(same_day=True, current={"喜び": "medium", "不安": "weak"}, previous={"不安": "medium"})
    chart = view.chart(current, text, comparison, {"weak": 1, "medium": 2})
    assert chart.index("一人で使えるか") < chart.index("今回の不安") < chart.index("先生と一緒に")
    context = (f"以前、{tool}を買わなかったときは、消耗品が店頭受け取りの対象外でした。"
               "前に買ったときも今回も、店頭で受け取れることが決め手の一つだったんですね。")
    for original in (text, chart):
        combined = view.with_choice_context(current, original, context)
        assert combined.index(trial) < combined.index("対象外") < combined.index("決め手") < combined.index(project)
        assert combined.index(project) < combined.index("一人で使えるか") < combined.index("先生と一緒に")
        assert ("今回の不安" in combined) == (original == chart)
        assert combined.count("店頭で受け取れる") == 1
    assert not view.with_choice_context(current, chart, context.replace(tool, "オーブン"))
