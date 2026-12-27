"""Reconcile literal single-record headings only when every quotation remains."""

import json
from copy import deepcopy

import analysis_cumulative_service as service
from test_analysis_activity_series import READING
from test_analysis_named_contacts import maps
from test_analysis_timing_purposes import _save


def test_three_quoted_scenes_can_be_read_as_one_without_losing_evidence(monkeypatch):
    compiled = []
    build = maps.build_semantic_map

    def capture(*args, **kwargs):
        artifact, coverage = build(*args, **kwargs)
        compiled.append(artifact)
        return artifact, coverage

    monkeypatch.setattr(maps, "build_semantic_map", capture)
    _save(monkeypatch, READING)
    (artifact,) = compiled
    axes, proofs = [], []
    for node, (memo, action, _) in zip(
        json.loads(artifact.graph.nodes_json), READING, strict=True
    ):
        memo = memo.removesuffix("、")
        action = action.removesuffix("。")
        criterion = f"この場面では、{action}と記録しています。"
        axes.append(
            {
                "scope": "in_this_record",
                "title": action + "場面",
                "criterion": criterion,
                "description": criterion + f"そのとき、{memo}と記録しています。",
                "node_refs": [node["node_ref"]],
            }
        )
        proofs.append(
            {
                "factor": action + "場面",
                "records": node["record_refs"],
                "contrasts": [],
                "roots": sorted(ref["evidence_id"] for ref in node["evidence_refs"]),
            }
        )
    joins = service._joins_quoted_activity_scenes
    assert joins(artifact, axes, proofs)
    assert not joins(artifact, axes, proofs[::-1])
    assert not joins(artifact, axes[1:], proofs[1:])
    assert not joins(artifact, axes, None)
    for i in range(3):
        altered = deepcopy(axes)
        altered[i]["description"] += "本人の補足です。"
        assert not joins(artifact, altered, proofs)
        changed = deepcopy(proofs)
        changed[i]["roots"][0] = "different"
        assert not joins(artifact, axes, changed)
        changed = deepcopy(proofs)
        changed[i]["records"][0] = "different"
        assert not joins(artifact, axes, changed)
