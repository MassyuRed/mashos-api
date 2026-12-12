"""An ordinary comparison may replace a same-source map with individual scenes."""

import asyncio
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


def test_refresh_requires_an_independent_visible_comparison():
    def graph(*axes):
        return {'wire_kind': 'watashi.map.v3', 'overview': {'primary_structures': list(axes)}}

    scene = {'title': '作業を引き受けた場面', 'scope': 'in_this_record',
             'criterion': '対応できる作業を伝えました。'}
    comparison = {'title': '引き受ける範囲を分けた場面', 'scope': 'across_records',
                  'criterion': '仕事の区切りを見て、返事を分けています。'}
    records = ['record-one', 'record-two']
    roots = ['evidence-one', 'evidence-two']
    proof = dict(title=comparison['title'], factor='仕事の区切り', records=records, roots=roots,
                 contrasts=[dict(records=records, roots=roots, different_choices=True)])

    adds = service._adds_proven_map_comparison
    assert adds(graph(scene), graph(comparison, scene), [proof])
    assert adds(graph(scene), graph(comparison), [proof])
    assert not adds(graph(scene), graph(scene), [proof])
    assert not adds(graph(comparison, scene), graph(comparison, scene), [proof])
    assert not adds(graph(scene), graph(comparison), [dict(proof, contrasts=[])])
    assert not adds(graph(scene), graph(comparison), [dict(proof, records=records[:1])])


@pytest.mark.parametrize('target_tier', ['plus', 'premium'])
def test_same_source_plus_refresh_saves_and_rereads_a_wider_comparison(choice_sql_source, monkeypatch, target_tier):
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
        saved = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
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
        previous_packet = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True),
                                           commitment=True, ordinary=False)
        ordinary_packet = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), commitment=True)
        outcomes = [core.build_semantic_stage(stage, response(stage, packet))
                    for packet in (previous_packet, ordinary_packet)]
        monkeypatch.setattr(service, '_semantic_history_map', AsyncMock(side_effect=[
            (output.artifact, output.coverage) for output in outcomes]))
        source = object()
        previous = await service.ensure_map(OWNER, model_source=source)
        assert [axis['scope'] for axis in previous['meta']['overview']['primary_structures']] == ['in_this_record']
        assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1',
                                      [OWNER, target_tier])
        inherited = await service.ensure_map(OWNER, ensure=False)
        assert inherited['report_id'] == previous['report_id']
        assert inherited['meta'] == previous['meta']
        assert inherited['content_text'] == previous['content_text']
        current = await service.ensure_map(OWNER, force=True, model_source=source)
        assert current['refreshed'] and current['report_id'] != previous['report_id']
        assert [axis['scope'] for axis in current['meta']['overview']['primary_structures']] == [
            'in_this_record', 'across_records']
        saved = await service.ensure_map(OWNER, ensure=False)
        detail, tier, _ = await service.read_watashi_map_report(OWNER, current['report_id'])
        assert tier == target_tier
        detail, scoped = service.map_report_for_plan(detail, tier)
        assert scoped
        assert saved['report_id'] == detail['id'] == current['report_id']
        assert saved['content_text'] == detail['content_text'] == current['content_text']
        assert saved['meta'] == detail['content_json']['watashiMap'] == current['meta']

    asyncio.run(check())
