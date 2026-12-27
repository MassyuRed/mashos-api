"""A different environment must not detach a purpose from its place."""
from copy import deepcopy
import json
from itertools import pairwise
import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import read, PLACE_EDGE
from cocolon_meaning_experience_engine.cores.analysis.activity_series import compare_places
from test_analysis_place_purposes import _save

REPORTS = [('一人で集中したくて、','自宅でレポートを書きました。',['仕事']),('同僚と相談しながら書きたくて、','会議室でレポートを書きました。',['仕事']),('静かな場所で作業したくて、','図書館でレポートを書きました。',['学習']),('混雑を避けたくて、','カフェでレポートを書きました。',['学習'])]


@pytest.mark.parametrize('size', [3, 4])
@pytest.mark.parametrize('reverse', [False, True])
def test_every_scene_survives_projection(monkeypatch, size, reverse):
    rows = REPORTS[:size]
    if reverse:
        rows.reverse()
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, plan)
        assert text == graph['overview']['summary']
        assert len(graph['edges']) == size - 1
        assert '仕事' in text and '勉強' in text and '集中できた' not in text
        for index, (node, (memo, action, labels)) in enumerate(zip(graph['nodes'], rows, strict=True)):
            scene = read(memo + action)
            assert node['explanation'] == memo + action
            assert node['context'] == (['選んだ理由', scene.reason] if plan == 'premium' else [])
            assert labels[0] in node['title']
            for field in (text, node['summary']):
                assert scene.reason in field and scene.place in field
            for i, edge in enumerate(graph['edges']):
                assert edge['label'] == PLACE_EDGE
                assert (scene.reason in edge['explanation']) == (index in (i, i+1))
    assert original == saved
    for key, field in [('nodes', 'title'), ('nodes', 'explanation'), ('edges', 'explanation'), ('edges', 'label')]:
        changed = deepcopy(saved)
        changed[key][1][field] += '別'
        assert map_projection_for_plan(changed, 'premium') == map_projection_for_plan(changed, 'plus')


@pytest.mark.parametrize('bad', [
    '一人で食べたかったので、図書館でレポートを書きました。',
    '静かな場所で作業したくて、家でレポートを書きました。',
    '一人で集中したくて、図書館でレポートを書きました。',
    '静かな場所で作業したくて、図書館で原稿を書きました。',
    '静かな場所で作業したくて、図書館でレポートを書く予定です。',
    '静かな場所で作業したくて、母が図書館でレポートを書きました。',
])
def test_no_false_contrast(bad):
    assert not compare_places([m+a for m,a,_ in REPORTS[:2]]+[bad], ['仕事']*3)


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
        _save(monkeypatch, REPORTS[:size])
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


@pytest.mark.parametrize("purpose", ["一人で集中したかったので、", "一人で集中したくて、"])
@pytest.mark.parametrize("event", ["自宅で英語の勉強をしました。", "自宅で自習しました。"])
def test_study_remains_a_compatible_purpose(purpose, event):
    assert read(purpose + event)
