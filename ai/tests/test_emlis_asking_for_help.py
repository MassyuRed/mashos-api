"""Relief can coexist with a concern about someone else's workload."""

import json
from datetime import UTC, datetime, timedelta

import kokoro_weather_service as kokoro
import pytest
from cocolon_meaning_experience_engine import asking_for_help as help_request
from test_emlis_kokoro_first_response import record
from test_emlis_natural_reply_application import insert_past
from test_emlis_receiving_news import _continue, _input, _replay, _start, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414 - pytest fixture
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414 - pytest fixture

_REPLIES = (
    "同僚も締め切りが近い",
    "一人では間に合わないと思った",
    "無理なら断ってほしい",
)


def _record(**kw):
    fields = {
        "memo": "頼めてほっとしたけど、負担をかけていないか心配",
        "memo_action": "同僚に資料の確認を頼んだ。",
        "category": ["仕事"],
        "emotions": ["平穏", "不安"],
        "emotion_details": [
            {"type": "平穏", "strength": "medium"},
            {"type": "不安", "strength": "strong"},
        ],
    }
    return dict(fields, **kw)


@pytest.mark.parametrize("tier,count", [("free", 0), ("plus", 1), ("premium", 3)])
def test_distinguish_the_other_persons_deadline_from_the_writers_reason(
    qdb, natural_questions, monkeypatch, tier, count
):
    def add_past(**kw):
        result = natural_questions(**kw)
        insert_past(qdb, result[0], "同僚に資料の確認を頼むか迷った。")
        return result

    user, key, owner, dto = _start(qdb, add_past, monkeypatch, tier, _record())
    for i, reply in enumerate(_REPLIES[:count]):
        if i:
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not dto["current_observation"]
        prompt = dto["pending_question"]["text"]
        assert ("負担が気になった", "お願いする前", "伝えたいこと")[
            i
        ] in prompt and prompt.endswith("？")
        dto = run(answer(owner, user, dto, reply, f"request-{i}"))
    assert (
        dto == run(owner.get(user, key))
        and dto["state"] == "COMPLETED"
        and dto["issued_count"] == count
    )
    body = dto["current_observation"]["text"]
    assert body.index("資料の確認") < body.index("ほっと") < body.index("とても心配")
    assert all(
        x not in body for x in ("嫌われた", "引き受け", "負担をかけた", "？", "責任感")
    )
    if count:
        assert (
            body.index("迷って")
            < body.index("今回は")
            < body.index("締め切り")
            < body.index("負担を")
        )
    else:
        assert "迷って" not in body and "締め切り" not in body and len(body) <= 70
    assert (
        ("間に合わないと思った" in body)
        == ("無理なら断ってほしい" in body)
        == (count == 3)
    )


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_the_chart_comparison_is_separate_from_the_reason_for_asking(
    qdb, natural_questions, monkeypatch, tier
):
    current = _record()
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
    now = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    qdb.query(
        "update public.emotions set emotions=$2,emotion_details=$3,created_at=$4 where id=$1",
        [
            key,
            current["emotions"],
            json.dumps(current["emotion_details"]),
            now.astimezone(UTC).replace(tzinfo=None).isoformat(),
        ],
    )
    today = dict(record(user, now, {"平穏": "medium", "不安": "strong"}), id=key)
    before = record(user, now - timedelta(hours=2), {"平穏": "strong", "不安": "weak"})

    async def fetch(uid, start, end, clock, **kwargs):
        return [r for r in (today, before) if not r["is_secret"]]

    monkeypatch.setattr(kokoro, "_fetch_live_weather_rows", fetch)
    owner = _replay(monkeypatch, "責任感の強い人ですね。", [])
    owner.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    dto = run(owner.start(user, key))
    for i, reply in enumerate(_REPLIES[: (1 if tier == "plus" else 3)]):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, reply, f"request-{i}"))
    assert dto == run(owner.get(user, key))
    body, change = dto["current_observation"]["text"].split("\n\n")
    assert "締め切り" in body and "不安が強く" in change and "穏やかな気持ち" in change
    before["is_secret"] = True
    assert run(owner.get(user, key))["current_observation"]["text"] == body


def test_do_not_invent_acceptance_or_switch_people_and_settings():
    action = "先輩に相談した。"
    current = _record(
        memo="ほっとしたけど、負担になってないか心配。", memo_action=action
    )
    previous = _record(memo="先輩に相談するか迷った", memo_action="")
    source = {"current": current, "past_user_records": [{"original": previous}]}
    assert "以前は先輩に相談するか迷って" in help_request.receive(source, None)
    previous["category"] = ["学習"]
    assert help_request.receive(source, None) is None
    source.pop("past_user_records")
    draft = "先輩が引き受けてくれたのですね。"
    assert "お仕事" in help_request.receive(source, draft)
    current["category"] = ["学習"]
    body = help_request.receive(source, draft)
    assert "勉強" in body and "お仕事" not in body and "引き受け" not in body
    scene = help_request.experience(*help_request._parts_for(current))
    assert help_request.rows(scene, ["同僚も忙しい"]) is None
    assert help_request.rows(scene, ["先輩は忙しくなかった"]) is None
    assert (
        help_request.prompt(scene, help_request.rows(scene, ["まだ分からない"])) is None
    )
    assert help_request.receive(dict(source, prior_answers=["x"]), draft) is None
    assert (
        help_request.receive(dict(source, interpretation_corrections=["x"]), draft)
        is None
    )
    assert (
        help_request.receive(dict(source, watashi_map_reception=["x"]), draft) is None
    )


@pytest.mark.parametrize(
    "change",
    [
        {"memo": "頼めて少しほっとしたけど、負担をかけていないか心配"},
        {"memo": "頼めてほっとしたけど、友人に負担をかけていないか心配"},
        {"memo": "手伝ってもらえてほっとしたけど、負担になってないか心配"},
        {"memo_action": "同僚に資料の確認を頼めなかった"},
        {"memo_action": "同僚に資料の確認を頼まれた"},
        {"memo_action": "友達が同僚に資料の確認を頼んだ"},
        {"memo": "頼めてほっとしたけど、負担になっていないか心配なのは私ではない"},
    ],
)
def test_do_not_make_a_claim_from_an_unmatched_role_or_contradicted_feeling(change):
    assert help_request.read(_record(**change)) is None


def test_the_friend_helped_but_fatigue_does_not_prove_the_writer_caused_it(
    natural_questions, qdb, monkeypatch
):
    current = _record(
        memo="手伝ってもらえてほっとした。でも、無理をさせてないか心配。",
        memo_action="友人に引っ越しを手伝ってもらった。",
        category=["人間関係"],
    )
    user, key, owner, dto = _start(
        qdb, natural_questions, monkeypatch, "premium", current
    )
    for i, reply in enumerate(
        ("友人は疲れていた", "一人では運べなかった", "今度は私が手伝いたい")
    ):
        if i:
            dto = _continue(owner, user, dto)
        prompt = dto["pending_question"]["text"]
        assert ("無理をさせていないか", "手伝ってもらう前", "今、")[i] in prompt
        dto = run(answer(owner, user, dto, reply, f"friend-{i}"))
    assert dto == run(owner.get(user, key)) and dto["state"] == "COMPLETED"
    body = dto["current_observation"]["text"]
    assert (
        body.index("一人では運べなかった")
        < body.index("ほっと")
        < body.index("疲れていたご友人")
        < body.index("今度はご自身")
    )
    assert "無理をさせていないか" in body and "疲れさせ" not in body
    assert "今度はご自身が手伝いたい" in body and "とても心配" in body
