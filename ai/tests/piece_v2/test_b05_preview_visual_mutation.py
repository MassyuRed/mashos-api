"""Persisted visual-only PATCH with synthetic Auth/DB and real CMEE review.

The source/row/transport are test doubles. The original author runs only to
construct the fixture; mutation and restart replay must never call it again.
Native SQL concurrency lives in the separate disposable-database suite. These
cases do not admit a renderer, save-time fit, production route or live tier.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import sys
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, HTTPException

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / 'ai/services/ai_inference'))

import api_piece_v2 as api
import piece_v2_preview_service as service
import piece_v2_safety_review as safety
import supabase_client as shared
from piece_v2_contract import PieceContractError, canonical_json_bytes, canonical_sha256_hex
from piece_v2_runtime_control import PIECE_FEATURE_NAMES
from piece_v2_store import _PREVIEW_RESPONSE_FIELDS
from piece_v2_visual import build_visual_recipe
from test_b05b_piece_visual_change import Adapter, INPUT, OWNER, choice, request as preview_request

AUTH = 'Bearer synthetic-owner'
VIEWER = '40000000-0000-4000-8000-000000000099'
KEY = 'synthetic-existing-preview'
PRIVATE = 'SYNTHETIC_PRIVATE_DIAGNOSTIC_NOT_FOR_RESPONSE'
PREVIEW_FLAG = 'piece_v2_preview_enabled'
RPC = 'piece_mutate_preview_visual_v2'
RPC_FIELDS = {'p_owner_user_id', 'p_preview_id', 'p_expected_preview_revision',
    'p_expected_record', 'p_visual_recipe', 'p_visual_recipe_hash',
    'p_expected_subscription_tier', 'p_expected_source_state'}
PUBLIC_FIELDS = {'api_contract_version', 'piece_contract_version', 'preview_id',
    'preview_revision', 'row_version', 'expires_at', 'visibility_scope',
    'content_status', 'format_type', 'eligible_formats', 'content_payload',
    'content_payload_hash', 'piece_text', 'piece_text_hash', 'visual_recipe',
    'visual_recipe_hash', 'renderer_version', 'quota', 'plan_capabilities'}
UNCHANGED = ('id', 'owner_user_id', 'piece_contract_version', 'lifecycle_status',
    'preview_request_hash', 'expires_at', 'visibility_scope', 'source_lineage',
    'format_type', 'preview_eligible_formats', 'content_payload',
    'content_payload_hash', 'piece_text', 'piece_text_hash', 'safety_state',
    'renderer_version')
run = asyncio.run


def mutation(selection=None, revision=1):
    return {'expected_preview_revision': revision,
            'visual_selection': choice('quiet_night', '9:16', 'off')
            if selection is None else deepcopy(selection)}


def persisted_result(row, *, replay=False):
    value = dict(row, preview_id=row['id'], eligible_formats=row['preview_eligible_formats'],
                 idempotency_replayed=replay)
    return {key: deepcopy(value[key]) for key in _PREVIEW_RESPONSE_FIELDS}


@pytest.fixture
def harness(monkeypatch, request):
    adapter = Adapter('premium')
    # The pre-issuance helper's fixture intentionally has only control refs.
    # Add the full synthetic persisted lineage before any artifact is created.
    lineage = adapter.handoff.lineage_payload()
    lineage['source_input'].update(source_owner_user_id=OWNER,
        source_recorded_at=adapter.handoff.original.recorded_at)
    lineage['observation'].update(emlis_observation_result_state='terminal_success',
        supplemental_answer_version=None, supplemental_answer_bundle_commitment=None)
    lineage.update(handoff_contract_version='cocolon.cross_core.source_handoff.v1',
        piece_source_lineage_version='piece.source_lineage.v1',
        semantic_source_roles=['original_input'], lineage_control_roles=['emlis_observation_result'],
        piece_generation_eligibility={'contract_version': 'piece.generation_eligibility.v1',
            'decision': 'eligible', 'reason_codes': []}, body_free=True)
    adapter.handoff = replace(adapter.handoff, _lineage_json=canonical_json_bytes(lineage))
    owner = service.PiecePreviewService(source_adapter=adapter)
    original_request = preview_request(adapter.handoff, getattr(request, 'param', None))
    prepared = run(owner.prepare_original(AUTH, original_request))
    artifact = prepared.artifact_payload()
    assert run(safety.review_prepared_original(prepared)) == 'ready'
    key_hash = hashlib.sha256(KEY.encode()).hexdigest()
    pid = str(UUID(hashlib.sha256(f'piece.preview.v2:{OWNER}:{key_hash}'.encode()).hexdigest()[:32]))
    row = {key: deepcopy(artifact[key]) for key in (
        'format_type', 'content_payload', 'content_payload_hash', 'piece_text',
        'piece_text_hash', 'visual_recipe', 'visual_recipe_hash')}
    row.update(id=pid, owner_user_id=OWNER, piece_contract_version='piece.record.v2',
        lifecycle_status='preview_draft', preview_request_hash=canonical_sha256_hex(original_request),
        preview_revision=1, row_version=1,
        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
        visibility_scope='private', source_lineage=adapter.handoff.lineage_payload(),
        preview_eligible_formats=artifact['eligible_formats'], safety_state='ready',
        renderer_version='synthetic-retained-renderer.v1')
    assert set(row) == set(service._REPLAY_COLUMNS)
    adapter.checks = 0
    state = {'row': row, 'original': deepcopy(row), 'request': original_request,
        'adapter': adapter, 'owner': owner, 'reads': [], 'posts': [], 'reviews': [],
        'auth': [], 'quota': [], 'read_hook': None, 'before_rpc': None,
        'after_rpc': None, 'review_hook': None, 'review_error': None,
        'review_verdict': None, 'transport_error': None, 'source_error': None,
        'quota_tier': 'premium', 'result_hook': None}
    real_review = safety.review_prepared_original
    real_resolve = adapter.resolve_original_handoff

    def no_author(*args, **kwargs):
        pytest.fail('Persisted visual mutation/replay must not generate Piece text')
    monkeypatch.setattr(service, 'generate_piece_candidate', no_author)

    async def resolve(authorization, input_id):
        if state['source_error']:
            raise state['source_error']
        return await real_resolve(authorization, input_id)
    adapter.resolve_original_handoff = resolve

    async def review(candidate):
        state['reviews'].append(candidate)
        if state['review_hook']:
            state['review_hook'](candidate)
        if state['review_error']:
            raise state['review_error']
        if state['review_verdict'] is not None:
            return state['review_verdict']
        return await real_review(candidate)
    monkeypatch.setattr(safety, 'review_prepared_original', review)
    monkeypatch.setattr(service, 'PieceSavedSourceAdapter', lambda: adapter)

    async def load(owner_id, preview_id):
        state['reads'].append((owner_id, preview_id))
        if state['read_hook']:
            state['read_hook']()
        current = state['row']
        return deepcopy(current) if current is not None and owner_id == OWNER and preview_id == pid else None

    async def rpc(name, args):
        assert name == RPC and set(args) == RPC_FIELDS
        state['posts'].append(deepcopy(args))
        if state['before_rpc']:
            state['before_rpc']()
        if state['transport_error']:
            raise state['transport_error']
        current = state['row']
        assert args['p_owner_user_id'] == OWNER and args['p_preview_id'] == pid
        assert args['p_expected_record'] == current
        assert args['p_expected_preview_revision'] == current['preview_revision']
        current.update(visual_recipe=deepcopy(args['p_visual_recipe']),
            visual_recipe_hash=args['p_visual_recipe_hash'],
            preview_revision=current['preview_revision'] + 1, row_version=current['row_version'] + 1)
        if state['after_rpc']:
            state['after_rpc']()
        result = persisted_result(current)
        if state['result_hook']:
            state['result_hook'](result)
        return result

    state.update(load=load, rpc=rpc, pid=pid)
    app = FastAPI()
    app.include_router(api.router)
    flags = dict.fromkeys(PIECE_FEATURE_NAMES, False)
    flags[PREVIEW_FLAG] = True
    app.state.piece_v2_runtime = {'requested': flags.copy(), 'ready': flags.copy()}
    # No runtime renderer/TTL configuration: mutation retains the stored ones.
    state['app'] = app

    async def verify(authorization):
        state['auth'].append(authorization)
        if authorization not in (AUTH, 'Bearer synthetic-viewer'):
            raise HTTPException(401, PRIVATE)
        return VIEWER if authorization.endswith('viewer') else OWNER
    monkeypatch.setattr(api, '_verify_bearer', verify)

    async def get(path, *, params, timeout):
        assert path == '/rest/v1/piece_records' and timeout == 8.0
        assert params['select'] == ','.join(service._REPLAY_COLUMNS)
        assert params['limit'] == '2'
        value = await load(params['owner_user_id'].removeprefix('eq.'), params['id'].removeprefix('eq.'))
        return httpx.Response(200, json=[] if value is None else [value])

    async def post(name, args, *, timeout):
        assert timeout == 8.0
        if name == 'piece_read_quota_v2':
            state['quota'].append(deepcopy(args))
            return httpx.Response(200, json={'subscription_tier': state['quota_tier'],
                'saved_count': 2, 'server_now': datetime.now(timezone.utc).isoformat()})
        return httpx.Response(200, json=await rpc(name, args))
    monkeypatch.setattr(shared, 'sb_get', get)
    monkeypatch.setattr(shared, 'sb_post_rpc', post)
    return state


def mutate(state, body=None, **overrides):
    options = dict(authenticated_user_id=OWNER, preview_id=state['pid'],
        request=mutation() if body is None else body, expected_subscription_tier=state['quota_tier'],
        rpc=state['rpc'], load_record=state['load'])
    options.update(overrides)
    return run(state['owner'].mutate_original_visual(AUTH, **options))


def send(state, *, body=None, content=None, headers=None, query='', method='PATCH'):
    async def call():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=state['app']),
                base_url='https://test.invalid') as client:
            kwargs = {'headers': {'Authorization': AUTH} if headers is None else headers}
            kwargs['content' if content is not None else 'json'] = content if content is not None else (
                mutation() if body is None else body)
            return await client.request(method, '/emotion/piece/preview/' + state['pid'] + query, **kwargs)
    return run(call())


def error(response, status, code):
    assert response.status_code == status and response.json() == {'code': code}
    assert response.headers['cache-control'] == 'no-store'
    assert PRIVATE not in response.text


@pytest.mark.parametrize('selection', [choice('quiet_night'), choice(ratio='9:16'),
    choice(branding='off'), choice('quiet_night', '9:16', 'off')])
def test_service_mutates_only_recipe_with_current_source_fence_and_no_author(harness, selection):
    s = harness
    result = mutate(s, mutation(selection))
    assert result['preview_id'] == s['pid'] and result['preview_revision'] == result['row_version'] == 2
    assert len(s['posts']) == len(s['reviews']) == s['adapter'].checks == 1
    assert {k: s['row'][k] for k in UNCHANGED} == {k: s['original'][k] for k in UNCHANGED}
    assert result['piece_text'].encode() == s['original']['piece_text'].encode()
    assert result['visual_recipe_hash'] == canonical_sha256_hex(result['visual_recipe'])
    args = s['posts'][0]
    assert args['p_expected_record'] == s['original']
    assert args['p_expected_subscription_tier'] == 'premium'
    assert args['p_expected_source_state'] == {
        'original': s['adapter'].handoff.original.original_payload(),
        'thread_id': s['adapter'].handoff.thread_id,
        'thread_revision': s['adapter'].handoff.thread_revision,
        'lineage': s['row']['source_lineage']}
    assert s['reviews'][0].artifact_payload()['piece_text'] == result['piece_text']


@pytest.mark.parametrize('body', [None, [], {}, {'expected_preview_revision': 1},
    dict(mutation(), requested_format='quote'), dict(mutation(), owner_user_id=VIEWER),
    dict(mutation(), piece_text=PRIVATE), dict(mutation(), content_payload={}),
    dict(mutation(), visual_recipe={}), dict(mutation(), source_ref={}),
    mutation(revision=True), mutation(revision=0), mutation(revision='1'),
    mutation(revision=9223372036854775808),
    {'expected_preview_revision': 1, 'visual_selection': {'theme_id': None}},
    {'expected_preview_revision': 1, 'visual_selection': dict(choice(), extra=PRIVATE)}])
def test_closed_mutation_request_rejects_before_any_read(harness, body):
    s = harness
    with pytest.raises(PieceContractError) as caught:
        run(s['owner'].mutate_original_visual(AUTH, authenticated_user_id=OWNER,
            preview_id=s['pid'], request=body, expected_subscription_tier='premium',
            rpc=s['rpc'], load_record=s['load']))
    assert caught.value.code == 'PIECE_REQUEST_INVALID' and caught.value.detail is None
    assert s['reads'] == s['posts'] == s['reviews'] == []


@pytest.mark.parametrize('field,value,code', [
    ('preview_revision', 2, 'PIECE_PREVIEW_STALE'),
    ('lifecycle_status', 'saved', 'PIECE_CONFLICT'),
    ('lifecycle_status', 'cancelled', 'PIECE_CONFLICT'),
    ('expires_at', '2000-01-01T00:00:00+00:00', 'PIECE_PREVIEW_EXPIRED'),
    ('piece_text_hash', '0' * 64, 'PIECE_HASH_MISMATCH'),
    ('content_payload_hash', '0' * 64, 'PIECE_HASH_MISMATCH'),
    ('visual_recipe_hash', '0' * 64, 'PIECE_HASH_MISMATCH')])
def test_noncurrent_or_corrupt_preview_cannot_be_repaired(harness, field, value, code):
    s = harness; s['row'][field] = value
    with pytest.raises(PieceContractError) as caught:
        mutate(s)
    assert caught.value.code == code and caught.value.detail is None
    assert s['posts'] == s['reviews'] == []


def test_source_change_at_visual_final_check_prevents_write(harness):
    s = harness
    def changed(_):
        s['adapter'].handoff = replace(s['adapter'].handoff, thread_revision=2)
    s['adapter'].on_check = changed
    with pytest.raises(PieceContractError, match='^PIECE_CONFLICT$'):
        mutate(s)
    assert s['posts'] == []


def test_source_change_during_safety_review_prevents_write(harness):
    s = harness
    def changed(_candidate):
        s['adapter'].handoff = replace(s['adapter'].handoff, thread_revision=2)
    s['review_hook'] = changed
    with pytest.raises(PieceContractError, match='^PIECE_CONFLICT$'):
        mutate(s)
    assert len(s['reviews']) == 1 and s['posts'] == []


@pytest.mark.parametrize('code', ['PIECE_SOURCE_NOT_FOUND', 'PIECE_SOURCE_NOT_ELIGIBLE',
                                'PIECE_AUTH_REQUIRED'])
def test_lost_source_access_preserves_exact_body_free_code(harness, code):
    s = harness; s['source_error'] = PieceContractError(code, PRIVATE)
    with pytest.raises(PieceContractError) as caught:
        mutate(s)
    assert caught.value.code == code and caught.value.detail is None
    assert s['posts'] == s['reviews'] == []


def test_current_tier_must_equal_quota_snapshot(harness):
    s = harness
    with pytest.raises(PieceContractError, match='^PIECE_CONFLICT$'):
        mutate(s, expected_subscription_tier='free')
    assert s['posts'] == s['reviews'] == []


@pytest.mark.parametrize('selection', [choice('quiet_night'),
    choice(ratio='9:16'), choice(branding='off')])
def test_subscriber_visuals_use_fresh_plus_tier_not_previous_premium(harness, selection):
    s = harness
    s['adapter'].handoff = replace(s['adapter'].handoff,
        original=replace(s['adapter'].handoff.original, subscription_tier='plus'))
    s['quota_tier'] = 'plus'
    result = mutate(s, mutation(selection))
    assert result['visual_recipe']['theme']['theme_id'] == (selection['theme_id'] or 'soft_paper')
    assert result['visual_recipe']['aspect_ratio'] == (selection['aspect_ratio'] or '4:5')
    assert result['visual_recipe']['branding']['branding_mode'] == (selection['branding_mode'] or 'required_subtle')
    assert s['posts'][0]['p_expected_subscription_tier'] == 'plus'


@pytest.mark.parametrize(('harness', 'tier'), [
    ('short_essay', 'free'), ('declaration', 'plus'), ('declaration', 'premium'),
], indirect=['harness'])
def test_plus_image_editor_patch_is_bound_to_plan_and_client(harness, tier):
    state = harness
    state['adapter'].handoff = replace(state['adapter'].handoff,
        original=replace(state['adapter'].handoff.original, subscription_tier=tier))
    state['quota_tier'] = tier
    state['row']['renderer_version'] = 'piece.rn_bitmap_renderer.ios.v2'
    headers = {'Authorization': AUTH, 'X-Piece-Palette': '7', 'X-Piece-Decoration-Palette': '8',
               'X-Piece-Color-Palette': '9', 'X-Piece-Layout-Edit': '10'}
    selection = dict(choice('deep_teal'), background_style='floral_pattern',
                     font_style_id='serif_readable', text_alignment='right', text_size='small_expanded')
    error(send(state, body=mutation(selection), headers=headers),
          422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
    headers['X-Piece-Plus-Editor'] = '11'
    response = send(state, body=mutation(selection), headers=headers)
    if tier != 'plus':
        error(response, 422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
        assert state['posts'] == []
        return
    assert response.status_code == 200, response.json()
    artifact = response.json()
    assert artifact['preview_revision'] == 2 and len(state['posts']) == 1
    assert artifact['piece_text'] == state['original']['piece_text']
    assert artifact['visual_recipe_hash'] == canonical_sha256_hex(artifact['visual_recipe'])
    assert artifact['plan_capabilities']['text_alignments'] == ['left', 'center', 'right']
    assert artifact['plan_capabilities']['text_sizes'] == ['small_expanded', 'standard', 'large_expanded']
    assert artifact['plan_capabilities']['background_styles'] == ['solid', 'dot_pattern', 'stripe_pattern', 'floral_pattern']
    assert 'rose_berry' not in artifact['plan_capabilities']['theme_ids']


@pytest.mark.parametrize('verdict', ['transformed', 'blocked', 'ineligible'])
def test_visual_change_cannot_change_or_bypass_persisted_safety_state(harness, verdict):
    s = harness; s['review_verdict'] = verdict
    with pytest.raises(PieceContractError, match='^PIECE_SAFETY_UNAVAILABLE$'):
        mutate(s)
    assert len(s['reviews']) == 1 and s['posts'] == []
    assert s['row'] == s['original']


def test_request_selection_is_detached_before_first_await(harness):
    s = harness; body = mutation()
    s['read_hook'] = lambda: body['visual_selection'].update(theme_id='soft_paper', branding_mode=None)
    result = mutate(s, body)
    assert result['visual_recipe']['theme']['theme_id'] == 'quiet_night'
    assert result['visual_recipe']['branding']['branding_mode'] == 'off'


@pytest.mark.parametrize('at', ['source', 'review', 'rpc'])
def test_cancellation_propagates_without_recovery_write(harness, at):
    s = harness
    s[{'source': 'source_error', 'review': 'review_error', 'rpc': 'transport_error'}[at]] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        mutate(s)
    assert len(s['posts']) == (1 if at == 'rpc' else 0)
    assert s['row'] == s['original']


def test_lost_mutation_ack_is_not_automatically_retried_or_newly_issued(harness):
    s = harness
    def lose_ack():
        raise httpx.ReadTimeout(PRIVATE)
    s['after_rpc'] = lose_ack
    with pytest.raises(PieceContractError) as caught:
        mutate(s)
    assert caught.value.code == 'PIECE_TEMPORARILY_UNAVAILABLE' and caught.value.detail is None
    assert len(s['posts']) == 1 and s['row']['preview_revision'] == 2
    assert {k: s['row'][k] for k in UNCHANGED} == {k: s['original'][k] for k in UNCHANGED}
    with pytest.raises(PieceContractError, match='^PIECE_PREVIEW_STALE$'):
        mutate(s)
    assert len(s['posts']) == 1
    replay = run(s['owner'].read_original_preview(AUTH, s['request'], idempotency_key=KEY,
        expected_subscription_tier='premium', load_record=s['load']))
    assert replay['preview_revision'] == 2 and replay['idempotency_replayed'] is True
    assert len(s['posts']) == 1


@pytest.mark.parametrize('field,value', [('piece_text', PRIVATE), ('preview_revision', 1),
    ('row_version', 1), ('renderer_version', 'substituted-renderer.v1'),
    ('expires_at', '2099-01-01T00:00:00+00:00'), ('idempotency_replayed', True),
    ('private_debug', PRIVATE)])
def test_malformed_success_ack_is_not_exposed_or_retried(harness, field, value):
    s = harness; s['result_hook'] = lambda result: result.update({field: value})
    with pytest.raises(PieceContractError, match='^PIECE_TEMPORARILY_UNAVAILABLE$'):
        mutate(s)
    assert len(s['posts']) == 1 and s['row']['preview_revision'] == 2


def test_same_create_request_key_recovers_current_revision_without_author_or_write(harness):
    s = harness; current = mutate(s)
    s['posts'].clear(); s['reviews'].clear(); s['reads'].clear()
    result = run(s['owner'].read_original_preview(AUTH, s['request'], idempotency_key=KEY,
        expected_subscription_tier='premium', load_record=s['load']))
    assert result == dict(current, idempotency_replayed=True)
    assert result['visual_recipe'] != s['original']['visual_recipe']
    assert result['expires_at'] == s['original']['expires_at']
    assert s['posts'] == s['reviews'] == []


@pytest.mark.parametrize('revision', [1, 2])
def test_create_replay_still_binds_original_request_hash_after_visual_change(harness, revision):
    s = harness
    if revision == 2:
        mutate(s)
    altered = deepcopy(s['request']); altered['visual_selection'] = choice('quiet_night')
    s['posts'].clear(); s['reviews'].clear()
    with pytest.raises(PieceContractError, match='^PIECE_CONFLICT$'):
        run(s['owner'].read_original_preview(AUTH, altered, idempotency_key=KEY,
            expected_subscription_tier='premium', load_record=s['load']))
    assert s['posts'] == s['reviews'] == []


def test_revision_one_replay_does_not_adopt_different_valid_recipe(harness):
    s = harness
    recipe = build_visual_recipe(s['row']['format_type'], tier='premium',
        language=s['row']['content_payload']['language'], theme='quiet_night')
    s['row'].update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe))
    with pytest.raises(PieceContractError, match='^PIECE_VISUAL_SELECTION_NOT_ALLOWED$'):
        run(s['owner'].read_original_preview(AUTH, s['request'], idempotency_key=KEY,
            expected_subscription_tier='premium', load_record=s['load']))
    assert s['posts'] == s['reviews'] == []


def test_http_patch_uses_current_plan_and_exact_preview_response_without_runtime_upgrade(harness):
    s = harness; response = send(s)
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    value = response.json()
    assert set(value) == PUBLIC_FIELDS
    assert value['preview_id'] == s['pid'] and value['preview_revision'] == value['row_version'] == 2
    assert value['renderer_version'] == s['original']['renderer_version']
    assert value['quota']['saved_count'] == 2 and value['quota']['subscription_tier'] == 'premium'
    assert value['plan_capabilities']['format_selection'] == 'eligible_choice'
    assert value['plan_capabilities']['aspect_ratios'] == ['4:5', '9:16']
    assert s['quota'] == [{'p_owner_user_id': OWNER}] and s['auth'] == [AUTH]
    assert len(s['posts']) == len(s['reviews']) == 1
    assert not hasattr(s['app'].state, 'piece_preview_runtime')
    assert 'source_lineage' not in value and PRIVATE not in response.text


@pytest.mark.parametrize('headers', [{}, {'Authorization': 'Bearer bad'},
    [('Authorization', AUTH), ('Authorization', AUTH)]])
def test_http_auth_precedes_feature_gate_and_private_body_parsing(harness, headers):
    s = harness; s['app'].state.piece_v2_runtime = {}
    response = send(s, headers=headers, content=PRIVATE.encode())
    error(response, 401, 'PIECE_AUTH_REQUIRED')
    assert response.headers['www-authenticate'] == 'Bearer'
    assert s['quota'] == s['reads'] == s['posts'] == []


def test_http_default_off_does_not_parse_or_start_quota_or_preview_io(harness):
    s = harness; s['app'].state.piece_v2_runtime = {}
    error(send(s, content=PRIVATE.encode()), 503, 'PIECE_FEATURE_DISABLED')
    assert s['auth'] == [AUTH] and s['quota'] == s['reads'] == s['posts'] == []


@pytest.mark.parametrize('content', [b'null', b'[]', b'{', b'\xff'])
def test_http_malformed_json_returns_closed_error_without_io(harness, content):
    s = harness
    error(send(s, content=content), 400, 'PIECE_REQUEST_INVALID')
    assert s['quota'] == s['reads'] == s['posts'] == []


def test_http_query_and_client_format_are_rejected_before_io(harness):
    s = harness
    error(send(s, query='?subscription_tier=premium'), 400, 'PIECE_REQUEST_INVALID')
    error(send(s, body=dict(mutation(), requested_format='quote')), 400, 'PIECE_REQUEST_INVALID')
    assert s['quota'] == s['reads'] == s['posts'] == []


def test_http_mutation_uses_revision_not_a_new_creation_key(harness):
    s = harness
    error(send(s, headers={'Authorization': AUTH, 'Idempotency-Key': 'new-key'}),
          400, 'PIECE_REQUEST_INVALID')
    assert s['quota'] == s['reads'] == s['posts'] == []


@pytest.mark.parametrize('body,code,status', [(mutation(revision=2), 'PIECE_PREVIEW_STALE', 409),
    (mutation(choice('unknown-theme')), 'PIECE_VISUAL_SELECTION_NOT_ALLOWED', 422)])
def test_http_stale_revision_or_unavailable_visual_choice_has_no_write(harness, body, code, status):
    s = harness
    error(send(s, body=body), status, code)
    assert s['posts'] == [] and s['row'] == s['original']


def test_http_other_owner_is_concealed_without_source_review_or_write(harness):
    s = harness
    error(send(s, headers={'Authorization': 'Bearer synthetic-viewer'}), 404, 'PIECE_NOT_FOUND')
    assert s['reads'] == [(VIEWER, s['pid'])] and s['reviews'] == s['posts'] == []


@pytest.mark.parametrize('where,write_count', [('review', 0), ('after_rpc', 1)])
def test_http_stop_latches_before_dispatch_or_after_committed_write(harness, where, write_count):
    s = harness
    def stop(*_args):
        s['app'].state.piece_v2_runtime = {}
    s['review_hook' if where == 'review' else 'after_rpc'] = stop
    error(send(s), 503, 'PIECE_FEATURE_DISABLED')
    assert len(s['posts']) == write_count
    assert s['row']['preview_revision'] == 1 + write_count


@pytest.mark.parametrize('operation', ['create', 'visual'])
@pytest.mark.parametrize('failure', ['PIECE_SOURCE_NOT_FOUND', 'PIECE_SOURCE_NOT_ELIGIBLE',
                                     'PIECE_AUTH_REQUIRED', 'PIECE_CONFLICT', 'transport'])
def test_http_source_failure_after_stop_keeps_feature_disabled(harness, operation, failure):
    s = harness
    async def stopped_source(authorization, input_id):
        assert authorization == AUTH and input_id == INPUT
        await asyncio.sleep(0)
        s['app'].state.piece_v2_runtime = {}
        if failure == 'transport':
            raise TimeoutError(PRIVATE)
        raise PieceContractError(failure, PRIVATE)
    s['adapter'].resolve_original_handoff = stopped_source
    if operation == 'visual':
        response = send(s)
    else:
        s['app'].state.piece_preview_runtime = {
            'ttl_seconds': 600, 'renderer_version': s['row']['renderer_version']}
        async def create():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=s['app']),
                    base_url='https://test.invalid') as client:
                return await client.post('/emotion/piece/preview', json=s['request'],
                    headers={'Authorization': AUTH, 'Idempotency-Key': KEY})
        response = run(create())
    error(response, 503, 'PIECE_FEATURE_DISABLED')
    assert s['posts'] == s['reviews'] == [] and s['row'] == s['original']


def test_http_lost_ack_returns_body_free_unavailable_once(harness):
    s = harness; s['transport_error'] = httpx.ReadTimeout(PRIVATE)
    error(send(s), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')
    assert len(s['posts']) == 1


def test_http_cancellation_remains_cancellation_through_all_wrappers(harness):
    s = harness; s['transport_error'] = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        send(s)
    assert len(s['posts']) == 1 and s['row'] == s['original']


@pytest.mark.parametrize('version', ['piece.rn_bitmap_renderer.ios.v1', 'piece.rn_bitmap_renderer.ios.v2'])
def test_new_bitmap_client_replays_and_mutates_stored_brand_without_reauthoring(harness, version):
    s = harness
    s['row']['renderer_version'] = version
    allowed = ('piece.rn_bitmap_renderer.ios.v1', 'piece.rn_bitmap_renderer.ios.v2')
    replay = run(s['owner'].read_original_preview(AUTH, s['request'], idempotency_key=KEY,
        expected_subscription_tier='premium', load_record=s['load'], allowed_renderers=allowed))
    assert replay['renderer_version'] == version and s['posts'] == []
    result = mutate(s, allowed_renderers=allowed)
    assert result['renderer_version'] == version and s['row']['renderer_version'] == version
    assert len(s['posts']) == 1


def test_old_bitmap_client_cannot_mutate_a_new_brand_record(harness):
    s = harness
    s['row']['renderer_version'] = 'piece.rn_bitmap_renderer.ios.v2'
    s['app'].state.piece_preview_runtime = {'ttl_seconds': 600, 'renderer_version': 'piece.rn_bitmap_renderer.ios.v1'}
    result = send(s)
    assert result.status_code == 400 and result.json() == {'code': 'PIECE_REQUEST_INVALID'}
    assert s['posts'] == []


def test_expanded_palette_patch_and_replay_keep_original_text_and_revision(harness):
    from piece_v2_visual import THEME_IDS

    s = harness
    v2 = 'piece.rn_bitmap_renderer.ios.v2'
    s['row']['renderer_version'] = v2
    s['app'].state.piece_preview_runtime = {
        'ttl_seconds': 600, 'renderer_version': 'piece.rn_bitmap_renderer.ios.v1'}
    bitmap = {'Authorization': AUTH, 'X-Piece-Renderer': v2}
    expanded = dict(bitmap, **{'X-Piece-Palette': '2'})
    body = mutation(choice('forest_mint', '9:16', 'off'))

    error(send(s, headers=bitmap, body=body), 422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
    assert s['posts'] == []
    changed = send(s, headers=expanded, body=body)
    assert changed.status_code == 200
    payload = changed.json()
    assert payload['plan_capabilities']['theme_ids'] == list(THEME_IDS)
    assert payload['visual_recipe']['theme']['theme_id'] == 'forest_mint'
    assert payload['visual_recipe_hash'] == canonical_sha256_hex(payload['visual_recipe'])
    assert payload['piece_text_hash'] == s['original']['piece_text_hash']
    error(send(s, headers=bitmap, body=mutation(revision=2)), 422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')

    async def replay(headers):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=s['app']),
                base_url='https://test.invalid') as client:
            return await client.post('/emotion/piece/preview', json=s['request'],
                headers=dict(headers, **{'Idempotency-Key': KEY}))

    error(run(replay(bitmap)), 422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
    recovered = run(replay(expanded))
    assert recovered.status_code == 200
    assert recovered.json()['visual_recipe_hash'] == payload['visual_recipe_hash']
    assert recovered.json()['preview_revision'] == 2
    assert len(s['posts']) == 1


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('palette_version', [None, '2', '3'])
def test_subscriber_settings_negotiation_preserves_older_clients_and_saved_replay(harness, tier, palette_version):
    from piece_v2_visual import LEGACY_THEME_IDS, THEME_IDS
    s = harness
    s['adapter'].handoff = replace(s['adapter'].handoff,
        original=replace(s['adapter'].handoff.original, subscription_tier=tier))
    s['quota_tier'] = tier
    v2 = 'piece.rn_bitmap_renderer.ios.v2'
    s['row']['renderer_version'] = v2
    s['app'].state.piece_preview_runtime = {
        'ttl_seconds': 600, 'renderer_version': 'piece.rn_bitmap_renderer.ios.v1'}
    headers = {'Authorization': AUTH, 'X-Piece-Renderer': v2}
    if palette_version is not None:
        headers['X-Piece-Palette'] = palette_version
    changed = send(s, headers=headers, body=mutation(choice()))
    assert changed.status_code == 200
    payload = changed.json()
    caps = payload['plan_capabilities']
    assert caps['theme_ids'] == list(THEME_IDS if palette_version is not None else LEGACY_THEME_IDS)
    richer = tier == 'premium' or palette_version == '3'
    assert caps['aspect_ratios'] == (['4:5', '9:16'] if richer else ['4:5'])
    assert caps['branding_modes'] == (['required_subtle', 'off'] if richer else ['required_subtle'])
    assert caps['format_selection'] == ('eligible_choice' if tier == 'premium' else 'automatic')
    assert payload['piece_text_hash'] == s['original']['piece_text_hash']

    async def replay():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=s['app']),
                base_url='https://test.invalid') as client:
            return await client.post('/emotion/piece/preview', json=s['request'],
                headers=dict(headers, **{'Idempotency-Key': KEY}))
    recovered = run(replay())
    assert recovered.status_code == 200
    assert recovered.json()['plan_capabilities'] == caps
    assert recovered.json()['visual_recipe_hash'] == payload['visual_recipe_hash']
    assert recovered.json()['preview_revision'] == 2
    assert len(s['posts']) == 1


def test_premium_color_patch_round_trips_each_channel_and_legacy_recipe(harness):
    s = harness
    s['row']['renderer_version'] = 'piece.rn_bitmap_renderer.ios.v2'
    legacy_recipe = deepcopy(s['row']['visual_recipe'])
    legacy_hash = s['row']['visual_recipe_hash']
    headers = {'Authorization': AUTH, 'X-Piece-Palette': '7', 'X-Piece-Decoration-Palette': '8'}
    error(send(s, body=mutation(dict(choice(), text_color='#c0ffee')), headers=headers),
          422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')

    headers['X-Piece-Color-Palette'] = '9'
    selections = [
        ({'text_color': '#c0ffee'}, '#C0FFEE', None),
        ({'background_color': '#182a3c'}, '#C0FFEE', '#182A3C'),
        ({'text_color': None}, None, '#182A3C'),
        ({'background_color': None}, None, None),
    ]
    for revision, (selection, text, background) in enumerate(selections, start=1):
        response = send(s, body=mutation(dict(choice(), **selection), revision), headers=headers)
        assert response.status_code == 200, response.json()
        body = response.json()
        assert body['preview_revision'] == revision + 1
        assert body['plan_capabilities']['custom_colors'] is True
        assert body['piece_text'] == s['original']['piece_text']
        recipe = s['row']['visual_recipe']
        assert recipe == body['visual_recipe']
        assert recipe['font_style'].get('text_color') == text
        assert recipe['theme'].get('background_color') == background
        assert body['visual_recipe_hash'] == canonical_sha256_hex(recipe)
    assert s['row']['visual_recipe'] == legacy_recipe
    assert s['row']['visual_recipe_hash'] == legacy_hash


@pytest.mark.parametrize('selection', [{'text_color': '#ABC'}, {'background_color': '#12345678'},
                                      {'text_color': '#12XYZ3'}, {'background_color': ' #123456'}])
def test_invalid_custom_color_has_no_preview_write(harness, selection):
    s = harness
    s['row']['renderer_version'] = 'piece.rn_bitmap_renderer.ios.v2'
    headers = {'Authorization': AUTH, 'X-Piece-Palette': '7',
               'X-Piece-Decoration-Palette': '8', 'X-Piece-Color-Palette': '9'}
    error(send(s, body=mutation(dict(choice(), **selection)), headers=headers), 422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
    assert s['posts'] == []


@pytest.mark.parametrize('harness', ['short_essay'], indirect=True)
def test_premium_body_layout_patch_commits_and_resets_each_control(harness):
    s = harness
    s['row']['renderer_version'] = 'piece.rn_bitmap_renderer.ios.v2'
    original_recipe = deepcopy(s['row']['visual_recipe'])
    original_hash = s['row']['visual_recipe_hash']
    headers = {'Authorization': AUTH, 'X-Piece-Palette': '7',
               'X-Piece-Decoration-Palette': '8', 'X-Piece-Color-Palette': '9'}
    choices = {'line_spacing': 'compact', 'paragraph_spacing': 'relaxed',
               'content_margin': 'wide', 'text_position': 'top'}
    error(send(s, body=mutation(dict(choice(), **choices)), headers=headers),
          422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
    headers['X-Piece-Layout-Edit'] = '10'
    changed = send(s, body=mutation(dict(choice(), **choices)), headers=headers)
    assert changed.status_code == 200, changed.json()
    response = changed.json()
    caps = response['plan_capabilities']
    assert caps['line_spacing_ids'] == ['compact', 'default', 'relaxed']
    assert caps['paragraph_spacing_ids'] == ['compact', 'default', 'relaxed']
    assert caps['content_margin_ids'] == ['narrow', 'default', 'wide']
    assert caps['text_position_ids'] == ['top', 'center', 'bottom']
    assert {key: response['visual_recipe']['font_style'][key] for key in choices} == choices
    assert {k: s['row'][k] for k in UNCHANGED} == {k: s['original'][k] for k in UNCHANGED} | {
        'renderer_version': 'piece.rn_bitmap_renderer.ios.v2'}
    reset_one = send(s, body=mutation(dict(choice(), content_margin=None), revision=2), headers=headers)
    assert reset_one.status_code == 200, reset_one.json()
    font = reset_one.json()['visual_recipe']['font_style']
    assert 'content_margin' not in font
    assert {key: font[key] for key in choices if key != 'content_margin'} == {
        key: val for key, val in choices.items() if key != 'content_margin'}
    reset_all = send(s, body=mutation(dict(choice(), **dict.fromkeys(choices)), revision=3), headers=headers)
    assert reset_all.status_code == 200, reset_all.json()
    assert reset_all.json()['visual_recipe'] == original_recipe
    assert reset_all.json()['visual_recipe_hash'] == original_hash


@pytest.mark.parametrize('harness', ['quote'], indirect=True)
def test_premium_quote_has_no_paragraph_spacing_control(harness):
    harness['row']['renderer_version'] = 'piece.rn_bitmap_renderer.ios.v2'
    headers = {'Authorization': AUTH, 'X-Piece-Palette': '7', 'X-Piece-Decoration-Palette': '8',
               'X-Piece-Color-Palette': '9', 'X-Piece-Layout-Edit': '10'}
    error(send(harness, body=mutation(dict(choice(), paragraph_spacing='relaxed')), headers=headers),
          422, 'PIECE_VISUAL_SELECTION_NOT_ALLOWED')
    assert not harness['posts']
    response = send(harness, body=mutation(dict(choice(), line_spacing='relaxed')), headers=headers)
    assert response.status_code == 200, response.json()
    assert response.json()['plan_capabilities']['paragraph_spacing_ids'] == []
