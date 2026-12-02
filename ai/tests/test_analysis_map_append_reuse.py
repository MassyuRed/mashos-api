"""Normal worker saves qualify append reuse and retain the real author receipt."""
import asyncio
from datetime import datetime, timedelta
import json

import httpx
import pytest

import analysis_cumulative_service as cumulative
import analysis_job_progress as progress
import analysis_merge_wire as wire
import analysis_model_source as sources
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_analysis_v24_direct_capacity_recovery import bind_reply


@pytest.mark.parametrize('change', ['append', 'plus-append', 'edited', 'source', 'tier', 'epoch', 'expired'])
def test_worker_reuses_only_unchanged_leaf_receipts(monkeypatch, sql_source, choice_sql_source, change):
    import astor_job_queue as queue
    import astor_worker as worker
    from astor_self_structure_report import refresh_myprofile_latest_report
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY

    plus = change == 'plus-append'
    appends = change in {'append', 'plus-append'}
    _, db_rpc = sql_source
    db = choice_sql_source
    sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
    sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
    notes = (['引き出しに入ったので、私は裁縫箱を選んだ。', '引き出しに入らなかったので、私は裁縫箱を選ばなかった。',
             '列の案内を分担できたので、私は募金受付を引き受けた。', '列の案内を分担できなかったので、私は募金受付を引き受けなかった。']
             if plus else ['私は朝に庭の土を見た。', '私は夕方に植木鉢へ水を足した。', '私は窓を開けた。'])
    plan = 'plus' if plus else 'premium'
    snapshot = source_snapshot(len(notes), tier=plan)

    def write(sql, *params):
        result = db.query(sql, list(params))
        assert 'code' not in result, result

    def add_record(index):
        original = snapshot['members'][index]['original']
        write('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            original['id'], OWNER, original['created_at'], notes[index], '',
            original['category'], original['emotions'], '[]')

    write('insert into auth.users values ($1)', OWNER)
    write('insert into public.profiles values ($1, $2)', OWNER, plan)
    add_record(0)
    add_record(1)
    seen, writes = [], []

    async def rpc(name, payload):
        if name == 'analysis_cumulative_commit':
            writes.append(payload)
        result = await db_rpc(name, payload)
        if name == 'analysis_cumulative_source_snapshot' and change == 'epoch' and not writes:
            for key in ('period_end', 'now'):
                result[key] = (datetime.fromisoformat(result[key]) - timedelta(days=1)).isoformat()
        return result

    def model(request):
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, packet = bind_reply(messages)
        material = json.loads((wire.legacy_messages(messages) if wire.is_compact(messages) else messages)[1]['content'])
        seen.append((kind, phase, tuple(material['history_stage']['records'])))
        if plus and (kind, phase) == ('MERGE', 'RELATIONS'):
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=20),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(packet)))]))

    def source(endpoint):
        return sources.SelfHostedSemanticAnalysisModelSource(endpoint=f'https://{endpoint}.invalid/chat/completions',
            model=sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL if plus else 'synthetic-v24',
            api_key='synthetic-only', transport=httpx.MockTransport(model),
            semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)

    fits = sources.semantic_analysis_input_fits
    target_fits = sources.semantic_history_leaf_target_fits
    monkeypatch.setattr(sources, 'semantic_analysis_input_fits',
        lambda stage: type(stage) is not core.AnalysisSemanticMapInput and fits(stage))
    monkeypatch.setattr(sources, 'semantic_history_leaf_target_fits',
        lambda stage: len(stage.record_refs) == 1 and target_fits(stage))
    monkeypatch.setattr(progress, '_map_append_cache', {})
    monkeypatch.setattr(cumulative, '_rpc', rpc)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    if plus:
        monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
        monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
            'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
            [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=result['rows'])

    if plus:
        monkeypatch.setattr('supabase_client.sb_get', previous_proof)

    async def claim_check(*args, **kwargs):
        return None

    monkeypatch.setattr(worker, 'renew_map_job_progress', claim_check)
    monkeypatch.setattr(worker, 'check_map_job_owner', claim_check)
    monkeypatch.setattr(worker, 'map_history_checkpoint', claim_check)
    claim = queue._row_to_job(dict(job_key='myprofile_latest_refresh:' + OWNER,
        job_type='myprofile_latest_refresh_v1', user_id=OWNER, attempts=1, max_attempts=8))

    async def exercise():
        async def generate(candidate):
            if not plus:
                return await worker._run_map_job(claim, cumulative.ensure_map, model_source=candidate)
            monkeypatch.setattr(sources, 'application_analysis_model_source', lambda: candidate)
            assert (await worker._run_map_job(claim, refresh_myprofile_latest_report))['status'] == 'ok'
            return await cumulative.ensure_map(OWNER, ensure=False, paid_only=True)

        phases = core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES
        first_source = source('first')
        first = await generate(first_source)
        assert len(writes) == 1 and first['content_text'] and first['meta']['nodes']
        assert set(progress._map_append_cache) == {OWNER}
        assert seen == ([('LEAF', phase, records) for records in ((1,), (2,)) for phase in phases]
                        + [('MERGE', phase, (1, 2)) for phase in phases])
        seen.clear()
        add_record(2)
        if plus:
            add_record(3)
        if change == 'edited':
            write('update public.emotions set memo=$1 where id=$2',
                '私は午後に土を見た。', snapshot['members'][0]['original']['id'])
        elif change == 'tier':
            write("update public.profiles set subscription_tier='plus' where id=$1", OWNER)
        elif change == 'expired':
            progress._drop_map_append_leaves(OWNER)
        second_source = source('second') if change == 'source' else first_source
        second = await generate(second_source)
        assert len(writes) == 2 and second['report_id'] != first['report_id']
        assert second['content_text'] and second['meta']['nodes']
        first_new = 3 if appends else 1
        leaf_records = [(number,) for number in range(first_new, len(notes) + 1)]
        merge_records = tuple(range(1, len(notes) + 1))
        assert seen == ([('LEAF', phase, records) for records in leaf_records for phase in phases]
                        + [('MERGE', phase, merge_records) for phase in phases])
        current = await cumulative.ensure_map(OWNER, ensure=False)
        assert current['report_id'] == second['report_id']
        assert current['content_text'] == second['content_text'] and current['meta'] == second['meta']
        if plus:
            previous_titles = [axis['title'] for axis in first['meta']['overview']['primary_structures']]
            current_titles = [axis['title'] for axis in current['meta']['overview']['primary_structures']]
            assert len(previous_titles) == 1 and len(current_titles) == 2
            assert current_titles[:1] == previous_titles
            write("update public.profiles set subscription_tier='free' where id=$1", OWNER)
            seen.clear()
            assert (await worker._run_map_job(claim, refresh_myprofile_latest_report))['status'] == 'empty'
            assert not seen and len(writes) == 2
        original, updated = [write['p_private_evidence']['graph']['meaning_review']['history_synthesis']
            for write in writes]
        if appends:
            assert updated['leaf_receipts'][:2] == original['leaf_receipts']
            for old, historical in zip(original['leaf_candidates'], updated['leaf_candidates']):
                assert historical == dict(old, prior_parent_request_ref=original['parent_request_ref'])
        else:
            assert not any('prior_parent_request_ref' in leaf for leaf in updated['leaf_candidates'])
        for owner in list(progress._map_append_cache):
            progress._drop_map_append_leaves(owner)

    asyncio.run(exercise())
