"""A failed leaf cannot turn stale content into a new map."""

import asyncio
from dataclasses import replace

from fastapi import HTTPException
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as service
import analysis_model_source as model_source
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
from test_analysis_commitment_distinction import ACTION
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import _merge_snapshot, choice_sql_source, merge_artifact, response  # noqa: F401
from test_analysis_ordinary_structures import _bind_ordinarily


@pytest.mark.parametrize('target_tier', ['plus', 'premium'])
def test_leaf_plan_failure_rechecks_previous_evidence_and_added_records(choice_sql_source, monkeypatch, target_tier):
    db = choice_sql_source
    sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    inputs = (
        ('対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。', ACTION),
        ('静かに過ごしたくて、私は夕方の予定を見送った。', ''),
        ('夜の予定を取り下げたら、家でゆっくり食べられた。', ''),
    )
    for i, (member, (thought, action)) in enumerate(zip(source_snapshot(3)['members'], inputs, strict=True)):
        original = member['original']
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [original['id'], OWNER, f'2026-11-{11 + i:02d}T01:00:00', thought, action,
             original['category'], original['emotions'], '[]'])

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        saved = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof, "
                         "private_evidence->'graph'->'meaning_review'->'original_scoped_commitment_roots' as scoped, "
                         "private_evidence->'source_members' as members "
                         'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                         [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=saved['rows'])

    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setattr(model_source, 'is_semantic_analysis_model_source', lambda source: source is not None)
    monkeypatch.setattr(model_source, 'analysis_model_prompt_version', lambda _: core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    monkeypatch.setattr(model_source, 'analysis_model_primary_structure_reading', lambda _: 'karen.v3')
    monkeypatch.setattr(model_source, 'require_current_analysis_model_source', lambda _: None)
    monkeypatch.setattr(service, '_v24_history_uses_per_phase', AsyncMock(return_value=False))
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    async def check():
        snapshot = await service._rpc('analysis_cumulative_source_snapshot', {'p_user_id': OWNER})
        stage = _merge_snapshot(snapshot)
        packet = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), commitment=True)
        output = core.build_semantic_stage(stage, response(stage, packet))
        monkeypatch.setattr(service, '_semantic_history_map', AsyncMock(return_value=(output.artifact, output.coverage)))
        source = object()
        previous = await service.ensure_map(OWNER, model_source=source)
        assert len(previous['meta']['overview']['primary_structures']) == 2
        assert 'code' not in db.query("update public.profiles set subscription_tier='free' where id=$1", [OWNER])
        new = (('窓口が開いていたときは、私は手渡しを選びました。', ''),
               ('午後に窓口が閉まっていた時は、私は手渡しを選びませんでした。', ''))
        for i, (memo, action) in enumerate(new):
            row = source_snapshot(5)['members'][i + 3]['original']
            assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
                [row['id'], OWNER, f'2026-11-{14+i}T01:00:00', memo, action, row['category'], row['emotions'], '[]'])
        assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1',
                                      [OWNER, target_tier])

        async def unavailable(*args, **kwargs):
            try:
                raise model_source.MapAcquisitionFailure('LEAF', 'PLAN', 'http_status', 503)
            except RuntimeError:
                raise HTTPException(503, 'analysis_model_source_unavailable') from None

        monkeypatch.setattr(service, '_v24_history_uses_per_phase', AsyncMock(return_value=True))
        monkeypatch.setattr(service, '_semantic_history_map', unavailable)
        current = await service.ensure_map(OWNER, force=True, model_source=source)
        assert current['refreshed'] and current['report_id'] != previous['report_id']
        assert [axis['scope'] for axis in current['meta']['overview']['primary_structures']] == [
            'in_this_record', 'across_records', 'across_records']
        assert '手渡し' in current['content_text']
        saved = await service.ensure_map(OWNER, ensure=False)
        detail, tier, _ = await service.read_watashi_map_report(OWNER, current['report_id'])
        assert tier == target_tier
        detail, scoped = service.map_report_for_plan(detail, tier)
        assert scoped
        assert saved['report_id'] == detail['id'] == current['report_id']
        assert saved['content_text'] == detail['content_text'] == current['content_text']
        assert saved['meta'] == detail['content_json']['watashiMap'] == current['meta']

    asyncio.run(check())

def test_independent_original_comparison_proves_current_sources_and_rejects_edits():
    from test_analysis_named_contacts import _prepare
    from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history

    records = [('晴れていたときは、私は自転車を選びました。', ''),
               ('雨が降っていた時は、私は自転車を選びませんでした。', '')]
    parent = _prepare(records + [('近くの景色を眺めた。', '')] * 46)
    artifact, coverage = read_original_history(parent)
    assert coverage['processed_count'] == 48 and coverage['mapped_count'] == 2
    private = artifact.private_evidence()
    review = private['graph']['meaning_review']
    assert 'node_local_plan' not in review and 'history_synthesis' not in review
    assert private['response_sha256'] is None and private['messages_sha256'] is None
    assert len(private['source_members']) == review['original_history']['reviewed_count'] == 48
    assert '自転車' in artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text']
    saved = dict(members=private['source_members'], proof=review[REVIEW_KEY])
    assert read_original_history(parent, saved)
    saved['members'][0]['source_commitment'] = 'different'
    assert read_original_history(parent, saved) is None
    assert read_original_history(replace(parent, active_source_updates=True)) is None
    assert read_original_history(replace(parent, map_correction_sources_json='[{}]')) is None
    assert read_original_history(_prepare([('今日は晴れ。', ''), ('駅へ行った。', '')])) is None
    assert read_original_history(_prepare([('友人は晴れていたときは、自転車を選びました。', ''), records[1]])) is None
    with pytest.raises(core.AnalysisSemanticMapError):
        read_original_history(replace(parent, source_guard='other'))


@pytest.mark.parametrize('kind,phase,stage,status', [
    ('DIRECT', 'PLAN', 'http_status', 503), ('LEAF', 'NODES', 'http_status', 503),
    ('MERGE', 'PLAN', 'http_status', 503), ('LEAF', 'PLAN', 'http_status', 401),
    ('LEAF', 'PLAN', 'transport', 0), ('LEAF', 'PLAN', 'bridge_unavailable', 200),
])
def test_other_failures_are_not_reinterpreted(monkeypatch, kind, phase, stage, status):
    async def failed(*args, **kwargs):
        try:
            raise model_source.MapAcquisitionFailure(kind, phase, stage, status)
        except RuntimeError:
            raise HTTPException(503, 'analysis_model_source_unavailable') from None

    monkeypatch.setattr(service, '_semantic_history_map', failed)
    with pytest.raises(HTTPException) as error:
        asyncio.run(service._read_current_history_map(object(), None, per_phase=True,
                                                       current_row=None, monthly=False, tier='plus'))
    assert error.value.status_code == 503
