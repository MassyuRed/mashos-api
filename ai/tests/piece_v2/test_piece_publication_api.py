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
import middleware_active_user_touch as active_touch
import piece_public_read_service as service
import supabase_client as database

OWNER = '20b0483e-5729-4f8e-94ad-f43ae9d6e638'
FOLLOWER = '6edd38b6-0f3f-40ee-9d44-42df9a0206b1'
STRANGER = '460edee1-0636-44de-8abe-3fedc2bf3741'
PIECE = 'f1fcf08d-4baf-422e-8faa-fab45f23e54e'
PIECE_ID = 'piece:' + PIECE
MUTATION = '/emotion/piece/' + PIECE_ID + '/visibility'
FEED = '/nexus/pieces?include_piece_v2=true'
RESONANCE_FEED = FEED + '&include_piece_v2_resonance=true'
RESONANCE = '/nexus/pieces/' + PIECE_ID + '/resonance'
HISTORY = '/nexus/history/resonances?include_piece_v2=true'
PUBLISHED_AT = '2026-11-21T03:45:56+00:00'
RESONATED_AT = '2026-11-26T06:20:00+00:00'
BODY = 'この作品を通して、自分の気持ちをゆっくり言葉にできました。'
PRIVATE = 'SYNTHETIC_PRIVATE_SOURCE'
AUTH = {'owner': OWNER, 'follower': FOLLOWER, 'stranger': STRANGER}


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

    async def followed_owners(*, viewer_user_id, limit, received_only=False):
        return {OWNER} if viewer_user_id == FOLLOWER else set()

    async def no_legacy_rows(*args, **kwargs):
        return []

    async def read_profiles(user_ids):
        return {owner: {'display_name': 'あるユーザー', 'friend_code': PRIVATE} for owner in user_ids}

    async def read_retention(viewer_id):
        assert viewer_id == FOLLOWER
        return 'free', {'gte_iso': '2026-10-31T15:00:00Z', 'lt_iso': '2026-11-30T15:00:00Z'}

    async def read_legacy_history(_, *, path, detail, order, limit, offset, authorization):
        assert path == '/piece/resonances/pieces'
        state.setdefault('legacy_queries', []).append((limit, offset))
        rows = sorted(state.get('legacy_history', []), key=lambda row: (row['saved_at'], row['q_instance_id']),
                      reverse=order == 'newest')
        return {'status': 'ok', 'order': order, 'limit': limit, 'offset': offset,
                'total_items': len(rows), 'items': rows[offset:offset + limit]}

    def sql_error(message):
        return httpx.Response(400, json={'code': 'P0001', 'message': message, 'details': PRIVATE})

    def upstream(request):
        assert request.headers['authorization'] == 'Bearer synthetic-service-only'
        assert request.method == 'POST'
        path = request.url.path.removeprefix('/rest/v1/rpc/')
        args = json.loads(request.content)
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
        if path == 'piece_read_resonance_history_v2':
            assert args['p_viewer_user_id'] == FOLLOWER
            assert args['p_since'] == '2026-10-31T15:00:00Z' and args['p_until'] == '2026-11-30T15:00:00Z'
            rows = [dict(item, resonances=1, is_resonated=True, can_resonate=True,
                         saved_at=RESONATED_AT)] if can_follower_read and reacted else []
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
        return httpx.Response(200, json=[item])

    monkeypatch.setattr(socket.socket, 'connect', block_network)
    monkeypatch.setattr(nexus, '_resolve_user_id_from_token', require_user)
    monkeypatch.setattr(nexus, '_resolve_history_retention_for_user', read_retention)
    monkeypatch.setattr(nexus, '_call_registered_route_json', read_legacy_history)
    monkeypatch.setattr(piece, '_verify_bearer', verify_bearer)
    monkeypatch.setattr(active_touch, 'resolve_user_id_verified_cached', no_active_user)
    monkeypatch.setattr(service, 'fetch_followed_owner_ids', followed_owners)
    monkeypatch.setattr(service, 'fetch_active_emotion_generated_reflections_for_owner', no_legacy_rows)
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
    assert send('GET', '/nexus/pieces', token='follower').json()['items'] == []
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


def test_native_posts_and_legacy_display_share_sorting_only_for_opted_in_clients(application, monkeypatch):
    send, state, _ = application
    state['visibility_scope'] = 'public'
    legacy = {
        'source_type': 'emotion_generated', 'q_instance_id': 'reflection:legacy',
        'owner': {'user_id': OWNER, 'display_name': 'あるユーザー', 'friend_code': None},
        'question': {'q_key': 'legacy', 'title': '過去のタイトル'},
        'body': '過去の投稿本文', 'created_at': '2026-11-20T01:00:00+00:00',
        'metrics': {'views': 7, 'resonances': 2},
        'viewer_state': {'is_new': True, 'is_resonated': False, 'can_resonate': True},
    }

    async def legacy_items(*, viewer_user_id, rows, received_only=False):
        assert viewer_user_id == FOLLOWER
        return [legacy]

    monkeypatch.setattr(service, '_build_public_piece_items', legacy_items)
    current = send('GET', FEED, token='follower').json()
    assert current['items'][0]['q_instance_id'] == PIECE_ID
    assert current['items'][1] == legacy
    old = send('GET', '/nexus/pieces?include_piece_v2=false', token='follower').json()
    assert old['items'] == [legacy]
    alias = send('GET', '/nexus/reflections?include_piece_v2=true', token='follower')
    assert alias.status_code == 200 and alias.json()['items'] == [legacy]
    limited = send('GET', FEED + '&sort=oldest&limit=1', token='follower').json()
    assert limited['items'] == [legacy]
    assert limited['has_more'] is True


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
        assert send('GET', '/nexus/history/resonances', token='follower').json()['items'] == []


def test_native_resonance_rechecks_visibility_and_keeps_legacy_history_sorted(application):
    send, state, calls = application
    state['visibility_scope'] = 'public'
    assert send('PUT', RESONANCE, token=None, json={'resonated': True}).status_code == 401
    assert send('PUT', RESONANCE, token='owner', json={'resonated': True}).status_code == 404
    assert send('PUT', RESONANCE, token='stranger', json={'resonated': True}).status_code == 404
    before = len(calls)
    assert send('PUT', RESONANCE, token='follower', json={'resonated': 'true'}).status_code == 422
    assert send('PUT', '/nexus/pieces/reflection:legacy/resonance', token='follower', json={'resonated': True}).status_code == 404
    assert len(calls) == before
    legacy = {'q_instance_id': 'reflection:legacy', 'saved_at': '2026-11-22T07:00:00+09:00'}
    state['legacy_history'] = [legacy]
    assert send('PUT', RESONANCE, token='follower', json={'resonated': True}).status_code == 200
    assert [i['q_instance_id'] for i in send('GET', HISTORY, token='follower').json()['items']] == [PIECE_ID, legacy['q_instance_id']]
    assert send('GET', HISTORY + '&offset=1&limit=1', token='follower').json()['items'] == [legacy]
    assert send('GET', HISTORY + '&order=oldest&offset=0&limit=1', token='follower').json()['items'] == [legacy]
    for changed in ({'revoked': True}, {'secret': True}, {'visibility_scope': 'private'}):
        state.update(revoked=False, secret=False, visibility_scope='public')
        state.update(changed)
        assert send('GET', RESONANCE_FEED, token='follower').json()['items'] == []
        assert send('GET', HISTORY, token='follower').json()['items'] == [legacy]
        assert send('PUT', RESONANCE, token='follower', json={'resonated': False}).status_code == 404


def test_native_resonance_history_keeps_order_beyond_the_legacy_scan_cap(application):
    send, state, calls = application
    state.update(visibility_scope='public', resonated=True, legacy_history=[
        {'q_instance_id': f'reflection:{number:04d}', 'saved_at': '2026-11-22T07:00:00+09:00'}
        for number in range(4202)
    ])
    first_page = send('GET', HISTORY, token='follower').json()
    assert state['legacy_queries'] == [(20, 0)]
    assert first_page['items'][0]['q_instance_id'] == PIECE_ID
    assert first_page['total_items'] == 4203

    last_page = send('GET', HISTORY + '&order=oldest&offset=4201', token='follower').json()
    assert state['legacy_queries'] == [(20, 0), (4221, 0)]
    assert [item['q_instance_id'] for item in last_page['items']] == ['reflection:4201', PIECE_ID]
    assert calls[-1][1]['p_limit'] == 200
    assert send('GET', HISTORY + '&offset=4203', token='follower').json()['items'] == []


def test_legacy_resonance_history_loads_followed_items_after_two_thousand(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import api_piece_runtime as runtime

    records = [{'q_instance_id': f'reflection:{index:04d}', 'created_at': '2023-01-01T00:00:00Z'}
               for index in range(2202)]
    legacy_alias = '0000'
    records.append({'q_instance_id': legacy_alias, 'created_at': '2024-01-01T00:00:00Z'})
    calls = []

    async def user(token):
        assert token == 'follower'
        return FOLLOWER

    async def rows(path, *, params):
        assert params['viewer_user_id'] == f'eq.{FOLLOWER}'
        assert params['order'] == 'created_at.asc,q_instance_id.asc'
        offset, limit = int(params['offset']), int(params['limit'])
        assert limit <= 200
        calls.append((path, offset))
        return records[offset:offset + limit] if path.endswith(runtime.RESONANCES_TABLE) else []

    async def generated(ids, **kwargs):
        return {key: {'public_id': 'reflection:0000' if key == legacy_alias else key,
                      'owner_user_id': STRANGER if key == 'reflection:2200' else OWNER}
                for key in ids}

    async def followed(viewer_id, candidate_ids):
        assert viewer_id == FOLLOWER and candidate_ids == {OWNER, STRANGER}
        return {OWNER}

    async def build(*, prepared_rows, **kwargs):
        assert len(prepared_rows) <= 200
        return [runtime.QnaSavedReflectionItem(q_instance_id=iid, q_key=iid, title='Piece',
                 owner_user_id=owner, saved_at=at) for iid, owner, at in prepared_rows]

    monkeypatch.setattr(runtime, '_resolve_user_id_from_token', user)
    monkeypatch.setattr(runtime, '_sb_get_json_local', rows)
    monkeypatch.setattr(runtime, '_fetch_generated_reflections_by_public_ids', generated)
    monkeypatch.setattr(runtime, 'filter_piece_visible_owner_ids', followed)
    monkeypatch.setattr(runtime, '_build_saved_generated_items', build)
    app = FastAPI()
    runtime.register_piece_runtime_routes(app)
    result = TestClient(app).get('/piece/resonances/pieces?order=oldest&offset=2199&limit=3',
                                 headers={'Authorization': 'Bearer follower'})
    assert result.status_code == 200
    assert result.json()['total_items'] == 2201
    assert [item['q_instance_id'] for item in result.json()['items']] == [
        'reflection:2199', 'reflection:2201',
    ]
    assert any(offset == 2200 for _, offset in calls)


def test_large_legacy_resonance_page_keeps_original_piece_read_state_and_metrics(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import api_piece_runtime as runtime

    question_ids = range(1001, 1501)
    saved_at = '2022-05-06T07:08:09Z'
    secret_question = 1210
    records = [{'q_instance_id': f'{OWNER}:{qid}', 'created_at': saved_at} for qid in question_ids]
    echo = {'q_instance_id': f'{OWNER}:1002', 'target_user_id': OWNER, 'question_id': 1002,
            'created_at': '2020-05-06T07:08:09Z'}
    metric_read_sizes = []

    async def user(token):
        assert token == 'follower'
        return FOLLOWER

    async def upstream(path, *, params):
        table = path.rsplit('/', 1)[-1]
        if table in {runtime.RESONANCES_TABLE, runtime.ECHOES_TABLE}:
            assert params['viewer_user_id'] == f'eq.{FOLLOWER}'
            rows = records if table == runtime.RESONANCES_TABLE else [echo]
            offset = int(params.get('offset', 0))
            # Mirror a PostgREST result ceiling even if the API asks for more.
            limit = min(int(params['limit']), 200)
            return httpx.Response(200, json=rows[offset:offset + limit])
        assert table in {runtime.METRICS_READ_TABLE, runtime.READS_READ_TABLE}
        ids = json.loads('[' + params['q_instance_id'].removeprefix('in.(').removesuffix(')') + ']')
        metric_read_sizes.append(len(ids))
        if len(ids) > 200:
            return httpx.Response(414)
        if table == runtime.METRICS_READ_TABLE:
            return httpx.Response(200, json=[{'q_instance_id': iid, 'views': 7, 'resonances': 3}
                                             for iid in ids])
        assert params['viewer_user_id'] == f'eq.{FOLLOWER}'
        return httpx.Response(200, json=[{'q_instance_id': iid} for iid in ids])

    async def no_generated(*args, **kwargs):
        return {}

    async def following(*, viewer_user_id, **kwargs):
        assert viewer_user_id == FOLLOWER
        return {OWNER}

    async def visible(viewer_user_id, owner_user_ids):
        return (await following(viewer_user_id=viewer_user_id)) & owner_user_ids

    async def owner_policy(owner_ids):
        assert owner_ids <= {OWNER}
        return {oid: {'build_tier': 'standard'} for oid in owner_ids}

    async def questions(build_tiers):
        assert build_tiers == {'standard'}
        return {'standard': {qid: '最近うれしかったことは？' for qid in question_ids}}

    async def answers(*, user_id, question_ids):
        assert user_id == OWNER
        return {qid: {'answer_text': PRIVATE if qid == secret_question else BODY,
                      'created_at': PUBLISHED_AT, 'is_secret': qid == secret_question}
                for qid in question_ids}

    async def no_profiles(*args, **kwargs):
        return {}

    async def no_hidden_codes(*args, **kwargs):
        return set()

    monkeypatch.setattr(runtime, '_resolve_user_id_from_token', user)
    monkeypatch.setattr(runtime, '_sb_get', upstream)
    monkeypatch.setattr(runtime, '_fetch_generated_reflections_by_public_ids', no_generated)
    monkeypatch.setattr(runtime, '_fetch_followed_owner_ids', following)
    monkeypatch.setattr(runtime, 'filter_piece_visible_owner_ids', visible)
    monkeypatch.setattr(runtime, '_resolve_owner_reflection_policies', owner_policy)
    monkeypatch.setattr(runtime, '_fetch_question_maps_for_build_tiers', questions)
    monkeypatch.setattr(runtime, '_fetch_profile_answers', answers)
    monkeypatch.setattr(runtime, '_fetch_profiles_by_ids', no_profiles)
    monkeypatch.setattr(runtime, 'hidden_share_code_owner_ids', no_hidden_codes)
    app = FastAPI()
    runtime.register_piece_runtime_routes(app)

    headers = {'Authorization': 'Bearer follower'}
    with TestClient(app) as client:
        first_page = client.get('/piece/resonances/pieces?order=oldest&limit=2', headers=headers)
        last_page = client.get('/piece/resonances/pieces?order=oldest&offset=497&limit=2', headers=headers)

    for response, expected_ids in [(first_page, [1002, 1001]), (last_page, [1499, 1500])]:
        assert response.status_code == 200
        assert PRIVATE not in response.text
        payload = response.json()
        assert payload['total_items'] == 499
        assert [item['q_instance_id'] for item in payload['items']] == [f'{OWNER}:{qid}' for qid in expected_ids]
        for item in payload['items']:
            assert item['body'] == BODY
            assert item['metrics'] == {'views': 7, 'resonances': 3}
            assert item['viewer_state'] == {'is_new': False, 'is_resonated': True, 'can_resonate': True}
    assert first_page.json()['items'][0]['saved_at'] == echo['created_at']
    assert metric_read_sizes and max(metric_read_sizes) <= 200
