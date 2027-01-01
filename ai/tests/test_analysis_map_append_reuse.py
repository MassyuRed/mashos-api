"""Normal worker saves qualify append reuse and retain the real author receipt."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

import analysis_cumulative_service as cumulative
import analysis_job_progress as progress
import analysis_merge_wire as wire
import analysis_model_source as sources
from analysis_semantic_map import prepare_semantic_map
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import CHOICE_RECORDS, choice_sql_source  # noqa: F401
from test_analysis_saved_period import with_answer
from test_analysis_v24_direct_capacity_recovery import bind_reply
from test_emlis_natural_reply_application import _synthetic_provider_consent


def test_production_packing_keeps_the_full_earlier_leaves_after_append():
    notes = source_snapshot(32, tier='plus')
    detail = ('机の上に置いた道具と替えの材料を一つずつ確かめました。' * 20)[:350]
    for index, member in enumerate(notes['members']):
        member['original']['memo'] = CHOICE_RECORDS[index % len(CHOICE_RECORDS)] + detail

    def prepare(snapshot):
        parent = prepare_semantic_map(OWNER, snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
            recover_witnessed_structures=True)
        assert not sources.semantic_analysis_input_fits(parent)
        return cumulative.prepare_semantic_history_batches(parent)

    before = prepare(dict(notes, members=notes['members'][:-1]))
    after = prepare(dict(notes, guard='analysis-db-cumulative-v1:' + 'b' * 64,
        period_end='2026-11-01T08:01:00+00:00', now='2026-11-01T08:01:00+00:00'))
    assert [len(stage.record_refs) for stage in before] == [3] * 10 + [1]
    assert [len(stage.record_refs) for stage in after] == [3] * 10 + [2]
    for old, current in zip(before[:-1], after[:-1]):
        assert old.record_refs == current.record_refs
        assert old.request_ref != current.request_ref
        assert core._semantic_history_leaf_source(old) == core._semantic_history_leaf_source(current)
    assert before[-1].record_refs == after[-1].record_refs[:-1]


@pytest.mark.parametrize('change', ['append', 'plus-append', 'plus-expanded-tail',
    'plus-home-answer', 'plus-excluded-append-retry', 'plus-excluded-append-expired',
    'edited', 'source', 'tier', 'epoch', 'expired'])
def test_worker_reuses_only_unchanged_leaf_receipts(monkeypatch, sql_source, choice_sql_source, change):
    import astor_job_queue as queue
    import astor_worker as worker
    from astor_self_structure_report import refresh_myprofile_latest_report
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY

    expands_tail = change == 'plus-expanded-tail'
    answers_home = change == 'plus-home-answer'
    retries_merge = change.startswith('plus-excluded-append-')
    expires_before_retry = change == 'plus-excluded-append-expired'
    grouped_leaves = expands_tail or retries_merge or answers_home
    plus = change.startswith('plus-')
    appends = change == 'append' or plus
    _, db_rpc = sql_source
    db = choice_sql_source
    sql_script(db, '20261129123200_analysis_withhold_copied_self_report.sql')
    sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
    notes = list(CHOICE_RECORDS[:4]) if plus else [
        '私は朝に庭の土を見た。', '私は夕方に植木鉢へ水を足した。', '私は窓を開けた。']
    if expands_tail:
        notes.append('私は夕方に庭の窓を閉めた。')
    if retries_merge:
        notes.append('')  # Emotion-only saved input is outside the model's original-text fields.
    initial_count = 4 if grouped_leaves else 2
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
    for index in range(initial_count):
        add_record(index)
    seen, writes, checkpoints = [], [], []
    answer_source_seen = []
    answer_text = '私は日付を記録した。'
    interrupt_merge = False

    async def rpc(name, payload):
        if name == 'analysis_cumulative_commit':
            writes.append(payload)
        result = await db_rpc(name, payload)
        if name == 'analysis_cumulative_source_snapshot' and change == 'epoch' and not writes:
            for key in ('period_end', 'now'):
                result[key] = (datetime.fromisoformat(result[key]) - timedelta(days=1)).isoformat()
        return result

    def model(request):
        nonlocal interrupt_merge
        body = json.loads(request.content)
        messages = body['messages']
        kind, phase, packet = bind_reply(messages)
        material = json.loads((wire.legacy_messages(messages) if wire.is_compact(messages) else messages)[1]['content'])
        seen.append((kind, phase, tuple(material['history_stage']['records'])))
        if answers_home and phase == 'PLAN':
            from analysis_plan_source_choices import restore_view

            restored, _, _ = restore_view(material)
            if any(field['source_role'] == 'SUPPLEMENTAL_ANSWER' and field['text'] == answer_text
                   for field in restored['fields']):
                answer_source_seen.append(kind)
        if plus and (kind, phase) == ('MERGE', 'RELATIONS'):
            if interrupt_merge:
                interrupt_merge = False
                return httpx.Response(503)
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
    if answers_home:
        monkeypatch.setattr(sources, 'semantic_analysis_input_fits',
            lambda stage: type(stage) is not core.AnalysisSemanticMapInput and fits(stage))
        monkeypatch.setattr(sources, 'semantic_history_leaf_target_fits',
            lambda stage: len(stage.record_refs) <= 3 and target_fits(stage))
    elif grouped_leaves:
        initial_snapshot = dict(snapshot, members=snapshot['members'][:initial_count])
        for member, memo in zip(initial_snapshot['members'], notes):
            member['original']['memo'] = memo
        sample = prepare_semantic_map(OWNER, initial_snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
            recover_witnessed_structures=True)
        refs = tuple(member.saved_record_ref for member in sample.frozen.members)
        size = sources._semantic_message_bytes
        leaf_size = size(core.prepare_semantic_leaf(sample, refs[:3]))
        next_size = size(core.prepare_semantic_leaf(sample, refs))
        monkeypatch.setattr(sources, 'SEMANTIC_LEAF_MAX_PROMPT_BYTES', (leaf_size + next_size) // 2)
        # Scale the packing budget for a short fixture. The real serialized
        # message bytes and the planner choose which leaf must grow.
        first_parent_budget = size(sample) - 128
        monkeypatch.setattr(sources, 'semantic_analysis_input_fits',
            lambda stage: fits(stage) and (type(stage) is not core.AnalysisSemanticMapInput
                                          or size(stage) <= first_parent_budget))
    else:
        monkeypatch.setattr(sources, 'semantic_analysis_input_fits',
            lambda stage: type(stage) is not core.AnalysisSemanticMapInput and fits(stage))
        monkeypatch.setattr(sources, 'semantic_history_leaf_target_fits',
            lambda stage: len(stage.record_refs) == 1 and target_fits(stage))
    monkeypatch.setattr(progress, '_map_append_cache', {})
    monkeypatch.setattr(cumulative, '_rpc', rpc)
    notify = AsyncMock()
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', notify)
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

    async def checkpoint(*args, **kwargs):
        checkpoints.append(kwargs)

    monkeypatch.setattr(worker, 'renew_map_job_progress', claim_check)
    monkeypatch.setattr(worker, 'check_map_job_owner', claim_check)
    monkeypatch.setattr(worker, 'map_history_checkpoint', checkpoint)
    monkeypatch.setattr(worker, '_map_history_retries', {})
    claim = queue._row_to_job(dict(job_key='myprofile_latest_refresh:' + OWNER,
        job_type='myprofile_latest_refresh_v1', user_id=OWNER, attempts=1, max_attempts=8))

    async def exercise():
        nonlocal interrupt_merge
        if answers_home:
            write('update public.emotions set emotion_details=$2 where id=$1',
                  snapshot['members'][-1]['original']['id'],
                  json.dumps([dict(type='平穏', strength='medium')], ensure_ascii=False))
            saved = await db_rpc('analysis_cumulative_source_snapshot', {'p_user_id': OWNER})
            answered = with_answer(saved['members'][-1], answer_text)
            thread = answered['thread']
            write("""insert into public.emlis_input_threads
                (id,user_id,original_emotion_id,revision,state,issued_count,source_snapshot,data)
                values ($1,$2,$3,2,'AWAITING_ANSWER',$4,$5,$6)""",
                thread['id'], OWNER, thread['original_emotion_id'], thread['issued_count'],
                json.dumps(thread['source_snapshot']), json.dumps(thread['data']))

            def add_event(sequence, event):
                write("""insert into public.emlis_thread_events
                    (id,thread_id,seq,kind,round_index,question_id,payload) values ($1,$2,$3,$4,$5,$6,$7)""",
                    event['id'], thread['id'], sequence, event['kind'], event['round_index'],
                    event['question_id'], json.dumps(event['payload']))

            add_event(1, answered['events'][0])

        async def generate(candidate, job=claim):
            if not plus:
                return await worker._run_map_job(job, cumulative.ensure_map, model_source=candidate)
            monkeypatch.setattr(sources, 'application_analysis_model_source', lambda: candidate)
            assert (await worker._run_map_job(job, refresh_myprofile_latest_report))['status'] == 'ok'
            return await cumulative.ensure_map(OWNER, ensure=False, paid_only=True)

        phases = core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES
        first_source = source('first')
        first = await generate(first_source)
        assert len(writes) == 1 and first['content_text'] and first['meta']['nodes']
        assert set(progress._map_append_cache) == {OWNER}
        first_leaves = ((1, 2, 3), (4,)) if grouped_leaves else ((1,), (2,))
        assert seen == ([('LEAF', phase, records) for records in first_leaves for phase in phases]
                        + [('MERGE', phase, tuple(range(1, initial_count + 1))) for phase in phases])
        seen.clear()
        checkpoints.clear()
        for index in range(initial_count, len(notes)):
            add_record(index)
        if answers_home:
            add_event(2, answered['events'][1])
            write("update public.emlis_input_threads set state='COMPLETED',revision=3 where id=$1", thread['id'])
            updated = await db_rpc('analysis_cumulative_source_snapshot', {'p_user_id': OWNER})
            prepared = prepare_semantic_map(OWNER, updated, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
                primary_structures='karen.v3', recover_witnessed_structures=True)
            assert len(prepared.frozen.members) == initial_count, prepared.exclusion_reasons_json
        if change == 'edited':
            write('update public.emotions set memo=$1 where id=$2',
                '私は午後に土を見た。', snapshot['members'][0]['original']['id'])
        elif change == 'tier':
            write("update public.profiles set subscription_tier='plus' where id=$1", OWNER)
        elif change == 'expired':
            progress._drop_map_append_leaves(OWNER)
        second_source = source('second') if change == 'source' else first_source
        if retries_merge:
            interrupt_merge = True
            with pytest.raises(HTTPException, match='analysis_model_source_unavailable'):
                await generate(second_source)
            assert len(writes) == 1
            assert seen == [('MERGE', phase, (1, 2, 3, 4)) for phase in phases]
            assert not checkpoints
            previous = await cumulative.ensure_map(OWNER, ensure=False, paid_only=True, retained_read=True)
            assert previous['report_id'] == first['report_id'] and previous['content_text'] == first['content_text']
            seen.clear()
            if expires_before_retry:
                progress._drop_map_append_leaves(OWNER)
            second = await generate(second_source, replace(claim, attempts=2))
            if expires_before_retry:
                assert seen == ([('LEAF', phase, records) for records in first_leaves for phase in phases]
                                + [('MERGE', phase, (1, 2, 3, 4)) for phase in phases])
            else:
                assert seen == [('MERGE', 'RELATIONS', (1, 2, 3, 4))]
                assert not checkpoints
        else:
            second = await generate(second_source)
            first_new = 3 if appends else 1
            if answers_home:
                leaf_records = [(4,)]
                assert answer_source_seen == ['LEAF', 'MERGE']
            else:
                leaf_records = [(4, 5)] if expands_tail else [(number,) for number in range(first_new, len(notes) + 1)]
            merge_records = tuple(range(1, len(notes) + 1))
            assert seen == ([('LEAF', phase, records) for records in leaf_records for phase in phases]
                            + [('MERGE', phase, merge_records) for phase in phases])
        assert len(writes) == 2 and second['report_id'] != first['report_id']
        assert notify.await_count == 2
        assert second['content_text'] and second['meta']['nodes']
        if retries_merge:
            assert second['map_context']['source_count'] == 5 and second['map_context']['processed_count'] == 4
            assert second['map_context']['exclusion_reasons'] == {'analysis_semantic_text_empty': 1}
        current = await cumulative.ensure_map(OWNER, ensure=False)
        assert current['report_id'] == second['report_id']
        assert current['content_text'] == second['content_text'] and current['meta'] == second['meta']
        if plus:
            previous_titles = [axis['title'] for axis in first['meta']['overview']['primary_structures']]
            current_titles = [axis['title'] for axis in current['meta']['overview']['primary_structures']]
            assert len(previous_titles) == (2 if grouped_leaves else 1) and len(current_titles) == 2
            assert current_titles[:len(previous_titles)] == previous_titles
            if answers_home:
                assert current['content_text'] == first['content_text']
                assert current['meta']['edges'] == first['meta']['edges']
            write("update public.profiles set subscription_tier='free' where id=$1", OWNER)
            seen.clear()
            assert (await worker._run_map_job(claim, refresh_myprofile_latest_report))['status'] == 'empty'
            assert not seen and len(writes) == 2
        original, updated = [write['p_private_evidence']['graph']['meaning_review']['history_synthesis']
            for write in writes]
        if appends and not expires_before_retry:
            reused = 1 if expands_tail or answers_home else 2
            assert updated['leaf_receipts'][:reused] == original['leaf_receipts'][:reused]
            for old, historical in zip(original['leaf_candidates'][:reused], updated['leaf_candidates']):
                assert historical == dict(old, prior_parent_request_ref=original['parent_request_ref'])
            assert all('prior_parent_request_ref' not in leaf for leaf in updated['leaf_candidates'][reused:])
        else:
            assert not any('prior_parent_request_ref' in leaf for leaf in updated['leaf_candidates'])
        for owner in list(progress._map_append_cache):
            progress._drop_map_append_leaves(owner)

    # Calling _run_map_job directly skips the worker loop's owner binding.
    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(exercise())
