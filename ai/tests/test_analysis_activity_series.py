"""Keep every independent action with its own purpose in a dated series."""

import json
from copy import deepcopy
from itertools import pairwise

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_series import compare
from cocolon_meaning_experience_engine.cores.analysis.activity_times import (
    TIME_EDGE,
    _read,
    structures,
)
from test_analysis_activity_places import _field
from test_analysis_timing_purposes import _save

WALKS = [
    ("朝日を浴びたくて、", "早朝に散歩しました。", ["健康"]),
    ("外の空気を吸いたくて、", "昼休みに散歩しました。", ["健康"]),
    ("夕焼けを見たくて、", "夕方に散歩しました。", ["健康"]),
    ("気持ちを切り替えたくて、", "帰宅後に散歩しました。", ["健康"]),
]
READING = [
    ("発表に備えたくて、", "朝に資料を読みました。", ["仕事"]),
    ("内容を確認したくて、", "昼休みに資料を読みました。", ["仕事"]),
    ("予習したくて、", "夕食後に資料を読みました。", ["学習"]),
]
MUSIC = [
    ("本番に備えたくて、", "午後にギターを弾きました。", ["趣味"]),
    ("家族を起こしたくなくて、", "昼休みにギターを弾きました。", ["趣味"]),
    ("一人で練習したくて、", "帰宅後にギターを弾きました。", ["趣味"]),
]


@pytest.mark.parametrize("rows", (WALKS[:3], READING, WALKS, MUSIC))
@pytest.mark.parametrize("reverse", (False, True))
def test_same_activity_across_a_complete_series(monkeypatch, rows, reverse):
    if reverse:
        rows = rows[::-1]
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    texts = [memo + action for memo, action, _ in rows]
    scenes = [_read(text) for text in texts]
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (
            graph,
            body,
        )
        assert body == graph["overview"]["summary"]
        assert len(graph["edges"]) == len(rows) - 1
        assert graph["accessibility_linear_order"] == [
            n["node_ref"] for n in graph["nodes"]
        ]
        for i, (node, scene) in enumerate(zip(graph["nodes"], scenes, strict=True)):
            assert node["explanation"] == texts[i]
            assert node["context"] == (
                ["行動の理由", scene.note] if tier == "premium" else []
            )
            assert scene.when in node["title"]
            assert scene.note in body and scene.when in body
            assert scene.note in node["summary"] and scene.when in node["summary"]
            if "資料" in texts[i]:
                assert rows[i][2][0] in node["title"]
                assert "仕事" in body and "勉強" in body
        for i, edge in enumerate(graph["edges"]):
            assert edge["label"] == TIME_EDGE
            assert edge["from_ref"] == graph["nodes"][i]["node_ref"]
            assert edge["to_ref"] == graph["nodes"][i + 1]["node_ref"]
            for j, scene in enumerate(scenes):
                assert (scene.note in edge["explanation"]) == (j in (i, i + 1))
        assert all(
            s not in body
            for s in ("家族を起こしたかった", "いつも", "夕焼けが見えた", "予習できた")
        )
    assert original == saved


def test_projection_verifies_each_link_and_record_before_adding_details(monkeypatch):
    saved = _save(monkeypatch, READING)
    for kind, index, field in [
        ("nodes", 0, "title"),
        ("nodes", 1, "explanation"),
        ("nodes", 2, "summary"),
        ("edges", 0, "explanation"),
        ("edges", 1, "label"),
    ]:
        changed = deepcopy(saved)
        changed[kind][index][field] += "別の話"
        assert map_projection_for_plan(changed, "plus") == map_projection_for_plan(
            changed, "premium"
        )


@pytest.mark.parametrize(
    "third",
    (
        "朝日を浴びたくて、早朝に散歩しました。",
        "朝日を浴びたくて、夕方に散歩しました。",
        "夕焼けを見たくて、早朝に散歩しました。",
        "夕焼けを見たくて、夕方に散歩しませんでした。",
        "夕焼けを見たくて、夕方に散歩する予定です。",
        "夕焼けを見たくて、母が夕方に散歩しました。",
        "夕焼けを見たくて、夕方に散歩したと聞きました。",
        "夕焼けを見たくて、夕方に散歩したかもしれない。",
        "夕焼けを見たくて、夕方に筋トレしました。",
        "会議に備えたくて、夕方に資料を読みました。",
        "雨が降っていた。夕方に散歩しました。",
    ),
)
def test_not_three_confirmed_distinct_times_and_purposes(third):
    texts = [memo + action for memo, action, _ in WALKS[:2]]
    assert not compare([*texts, third], [None] * 3)


def test_never_sample_a_convenient_subset_or_borrow_quotes():
    def material(rows):
        fields = [
            _field(i + 1, i // 2 + 1, text, ("memo", "memo_action")[i % 2])
            for i, text in enumerate(part for row in rows for part in row[:2])
        ]
        return {"fields": fields}, {
            f["field"]: [("RECORDED", f["text"])] for f in fields
        }

    source, origins = material(WALKS)
    (result,) = structures(source, origins, set())
    assert len(result["scenes"]) == 4
    assert not list(structures(source, origins, {2}))
    assert not list(
        structures(source, {k: v for k, v in origins.items() if k != 7}, set())
    )
    assert not list(structures(source, {**origins, 3: origins[1]}, set()))
    source, origins = material(
        WALKS + [("運動不足を解消したくて、", "夜に散歩しました。", ["健康"])]
    )
    assert not list(structures(source, origins, set()))


def test_growing_from_two_split_records_requires_the_exact_earlier_evidence(
    monkeypatch,
):
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
        REVIEW_KEY,
        reconcile_admitted_structure_order,
    )
    from test_analysis_named_contacts import maps

    artifacts = []
    build = maps.build_semantic_map

    def capture(*args, **kwargs):
        artifact, coverage = build(*args, **kwargs)
        artifacts.append(artifact)
        return artifact, coverage

    monkeypatch.setattr(maps, "build_semantic_map", capture)
    for size in (2, 3, 4):
        _save(monkeypatch, WALKS[:size])
    for earlier, current in pairwise(artifacts):
        axes = json.loads(earlier.graph.overview_json)["primary_structures"]
        proof = json.loads(earlier.graph.meaning_review_json)[REVIEW_KEY]
        original = deepcopy(proof)
        assert reconcile_admitted_structure_order(current, axes, proof)
        assert proof == original
        changed = deepcopy(proof)
        changed[0]["roots"][0] = "analysis-evidence:unrelated"
        assert reconcile_admitted_structure_order(current, axes, changed) is None
    axes = json.loads(artifacts[0].graph.overview_json)["primary_structures"]
    proof = json.loads(artifacts[0].graph.meaning_review_json)[REVIEW_KEY]
    altered = [dict(axes[0], description=axes[0]["description"] + "別の事情です。")]
    assert reconcile_admitted_structure_order(artifacts[1], altered, proof) is None
