"""Piece publication across the shared ASGI routes with synthetic Auth and PostgREST."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import sys

import httpx
import pytest
from fastapi import HTTPException

_AI_ROOT = Path(__file__).resolve().parents[2]
for _path in (_AI_ROOT, _AI_ROOT / 'services', _AI_ROOT / 'services' / 'ai_inference'):
    sys.path.insert(0, str(_path))

import api_nexus as nexus
import api_piece_v2 as piece
import app as shared
import health_consent_middleware as consent
import middleware_active_user_touch as active_touch
import piece_public_read_service as service
import supabase_client as database

OWNER = '20b0483e-5729-4f8e-94ad-f43ae9d6e638'
FOLLOWER = '6edd38b6-0f3f-40ee-9d44-42df9a0206b1'
STRANGER = '460edee1-0636-44de-8abe-3fedc2bf3741'
PIECE = 'f1fcf08d-4baf-422e-8faa-fab45f23e54e'
PIECE_ID = 'piece:' + PIECE
MUTATION = '/emotion/piece/' + PIECE_ID + '/visibility'
RESONANCE_FEED = '/nexus/pieces?include_piece_v2=true'
FEED = RESONANCE_FEED + '&include_piece_v2_resonance=false'
RESONANCE = '/nexus/pieces/' + PIECE_ID + '/resonance'
HISTORY = '/nexus/history/resonances?include_piece_v2=true'
PUBLISHED_AT = '2026-11-21T03:45:56+00:00'
RESONATED_AT = '2026-11-26T06:20:00+00:00'
BODY = 'この作品を通して、自分の気持ちをゆっくり言葉にできました。'
PRIVATE = 'SYNTHETIC_PRIVATE_SOURCE'
AUTH = {'owner': OWNER, 'follower': FOLLOWER, 'stranger': STRANGER}
SECOND_OWNER = '3a04822a-7516-4170-b3e8-e6c8c90a3f27'


def _history_row(index):
    return dict(public_id=f'piece:00000000-0000-4000-8000-{index:012d}', owner_user_id=SECOND_OWNER,
                body=BODY, published_at=PUBLISHED_AT, saved_at='2026-11-22T07:00:00+09:00',
                resonances=3, is_resonated=True, can_resonate=True)


@pytest.fixture
def application(monkeypatch):
    settings = dict(
        preview_requested=True, preview_ready=True,
        preview_runtime={'ttl_seconds': 600, 'renderer_version': 'synthetic-renderer.v1'},
        save_requested=True, save_ready=True,
        owner_read_requested=True, owner_read_ready=True,
        public_read_requested=True, public_read_ready=True,
        public_write_requested=True, public_write_ready=True,
        visibility_toggle_requested=True, visibility_toggle_ready=True,
    )
    app = shared.create_application(piece_preview_configuration=settings)
    state = {'visibility_scope': 'private', 'row_version': 2, 'secret': False}
    rpc_calls = []

    def block_network(*args, **kwargs):
        raise AssertionError('Only synthetic PostgREST requests may leave the ASGI app')

    async def require_user(token):
        if token not in AUTH:
            raise HTTPException(401, PRIVATE)
        return AUTH[token]

    async def verify_bearer(authorization):
        return await require_user(authorization.removeprefix('Bearer '))

    async def no_active_user(_token):
        return None

    async def read_profiles(user_ids):
        return {owner: {'display_name': 'あるユーザー', 'friend_code': PRIVATE} for owner in user_ids}

    async def read_retention(viewer_id):
        assert viewer_id == FOLLOWER
        return 'free', {'gte_iso': '2026-10-31T15:00:00Z', 'lt_iso': '2026-11-30T15:00:00Z'}

    async def no_legacy_history(*args, **kwargs):
        raise AssertionError('Native Piece history must not invoke the retired reader')

    def sql_error(message):
        return httpx.Response(400, json={'code': 'P0001', 'message': message, 'details': PRIVATE})

    def upstream(request):
        assert request.headers['authorization'] == 'Bearer synthetic-service-only'
        if request.method == 'GET':
            assert request.url.path == '/rest/v1/piece_records'
            params = request.url.params
            assert params['id'] == 'eq.' + PIECE and params['lifecycle_status'] == 'eq.saved'
            entry = {'id': PIECE, 'owner_user_id': OWNER, 'lifecycle_status': 'saved',
                     'row_version': state['row_version'], 'piece_text': BODY}
            return httpx.Response(200, json=[entry] if params['owner_user_id'] == 'eq.' + OWNER else [])
        assert request.method == 'POST'
        path = request.url.path.removeprefix('/rest/v1/rpc/')
        args = json.loads(request.content)
        if path == 'emlis_server_health_consent':
            assert args['p_user_id'] in AUTH.values()
            return httpx.Response(200, json={'version': 'test-only', 'revision': 1,
                                             'granted': args['p_user_id'] != state.get('withdrawn_user')})
        rpc_calls.append((path, args))
        if path == 'piece_set_visibility_v2':
            if args['p_owner_user_id'] != OWNER or args['p_piece_id'] != PIECE:
                return sql_error('PIECE_NOT_FOUND')
            if args['p_expected_row_version'] != state['row_version']:
                return sql_error('PIECE_CONFLICT')
            if args['p_visibility_scope'] == 'public' and state['secret']:
                return sql_error('PIECE_PUBLICATION_NOT_ALLOWED')
            if state['visibility_scope'] != args['p_visibility_scope']:
                state['visibility_scope'] = args['p_visibility_scope']
                state['row_version'] += 1
            return httpx.Response(200, json={
                'piece_id': PIECE,
                'visibility_scope': state['visibility_scope'],
                'row_version': state['row_version'],
            })
        can_follower_read = state['visibility_scope'] == 'public' and not state['secret'] and not state.get('revoked')
        reacted = state.get('resonated', False)
        if path == 'piece_set_resonance_v2':
            if args['p_viewer_user_id'] != FOLLOWER or args['p_piece_id'] != PIECE or not can_follower_read:
                return sql_error('PIECE_NOT_FOUND')
            reacted = state['resonated'] = args['p_resonated']
            return httpx.Response(200, json={'public_id': PIECE_ID, 'resonated': reacted,
                                             'resonances': int(reacted)})
        item = {'public_id': PIECE_ID, 'owner_user_id': OWNER, 'body': BODY, 'published_at': PUBLISHED_AT}
        if path == 'piece_read_public_unread_v2':
            assert args['p_viewer_user_id'] == FOLLOWER
            ids = ['piece:' + uid for uid in args['p_piece_ids']
                   if can_follower_read and uid != state.get('withdrawn_between_reads')]
            return httpx.Response(200, json={'eligible_ids': ids,
                'unread_ids': [iid for iid in ids if iid in state.get('unread', ())]})
        if path == 'piece_read_resonance_history_v2':
            assert args['p_viewer_user_id'] == FOLLOWER
            assert args['p_since'] == '2026-10-31T15:00:00Z' and args['p_until'] == '2026-11-30T15:00:00Z'
            rows = [dict(item, resonances=1, is_resonated=True, can_resonate=True,
                         saved_at=RESONATED_AT)] if can_follower_read and reacted else []
            # The current RPC filters and pages at the database, before
            # identity projection. The API must request only this page.
            rows.extend(row for row in state.get('history', [])
                        if row['owner_user_id'] == SECOND_OWNER and row['public_id'] not in state.get('hidden', ()))
            rows.sort(key=lambda row: (row['saved_at'], row['public_id']), reverse=args['p_order'] == 'newest')
            offset = args['p_offset']
            return httpx.Response(200, json={'total_items': len(rows),
                'items': rows[offset:offset + args['p_limit']]})
        assert path in {'piece_read_public_feed_v2', 'piece_read_resonance_feed_v2'}
        assert args['p_target_owner_user_id'] is None
        eligible = (args['p_viewer_user_id'] == FOLLOWER or
                    (args['p_viewer_user_id'] == OWNER and not args['p_following_only']))
        if not eligible or state['visibility_scope'] != 'public' or state['secret'] or (
                state.get('revoked') and args['p_viewer_user_id'] == FOLLOWER):
            return httpx.Response(200, json=[])
        if path == 'piece_read_resonance_feed_v2':
            can_resonate = args['p_viewer_user_id'] == FOLLOWER
            item.update(resonances=int(reacted), is_resonated=can_resonate and reacted, can_resonate=can_resonate)
        if state.get('malformed'):
            item['source_input_id'] = PRIVATE
        rows = [item]
        if state.get('older_post'):
            rows.append(dict(item, public_id=state['older_post'], published_at='2026-11-20T01:00:00+00:00'))
        if args['p_sort'] == 'oldest':
            rows.reverse()
        return httpx.Response(200, json=rows[:args['p_limit']])

    monkeypatch.setattr(socket.socket, 'connect', block_network)
    monkeypatch.setattr(consent, 'resolve_user_id_verified_fresh', require_user)
    monkeypatch.setattr(nexus, '_resolve_user_id_from_token', require_user)
    monkeypatch.setattr(nexus, '_resolve_history_retention_for_user', read_retention)
    monkeypatch.setattr(nexus, '_call_registered_route_json', no_legacy_history)
    monkeypatch.setattr(piece, '_verify_bearer', verify_bearer)
    monkeypatch.setattr(active_touch, 'resolve_user_id_verified_cached', no_active_user)
    monkeypatch.setattr(service, 'fetch_profiles_by_ids', read_profiles)
    monkeypatch.setattr(database, 'SUPABASE_URL', 'https://piece.invalid')
    monkeypatch.setattr(database, 'SUPABASE_SERVICE_ROLE_KEY', 'synthetic-service-only')

    def send(method, path, *, token='owner', **kwargs):
        headers = {'X-Piece-Publication': '1', **kwargs.pop('headers', {})}
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as backend:
                async def get_backend():
                    return backend
                monkeypatch.setattr(database, 'get_async_client', get_backend)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                             base_url='https://test.invalid') as http:
                    return await http.request(method, path, headers=headers, **kwargs)

        return asyncio.run(run())

    return send, state, rpc_calls


def test_publication_followers_and_withdrawal_use_one_saved_piece(application):
    send, _, calls = application
    assert send('GET', FEED, token='follower').json()['items'] == []

    published = send('PATCH', MUTATION, json={'expected_row_version': 2, 'visibility_scope': 'public'})
    assert published.status_code == 200
    assert published.headers['x-cocolon-contract-id'] == 'emotion.piece.visibility.v2'
    assert published.json() == {'piece_id': PIECE, 'visibility_scope': 'public', 'row_version': 3}

    call_count = len(calls)
    assert send('GET', '/nexus/pieces?include_piece_v2=false', token='follower').json()['items'] == []
    assert len(calls) == call_count
    follower = send('GET', FEED + '&sort=oldest&limit=7', token='follower')
    assert follower.status_code == 200
    assert 'no-store' in follower.headers['cache-control']
    assert calls[-1] == ('piece_read_public_feed_v2', {
        'p_viewer_user_id': FOLLOWER, 'p_target_owner_user_id': None, 'p_following_only': True,
        'p_sort': 'oldest', 'p_limit': 8,
    })
    items = [{
        'source_type': 'piece_v2', 'q_instance_id': PIECE_ID, 'body': BODY, 'created_at': PUBLISHED_AT,
        'owner': {'user_id': OWNER, 'display_name': 'あるユーザー'},
    }]
    assert follower.json()['items'] == items
    assert send('GET', FEED + '&following_only=false').json()['items'] == items
    assert send('GET', FEED, token='stranger').json()['items'] == []
    assert send('GET', FEED, token=None).status_code == 401

    withdrawn = send('PATCH', MUTATION, json={'expected_row_version': 3, 'visibility_scope': 'private'})
    assert withdrawn.status_code == 200
    assert withdrawn.json() == {'piece_id': PIECE, 'visibility_scope': 'private', 'row_version': 4}
    assert send('GET', FEED, token='follower').json()['items'] == []


def test_default_feed_orders_only_native_posts_and_retired_readers_cannot_expose_content(application):
    send, state, calls = application
    older = _history_row(1)['public_id']
    state.update(visibility_scope='public', older_post=older, unread={PIECE_ID})
    current = send('GET', '/nexus/pieces', token='follower')
    assert current.status_code == 200 and PRIVATE not in current.text
    rows = current.json()['items']
    assert [row['q_instance_id'] for row in rows] == [PIECE_ID, older]
    assert [row['viewer_state']['is_new'] for row in rows] == [True, False]
    assert all(row['source_type'] == 'piece_v2' for row in rows)
    limited = send('GET', RESONANCE_FEED + '&sort=oldest&limit=1', token='follower').json()
    assert limited['items'] == [rows[1]] and limited['has_more'] is True
    count = len(calls)
    for path in ('/nexus/reflections?include_piece_v2=true', '/piece/resonances/pieces?offset=2199'):
        retired = send('GET', path, token='follower')
        assert retired.status_code == 410 and BODY not in retired.text and PRIVATE not in retired.text
    assert len(calls) == count


def test_ineligible_or_non_owner_publication_keeps_private_state(application):
    send, state, _ = application
    body = {'expected_row_version': 2, 'visibility_scope': 'public'}
    rejected = send('PATCH', MUTATION, token='follower', json=body)
    assert rejected.status_code == 404 and rejected.json() == {'code': 'PIECE_NOT_FOUND'}
    state['secret'] = True
    rejected = send('PATCH', MUTATION, json=body)
    assert rejected.status_code == 422 and rejected.json() == {'code': 'PIECE_PUBLICATION_NOT_ALLOWED'}
    assert PRIVATE not in rejected.text
    assert state['visibility_scope'] == 'private' and state['row_version'] == 2


def test_withdrawal_between_feed_and_read_state_checks_removes_only_the_affected_piece(application):
    send, state, calls = application
    older = _history_row(2)['public_id']
    state.update(visibility_scope='public', older_post=older, withdrawn_between_reads=PIECE)
    response = send('GET', '/nexus/pieces', token='follower')
    assert response.status_code == 200 and PIECE_ID not in response.text
    assert [item['q_instance_id'] for item in response.json()['items']] == [older]
    assert [name for name, _ in calls] == ['piece_read_resonance_feed_v2', 'piece_read_public_unread_v2']


def test_consent_withdrawal_prevents_publication_reads_and_resonance_before_piece_rpc(application):
    send, state, calls = application
    for token, method, path, payload in (
            ('owner', 'PATCH', MUTATION, {'expected_row_version': 2, 'visibility_scope': 'public'}),
            ('follower', 'GET', RESONANCE_FEED, None),
            ('follower', 'GET', HISTORY, None),
            ('follower', 'PUT', RESONANCE, {'resonated': True})):
        state['withdrawn_user'] = AUTH[token]
        blocked = send(method, path, token=token, json=payload)
        assert blocked.status_code == 403 and blocked.json() == {'detail': 'health_consent_required'}
        assert 'no-store' in blocked.headers['cache-control']
    assert not calls and state['visibility_scope'] == 'private'


def test_malformed_native_projection_does_not_expose_source_metadata(application):
    send, state, _ = application
    state.update(visibility_scope='public', malformed=True)
    response = send('GET', FEED, token='follower')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Piece publication unavailable'}
    assert 'no-store' in response.headers['cache-control']
    assert PRIVATE not in response.text and BODY not in response.text


def test_initial_save_rejects_public_visibility_even_if_publication_is_enabled(application):
    send, state, calls = application
    response = send('POST', '/emotion/piece/save', headers={'Idempotency-Key': 'synthetic-save'}, json={
        'preview_id': PIECE,
        'expected_preview_revision': 1,
        'piece_text_hash': 'a' * 64,
        'content_payload_hash': 'b' * 64,
        'visual_recipe_hash': 'c' * 64,
        'visibility_scope': 'public',
    })
    assert response.status_code == 400
    assert response.json() == {'code': 'PIECE_REQUEST_INVALID'}
    assert calls == [] and state['visibility_scope'] == 'private'


def test_native_resonance_is_retained_on_read_and_removed_without_duplicates(application):
    send, state, calls = application
    state['visibility_scope'] = 'public'
    own = send('GET', RESONANCE_FEED + '&following_only=false').json()['items'][0]
    assert own['viewer_state'] == {'is_new': False, 'is_resonated': False, 'can_resonate': False}
    before = send('GET', RESONANCE_FEED, token='follower').json()['items'][0]
    assert before['metrics'] == {'views': 0, 'resonances': 0}
    assert before['viewer_state']['can_resonate'] is True
    for state_value in (True, True, False, False):
        updated = send('PUT', RESONANCE, token='follower', json={'resonated': state_value})
        assert updated.status_code == 200 and updated.headers['cache-control'] == 'private, no-store'
        assert updated.json() == {'q_instance_id': PIECE_ID, 'resonated': state_value, 'resonances': int(state_value)}
        assert calls[-1] == ('piece_set_resonance_v2', {
            'p_viewer_user_id': FOLLOWER, 'p_piece_id': PIECE, 'p_resonated': state_value,
        })
        item = send('GET', RESONANCE_FEED, token='follower').json()['items'][0]
        assert item['viewer_state']['is_resonated'] is state_value
        assert item['metrics']['resonances'] == int(state_value)
        history = send('GET', HISTORY, token='follower')
        assert history.headers['cache-control'] == 'private, no-store'
        assert history.json()['items'] == ([dict(item, saved_at=RESONATED_AT)] if state_value else [])
        history_status = send('GET', HISTORY + '&status_only=true&limit=1', token='follower')
        assert history_status.headers['cache-control'] == 'private, no-store'
        assert history_status.json()['items'] == (
            [{"q_instance_id": item["q_instance_id"], "saved_at": RESONATED_AT}] if state_value else []
        )
        assert send('GET', '/nexus/history/resonances', token='follower').json() == history.json()
        count = len(calls)
        assert send('GET', '/nexus/history/resonances?include_piece_v2=false', token='follower').json()['items'] == []
        assert len(calls) == count


def test_native_resonance_rechecks_visibility_and_keeps_other_history_sorted(application):
    send, state, calls = application
    state['visibility_scope'] = 'public'
    assert send('PUT', RESONANCE, token=None, json={'resonated': True}).status_code == 401
    assert send('PUT', RESONANCE, token='owner', json={'resonated': True}).status_code == 404
    assert send('PUT', RESONANCE, token='stranger', json={'resonated': True}).status_code == 404
    before = len(calls)
    assert send('PUT', RESONANCE, token='follower', json={'resonated': 'true'}).status_code == 422
    assert send('PUT', '/nexus/pieces/reflection:legacy/resonance', token='follower', json={'resonated': True}).status_code == 404
    assert len(calls) == before
    other = _history_row(2)
    state['history'] = [other]
    assert send('PUT', RESONANCE, token='follower', json={'resonated': True}).status_code == 200
    items = send('GET', HISTORY, token='follower').json()['items']
    assert [i['q_instance_id'] for i in items] == [PIECE_ID, other['public_id']]
    assert send('GET', HISTORY + '&offset=1&limit=1', token='follower').json()['items'] == items[1:]
    assert send('GET', HISTORY + '&order=oldest&offset=0&limit=1', token='follower').json()['items'] == items[1:]
    for changed in ({'revoked': True}, {'secret': True}, {'visibility_scope': 'private'}):
        state.update(revoked=False, secret=False, visibility_scope='public')
        state.update(changed)
        assert send('GET', RESONANCE_FEED, token='follower').json()['items'] == []
        assert send('GET', HISTORY, token='follower').json()['items'] == items[1:]
        assert send('PUT', RESONANCE, token='follower', json={'resonated': False}).status_code == 404


def test_native_resonance_history_keeps_order_beyond_the_legacy_scan_cap(application):
    send, state, calls = application
    state.update(visibility_scope='public', resonated=True, history=[_history_row(i) for i in range(4202)])
    first_page = send('GET', HISTORY, token='follower').json()
    assert first_page['items'][0]['q_instance_id'] == PIECE_ID
    assert first_page['total_items'] == 4203
    last_page = send('GET', HISTORY + '&order=oldest&offset=4201', token='follower').json()
    assert [i['q_instance_id'] for i in last_page['items']] == [_history_row(4201)['public_id'], PIECE_ID]
    assert send('GET', HISTORY + '&offset=4203', token='follower').json()['items'] == []
    assert [(name, args['p_limit'], args['p_offset']) for name, args in calls] == [
        ('piece_read_resonance_history_v2', 20, offset) for offset in (0, 4201, 4203)]


def test_native_history_keeps_visible_page_after_two_thousand(application):
    send, state, calls = application
    records = [_history_row(i) for i in range(2202)]
    records[2200].update(owner_user_id=STRANGER, body=PRIVATE)
    state['history'] = records
    result = send('GET', HISTORY + '&order=oldest&offset=2199&limit=3', token='follower')
    assert result.status_code == 200 and PRIVATE not in result.text
    assert result.json()['total_items'] == 2201
    assert [i['q_instance_id'] for i in result.json()['items']] == [records[i]['public_id'] for i in (2199, 2201)]
    assert len(calls) == 1
    assert calls[0][1]['p_offset'] == 2199 and calls[0][1]['p_limit'] == 3
    # Repeated or non-native identifiers must not revive a retired alias.
    for invalid in (records[2199]['public_id'], 'reflection:legacy'):
        records[2201]['public_id'] = invalid
        rejected = send('GET', HISTORY + '&order=oldest&offset=2199&limit=3', token='follower')
        assert rejected.status_code == 503 and PRIVATE not in rejected.text and BODY not in rejected.text


def test_large_native_history_page_keeps_read_state_metrics_and_private_fields(application):
    send, state, calls = application
    records = [_history_row(i) for i in range(1001, 1501)]
    records[1]['saved_at'] = '2026-11-21T08:00:00+00:00'
    records[209]['body'] = PRIVATE
    state.update(history=records, hidden={records[209]['public_id']})
    for offset, indices in [(0, [1002, 1001]), (497, [1499, 1500])]:
        response = send('GET', HISTORY + f'&order=oldest&offset={offset}&limit=2', token='follower')
        assert response.status_code == 200 and PRIVATE not in response.text
        payload = response.json()
        assert payload['total_items'] == 499
        assert [i['q_instance_id'] for i in payload['items']] == [_history_row(i)['public_id'] for i in indices]
        if offset == 0:
            assert payload['items'][0]['saved_at'] == records[1]['saved_at']
        for item in payload['items']:
            assert item['body'] == BODY
            assert item['metrics'] == {'views': 0, 'resonances': 3}
            assert item['viewer_state'] == {'is_new': False, 'is_resonated': True, 'can_resonate': True}
    assert [(args['p_offset'], args['p_limit']) for _, args in calls] == [(0, 2), (497, 2)]
    # Unexpected private data from storage must fail the whole projection.
    records[-1]['source_input_id'] = PRIVATE
    rejected = send('GET', HISTORY + '&order=oldest&offset=497&limit=2', token='follower')
    assert rejected.status_code == 503 and PRIVATE not in rejected.text and BODY not in rejected.text
