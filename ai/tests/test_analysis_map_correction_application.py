"""Map correction source qualification, owner API and confirmed-save queue.

SQL target/cohort races have separate PGlite coverage. No real model, remote
account, live database or worker is called here.
"""
import asyncio
import copy
from unittest.mock import AsyncMock
from uuid import UUID

from test_emlis_two_preparations import consent as consent  # noqa: PLC0414

from fastapi import FastAPI, HTTPException
import httpx
import pytest

import analysis_map_correction_service as service
import analysis_cumulative_service as cumulative
import analysis_observed_service as observed
from cocolon_meaning_experience_engine.cores.analysis.map_interpretation_correction import (
    checked_map_correction, map_correction_target_field, qualify_map_correction,
)

OWNER, OTHER = str(UUID(int=1)), str(UUID(int=2))
ARTIFACT = 'artifact:' + UUID(int=10).hex + '@1'


def row():
    return dict(schema_version='cocolon.analysis.map_correction.v1',
        correction_id=str(UUID(int=20)), owner_scope=OWNER,
        recorded_at='2026-11-14T14:00:00+00:00', source_state='ACTIVE',
        target_context=dict(artifact_ref=ARTIFACT, kind='node', ref='n1', field='summary',
            target_text='いつも他人に合わせる', field_text='あなたはいつも他人に合わせる人です。',
            source_guard='analysis-db-cumulative-v1:' + 'a' * 64,
            cohort=[dict(record_ref=str(UUID(int=101)), source_guard='analysis-map-member-v1:' + 'b' * 64),
                    dict(record_ref=str(UUID(int=102)), source_guard='analysis-map-member-v1:' + 'c' * 64)]),
        explanation=dict(source_role='USER_ANALYSIS_MAP_CORRECTION',
            text='今回だけ作業の都合で合わせました。🦉普段の選び方とは違います。'))


def command():
    source = row()
    target = source['target_context']
    return {**{key: target[key] for key in ('artifact_ref', 'kind', 'ref', 'field', 'target_text')},
        'explanation': source['explanation']['text'], 'idempotency_key': 'correction-once'}


def run(value):
    return asyncio.run(value)


def test_explanation_alone_is_a_qualified_source_with_multirecord_control():
    source = qualify_map_correction(OWNER, row())
    assert source.envelope.source_role == 'USER_ANALYSIS_MAP_CORRECTION'
    assert source.envelope.source_record_id == row()['correction_id']
    assert source.envelope.raw_utf8.decode() == row()['explanation']['text']
    assert row()['target_context']['field_text'] not in source.envelope.raw_utf8.decode()
    assert source.cohort_refs == tuple(m['record_ref'] for m in row()['target_context']['cohort'])
    evidence = source.evidence
    assert evidence.field_path == 'explanation'
    assert source.envelope.raw_utf8[evidence.utf8_start:evidence.utf8_end].decode() == source.explanation
    assert evidence.scalar_end == len(source.explanation)
    assert evidence.utf8_end == len(source.explanation.encode())
    assert source.target_context['artifact_ref'] == ARTIFACT
    assert source.target_context['field_text'] == row()['target_context']['field_text']


def test_stale_cannot_qualify_as_current_but_preserves_historical_source_identity():
    current = qualify_map_correction(OWNER, row())
    stale = row(); stale['source_state'] = 'STALE'
    with pytest.raises(ValueError):
        qualify_map_correction(OWNER, stale)
    old = qualify_map_correction(OWNER, stale, allow_stale=True)
    assert old.envelope == current.envelope and old.evidence == current.evidence
    with pytest.raises(ValueError):
        qualify_map_correction(OTHER, row())


@pytest.mark.parametrize('field', ['context.0', 'unknowns.0'])
def test_displayed_array_field_and_unique_substring_bind_without_generated_source(field):
    projection = dict(wire_kind='watashi.map.v3', projection_of=ARTIFACT,
        nodes=[dict(node_ref='n1', context=['その場の条件'], unknowns=['相手の意図は分からない'])])
    expected = projection['nodes'][0][field.split('.')[0]][0]
    assert map_correction_target_field(projection, artifact_ref=ARTIFACT, kind='node',
        reference='n1', field=field, target_text=expected) == expected
    with pytest.raises(ValueError):
        map_correction_target_field(projection, artifact_ref=ARTIFACT, kind='node',
            reference='n1', field=field.replace('.0', '.1'), target_text=expected)


def test_overlapping_or_wrong_field_target_and_duplicate_cohort_are_not_admitted():
    value = row(); value['target_context'].update(field_text='aaaa', target_text='aa')
    with pytest.raises(ValueError):
        checked_map_correction(OWNER, value)
    value = row(); value['target_context']['cohort'].append(copy.deepcopy(value['target_context']['cohort'][0]))
    with pytest.raises(ValueError):
        checked_map_correction(OWNER, value)
    value = row(); value['target_context']['field'] = 'source_id'
    with pytest.raises(ValueError):
        checked_map_correction(OWNER, value)


@pytest.fixture
def environment(monkeypatch, consent):
    consent(OWNER)
    monkeypatch.setattr(observed, 'observed_mode', lambda: 'development')
    rpc = AsyncMock(return_value=row())
    queue = AsyncMock(return_value='queued')
    graph = dict(wire_kind='watashi.map.v3', projection_of=ARTIFACT, overview={},
                 nodes=[dict(node_ref='n1', summary=row()['target_context']['field_text'])])
    async def current(*args, metadata_only=False, **kwargs):
        return dict(subscription_tier='plus', items=[] if metadata_only else [dict(content_json=dict(watashiMap=graph))])
    reads = AsyncMock(side_effect=current)
    status = AsyncMock(return_value=None)
    monkeypatch.setattr(observed, '_rpc', rpc)
    monkeypatch.setattr(cumulative, 'request_map_refresh', queue)
    monkeypatch.setattr(cumulative, 'read_maps', reads)
    monkeypatch.setattr(cumulative, 'map_refresh_status', status)
    return rpc, queue, reads, status


def test_confirmed_save_uses_existing_queue_and_owner_only_response(environment):
    rpc, queue, reads, status = environment
    result = run(service.submit_map_correction(OWNER, command()))
    assert result['source_state'] == 'ACTIVE' and result['refresh_status'] == 'queued'
    assert result['explanation'] == row()['explanation']['text']
    assert set(result) == {'schema_version', 'correction_id', 'artifact_ref', 'kind', 'ref', 'field',
        'target_text', 'explanation', 'recorded_at', 'source_state', 'refresh_status'}
    assert rpc.call_args.args[0] == 'analysis_map_correction_submit'
    assert rpc.call_args.args[1]['p_user_id'] == OWNER
    assert rpc.call_args.args[1]['p_visible_tier'] == 'plus'
    assert rpc.call_args.args[1]['p_consent_version'] == 'test-only'
    assert rpc.call_args.args[1]['p_consent_revision'] == 1
    queue.assert_awaited_once_with(OWNER, force=True, trigger='manual',
        requested_at=row()['recorded_at'], debounce_seconds=0)


def test_lost_write_ack_is_recovered_by_one_read_not_a_second_write(environment):
    rpc, queue, *_ = environment
    rpc.side_effect = [HTTPException(503, 'unknown write result'), row()]
    result = run(service.submit_map_correction(OWNER, command()))
    assert [call.args[0] for call in rpc.call_args_list] == [
        'analysis_map_correction_submit', 'analysis_map_correction_read']
    assert result['correction_id'] == row()['correction_id'] and result['refresh_status'] == 'queued'
    assert queue.await_count == 1


def test_unknown_write_without_matching_saved_result_stays_unknown(environment):
    rpc, queue, *_ = environment
    rpc.side_effect = [HTTPException(503, 'unknown'), HTTPException(404, 'missing')]
    with pytest.raises(HTTPException) as error:
        run(service.submit_map_correction(OWNER, command()))
    assert error.value.status_code == 503 and queue.await_count == 0
    assert rpc.await_count == 2


def test_same_key_conflict_or_stale_source_does_not_queue(environment):
    rpc, queue, *_ = environment
    changed = row(); changed['explanation']['text'] = '別の本人説明'
    rpc.return_value = changed
    with pytest.raises(HTTPException) as error:
        run(service.submit_map_correction(OWNER, command()))
    assert error.value.status_code == 409 and queue.await_count == 0
    stale = row(); stale['source_state'] = 'STALE'; rpc.return_value = stale
    assert run(service.submit_map_correction(OWNER, command()))['source_state'] == 'STALE'
    assert queue.await_count == 0


def test_queue_failure_preserves_confirmed_source_and_get_is_read_only(environment):
    rpc, queue, *_ = environment
    queue.side_effect = RuntimeError('queue temporarily unavailable')
    saved = run(service.submit_map_correction(OWNER, command()))
    assert saved['correction_id'] == row()['correction_id'] and saved['refresh_status'] == 'failed'
    queue.reset_mock()
    read = run(service.read_map_correction(OWNER, idempotency_key='correction-once'))
    assert read['correction_id'] == saved['correction_id']
    assert queue.await_count == 0


def test_read_only_mode_refuses_new_source_write(environment, monkeypatch):
    rpc, queue, *_ = environment
    monkeypatch.setattr(observed, 'observed_mode', lambda: 'read_only')
    with pytest.raises(HTTPException) as error:
        run(service.submit_map_correction(OWNER, command()))
    assert error.value.status_code == 503 and rpc.await_count == queue.await_count == 0


@pytest.mark.parametrize('explanation', ['違います。', ' なんか違う！ ', '分からない'])
def test_bare_disagreement_saves_only_the_persons_words(environment, explanation):
    rpc, queue, *_ = environment
    saved = row()
    saved['explanation']['text'] = explanation
    rpc.return_value = saved
    result = run(service.submit_map_correction(OWNER, dict(command(), explanation=explanation)))
    assert result['explanation'] == explanation
    assert rpc.await_args.args[1]['p_explanation'] == explanation
    assert queue.await_count == 1


def test_existing_api_registration_authenticates_and_never_takes_a_body_owner(monkeypatch):
    import analysis_cumulative_service as cumulative
    import api_self_structure as api
    submitted, read = AsyncMock(return_value={'saved': True}), AsyncMock(return_value={'saved': True})
    monkeypatch.setattr(service, 'submit_map_correction', submitted)
    monkeypatch.setattr(service, 'read_map_correction', read)
    resolver = AsyncMock(return_value=OWNER)
    monkeypatch.setattr(api, '_resolve_user_id_from_token', resolver)
    monkeypatch.setattr(cumulative, 'legacy_watashi_map_tier', AsyncMock(return_value='plus'))
    app = FastAPI(); api.register_self_structure_routes(app)
    routes = [route for route in app.routes if route.path == '/self-structure/map-corrections']
    assert len(routes) == 2 and all(route.response_model is dict for route in routes)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://synthetic') as client:
            assert (await client.post('/self-structure/map-corrections', json=command())).status_code == 401
            headers = {'Authorization': 'Bearer synthetic'}
            assert (await client.post('/self-structure/map-corrections', headers=headers,
                json={**command(), 'owner_scope': OTHER})).status_code == 422
            assert (await client.post('/self-structure/map-corrections', headers=headers,
                json=command())).status_code == 200
            assert (await client.get('/self-structure/map-corrections?idempotency_key=correction-once',
                headers=headers)).status_code == 200
    run(scenario())
    submitted.assert_awaited_once_with(OWNER, command())
    read.assert_awaited_once_with(OWNER, idempotency_key='correction-once')


@pytest.mark.parametrize('kind, ref, field, text', [
    ('node', 'n1', 'summary', '本人のタイトル'),
    ('node', 'n3', 'title', '隠された図の項目'),
    ('edge', 'e1', 'explanation', '判断の違い'),
    ('overview', 'overview', 'summary', '本人の短い結論です。'),
])
def test_scoped_free_never_uses_hidden_or_computed_correction_fields(environment, kind, ref, field, text):
    rpc, queue, reads, _ = environment
    reads.side_effect = None
    reads.return_value = scoped_target_read()
    rpc.side_effect = HTTPException(404, 'analysis_source_or_access_unavailable')
    corrected = dict(command(), kind=kind, ref=ref, field=field, target_text=text)
    with pytest.raises(HTTPException) as unavailable:
        run(service.submit_map_correction(OWNER, corrected))
    assert unavailable.value.status_code == 403
    rpc.assert_not_awaited()
    queue.assert_not_awaited()


def scoped_target_read(tier='free'):
    nodes = [dict(node_ref='n1', title='本人のタイトル', summary='有料要約'),
             dict(node_ref='n2', title='本人の条件', summary='別の説明'),
             dict(node_ref='n3', title='隠された図の項目', summary='許可されていない説明')]
    for node in nodes:
        node.update(explanation=node['summary'], context=[], unknowns=[])
    graph = dict(wire_kind='watashi.map.v3', projection_of=ARTIFACT,
        overview=dict(title='実際の選択', summary='有料全体説明', primary_structures=[dict(
            scope='across_records', title='本人の基準', criterion='本人の短い結論です。',
            description='本人の短い結論です。有料の説明です。', node_refs=['n1', 'n2'])]),
        nodes=nodes, edges=[dict(edge_ref='e1', from_ref='n1', to_ref='n2', relation_kind='CONTEXT_CONTRAST',
                                label='判断の違い', explanation='判断の違いについての有料説明')])
    return dict(items=[dict(content_json=dict(watashiMap=graph))], matched=True, subscription_tier=tier)


def test_scoped_correction_authorizes_original_field_and_passes_exact_plan(environment):
    rpc, queue, reads, _ = environment
    reads.side_effect = None
    reads.return_value = scoped_target_read('plus')
    corrected = dict(command(), field='title', target_text='本人のタイトル')
    result = row()
    result['target_context'].update(field=corrected['field'], target_text=corrected['target_text'],
                                    field_text=corrected['target_text'])
    rpc.return_value = result
    assert run(service.submit_map_correction(OWNER, corrected))['target_text'] == corrected['target_text']
    call = rpc.await_args
    assert call.args[0] == 'analysis_map_correction_submit' and call.args[1]['p_visible_tier'] == 'plus'
    reads.assert_any_await(OWNER, limit=1, include_branches=True, include_overflow='items.v1')


def test_scoped_correction_does_not_replay_after_downgrade(environment):
    rpc, _, reads, _ = environment
    reads.side_effect = None
    reads.return_value = scoped_target_read('free')
    with pytest.raises(HTTPException) as denied:
        run(service.submit_map_correction(OWNER, dict(command(), field='title', target_text='本人のタイトル')))
    assert denied.value.status_code == 403
    rpc.assert_not_awaited()


def test_legacy_figure_requires_the_current_owners_grant(environment, monkeypatch):
    rpc, queue, _, _ = environment
    async def revoked(*args, **kwargs):
        return httpx.Response(200, json=dict(version='test-only', revision=2, granted=False))
    monkeypatch.setattr('health_consent_guard.sb_post_rpc', revoked)
    with pytest.raises(HTTPException) as denied:
        run(service.submit_map_correction(OWNER, command()))
    assert denied.value.status_code == 403
    rpc.assert_not_awaited()
    queue.assert_not_awaited()


def test_omitted_legacy_paragraph_cannot_redirect_a_matching_title(environment):
    rpc, queue, reads, _ = environment
    saved = scoped_target_read('premium')
    axes = saved['items'][0]['content_json']['watashiMap']['overview']['primary_structures']
    shown = axes[0]['description']
    quote = '「以前の記録」と記しています。'
    axes.insert(0, dict(scope='self_report', title=axes[0]['title'], criterion=quote,
                        description=quote + '2月1日に残した自己理解です。', node_refs=['n3']))
    reads.side_effect = None
    reads.return_value = saved
    rpc.side_effect = HTTPException(404, 'unknown_key')
    with pytest.raises(HTTPException) as denied:
        run(service.submit_map_correction(OWNER, dict(command(), kind='structure',
            ref='s1', field='description', target_text=shown)))
    assert denied.value.status_code == 404
    rpc.assert_awaited_once_with('analysis_map_correction_read', dict(p_user_id=OWNER, p_key=command()['idempotency_key']))
    queue.assert_not_awaited()


@pytest.mark.parametrize('ref, field, text', [
    ('s0', 'description', '本人の短い結論です。有料の説明です。'),
    ('s2', 'description', '本人の短い結論です。有料の説明です。'),
    ('s1', 'description', '本人の短い結論です。'),
    ('s1', 'description', '別の段落です。'),
    ('s1', 'criterion', '本人の短い結論です。'),
])
def test_only_one_current_visible_whole_paragraph_can_be_selected(environment, ref, field, text):
    rpc, queue, reads, _ = environment
    reads.side_effect = None
    reads.return_value = scoped_target_read('premium')
    rpc.side_effect = HTTPException(404, 'unknown_key')
    with pytest.raises(HTTPException) as denied:
        run(service.submit_map_correction(OWNER, dict(command(), kind='structure', ref=ref, field=field, target_text=text)))
    assert denied.value.status_code in (404, 422)
    assert all(call.args[0] == 'analysis_map_correction_read' for call in rpc.await_args_list)
    queue.assert_not_awaited()
