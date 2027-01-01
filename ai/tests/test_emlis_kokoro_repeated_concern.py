"""A graph point must be the same dated concern the initial writer saw."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from cocolon_meaning_experience_engine import kokoro_history

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION,
)
import kokoro_weather_service as chart
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case, qdb
from test_emlis_q2_application import run


# Captured on synthetic P1. A juxtaposed action is not an explanation.
_CAPTURED = ("仕事の発表を控えて、会場に到着したのですね。\n"
             "資料を仕上げた昨日の時点での不安から、今日、実際にその場所に身を置くことで、"
             "より強い不安を感じていることが伝わってきます。")


@pytest.mark.parametrize("tier,actions", [
    ("free", False), ("plus", False), ("premium", False), ("plus", True), ("premium", True),
])
def test_comparison_follows_the_same_record_and_disappears_when_hidden(natural_case, qdb, monkeypatch, tier, actions):
    user, current_id, _, calls = natural_case
    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    earlier_id = insert_past(qdb, user, "明日の発表でうまく話せるか不安です。")
    current = (datetime.now(chart.JST) - timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    # Both instants are the same UTC date, but different days on the chart.
    rows = []
    for key, day, when, strength in ((current_id, "今日", current, "strong"),
                                     (earlier_id, "明日", current - timedelta(minutes=10), "weak")):
        details = [dict(type="不安", strength=strength)]
        memo = f"{day}の発表でうまく話せるか不安です。"
        action = ""
        if actions:
            memo = memo.replace("です。", "。")
            action = "会場に着いた。" if key == current_id else "発表の資料を仕上げた。"
        assert "code" not in qdb.query(
            "update public.emotions set memo=$2,created_at=$3,emotions=array['不安'],"
            "emotion_details=$4,memo_action=$5 where id=$1",
            [key, memo, when.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), json.dumps(details), action])
        rows.append(dict(id=key, created_at=when.isoformat(), user_id=user, emotions=["不安"],
                         emotion_details=details, is_secret=False))

    async def fetch(owner, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert owner == user and end == current and current_id == rows[0]["id"]
        assert record_id in (None, earlier_id)
        return [row for row in rows if not row["is_secret"]]

    base = ("会場に着いたのですね。今日の発表でうまく話せるか、とても不安なのですね。" if actions
            else "今日の発表でうまく話せるか、不安なのですね。")

    async def provider(material):
        calls.append(material)
        return NaturalReply(_CAPTURED if actions else base, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    monkeypatch.setattr(chart, "_fetch_live_weather_rows", fetch)
    owner = _active_application_owner(monkeypatch, provider, "paid")
    map_line = "前には、少人数で練習できる場所を選ばれましたね。"

    async def saved_map(owner, original, *, binding=None):
        assert tier == "premium" and owner == user and original["id"] == current_id
        return binding or {"text": map_line, "binding": {"report_id": "map"}}

    owner.watashi_map_source = saved_map
    result = run(owner.start(user, current_id))
    assert result["state"] == "COMPLETED", result
    text = result["current_observation"]["text"]
    if tier == "free":
        assert text == base and not calls[0].eius_record_ids
        return
    suffix = "\n\n" + map_line if tier == "premium" else ""
    if actions:
        assert text == ("会場に着いたのですね。今日の発表でうまく話せるか、"
                        "前日の記録にもあった不安が、今回はいっそう強く伝わってきます。" + suffix)
        assert "身を置くことで" not in str(result) and "資料を仕上げた" not in text
    else:
        assert text == ("今日の発表でうまく話せるか、前日の記録でも気にかけていらっしゃいましたね。"
                        "今回はそのときよりも強い不安が伝わってきます。" + suffix)
    assert calls[0].eius_record_ids == (earlier_id,)
    assert "kokoro" not in calls[0].writer_material_json and earlier_id not in calls[0].writer_material_json
    snapshot = run(owner.store.read(user, input_id=current_id))
    saved, = [e["payload"] for e in snapshot["events"] if e["kind"] == "OBSERVATION"]
    assert saved["text"] == saved["artifact"]["text"] == base
    assert saved["kokoro_comparison"]["source_id"] == earlier_id
    assert saved["kokoro_reply"] + suffix == text
    assert earlier_id not in json.dumps(result)
    assert run(owner.get(user, current_id)) == result
    rows[1]["emotion_details"][0]["strength"] = "medium"
    assert run(owner.get(user, current_id))["current_observation"]["text"] == base + suffix
    rows[1]["emotion_details"][0]["strength"] = "weak"
    assert run(owner.get(user, current_id)) == result
    rows[1]["is_secret"] = True
    assert run(owner.get(user, current_id))["current_observation"]["text"] == base + suffix
    # The writer history is separately revocable. Losing it invalidates the
    # saved observation, even if a graph reader were to return a stale row.
    rows[1]["is_secret"] = False
    assert "code" not in qdb.query("delete from public.emotions where id=$1", [earlier_id])
    removed = run(owner.get(user, current_id))
    assert removed["current_observation"] is None
    assert not any(event["kind"] == "OBSERVATION" for event in removed["timeline"])
    assert len(calls) == 1


def _pair(current, past, *, today="medium", prior="medium", same_day=False, change=None):
    def view(memo, strength, timestamp, scope):
        meta = dict(created_at=timestamp, category=["仕事"], emotions=["不安"],
                    emotion_details=[dict(type="不安", strength=strength)])
        field = dict(source_role="ORIGINAL_INPUT", field_path="memo", text=memo)
        return dict(meta, memo=memo), dict(scope=scope, metadata=meta, active_state="RESOLVED", active_fields=[field])

    now, first = view(current, today, "2026-12-26T07:00:00+09:00", "CURRENT_INPUT")
    previous, second = view(past, prior, "2026-12-26T06:00:00+09:00" if same_day else "2026-12-25T11:00:00+09:00",
                            "PAST_RECORD")
    older = dict(original=previous, input_id="prior", answers=[])
    source = dict(current=now, past_user_records=[older])
    writer = dict(source_context_version=SOURCE_CONTEXT_VERSION, records=[first, second])
    comparison = dict(source_id="prior", same_day=same_day, previous={"不安": prior}, current={"不安": today})
    if change:
        change(source, writer, comparison)
    material = NaturalReplyInput("test", json.dumps(source), writer_material_json=json.dumps(writer),
                                 eius_record_ids=("prior",))
    return comparison, material, NaturalReply("今回は不安なのですね。", QWEN_9B_NATURAL_ALIAS, "test")


def test_same_day_and_next_day_are_calendar_relations_not_durations():
    evidence = {"source_id": "prior"}
    pair = _pair("明日の面接が心配です。", "明日の面接が心配。", same_day=True)
    assert kokoro_history.dated_concern(evidence, *pair)["selection_reply"] == (
        "明日の面接が、同じ日の前の記録と同じように、今回も心配なのですね。")
    pair = _pair("明日の演奏会で一人で弾けるか、少し心配です。", "明後日の演奏会で、一人で弾けるかとても不安。",
                 today="weak", prior="strong")
    text = kokoro_history.dated_concern(evidence, *pair)["selection_reply"]
    assert "明日の演奏会で一人で弾けるか" in text and "前日の記録" in text and "今回も心配" in text
    assert not any(word in text for word in ("安心", "解消", "準備", "からです", "ずっと"))


@pytest.mark.parametrize("old", ["明日の面接で答えられるか心配。", "明日の試験に間に合うか不安。",
                                 "今日の面接に間に合うか不安。"])
def test_similar_words_do_not_connect_different_subjects_dates_or_questions(old):
    pair = _pair("今日の面接に間に合うか不安。", old)
    assert kokoro_history.dated_concern({"source_id": "prior"}, *pair) is None


@pytest.mark.parametrize("change", [
    lambda s, w, c: c.update(source_id="another"),
    lambda s, w, c: c.update(previous_day_id="extra"),
    lambda s, w, c: c.update(previous={"不安": "weak"}),
    lambda s, w, c: w["records"][1].update(active_state="PENDING"),
    lambda s, w, c: w["records"][1]["active_fields"][0].update(text="別の原文"),
    lambda s, w, c: s["past_user_records"][0].update(interpretation_corrections=["訂正"]),
    lambda s, w, c: s["past_user_records"][0].update(answers=["回答"]),
    lambda s, w, c: s.update(user_frame_feedback=["修正"]),
    lambda s, w, c: s["current"].update(memo_action="友人に相談した。"),
])
def test_leave_the_separate_chart_reading_untouched_without_exact_permission(change):
    pair = _pair("今日の試験が心配です。", "明日の試験が不安です。", change=change)
    evidence = {"source_id": "prior"}
    assert kokoro_history.dated_concern(evidence, *pair) is evidence


@pytest.mark.parametrize("old", ["妹は明日の試験が心配です。", "「明日の試験が心配」と聞いた。", "明日の試験が心配ではない。",
                                 "明日の試験がとても心配です。", "明日の試験が心配なので、勉強した。"])
def test_do_not_interpret_a_quote_qualification_or_conflicting_degree_as_the_writers_concern(old):
    pair = _pair("今日の試験が心配です。", old)
    evidence = {"source_id": "prior"}
    assert kokoro_history.dated_concern(evidence, *pair) is evidence


def test_reject_changed_binding_or_new_explanation():
    chart_value, material, candidate = _pair("今日の面接が心配です。", "明日の面接が心配です。")
    evidence = {"source_id": "prior"}
    assert kokoro_history.dated_concern(evidence, chart_value, material, replace(candidate, source_prefix_ref="old")) is None
    explained = replace(material, eius_context_json="補足")
    assert kokoro_history.dated_concern(evidence, chart_value, explained, candidate) is evidence
