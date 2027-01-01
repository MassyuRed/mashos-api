"""Chart strength belongs to the selection. Each reason belongs to its own entry."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import pytest

from cocolon_meaning_experience_engine.kokoro_history import shared_joy_comparison
from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION,
)
import kokoro_weather_service as chart
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case, qdb
from test_emlis_q2_application import run


_CURRENT = ("昨日、写真の並べ方で美紀さんと意見が分かれた。今日は展示室で声をかけるのを少しためらった。"
            "いつもどおり二人で写真を見て、同じ一枚で笑えたことが嬉しかった。")
_PRIOR = ("写真の並べ方を考えていたら、前に出した自分の作品が展示室の入口に飾られた。"
          "自分の写真を見てもらえたことが嬉しかった。")
_TODAY = ("今日は展示室で声をかけるのを少しためらったあと、いつもどおり二人で写真を見て、"
          "同じ一枚で笑えたことがうれしかったと伺って、Emlisも笑顔になりました。")
_BOTH = "以前は、ご自身の写真を見てもらえたことがうれしかったんですね。" + _TODAY
_RESPONSE = "展示室で声をかけるのを少しためらったあとの「いつもどおり」に、Emlisも笑顔になりました。"
_ALONE = "いつもどおり二人で写真を見て、同じ一枚で笑えたことが、うれしかったんですね。" + _RESPONSE
_DRAFT = ("声をかける前の緊張を乗り越え、元の関係に戻れたのですね。"
          "いつもどおり二人で写真を見て、同じ一枚で笑えたことが嬉しかったのですね。")
_GLASS = "今日は工房で声をかけるのを少しためらった。いつもどおり二人で風鈴を作れたことがうれしかった。"
_GLASS_DRAFT = ("趣味で取り組んでいた風鈴作りの中で、声をかけるのを少しためらってしまった瞬間があったのですね。"
                "それでも、いつも通り二人で制作ができたことに喜びを感じられたことが、Emlisには伝わってきました。")
_CUP = "工房で声をかけるのを少しためらった。いつもどおり二人で湯のみを作れたことがうれしかった。"
_CUP_DRAFT = ("趣味の工房での出来事について、大切にされていることが伝わってきます。\n\n"
              "昨日、一人で湯のみを作れたことがうれしかったという記録のあとに、今日は声をかけるのを"
              "少しためらいながらも、二人で湯のみを作ることができて、そのことがうれしかったのですね。")


@pytest.mark.parametrize("tier,current,prior,draft,base,expected", [
    ("plus", _CURRENT, None, _DRAFT, _ALONE, "前日は、喜びを今回より一段強く記録していましたね。"
     "今日は、いつもどおり二人で写真を見て、同じ一枚で笑えたことがうれしかったと伺いました。" + _RESPONSE),
    ("premium", _CURRENT, _PRIOR, _DRAFT, _BOTH,
     "前日は、ご自身の写真を見てもらえた喜びを、今回より一段強く記録していましたね。" + _TODAY),
    ("plus", _GLASS, None, _GLASS_DRAFT, _GLASS_DRAFT, "前日は、喜びを今回より一段強く記録していましたね。"
     "今日は工房で声をかけるのを少しためらったんですね。いつもどおり二人で風鈴を作れたことがうれしかったと伺って、Emlisも笑顔になりました。"),
    ("premium", _CUP, "工房で練習した。一人で湯のみを作れたことがうれしかった。", _CUP_DRAFT,
     # Hiding the optional earlier comparison must not leave yesterday or
     # the invented category label in the independently saved observation.
     "いつもどおり二人で湯のみを作れたことが、うれしかったんですね。"
     "工房で声をかけるのを少しためらったあとに、一緒に作る時間が持てたこと、Emlisもうれしいです。",
     "前日は、一人で湯のみを作れた喜びを、今回より一段強く記録していましたね。"
     "今回は、工房で声をかけるのを少しためらったんですね。いつもどおり二人で湯のみを作れたことがうれしかったと伺って、Emlisも笑顔になりました。"),
], ids=["graph", "history", "loose-graph", "loose-history"])
def test_optional_comparison_is_read_again_but_the_base_is_unchanged(
        natural_case, qdb, monkeypatch, tier, current, prior, draft, base, expected):
    user, current_id, _, calls = natural_case
    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    old_id = insert_past(qdb, user, prior) if prior else str(uuid4())
    now = (datetime.now(chart.JST) - timedelta(days=1)).replace(hour=0, minute=5)
    rows = []
    for key, memo, when, strength in ((current_id, current, now, "medium"),
                                       (old_id, prior, now - timedelta(minutes=10), "strong")):
        details = [dict(type="喜び", strength=strength)]
        if prior or key == current_id:
            assert "code" not in qdb.query(
                "update public.emotions set memo=$2,created_at=$3,emotions=array['喜び'],"
                "emotion_details=$4,category=array['趣味'] where id=$1",
                [key, memo, when.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), json.dumps(details)])
        rows.append(dict(id=key, created_at=when.isoformat(), user_id=user, emotions=["喜び"],
                         emotion_details=details, is_secret=False))

    async def fetch(owner, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert owner == user and record_id in (None, old_id)
        return [row for row in rows if not row["is_secret"]]

    async def provider(material):
        calls.append(material)
        return NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    monkeypatch.setattr(chart, "_fetch_live_weather_rows", fetch)
    owner = _active_application_owner(monkeypatch, provider, "paid")
    owner.natural_questions_enabled = False
    owner.watashi_map_source = None
    result = run(owner.start(user, current_id))
    assert result["state"] == "COMPLETED", result
    snapshot = run(owner.store.read(user, input_id=current_id))
    saved, = [e["payload"] for e in snapshot["events"] if e["kind"] == "OBSERVATION"]
    assert saved["text"] == saved["artifact"]["text"] == base
    assert saved["kokoro_comparison"]["source_id"] == old_id
    assert result["current_observation"]["text"] == saved["kokoro_reply"] == expected
    assert old_id not in str(result)
    assert run(owner.get(user, current_id)) == result
    rows[1]["emotion_details"][0]["strength"] = "weak"
    assert run(owner.get(user, current_id))["current_observation"]["text"] == base
    rows[1]["emotion_details"][0]["strength"] = "strong"
    assert run(owner.get(user, current_id)) == result
    rows[1]["is_secret"] = True
    assert run(owner.get(user, current_id))["current_observation"]["text"] == base
    assert len(calls) == 1


def _pair(change=None):
    def view(memo, strength, hour, scope):
        meta = dict(created_at=f"2026-12-31T{hour}:00:00+09:00", category=["趣味"], emotions=["喜び"],
                    emotion_details=[dict(type="喜び", strength=strength)])
        field = dict(source_role="ORIGINAL_INPUT", field_path="memo", text=memo)
        return dict(meta, memo=memo), dict(scope=scope, metadata=meta, active_state="RESOLVED", active_fields=[field])

    now, first = view(_CURRENT, "strong", 13, "CURRENT_INPUT")
    previous, second = view(_PRIOR, "weak", 12, "PAST_RECORD")
    source = dict(current=now, current_input_id="now", past_user_records=[dict(original=previous, input_id="prior")])
    writer = dict(source_context_version=SOURCE_CONTEXT_VERSION, records=[first, second])
    comparison = dict(source_id="prior", same_day=True, previous={"喜び": "weak"}, current={"喜び": "strong"})
    if change:
        change(source, writer, comparison)
    material = NaturalReplyInput("test", json.dumps(source), writer_material_json=json.dumps(writer),
                                 eius_record_ids=("prior",), recipient_display_name_call="海さん")
    return comparison, material, NaturalReply("海さん、\n" + _BOTH, QWEN_9B_NATURAL_ALIAS, "test")


def test_same_day_two_steps_and_address_remain_distinct():
    chart_value, material, candidate = _pair()
    assert shared_joy_comparison(chart_value, material, candidate) == (
        "海さん、\n同じ日の前の入力では、ご自身の写真を見てもらえた喜びを、今回より二段弱く記録していましたね。" + _TODAY)
    assert shared_joy_comparison(chart_value, material, replace(candidate, source_prefix_ref="old")) is None
    assert shared_joy_comparison(chart_value, material, replace(candidate, text=_ALONE)) is None


@pytest.mark.parametrize("change", [
    lambda s, w, c: c.update(source_id="different"),
    lambda s, w, c: c.update(previous_day_id="extra"),
    lambda s, w, c: c.update(same_day=False),
    lambda s, w, c: c.update(previous={"喜び": "medium"}),
    lambda s, w, c: c.update(current={"喜び": "medium"}),
    lambda s, w, c: w["records"][1].update(active_state="PENDING"),
    lambda s, w, c: w["records"][0]["active_fields"][0].update(text="別の原文"),
    lambda s, w, c: s["past_user_records"][0].update(interpretation_corrections=["訂正"]),
    lambda s, w, c: s.update(user_frame_feedback=["訂正"]),
])
def test_no_relabelling_when_a_record_or_its_evidence_differs(change):
    assert shared_joy_comparison(*_pair(change)) is None


def _reading_pair(change=None):
    def amend(s, w, c):
        c["current"]["喜び"] = "medium"
        s["current"]["emotion_details"][0]["strength"] = "medium"
        s["current"]["memo"] = w["records"][0]["active_fields"][0]["text"] = (
            "今朝は図書室で話しかけるのをちょっと迷った。普段どおりふたりで絵本を読めたのが嬉しかった。")
        s["past_user_records"][0]["original"]["memo"] = w["records"][1]["active_fields"][0]["text"] = (
            "図書室で練習した。ひとりで絵本を読めたことが嬉しかった。")
        if change:
            change(s, w, c)

    comparison, material, draft = _pair(amend)
    return comparison, replace(material, polite_observation=True), replace(
        draft, text="海さん、\n図書室で迷いながらも、ふたりで読書ができてうれしかったんですね。")


def test_shared_activity_dates_only_the_authors_hesitation():
    comparison, material, draft = _reading_pair()
    assert shared_joy_comparison(comparison, material, draft) == (
        "海さん、\n同じ日の前の入力では、ひとりで絵本を読めた喜びを、今回より一段弱く記録していましたね。"
        "今朝は図書室で話しかけるのをちょっと迷ったんですね。"
        "普段どおりふたりで絵本を読めたことがうれしかったと伺って、Emlisも笑顔になりました。")
    for change in (dict(eius_context_json="{}"), dict(eius_reread=True), dict(eius_record_ids=()),
                   dict(account_scope=True), dict(brief_free_turn=True)):
        assert shared_joy_comparison(comparison, replace(material, **change), draft) is None


@pytest.mark.parametrize("change", [
    lambda s, w, c: c.update(source_id="different"),
    lambda s, w, c: c.update(same_day=False),
    lambda s, w, c: c.pop("same_day"),
    lambda s, w, c: s["past_user_records"][0]["original"].update(is_secret=True),
    lambda s, w, c: w["records"][1].update(active_state="PENDING"),
    lambda s, w, c: w["records"][0].update(source_updates=["編集"]),
    lambda s, w, c: s["past_user_records"][0].pop("original"),
    lambda s, w, c: s["past_user_records"][0].update(interpretation_corrections=["訂正"]),
    lambda s, w, c: s.update(watashi_map_reception=["別の目的"]),
])
def test_a_loose_draft_cannot_supply_missing_evidence(change):
    assert shared_joy_comparison(*_reading_pair(change)) is None


def test_same_object_different_activity_is_not_an_admitted_pair():
    def amend(s, w, c):
        s["past_user_records"][0]["original"]["memo"] = w["records"][1]["active_fields"][0]["text"] = (
            "図書室で練習した。ひとりで絵本を作れたことが嬉しかった。")

    assert shared_joy_comparison(*_reading_pair(amend)) is None


def test_the_hesitation_does_not_date_the_later_joy():
    chart_value, material, _ = _pair()
    source = json.loads(material.material_json)
    writer = json.loads(material.writer_material_json)
    source["past_user_records"] = []
    writer["records"] = writer["records"][:1]
    memo = _CURRENT.replace("今日は", "今朝は").replace("いつもどおり", "夜にいつもどおり")
    source["current"]["memo"] = writer["records"][0]["active_fields"][0]["text"] = memo
    current = replace(material, material_json=json.dumps(source), writer_material_json=json.dumps(writer),
                      eius_record_ids=(), recipient_display_name_call="")
    base = _ALONE.replace("いつもどおり", "夜にいつもどおり", 1).replace("、うれしかった", "、とてもうれしかった")
    candidate = NaturalReply(base, QWEN_9B_NATURAL_ALIAS, "test")
    assert shared_joy_comparison(chart_value, current, candidate) == (
        "同じ日の前の入力では、喜びを今回より二段弱く記録していましたね。" + base)


@pytest.mark.parametrize("prior,admitted", [("本を読めた", True), ("本を作れた", False), ("詩を読めた", False)])
def test_one_character_object_still_needs_the_full_matching_action(prior, admitted):
    def amend(s, w, c):
        for i, (r, phrase) in enumerate(((s["current"], "本を読めた"), (s["past_user_records"][0]["original"], prior))):
            r["memo"] = w["records"][i]["active_fields"][0]["text"] = r["memo"].replace("絵本を読めた", phrase)

    comparison, material, draft = _reading_pair(amend)
    body = shared_joy_comparison(comparison, material, draft)
    if admitted:
        assert "ひとりで本を読めた喜び" in body and "ふたりで本を読めた" in body
    else:
        assert body is None
