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


def _reports_at(places, order, *, topic=None):
    rows = []
    for index in order:
        memo, _, categories = REPORTS[index]
        rows.append((memo, places[index] + "でレポートを書きました。", [topic] if topic else categories))
    return rows


_LOCATIONS = ("自宅", "会議室", "自宅", "カフェ")


@pytest.mark.parametrize(
    "places,order,topic",
    [
        (_LOCATIONS, [0, 1, 2], None),
        (_LOCATIONS, [0, 2, 1, 3], None),
        (_LOCATIONS, [3, 1, 2, 0], None),
        (("自宅", "会議室", "自宅", "会議室"), [0, 1, 2, 3], "仕事"),
        (("図書館",) * 4, [0, 1, 2, 3], "学習"),
    ],
)
def test_repeat_keeps_each_reason_and_each_comparison(monkeypatch, places, order, topic):
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
        REVIEW_KEY, reconcile_admitted_structure_order,
    )
    from test_analysis_named_contacts import maps

    artifacts = []
    build = maps.build_semantic_map

    def capture(*args, **kwargs):
        artifact, coverage = build(*args, **kwargs)
        artifacts.append(artifact)
        return artifact, coverage

    monkeypatch.setattr(maps, "build_semantic_map", capture)
    rows = _reports_at(places, order, topic=topic)
    for size in range(2, len(rows) + 1):
        saved = _save(monkeypatch, rows[:size])
    for earlier, current in pairwise(artifacts):
        axes = json.loads(earlier.graph.overview_json)["primary_structures"]
        proofs = json.loads(earlier.graph.meaning_review_json)[REVIEW_KEY]
        original = deepcopy(proofs)
        assert reconcile_admitted_structure_order(current, axes, proofs)
        assert original == proofs
        for key in ("roots", "factor"):
            altered = deepcopy(proofs)
            if key == "roots":
                altered[0][key][0] += "別"
            else:
                altered[0][key] += "別"
            assert reconcile_admitted_structure_order(current, axes, altered) is None
        if len(axes[0]["node_refs"]) == 2:
            changed = [dict(axes[0], description=axes[0]["description"] + "別の事情です。")]
            assert reconcile_admitted_structure_order(current, changed, proofs) is None
    graph = artifacts[-1].graph
    proof, = json.loads(graph.meaning_review_json)[REVIEW_KEY]
    nodes = json.loads(graph.nodes_json)
    loc = {node["record_refs"][0]: places[i] for node, i in zip(nodes, order, strict=True)}
    assert len(proof["contrasts"]) == len(rows) * (len(rows) - 1) // 2
    for link in proof["contrasts"]:
        a, b = link["records"]
        assert link["different_choices"] == (loc[a] != loc[b])
    texts = [m + a for m, a, _ in rows]
    scenes = [read(text) for text in texts]
    original = deepcopy(saved)
    for tier in ("plus", "premium"):
        view, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (view, body)
        assert len(view["edges"]) == len(rows) - 1
        assert len({node["title"] for node in view["nodes"]}) == len(rows)
        assert [node["explanation"] for node in view["nodes"]] == texts
        for i, scene in enumerate(scenes):
            point = view["nodes"][i]
            assert scene.reason in point["summary"] and scene.place in point["title"]
            assert scene.reason in body and scene.place in body
            assert point["context"] == (["選んだ理由", scene.reason] if tier == "premium" else [])
            for j, edge in enumerate(view["edges"]):
                assert (scene.reason in edge["explanation"]) == (i in (j, j + 1))
        if order in ([0, 1, 2], [0, 2, 1, 3]):
            if tier == "plus":
                assert "仕事では一人で集中したかったからで、勉強では静かな場所で作業したかったからです。" in body
            else:
                assert "自宅を選んだ理由は、場面によって違っていました。" in body
        assert all(word not in body for word in ("いつも", "集中できた", "相談できた"))
    assert saved == original


def test_repeated_places_do_not_license_sampling_or_weaker_evidence():
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import structures
    from test_analysis_activity_places import _field

    rows = _reports_at(_LOCATIONS, [0, 1, 2, 3])
    fields = [_field(i + 1, i // 2 + 1, value, ("memo", "memo_action")[i % 2])
              for i, value in enumerate(part for row in rows for part in row[:2])]
    origins = {f["field"]: [("RECORDED", f["text"])] for f in fields}
    source = {"fields": fields}
    assert len(list(structures(source, origins, set()))) == 1
    assert not list(structures(source, origins, {3}))
    assert not list(structures(source, {**origins, 5: origins[1]}, set()))
    assert not list(structures(source, {**origins, 6: []}, set()))
    fifth = _field(9, 5, "後輩と相談しながら書きたくて、食堂でレポートを書きました。")
    assert read(fifth["text"])
    assert not list(structures({"fields": fields + [fifth]},
                               {**origins, 9: [("RECORDED", fifth["text"])]}, set()))


def test_complete_thought_is_reviewed_before_the_repeat_can_be_compared():
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import (
        preview_repeated_places, structures,
    )
    from test_analysis_activity_places import _field

    fields, nodes = [], []
    for i, (memo, action, _) in enumerate(_reports_at(_LOCATIONS, [0, 1, 2])):
        thought = _field(2 * i + 1, i + 1, memo)
        event = _field(2 * i + 2, i + 1, action, "memo_action")
        fields.extend([thought, event])
        unit = dict(source_mode="RECORDED",
                    unknowns=[dict(source_field=thought["field"], source_quote=memo)],
                    evidence=[dict(field=f["field"], quote=f["text"]) for f in (thought, event)])
        nodes.append(dict(perspective="SELF", units=[unit, deepcopy(unit)] if i == 0 else [unit]))
    source = {"fields": fields}
    original = deepcopy(nodes)

    def compared(values):
        origins = {}
        for node in values:
            for unit in node["units"]:
                mode = unit["source_mode"] if node["perspective"] == "SELF" and not unit["unknowns"] else None
                for root in unit["evidence"]:
                    origins.setdefault(root["field"], []).append((mode, root["quote"]))
        return any(c.get("place_captions") for c in structures(source, origins, set(), nodes=values))

    assert not compared(nodes)
    reviewed = preview_repeated_places(source, nodes)
    assert compared(reviewed)
    assert original == nodes
    # Even one remaining OPEN qualification must prevent a full comparison.
    unresolved = deepcopy(reviewed)
    unresolved[0]["units"][0] = nodes[0]["units"][0]
    assert not compared(unresolved)
    for change in ("other", "fragment", "wrong-action", "unknown-action", "wish", "missing"):
        altered = deepcopy(nodes)
        unit = altered[-1]["units"][0]
        if change == "other":
            altered[-1]["perspective"] = "OTHER"
        elif change == "fragment":
            unit["unknowns"][0]["source_quote"] = fields[4]["text"][:-1]
        elif change == "wrong-action":
            unit["evidence"][1]["field"] = 2
        elif change == "unknown-action":
            unit["unknowns"] = [dict(source_field=6, source_quote=fields[5]["text"])]
        elif change == "wish":
            unit["source_mode"] = "PERSON_WISH"
        else:
            unit["evidence"].pop()
        assert not compared(preview_repeated_places(source, altered))


DIARIES = [
    ('ひとりで集中したいので、', '自宅で日記を書いた。', ['仕事']),
    ('家族に迷惑をかけたくなくて、', '書斎で日記を書いた。', ['仕事']),
    ('一人で集中したくて、', 'カフェで日記を書いた。', ['趣味']),
    ('静かな場所で書きたくて、', '図書館で日記を書いた。', ['趣味']),
]


@pytest.mark.parametrize('rows', [DIARIES[::2], DIARIES[:3], DIARIES])
def test_same_reason_across_settings_survives_reread(monkeypatch, rows):
    saved = _save(monkeypatch, rows)
    for plan in ('plus', 'premium'):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), plan)
        assert len(graph['edges']) == len(rows) - 1
        assert [n['explanation'] for n in graph['nodes']] == [m+a for m,a,_ in rows]
        assert all(x in body for x in ('仕事', '自宅', '趣味', 'カフェ', '一人で集中したかった'))
        assert '集中できた' not in body
        if plan == 'premium':
            assert '仕事では自宅で、趣味ではカフェで日記を書きました' in body
            assert body.count('一人で集中したかった') == 1


@pytest.mark.parametrize('last', [None, '仕事'])
def test_missing_or_same_topic_cannot_create_a_new_context(last):
    assert not compare_places([m+a for m,a,_ in DIARIES[:3]], ['仕事','仕事',last])
