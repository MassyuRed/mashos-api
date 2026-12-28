"""A reason can describe a circumstance or an aim without becoming the other."""
import asyncio
from copy import deepcopy
from itertools import pairwise
import json

import pytest

import analysis_cumulative_service as service
import test_analysis_consultation_turns as turns
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_premium_structure_relations import saved_map_source as saved_map_source
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import PLACE_EDGE, read
from cocolon_meaning_experience_engine.cores.analysis.activity_series import compare_places
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
    REVIEW_KEY, reconcile_admitted_structure_order,
)
from test_analysis_activity_place_groups import _capture, _save
from test_emlis_premium_place_map import _stored

MATERIALS = [
    ("自宅では集中できなかったので、", "図書館で資料を読みました。", ["仕事"]),
    ("静かな場所で読みたくて、", "書斎で資料を読みました。", ["仕事"]),
    ("図書館が混んでいたので、", "教室で資料を読みました。", ["学習"]),
    ("一人で集中したくて、", "自習室で資料を読みました。", ["学習"]),
    ("家が騒がしかったので、", "書斎で資料を読みました。", ["学習"]),
    ("一人で読みたくて、", "図書館で資料を読みました。", ["趣味"]),
    ("図書室が満席だったので、", "カフェで資料を読みました。", ["趣味"]),
    ("人混みを避けたくて、", "公園で資料を読みました。", ["趣味"]),
]

GUITAR = [
    ("家では音を出せなかったので、", "練習室でギターを弾きました。", ["趣味"]),
    ("家族に迷惑をかけたくなくて、", "スタジオでギターを弾きました。", ["趣味"]),
    ("音楽室が閉まっていたので、", "教室でギターを弾きました。", ["学習"]),
    ("一人で練習したくて、", "音楽室でギターを弾きました。", ["学習"]),
]


def _assert_account(scene, text):
    assert scene.place in text
    if scene.wish:
        assert scene.reason.removesuffix("かった") in text
    else:
        assert scene.reason in text


@pytest.mark.parametrize("rows", [MATERIALS[:n] for n in range(2, 9)] + [
    MATERIALS[::-1], GUITAR, GUITAR[::-1], MATERIALS[::2],
])
def test_explicit_circumstances_and_wishes_survive_reopening(monkeypatch, rows):
    artifacts = _capture(monkeypatch)
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    assert json.loads(artifacts[0].graph.coverage_json)["mapped_count"] == len(rows)
    texts = []
    for plan in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, plan)
        assert (graph, body) == map_projection_for_plan(json.loads(json.dumps(saved)), plan)
        assert body == graph["overview"]["summary"]
        texts.append(body)
        points = graph["nodes"]
        assert len(points) == min(len(rows), 4)
        assert len(graph["edges"]) == len(points)-1
        assert sorted(q for n in points for q in n["explanation"].split("\n")) == sorted(m+a for m, a, _ in rows)
        for memo, action, (topic,) in rows:
            scene = read(memo + action)
            node, = [n for n in points if memo + action in n["explanation"].split("\n")]
            for view in (body, node["summary"]):
                _assert_account(scene, view)
                assert topic in view or (topic == "学習" and "勉強" in view)
            if plan == "premium":
                assert scene.reason in node["context"]
            else:
                assert not node["context"]
        for edge, (left, right) in zip(graph["edges"], pairwise(points), strict=True):
            assert edge["label"] == PLACE_EDGE
            for node in (left, right):
                for quote in node["explanation"].split("\n"):
                    _assert_account(read(quote), edge["explanation"])
        assert not any(w in body for w in ("集中できた", "静かだった", "迷惑をかけたので", "いつも", "成功した"))
    assert texts[0] != texts[1]
    if rows == MATERIALS[:4]:
        assert "仕事の資料は、自宅では集中できなかったので、図書館で読みました。" in texts[0]
        assert "学習用の資料は、図書館が混んでいたので、教室で読みました。" in texts[0]
        assert "仕事では静かな場所で読みたくて書斎を、勉強では一人で集中したくて自習室を選びました。" in texts[1]
    assert saved == original
    for field, key in (("nodes", "title"), ("nodes", "explanation"), ("edges", "explanation")):
        changed = deepcopy(saved)
        changed[field][0][key] += "変更"
        assert map_projection_for_plan(changed, "plus") == map_projection_for_plan(changed, "premium")


def test_adding_a_condition_never_requires_losing_the_earlier_proof(monkeypatch):
    artifacts = _capture(monkeypatch)
    for size in range(2, 9):
        _save(monkeypatch, MATERIALS[:size])
    for old, current in pairwise(artifacts):
        axes = json.loads(old.graph.overview_json)["primary_structures"]
        proof = json.loads(old.graph.meaning_review_json)[REVIEW_KEY]
        assert reconcile_admitted_structure_order(current, axes, proof)
        proof[0]["roots"][0] = "analysis-evidence:unrelated"
        assert reconcile_admitted_structure_order(current, axes, proof) is None


@pytest.mark.parametrize("changed", [
    "図書館が混んでいた。教室で資料を読みました。",
    "図書館が混んでいたので、母が教室で資料を読みました。",
    "図書館が混んでいたので、教室で資料を読む予定です。",
    "図書館が混んでいたので、教室で資料を読みませんでした。",
    "図書館が混んでいたので、教室で本を読みました。",
    "図書館が混んでいたので、教室で資料を読みました。訂正、読んでいません。",
])
def test_never_supply_a_missing_reason_or_action(changed):
    texts = [m+a for m, a, _ in MATERIALS[:2]] + [changed]
    assert not compare_places(texts, ["仕事", "仕事", "学習"])


@pytest.mark.parametrize("index,other", [(0, 1), (1, 0), (2, 3), (3, 2)])
def test_reception_keeps_the_recorded_circumstance_in_the_past(monkeypatch, index, other):
    receive, state, records, current = _stored(monkeypatch, MATERIALS[:4], index)
    result = receive()
    assert result and result["binding"]["witness_ids"] == [records[i]["id"] for i in (index, other)]
    assert receive(binding=result["binding"]) == result["binding"]
    if index < 2:
        assert "自宅では集中できなかった" in result["text"] and "教室" not in result["text"]
    else:
        assert "図書館が混んでいた" in result["text"] and "書斎" not in result["text"]
    assert not any(w in result["text"] for w in ("集中できないとき", "混んでいたい", "いつも"))
    for row in (records[index], records[other], records[-1]):
        for key, value in (("category", ["学習", "仕事"]), ("is_secret", True), ("memo_action", "読みませんでした。")):
            old, row[key] = row[key], value
            assert receive() is None and receive(binding=result["binding"]) is None
            row[key] = old
    removed = records.pop(other)
    assert receive() is None and receive(binding=result["binding"]) is None
    records.insert(other, removed)
    assert receive(dict(current, category=["趣味"])) is None
    state["tier"] = "plus"
    assert receive() is None and receive(binding=result["binding"]) is None


def test_persisted_map_reopens_under_same_id_and_owner(saved_map_source, monkeypatch):
    """Real, isolated SQL storage and plan rendering with synthetic phase receipts."""
    db, rpc, other, originals, _ = saved_map_source
    sql_script(db, "20261125205000_analysis_premium_structure_relations.sql")
    assert "code" not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    for original, (thought, action, topics) in zip(originals, MATERIALS[:5], strict=True):
        assert "code" not in db.query("update public.emotions set memo=$1,memo_action=$2,category=$3 where id=$4",
                                       [thought, action, topics, original["id"]])
    snapshot = asyncio.run(rpc("analysis_cumulative_source_snapshot", dict(p_user_id=OWNER)))
    prepared = turns.maps.prepare_semantic_map(
        OWNER, snapshot, prompt_version=turns.core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        primary_structures="karen.v3")
    monkeypatch.setattr(turns, "_prepare", lambda records: prepared)
    artifacts = _capture(monkeypatch)
    records = [m["original"] for m in snapshot["members"]]
    graph = turns._save([(r["memo"], r["memo_action"]) for r in records], reading="activity_places")
    artifact, = artifacts
    private = artifact.private_evidence()
    private.update(coverage=json.loads(artifact.graph.coverage_json), source_record_refs=[r["id"] for r in records])
    rid = asyncio.run(rpc("analysis_cumulative_commit", dict(
        p_user_id=OWNER, p_guard=snapshot["guard"], p_artifact_id=artifact.artifact_id,
        p_private_evidence=private, p_projection=graph,
        p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)["text"],
        p_start=snapshot["period_start"], p_end=snapshot["period_end"])))
    monkeypatch.setenv("COCOLON_ANALYSIS_PLAN_READ_ROLLOUT", "free_plus.v1")
    for tier in ("plus", "premium", "free", "premium"):
        assert "code" not in db.query("update public.profiles set subscription_tier=$1 where id=$2", [tier, OWNER])
        for historical in (False, True):
            item, = asyncio.run(service.read_maps(OWNER, history=historical))["items"]
            assert item["id"] == rid and item["content_json"]["watashiMap"] == graph
        response = service.map_response_for_renderer(
            asyncio.run(service.ensure_map(OWNER, ensure=False)), "semantic.v3", "v1")
        expected, text = map_projection_for_plan(graph, tier)
        assert response["report_id"] == rid and response["content_text"] == text
        assert response["meta"]["nodes"] == expected["nodes"] and response["meta"]["edges"] == expected["edges"]
    assert not asyncio.run(service.read_maps(other, report_id=rid))["items"]
    assert "code" not in db.query("delete from public.emotions where id=$1", [records[0]["id"]])
    assert not asyncio.run(service.read_maps(OWNER, report_id=rid))["items"]
    assert not asyncio.run(service.read_maps(OWNER, history=True))["items"]


def test_existing_pair_and_three_isolated_places_need_every_previous_source(monkeypatch):
    from cocolon_meaning_experience_engine.cores.analysis import activity_places, activity_series

    artifacts = _capture(monkeypatch)
    # Recreate the previous release's stored, unlabelled comparison and three
    # separate axes. All phases and evidence IDs are produced by the compiler.
    with monkeypatch.context() as legacy:
        legacy.setattr(activity_places, "_for_purpose", lambda pair, scenes, topics: pair)
        legacy.setattr(activity_series, "_comparable_places", lambda scenes, topics: False)
        for size in (2, 3):
            _save(legacy, MATERIALS[:size])
    for size in (3, 4, 8):
        _save(monkeypatch, MATERIALS[:size])
    memo, action, topic = MATERIALS[0]
    for replacement in [(memo, "公園で資料を読みました。", topic),
                        ("家では集中できなかったので、", action, topic),
                        (memo, action, ["趣味"])]:
        _save(monkeypatch, [replacement, *MATERIALS[1:4]])
    for old in artifacts[:2]:
        axes = json.loads(old.graph.overview_json)["primary_structures"]
        proofs = json.loads(old.graph.meaning_review_json)[REVIEW_KEY]
        unchanged = deepcopy((axes, proofs))
        for current in artifacts[2:5]:
            result = reconcile_admitted_structure_order(current, axes, proofs)
            assert result and result.graph.overview_json == current.graph.overview_json
        for edited in artifacts[5:]:
            assert reconcile_admitted_structure_order(edited, axes, proofs) is None
        for i in range(len(axes)):
            for key in ("title", "criterion", "description"):
                altered = deepcopy(axes)
                altered[i][key] += "別の事情です。"
                assert reconcile_admitted_structure_order(artifacts[4], altered, proofs) is None
            for key in ("roots", "records"):
                altered = deepcopy(proofs)
                altered[i][key][0] += "別"
                assert reconcile_admitted_structure_order(artifacts[4], axes, altered) is None
        assert unchanged == (axes, proofs)
