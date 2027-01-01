"""A Premium initial reception can cite one still-visible, matching map comparison."""
import asyncio
from copy import deepcopy
import json
from uuid import UUID

import httpx
import pytest

import analysis_cumulative_service as maps
import emlis_watashi_map_context as context
import supabase_client
from test_analysis_activity_place_groups import DRAFTS, REPORTS, _capture, _save
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_places_across_settings import DIARIES


def _stored(monkeypatch, entries, index):
    artifacts = _capture(monkeypatch)
    projection = _save(monkeypatch, entries)
    artifact, = artifacts
    private = artifact.private_evidence()
    report = dict(id=str(UUID(artifact.artifact_id[9:])), source_profile=maps.PROFILE, report_mode="standard",
                  generated_at="2026-11-01T08:00:01+00:00", period_end="2026-11-01T08:00:00+00:00")
    snapshot = source_snapshot(len(entries))
    rows = [dict(member["original"], user_id=OWNER, is_secret=False, memo=m, memo_action=a, category=topics)
            for member, (m, a, topics) in zip(snapshot["members"], entries, strict=True)]
    current = dict(rows[index], id=str(UUID(int=301)), created_at="2026-11-02T01:00:00")
    records = rows + [deepcopy(current)]
    state = {"tier": "premium", "reads": [], "private": private, "report": report, "projection": projection}

    async def rpc(name, params):
        assert name == "analysis_cumulative_retained_read"
        assert params["p_user_id"] == OWNER and params["p_latest_only"]
        saved = dict(report)
        if not params["p_metadata_only"]:
            saved.update(content_json=dict(report_mode="standard", watashiMap=projection,
                                           map_context=json.loads(artifact.graph.coverage_json)),
                         content_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)["text"])
        return dict(items=[saved], subscription_tier=state["tier"], matched=True, history_limit=None)

    async def get(path, *, params, read_retry_count, timeout):
        state["reads"].append(path)
        assert params["user_id"] == "eq." + OWNER and read_retry_count == 0
        if path.endswith("/analysis_observed_artifacts"):
            assert params["id"] == "eq." + report["id"]
            assert "members:private_evidence->source_members" in params["select"]
            return httpx.Response(200, json=[dict(id=report["id"], user_id=OWNER, source_profile=maps.PROFILE,
                projection_of=projection["projection_of"], nodes=private["graph"]["nodes"],
                members=private["source_members"])])
        assert path.endswith("/emotions") and params["is_secret"] == "eq.false"
        assert "category" in params["select"]
        ids = params["id"].removeprefix("in.(").removesuffix(")").split(",")
        assert len(ids) == int(params["limit"]) and len(ids) in (3, len(entries)+1)
        return httpx.Response(200, json=[r for r in records if r["id"] in ids])

    monkeypatch.setattr(maps, "_rpc", rpc)
    monkeypatch.setattr(supabase_client, "sb_get", get)
    monkeypatch.setattr(context, "sb_get", get)

    def receive(original=current, **kwargs):
        return asyncio.run(context.read_emlis_watashi_map_context(OWNER, original, **kwargs))

    return receive, state, records, current


@pytest.mark.parametrize("rows,index,other,topic,excluded", [
    (DIARIES[:3], 0, 1, "仕事", ("趣味", "カフェ")),
    (DIARIES, 0, 1, "仕事", ("趣味", "カフェ", "図書館")),
    (REPORTS, 0, 1, "仕事", ("勉強", "図書館", "カフェ")),
    (REPORTS, 2, 4, "勉強", ("仕事", "カフェ", "会議室")),
    (DRAFTS, 1, 3, "仕事", ("趣味", "混雑", "図書館")),
    (DRAFTS, 5, 2, "趣味", ("仕事", "書斎", "混雑")),
])
def test_only_the_exact_activity_and_setting_can_supply_a_contrast(monkeypatch, rows, index, other, topic, excluded):
    receive, state, records, current = _stored(monkeypatch, rows, index)
    result = receive()
    assert result and topic in result["text"]
    assert all(w not in result["text"] for w in (*excluded, "いつも", "集中できた"))
    if rows == REPORTS and index == 2:
        assert result["text"] == ("勉強では以前も、静かな場所で作業したいときに図書館を選んでいましたね。"
                                  "先生と確認しながら進めたかったときも、同じ図書館でした。")
    assert result["binding"]["witness_ids"] == [records[i]["id"] for i in (index, other)]
    assert receive(binding=result["binding"]) == result["binding"]
    for i in (index, other, -1):
        for key, value in (("memo", "別の理由です。"), ("memo_action", "書きませんでした。"),
                           ("category", ["別"]), ("is_secret", True), ("user_id", str(UUID(int=2)))):
            previous = records[i][key]
            records[i][key] = value
            assert receive() is None
            assert receive(binding=result["binding"]) is None
            records[i][key] = previous
    assert receive(binding=result["binding"]) == result["binding"]
    state["tier"] = "plus"
    # Reopening the verified, saved Premium reply is distinct from asking
    # for a new comparison after changing plans. Each source still matters.
    assert receive() is None
    assert receive(binding=result["binding"]) == result["binding"]
    for i in (index, other, -1):
        for key, value in (("memo", "別の理由です。"), ("memo_action", "書きませんでした。"),
                           ("category", ["別"]), ("is_secret", True), ("user_id", str(UUID(int=2)))):
            previous = records[i][key]
            records[i][key] = value
            assert receive(binding=result["binding"]) is None
            records[i][key] = previous
    state["tier"] = "premium"
    state["report"]["generated_at"] = current["created_at"]
    assert not receive() and not receive(binding=result["binding"])


def test_no_answer_or_near_match_opens_the_private_map_evidence(monkeypatch):
    receive, state, records, current = _stored(monkeypatch, REPORTS, 0)
    for changed in (dict(category=["学習"]), dict(category=["学習", "仕事"]), dict(category=[]),
                    dict(memo="混雑を避けたくて、"), dict(memo_action="図書館でレポートを書きました。"),
                    dict(memo_action="自宅で原稿を書きました。"), dict(memo_action="母が自宅でレポートを書きました。"),
                    dict(memo_action="自宅でレポートを書く予定です。")):
        assert receive(dict(current, **changed)) is None
    assert not receive(answers=("そのときは嬉しかったです。",))
    assert not receive(answers=("本当は違います。",))
    assert not state["reads"]
    assert not receive(dict(current, id=records[0]["id"]))
    assert receive()
    for source, field in ((state["private"]["graph"]["nodes"][2]["evidence_refs"][3], "literal_sha256"),
                          (state["private"]["graph"]["nodes"][0]["evidence_refs"][1], "source_envelope_id"),
                          (state["private"]["source_members"][0], "saved_record_ref"),
                          (state["private"]["graph"]["nodes"][0], "title")):
        old = source[field]
        source[field] += "別"
        assert not receive()
        source[field] = old


def test_several_equal_contrasts_are_not_ranked_by_graph_order(monkeypatch):
    receive, _, _, _ = _stored(monkeypatch, REPORTS, 3)
    assert not receive()


def test_earlier_single_field_choices_keep_the_existing_read_contract(monkeypatch):
    rows = [dict(id=str(UUID(int=200+i)), user_id=OWNER, is_secret=False,
                 created_at=f"2026-11-0{i+1}T08:00:00", memo="", memo_action=value)
            for i, value in enumerate(("買った。", "買わなかった。", "買った。"))]
    report = dict(id=str(UUID(int=100)), source_profile=maps.PROFILE, report_mode="standard",
                  generated_at="2026-11-02T08:01:00+00:00", period_end="2026-11-02T08:00:00+00:00")
    sources = [(r["id"], r["created_at"], r["memo"], r["memo_action"]) for r in rows]
    binding = dict(report_id=report["id"], generated_at=report["generated_at"],
                   witness_ids=[r["id"] for r in rows[:2]],
                   records_guard=context.identity("emlis-watashi-map-choices", sources))

    async def rpc(name, params):
        assert params["p_metadata_only"] and params["p_latest_only"] and params["p_user_id"] == OWNER
        return dict(items=[report], subscription_tier="premium", matched=True, history_limit=None)

    async def get(path, *, params, **kwargs):
        assert params["select"] == "id,user_id,created_at,memo,memo_action,is_secret"
        return httpx.Response(200, json=rows)

    monkeypatch.setattr(maps, "_rpc", rpc)
    monkeypatch.setattr(context, "sb_get", get)
    assert asyncio.run(context.read_emlis_watashi_map_context(OWNER, rows[-1], binding=binding)) == binding
    rows[0]["memo_action"] = "訂正しました。"
    assert not asyncio.run(context.read_emlis_watashi_map_context(OWNER, rows[-1], binding=binding))
