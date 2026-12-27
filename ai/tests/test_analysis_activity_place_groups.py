"""Five through eight complete accounts stay on four points and keep all the originals."""

from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import PLACE_EDGE, read, structures
from cocolon_meaning_experience_engine.cores.analysis.activity_series import compare_places
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
    REVIEW_KEY, reconcile_admitted_structure_order, valid_axis_proof,
)
from test_analysis_activity_places import _field
from test_analysis_named_contacts import maps
from test_analysis_place_purposes import _save

REPORTS = [
    ("一人で集中したくて、", "自宅でレポートを書きました。", ["仕事"]),
    ("同僚と相談しながら書きたくて、", "会議室でレポートを書きました。", ["仕事"]),
    ("静かな場所で作業したくて、", "図書館でレポートを書きました。", ["学習"]),
    ("混雑を避けたくて、", "カフェでレポートを書きました。", ["学習"]),
    ("先生と確認しながら進めたくて、", "図書館でレポートを書きました。", ["学習"]),
]
DRAFTS = [
    ("友人と相談しながら書きたくて、", "喫茶店で原稿を書きました。", ["趣味"]),
    ("一人で集中したくて、", "書斎で原稿を書きました。", ["仕事"]),
    ("静かなところで作業したくて、", "図書館で原稿を書きました。", ["趣味"]),
    ("先輩と確認しながら書きたくて、", "職場で原稿を書きました。", ["仕事"]),
    ("混雑を避けたくて、", "書斎で原稿を書きました。", ["趣味"]),
    ("一人で集中したくて、", "図書館で原稿を書きました。", ["趣味"]),
]


EXTENDED = DRAFTS + [
    ("静かな場所で集中したくて、", "カフェで原稿を書きました。", ["趣味"]),
    ("同僚と話し合いながら進めたくて、", "会議室で原稿を書きました。", ["仕事"]),
]


def _capture(monkeypatch):
    artifacts = []
    build = maps.build_semantic_map

    def capture(*args, **kwargs):
        artifact, coverage = build(*args, **kwargs)
        artifacts.append(artifact)
        return artifact, coverage

    monkeypatch.setattr(maps, "build_semantic_map", capture)
    return artifacts


@pytest.mark.parametrize("rows", [REPORTS, DRAFTS, DRAFTS[::-1], EXTENDED[:7], EXTENDED])
def test_every_account_is_bound_to_its_original_fields_and_setting(monkeypatch, rows):
    artifacts = _capture(monkeypatch)
    saved = _save(monkeypatch, rows)
    before = deepcopy(saved)
    graph = artifacts[-1].graph
    nodes = json.loads(graph.nodes_json)
    proof, = json.loads(graph.meaning_review_json)[REVIEW_KEY]
    assert valid_axis_proof(proof)
    assert len(proof["records"]) == len(proof["roots"]) == 4
    assert len(proof["contrasts"]) == 6
    assert sorted(n["record_refs"][0] for n in nodes) == proof["records"]
    assert sorted(n["evidence_refs"][0]["evidence_id"] for n in nodes) == proof["roots"]
    assert len({r for n in nodes for r in n["record_refs"]}) == len(rows)
    assert len({r["evidence_id"] for n in nodes for r in n["evidence_refs"]}) == 2 * len(rows)
    assert json.loads(graph.coverage_json)["mapped_count"] == len(rows)
    for n in nodes:
        size = n["evidence_badge_count"]
        assert len(n["record_refs"]) == size and size in (1, 2)
        assert [r["field_path"] for r in n["evidence_refs"]] == ["memo", "memo_action"] * size
        for i in range(size):
            thought, action = n["evidence_refs"][2*i:2*i+2]
            assert thought["source_envelope_id"] == action["source_envelope_id"]

    for plan in ("plus", "premium"):
        view, body = map_projection_for_plan(saved, plan)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), plan) == (view, body)
        assert body == view["overview"]["summary"]
        points = view["nodes"]
        assert len(points) == len({n["title"] for n in points}) == 4
        assert len(view["edges"]) == 3
        assert sorted(text for n in points for text in n["explanation"].split("\n")) == sorted(
            m + a for m, a, _ in rows)
        for thought, action, (topic,) in rows:
            scene = read(thought + action)
            point, = [n for n in points if thought + action in n["explanation"].split("\n")]
            for part in (body, point["summary"]):
                assert scene.reason in part and scene.place in part
                assert ("勉強" if topic == "学習" else topic) in part
            if plan == "premium":
                assert scene.reason in point["context"]
            else:
                assert not point["context"]
        for link, left, right in zip(view["edges"], points[:-1], points[1:], strict=True):
            assert link["label"] == PLACE_EDGE
            for node in (left, right):
                for original in node["explanation"].split("\n"):
                    scene = read(original)
                    assert scene.place in link["explanation"] and scene.reason in link["explanation"]
        assert all(word not in body for word in ("いつも", "集中できた", "相談できた", "成功した"))
        if len(rows) >= 7:
            assert body.count("原稿を書きました。") <= 2
            assert "喫茶店を、" in body
            if plan == "plus":
                assert "書斎で原稿を書いたのは、仕事では" in body
            else:
                assert "一人で集中したかったとき、仕事では書斎で、趣味では図書館で" in body
            assert view["overview"]["primary_structures"][0]["description"] != (
                saved["overview"]["primary_structures"][0]["description"])
        if rows == REPORTS and plan == "plus":
            assert "静かな場所で作業したかったときも、先生と確認しながら進めたかったときも、図書館で" in body
        if rows == REPORTS:
            assert body.count("勉強では、") == 1
            assert not any("仕事では、自宅でレポートを書いたのは" in n["summary"] for n in points)
        if rows == DRAFTS and plan == "premium":
            assert "一人で集中したかったとき、仕事では書斎で、趣味では図書館で" in body
    assert before == saved

    for key, field in [("nodes", "title"), ("nodes", "explanation"), ("nodes", "evidence_badge_count"),
                       ("edges", "label"), ("edges", "explanation")]:
        changed = deepcopy(saved)
        target = next(n for n in changed["nodes"] if n["evidence_badge_count"] == 2) if key == "nodes" else changed[key][1]
        target[field] = 1 if field == "evidence_badge_count" else target[field] + "別"
        assert map_projection_for_plan(changed, "premium") == map_projection_for_plan(changed, "plus")


def test_continuity_rechecks_the_old_text_before_expanding_the_same_four_anchors(monkeypatch):
    artifacts = _capture(monkeypatch)
    for size in range(2, 9):
        _save(monkeypatch, EXTENDED[:size])
    for size in (5, 6, 7, 8):
        current = artifacts[size - 2]
        axes = json.loads(current.graph.overview_json)["primary_structures"]
        for prior in artifacts[:size - 2]:
            old = json.loads(prior.graph.overview_json)["primary_structures"]
            proof = json.loads(prior.graph.meaning_review_json)[REVIEW_KEY]
            unchanged = deepcopy((old, proof))
            refreshed = reconcile_admitted_structure_order(current, old, proof)
            assert refreshed and json.loads(refreshed.graph.overview_json)["primary_structures"] == axes
            assert unchanged == (old, proof)
            unrelated = deepcopy(proof)
            unrelated[0]["roots"][0] += "別"
            assert reconcile_admitted_structure_order(current, old, unrelated) is None
            if len(proof[0]["records"]) in (2, 4):
                changed = [dict(old[0], description=old[0]["description"] + "別の事情です。")]
                assert reconcile_admitted_structure_order(current, changed, proof) is None
    # Do not paste an eight-account reading onto a graph missing one of them.
    assert reconcile_admitted_structure_order(
        artifacts[-2], axes, json.loads(current.graph.meaning_review_json)[REVIEW_KEY]) is None


@pytest.mark.parametrize("rows,pair,singles", [(REPORTS, [0, 2], [1, 3]), (DRAFTS, [1, 2], [])])
def test_explicit_refresh_proves_every_literal_from_the_shorter_map(monkeypatch, rows, pair, singles):
    from analysis_cumulative_service import _joins_quoted_activity_scenes as joins
    artifacts = _capture(monkeypatch)
    _save(monkeypatch, rows)
    artifact, = artifacts
    points = json.loads(artifact.graph.nodes_json)
    records = [n["record_refs"][0] for n in points]
    citations = [[r["evidence_id"] for r in n["evidence_refs"][:2]] for n in points]
    texts = [rows[i][0] + rows[i][1] for i in pair]
    factor = read(texts[0]).plain
    axes = [dict(scope="across_records", title=factor + "場所とその理由", node_refs=["n1", "n2"],
                 criterion=texts[0], description="".join(texts))]
    contrasted = sorted(records[i] for i in pair)
    contrast = dict(records=contrasted, roots=sorted(citations[i][0] for i in pair), different_choices=True)
    proofs = [dict(factor=factor, records=contrasted, contrasts=[contrast],
                   roots=sorted(root for i in pair for root in citations[i]))]
    for index, i in enumerate(singles, 3):
        memo = rows[i][0].removesuffix("、")
        action = rows[i][1].removesuffix("。")
        criterion = f"この場面では、{action}と記録しています。"
        axes.append(dict(scope="in_this_record", title=action + "場面", node_refs=[f"n{index}"],
                         criterion=criterion, description=criterion + f"そのとき、{memo}と記録しています。"))
        proofs.append(dict(factor=action + "場面", records=[records[i]], contrasts=[], roots=sorted(citations[i])))
    assert joins(artifact, axes, proofs)
    for i in range(len(proofs)):
        for key in ("title", "criterion", "description"):
            altered = deepcopy(axes)
            altered[i][key] += "本人の補足"
            assert not joins(artifact, altered, proofs)
        for key in ("roots", "records"):
            altered = deepcopy(proofs)
            altered[i][key][0] += "別"
            assert not joins(artifact, axes, altered)
    proofs[0]["contrasts"][0]["different_choices"] = False
    assert not joins(artifact, axes, proofs)


def test_no_subset_or_incomplete_confirmation_qualifies():
    rows = EXTENDED + [("家族に迷惑をかけたくなくて、", "会議室で原稿を書きました。", ["仕事"])]
    fields = [_field(i+1, i//2+1, value, ("memo", "memo_action")[i % 2])
              for i, value in enumerate(part for row in rows for part in row[:2])]
    origins = {f["field"]: [("RECORDED", f["text"])] for f in fields}
    assert not list(structures({"fields": fields}, origins, set()))
    for size in (5, 6, 7, 8):
        material = {"fields": fields[:2*size]}
        assert len(list(structures(material, origins, set()))) == 1
        assert not list(structures(material, origins, {size}))
        for i in range(1, 2*size+1):
            for bad in ([], [("PERSON_WISH", fields[i-1]["text"])], [("RECORDED", "一部")]):
                assert not list(structures(material, {**origins, i: bad}, set()))


def test_reader_keeps_the_same_comparisons_when_extra_accounts_share_the_same_layout():
    from cocolon_meaning_experience_engine.cores.analysis.activity_place_groups import reconstruct
    rows = [DRAFTS[i] for i in (0, 1, 3, 5, 2, 4)]
    texts = [m + a for m, a, _ in rows]
    expected = compare_places(texts, [t for _, _, (t,) in rows])
    nodes = [dict(explanation="\n".join(texts[j] for j in group), evidence_badge_count=len(group), title=title)
             for group, title in zip(expected["groups"], expected["labels"], strict=True)]
    restored = [result for result, _, _ in reconstruct(nodes)]
    assert len(restored) == 2
    for result in restored:
        for key in ("description", "detail", "captions", "summaries", "details"):
            assert result[key] == expected[key]


@pytest.mark.parametrize("last", [
    "一人で集中したくて、自宅でレポートを書きました。",
    "一人で集中したくて、家でレポートを書きました。",
    "一人で集中したくて、母が図書館でレポートを書きました。",
    "一人で集中したくて、図書館でレポートを書きたかった。",
    "一人で食べたくて、図書館でレポートを書きました。",
    "一人で集中したくて、図書館で原稿を書きました。",
])
def test_unverified_or_redundant_place_is_not_a_contrast(last):
    texts = [m + a for m, a, _ in REPORTS[:4]] + [last]
    assert not compare_places(texts, [None] * len(texts))
