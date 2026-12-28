"""A later, direct map correction takes precedence only for its source records."""
import json
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import analysis_cumulative_service as maps
import analysis_map_correction_service as direct
import analysis_observed_service as observed
import analysis_semantic_map as semantic
import emlis_current_map_explanations as overlay
import emlis_interpretation_updates as updates
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as admission
from test_eius_map_paragraphs import OWNER, checked, install, run, save
from test_eius_map_paragraphs import consent as consent  # noqa: PLC0414
from test_eius_map_paragraphs import saved_map_source as saved_map_source  # noqa: PLC0414
from test_eius_map_paragraphs import sql_source as sql_source  # noqa: PLC0414


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_comment_on_a_saved_paragraph_is_bound_to_its_own_inputs(saved_map_source, monkeypatch, tier, consent):
    consent(OWNER)
    db, rpc, other, originals, _ = saved_map_source
    install(db)
    checked(db, "insert into emlis_health_consent.test_grant values ($1)", [OWNER])
    checked(db, "update public.profiles set subscription_tier=$1 where id=$2", [tier, OWNER])
    monkeypatch.setattr(observed, "_rpc", rpc)
    monkeypatch.setattr(observed, "observed_mode", lambda: "development")
    monkeypatch.setattr(maps, "request_map_refresh", AsyncMock(return_value="queued"))

    def snapshot():
        return run(rpc("analysis_cumulative_source_snapshot", dict(p_user_id=OWNER)))

    def material():
        prepared = semantic.prepare_semantic_map(
            OWNER, snapshot(), prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
            primary_structures="karen.v3")
        return dict(map_corrections=json.loads(prepared.map_correction_sources_json or "[]"))

    graph = save(rpc, snapshot())
    current = run(maps.ensure_map(OWNER, ensure=False))
    text = current["meta"]["overview"]["primary_structures"][0]["description"]
    command = dict(artifact_ref=graph["projection_of"], kind="structure", ref="s1", field="description",
                   target_text=text, explanation="その受け取り方は違います。", idempotency_key="scope-test")
    result = run(direct.submit_map_correction(OWNER, command))
    assert result["source_state"] == "ACTIVE"
    assert run(direct.submit_map_correction(OWNER, command))["correction_id"] == result["correction_id"]
    saved = material()
    assert len(saved["map_corrections"]) == 1
    refs = {item["id"] for item in originals[:2]}
    assert overlay._directly_corrected(OWNER, saved) == refs
    with pytest.raises(ValueError):
        overlay._directly_corrected(other, saved)
    saved["map_corrections"][0]["cohort_refs"].append(originals[2]["id"])
    with pytest.raises(ValueError):
        overlay._directly_corrected(OWNER, saved)
    checked(db, "update public.emotions set memo=memo || '追記' where id=$1", [originals[2]["id"]])
    assert overlay._directly_corrected(OWNER, material()) == refs
    checked(db, "update public.emotions set memo=memo || '変更' where id=$1", [originals[0]["id"]])
    assert snapshot()["map_corrections"][0]["source_state"] == "STALE"
    assert not overlay._directly_corrected(OWNER, material())
    history, = run(maps.read_maps(OWNER, history=True))["items"]
    assert history["content_json"]["watashiMap"] == graph


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("ambiguity", ["direct", "shared", "withdrawn", "none"])
def test_ambiguous_or_replaced_explanation_never_changes_the_other_section(monkeypatch, tier, ambiguity):
    ids = [str(uuid4()) for _ in range(4)]
    titles = ["仕事が入ったので、私は当番を断りました。", "時間があったので、私は当番を断りませんでした。",
              "予算があったので、私は印刷機を買いました。", "予算がなかったので、私は印刷機を買いませんでした。"]
    nodes = [dict(node_ref=f"n{i}", title=text, explanation=text, node_kind="CHOICE_OUTPUT")
             for i, text in enumerate(titles)]
    private = [dict(n, perspective="SELF", record_refs=[rid], evidence_refs=[
        dict(field_path="memo", scalar_start=0, scalar_end=len(n["title"]),
             literal_sha256=sha256(n["title"].encode("utf-8")).hexdigest())]) for n, rid in zip(nodes, ids)]
    sections = [dict(scope="across_records", title=title, node_refs=[f"n{i}", f"n{i+1}"],
                     description=titles[i] + titles[i+1]) for i, title in ((0, "当番のこと"), (2, "印刷機のこと"))]
    edges = [dict(from_ref=axis["node_refs"][0], to_ref=axis["node_refs"][1],
                  relation_kind="CONTEXT_CONTRAST", explanation=axis["description"]) for axis in sections]
    graph = dict(nodes=nodes, edges=edges, overview=dict(primary_structures=sections))
    saved = dict(nodes=private)
    if ambiguity == "direct":
        source = dict(owner_scope=OWNER, source_state="ACTIVE",
                      target_context=dict(cohort=[dict(record_ref=ids[0]), dict(record_ref=ids[1])]))
        saved["map_corrections"] = [dict(source=source, cohort_refs=ids[:2])]
    if ambiguity == "shared":
        sections.append(dict(scope="across_records", title="別の比較", node_refs=["n0", "n1", "n4"],
                             description="別の場面についての説明です。"))
    reasons = {ids[0]: "当番を断ったのは、休みたかったからです。",
               ids[2]: "印刷機を買ったのは、家でも版画を刷りたかったからです。"}
    requested = []

    async def context(owner, inputs):
        requested.append(inputs)
        assert owner == OWNER
        rows = [dict(input_id=rid, explanation=reasons[rid], disputed=False) for rid in inputs if rid in reasons]
        return rows if ambiguity != "withdrawn" or len(requested) == 1 else []

    async def visible(owner, inputs):
        assert owner == OWNER
        return {rid: dict(memo=titles[ids.index(rid)]) for rid in inputs}

    monkeypatch.setattr(maps, "_saved_branch_review", AsyncMock(return_value=saved))
    monkeypatch.setattr(updates, "read_context", context)
    monkeypatch.setattr(overlay, "_visible_records", visible)
    result = run(overlay._with_reasons(OWNER, "report", graph, tier))
    if ambiguity == "withdrawn":
        assert result is graph
        return
    if ambiguity != "none":
        assert all(ids[0] not in batch for batch in requested)
        assert all(ids[3] in batch for batch in requested)
        assert "休みたかった" not in str(result)
        assert result["nodes"][0] == nodes[0] and result["edges"][0] == edges[0]
    else:
        assert "休みたかった" in result["nodes"][0]["explanation"]
    assert "家でも版画を刷りたかった" in result["overview"]["summary"]
    assert "家でも版画を刷りたかった" in result["nodes"][2]["explanation"]
    assert "家でも版画を刷りたかった" in result["edges"][1]["explanation"]
    assert "家でも版画を刷りたかった" not in str(graph)
