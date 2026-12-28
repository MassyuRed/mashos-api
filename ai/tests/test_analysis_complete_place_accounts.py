"""Whole accounts retain one or two evidence fields per record, even on shared points."""
from copy import deepcopy
from itertools import pairwise
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_place_groups import account_roots
from cocolon_meaning_experience_engine.cores.analysis.activity_places import read, structures
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
    REVIEW_KEY, reconcile_admitted_structure_order,
)
import test_analysis_consultation_turns as turns
from test_analysis_activity_place_groups import _capture, _save
from test_analysis_activity_places import _field
from test_emlis_premium_place_map import _stored

PIANO = [
    ("家では音を出せなかったので、音楽室でピアノを弾きました。", "", ["趣味"]),
    ("音楽室でピアノを弾いたのは、先生と確認しながら練習したかったからです。", "", ["学習"]),
    ("家族に迷惑をかけたくなくて、スタジオでピアノを弾きました。", "", ["趣味"]),
    ("一人で練習したくて、練習室でピアノを弾きました。", "", ["学習"]),
    ("音楽室が閉まっていたので、ホールでピアノを弾きました。", "", ["趣味", "学習"]),
]

MORE = [
    ("人混みを避けたくて、", "書斎でピアノを弾きました。", ["趣味", "学習"]),
    ("", "友人と相談しながら練習したくて、スタジオでピアノを弾きました。", ["趣味"]),
    ("家が騒がしかったので、", "音楽室でピアノを弾きました。", ["学習"]),
]


def _source_choices(monkeypatch):
    packet = turns.packet

    def first(prepared, nodes):
        selected = [[[(field, quote.partition("、")[0]) for field, quote in unit] for unit in units] for units in nodes]
        return packet(prepared, selected)

    monkeypatch.setattr(turns, "packet", first)


@pytest.mark.parametrize("rows", [PIANO, PIANO[::-1], PIANO + MORE[:1], PIANO + MORE[:2], PIANO + MORE,
                                  [(a, m, topics) for m, a, topics in PIANO]])
def test_reopen_every_account_with_its_own_place_and_reason(monkeypatch, rows):
    artifacts = _capture(monkeypatch)
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    graph = artifacts[0].graph
    nodes = json.loads(graph.nodes_json)
    assert json.loads(graph.coverage_json)["mapped_count"] == len(rows)
    assert sum(len(n["record_refs"]) for n in nodes) == len(rows)
    assert sum(len(n["evidence_refs"]) for n in nodes) == sum(bool(m)+bool(a) for m, a, t in rows)
    for node in nodes:
        groups = account_roots(node)
        for roots, text in zip(groups, node["explanation"].split("\n"), strict=True):
            m, a, _ = next(row for row in rows if row[0]+row[1] == text)
            assert [r["field_path"] for r in roots] == [name for name, val in [("memo", m), ("memo_action", a)] if val]
    for tier in ("plus", "premium"):
        view, body = map_projection_for_plan(saved, tier)
        assert (view, body) == map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert len(view["nodes"]) == 4 and len(view["edges"]) == 3
        assert "学習と趣味" in body and all(w not in body for w in ("練習できた", "先生に言われ", "いつも"))
        for m, a, labels in rows:
            scene = read(m+a)
            node, = [n for n in view["nodes"] if m+a in n["explanation"].split("\n")]
            for text in (body, node["summary"]):
                assert scene.place in text
                assert scene.reason.removesuffix("かった") in text
                assert all(topic in text or (topic == "学習" and "勉強" in text) for topic in labels)
            if tier == "premium":
                assert scene.reason in node["context"]
            else:
                assert not node["context"]
        if rows == PIANO:
            if tier == "premium":
                assert "趣味でも学習でも、音楽室でピアノを弾きました。" in body
                assert "どんなふうに練習したいか" in body
            else:
                assert "趣味で音楽室を選んだのは、家では音を出せなかったからです。" in body
            assert "先生と確認しながら練習したかったときは音楽室" in body
            assert "一人で練習したかったときは練習室" in body
            assert "音楽室が閉まっていたので、ホールでピアノを弾きました。" in body
    assert original == saved


def test_source_cues_resolve_to_whole_fields_even_for_a_personal_explanation(monkeypatch):
    full = _save(monkeypatch, PIANO)
    _source_choices(monkeypatch)
    bind = turns.bind_reply

    def authored(messages):
        stage, phase, raw = bind(messages)
        if phase == "NODES":
            node = raw["nodes"]["n2"]
            node["node_kind"] = "SELF_POSITION"
            node["units"]["u1"]["source_mode"] = "PERSON_JUDGMENT"
            node["title"] = PIANO[1][0]
        return stage, phase, raw

    monkeypatch.setattr(turns, "bind_reply", authored)
    quoted = _save(monkeypatch, PIANO)
    for tier in ("plus", "premium"):
        assert map_projection_for_plan(quoted, tier)[1] == map_projection_for_plan(full, tier)[1]
    assert sorted(s for n in quoted["nodes"] for s in n["explanation"].split("\n")) == sorted(m for m,a,t in PIANO)


@pytest.mark.parametrize("change", ["actor", "negative", "plan", "correction", "separate", "fragment", "unknown",
                                    "missing", "different", "uncited", "incomplete"])
def test_an_unsupported_activity_cannot_join_other_accounts(change):
    fields = [_field(i, i, m) for i, (m, a, _) in enumerate(PIANO, 1)]
    material = dict(fields=fields, records=[dict(record=i, selected_categories=t)
                                           for i, (_, _, t) in enumerate(PIANO, 1)])
    origins = {i: [("RECORDED", m)] for i, (m, a, t) in enumerate(PIANO, 1)}
    assert list(structures(material, origins, set()))
    if change in ("actor", "negative", "plan", "correction", "separate"):
        fields[0]["text"] = {
            "actor":"家では音を出せなかったので、妹が音楽室でピアノを弾きました。",
            "negative":"家では音を出せなかったので、音楽室でピアノを弾きませんでした。",
            "plan":"家では音を出せなかったので、音楽室でピアノを弾く予定です。",
            "correction":PIANO[0][0]+"訂正、弾きませんでした。",
            "separate":"家では音を出せなかった。音楽室でピアノを弾きました。",
        }[change]
    elif change == "incomplete":
        fields[0]["fragment_is_complete_field"] = False
    else:
        origins[1] = {"fragment":[("RECORDED","家では音を出せなかったので")], "unknown":[(None,PIANO[0][0])],
                      "different":origins[3], "missing":[], "uncited":[("PERSON_WISH", PIANO[0][0])]}[change]
    result = list(structures(material, origins, set()))
    if change in ("fragment", "unknown", "different", "missing", "uncited"):
        # A known occurrence without a verified quote prevents sampling.
        assert not result
    else:
        # An unrelated or invalid occurrence must not erase the other records.
        item, = result
        assert sorted(r["field"] for roots, _, _ in item["scenes"] for r in roots) == [2, 3, 4, 5]
        assert "家では音を出せなかった" not in item["visible"]["description"]


@pytest.mark.parametrize("index,other", [(0, 2), (1, 3), (2, 0), (3, 1), (4, 5)])
def test_only_the_same_entire_selected_setting_can_return(monkeypatch, index, other):
    receive, state, rows, current = _stored(monkeypatch, PIANO + MORE[:1], index)
    response = receive()
    assert response and response["binding"]["witness_ids"] == [rows[i]["id"] for i in (index, other)]
    assert receive(binding=response["binding"]) == response["binding"]
    if index == 4:
        assert "学習と趣味" in response["text"]
    for key, value in (("category", ["仕事"]), ("memo_action", "補足"), ("is_secret", True)):
        old, rows[index][key] = rows[index][key], value
        assert not receive() and not receive(binding=response["binding"])
        rows[index][key] = old
    removed = rows.pop(other)
    assert not receive() and not receive(binding=response["binding"])
    rows.insert(other, removed)
    for n in state["private"]["graph"]["nodes"]:
        for root in n["evidence_refs"]:
            old, root["source_envelope_id"] = root["source_envelope_id"], "unrelated"
            assert not receive()
            root["source_envelope_id"] = old
    assert not receive(answers=("この話ではありません。",))


def test_previous_choice_remains_attached_when_a_point_gains_a_second_account(monkeypatch):
    artifacts = _capture(monkeypatch)
    for size in range(2, 9):
        _save(monkeypatch, (PIANO + MORE)[:size])
    for old, current in pairwise(artifacts):
        axes = json.loads(old.graph.overview_json)["primary_structures"]
        proof = json.loads(old.graph.meaning_review_json)[REVIEW_KEY]
        assert reconcile_admitted_structure_order(current, axes, proof)
        altered = deepcopy(proof)
        altered[0]["roots"][0] += "別"
        assert not reconcile_admitted_structure_order(current, axes, altered)


def test_personal_explanation_requires_an_explicit_action_and_the_complete_original():
    fields = [_field(i, i, m) for i, (m, a, _) in enumerate(PIANO, 1)]
    material = dict(fields=fields, records=[dict(record=i, selected_categories=t)
                                           for i, (_, _, t) in enumerate(PIANO, 1)])
    origins = {i: [("RECORDED", m)] for i, (m, a, t) in enumerate(PIANO, 1)}
    original = PIANO[1][0]
    origins[2] = [("PERSON_JUDGMENT", original)]
    unit = dict(source_mode="PERSON_JUDGMENT", unknowns=[], evidence=[dict(field=2, quote=original)])
    node = dict(perspective="SELF", node_kind="SELF_POSITION", title=original, units=[unit])
    assert list(structures(material, origins, set(), nodes=[node]))
    for altered in (dict(node, title="先生と確認した。"), dict(node, perspective="OTHER"),
                    dict(node, units=[dict(unit, evidence=[dict(field=4, quote=original)])]),
                    dict(node, units=[dict(unit, unknowns=[{"source_field": 2}])]),
                    dict(node, units=[dict(unit, source_mode="PERSON_WISH")])):
        assert not list(structures(material, origins, set(), nodes=[altered]))
    for mode in ("PERSON_WISH", "DECIDED_PLAN", None):
        changes = {**origins, 2: [(mode, original)]}
        assert not list(structures(material, changes, set(), nodes=[node]))
    for incomplete in ("音楽室でピアノを弾いたのは", "先生と確認しながら練習したかったからです。"):
        changes = {**origins, 2: [("PERSON_JUDGMENT", incomplete)]}
        assert not list(structures(material, changes, set(), nodes=[node]))
