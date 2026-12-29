"""A contrast may be anchored in an action instead of a clock time."""

import json
import pytest

from cocolon_meaning_experience_engine import feeling_sequence as timing
from test_emlis_receiving_news import _continue, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions
from test_emlis_receiving_news import qdb as qdb
from test_emlis_natural_reply_application import insert_past


def _record(
    memo="説明を聞いているうちは不安だった。でも、実際にやってみると楽しかった",
    category="仕事",
):
    return dict(
        memo=memo,
        memo_action="パン作りの体験会に参加した。",
        category=[category],
        emotions=["喜び", "不安"],
        emotion_details=[
            dict(type="喜び", strength="strong"),
            dict(type="不安", strength="weak"),
        ],
    )


@pytest.mark.parametrize("tier,count", [("free", 0), ("plus", 1), ("premium", 3)])
def test_the_answer_can_explain_trying_without_explaining_the_earlier_concern(
    qdb, natural_questions, monkeypatch, tier, count
):
    current = _record()
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    turns = ("初めてパンを焼けた", "一人でできるか", "次は一人で焼きたい")
    for i, response in enumerate(turns[:count]):
        if i:
            assert dto["can_continue"]
            dto = _continue(owner, user, dto)
        assert not dto["current_observation"] and run(owner.get(user, key)) == dto
        prompt = dto["pending_question"]["text"]
        assert ("楽しかった", "説明を聞いていた", "どんなふうにパンを焼いて")[
            i
        ] in prompt
        assert prompt.endswith("？")
        dto = run(answer(owner, user, dto, response, f"trial-{i}"))
    assert dto == run(owner.get(user, key))
    assert dto["issued_count"] == count and dto["state"] == "COMPLETED"
    assert not dto["can_continue"]
    body = dto["current_observation"]["text"]
    assert (
        body.index("お仕事で") < body.index("少し不安") < body.index("とても楽しかった")
    )
    assert all(
        word not in body
        for word in ("嫌われ", "乗り越え", "不安が消え", "一人で焼けた", "？")
    )
    if count:
        assert body.index("不安") < body.index("初めてパン") < body.index("楽しかった")
    else:
        assert "パンを焼" not in body and body.count("。") <= 2
    if count == 3:
        assert (
            body.index("一人でできるか")
            < body.index("少し不安")
            < body.index("次は一人で焼きたい")
        )
    else:
        assert "一人で" not in body


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_same_activity_different_outcome_is_scoped_to_its_own_record(
    qdb, natural_questions, monkeypatch, tier
):
    current = _record()

    def plus_past(**kw):
        result = natural_questions(**kw)
        old = insert_past(
            qdb, result[0], "不安だったけど、実際にやってみたらほっとした"
        )
        qdb.query(
            "update public.emotions set memo_action=$2, emotions=$3, emotion_details=$4, category=$5 where id=$1",
            [
                old,
                current["memo_action"],
                ["平穏", "不安"],
                json.dumps(
                    [
                        dict(type="平穏", strength="medium"),
                        dict(type="不安", strength="strong"),
                    ]
                ),
                current["category"],
            ],
        )
        return result

    user, key, owner, dto = _start(qdb, plus_past, monkeypatch, tier, current)
    for i, response in enumerate(
        ("同僚とパンを焼けた", "時間が足りるか", "次は自分で生地をこねたい")[
            : {"free": 0, "plus": 1, "premium": 3}[tier]
        ]
    ):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f"earlier-{i}"))
    assert dto == run(owner.get(user, key))
    body = dto["current_observation"]["text"]
    assert body.count("パン作りの体験会") == 1
    if tier == "free":
        assert "ほっと" not in body and "同僚" not in body
    else:
        assert (
            body.index("ほっとした")
            < body.index("今回は")
            < body.index("同僚とパン")
            < body.index("とても楽しかった")
        )


def test_do_not_compare_activities_across_categories_or_actions():
    current = _record()
    old = dict(
        _record("不安だったけど、実際にやってみたらほっとした"),
        emotions=["平穏"],
        emotion_details=[dict(type="平穏", strength="medium")],
    )
    source = {"current": current, "past_user_records": [{"original": old}]}
    body = timing.receive(source, "")
    assert (
        body.index("ほっとした") < body.index("今回は") < body.index("とても楽しかった")
    )
    old["category"] = ["趣味"]
    assert timing.receive(source, "") is None
    old.update(category=["仕事"], memo_action="陶芸の体験会に参加した。")
    assert timing.receive(source, "") is None


@pytest.mark.parametrize(
    "memo",
    [
        "妹が緊張してたけど、歌い始めたらうれしくなった",
        "緊張してたけど、娘が歌い始めたらうれしくなった",
        "緊張してたけど、歌い始めたらうれしくなると思う",
        "緊張してたけど、歌い始めたら楽しかったそうだ",
        "緊張してたけど、歌い始めたら楽しくなかった",
        "緊張してた。歌い始めたらうれしかった",
        "不安だったけど、実際にやってみたら少し楽しかった",
        "説明を聞いているうちは緊張してた。でも、やってみたらうれしい",
        "『緊張してたけど、やってみたら楽しかった』",
    ],
)
def test_unconfirmed_activity_stays_open(memo):
    fields = _record(memo)
    assert timing.read(fields) is None
    assert timing.receive({"current": fields}, "") is None


@pytest.mark.parametrize(
    "reply",
    [
        "娘が一人で説明できたから",
        "弟が同僚とパンを焼けた",
        "彼女がみんなと踊れたんです",
        "友達が自分で問題を解けた",
    ],
)
def test_do_not_take_someone_elses_speech_as_the_writers_action(reply):
    current = _record()
    scene = timing.experience(current["memo"], current["memo_action"].rstrip("。"))
    assert timing.rows(scene, [reply]) is None


@pytest.mark.parametrize(
    "point,memo,first,second,wish",
    [
        (
            "踊り",
            "緊張してたけど、踊り始めたら楽しくなった",
            "みんなと踊れた",
            "ついていけるか",
            "次は違う曲で踊りたい",
        ),
        (
            "歌い",
            "緊張してたけど、歌い始めたら嬉しくなった",
            "仲間と歌えた",
            "声が出るか",
            "また仲間と歌いたい",
        ),
        (
            "話し",
            "緊張してたけど、話し始めたら楽しかった",
            "先生と中国語で話せた",
            "発音が通じるか",
            "今度は自分から質問したい",
        ),
    ],
)
def test_a_first_reaction_need_not_have_a_named_time(point, memo, first, second, wish):
    current = dict(_record(memo), memo_action="練習会に参加した")
    scene = timing.experience(memo, current["memo_action"])
    assert point + "始めて" in scene.prompt
    seq = timing.read(current)
    evidence = timing.rows(scene, [first, second, wish])
    assert timing.prompt(scene, timing.rows(scene, ["まだ分からない"])) is None
    assert "緊張" in timing.prompt(scene, evidence[:1])[1]
    assert timing.prompt(scene, evidence) is None
    body = timing._compose(seq, evidence)
    assert "前半" not in body and "最初は" not in body
    assert body.index(second) < body.index(point + "始め")
    assert first in body


def test_only_the_attendance_clause_can_change_voice():
    source = {"current": _record()}
    body = timing.receive(source, "")
    polite = body.replace("参加した", "参加された")
    assert timing.receive(source, polite) == polite
    assert (
        timing.receive(source, polite.replace("楽しかった", "楽しかったそうです"))
        == body
    )
    assert timing.receive(source, polite.replace("少し", "とても")) == body
    assert timing.receive(source, polite.replace("お仕事", "趣味")) == body
    source["current"]["memo"] = "緊張していたけど、実際にやってみたら楽しかった"
    body = timing.receive(source, "")
    assert (
        "Emlisも" in body
        and timing.receive(source, body.replace("Emlisも", "Emlis も")) == body
    )


@pytest.mark.parametrize("tier,count", [("plus", 1), ("premium", 3)])
def test_single_contrast_with_explicit_change_asks_about_the_change(
    qdb, natural_questions, monkeypatch, tier, count
):
    current = dict(
        _record(
            "不安だったけど、実際にやってみたらうれしかった。数学の勉強会に参加した。",
            "学習",
        ),
        memo_action="",
        emotion_details=[
            dict(type="喜び", strength="medium"),
            dict(type="不安", strength="weak"),
        ],
    )
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    for i, response in enumerate(
        ("自分で問題を解けた", "内容についていけるか", "次は難しい問題も解きたい")[
            :count
        ]
    ):
        if i:
            dto = _continue(owner, user, dto)
        assert ("うれしかった", "不安に感じていた", "次はどんな問題")[i] in dto[
            "pending_question"
        ]["text"]
        dto = run(answer(owner, user, dto, response, f"change-{i}"))
    assert dto == run(owner.get(user, key))
    body = dto["current_observation"]["text"]
    assert (
        body.index("少し不安") < body.index("自分で問題") < body.index("うれしかった")
    )
    assert ("内容についていけるか" in body) == ("難しい問題" in body) == (count == 3)
