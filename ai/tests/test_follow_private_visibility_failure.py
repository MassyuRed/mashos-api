"""Visibility failure cannot bypass a private account's approval boundary."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException

import api_follow_graph as graph
import api_account_visibility as account
import api_self_structure as owner


def follow(monkeypatch, visibility):
    writes = []
    async def user(*args): return 'synthetic-viewer'
    async def existing(*args): return False
    async def read(*args, **kwargs):
        if isinstance(visibility, Exception): raise visibility
        return visibility
    async def link(*args): writes.append(('link', args))
    async def request(*args): writes.append(('request', args)); return True
    async def no_request(*args): return None
    async def cleanup(*args): return None
    monkeypatch.setattr(graph, "require_contact_available", cleanup)
    monkeypatch.setattr(graph, '_resolve_user_id_from_token', user)
    monkeypatch.setattr(graph, '_is_already_registered', existing)
    monkeypatch.setattr(owner, '_sb_get', read)
    monkeypatch.setattr(graph, '_insert_direct_follow', link)
    monkeypatch.setattr(graph, '_insert_follow_request', request)
    monkeypatch.setattr(graph, '_find_existing_follow_request_id', no_request)
    monkeypatch.setattr(graph, '_delete_follow_request_pair', cleanup)
    app = FastAPI()
    graph.register_follow_graph_routes(app)
    endpoint = next(r.endpoint for r in app.routes if r.path == '/follow/create')
    body = SimpleNamespace(owner_user_id='synthetic-owner', connect_code=None, myprofile_code=None)
    return endpoint(body, authorization='Bearer synthetic-token'), writes


@pytest.mark.parametrize('failure', [
    httpx.Response(500, text='upstream unavailable'),
    httpx.Response(403, text='denied'),
    ConnectionError('synthetic transport offline'),
])
def test_visibility_failure_has_no_link_or_request_side_effect(monkeypatch, failure):
    work, writes = follow(monkeypatch, failure)
    with pytest.raises((HTTPException, ConnectionError)):
        asyncio.run(work)
    assert writes == []


@pytest.mark.parametrize('rows,kind,result', [
    ([{'is_private_account': True}], 'request', 'requested'),
    ([{'is_private_account': False}], 'link', 'followed'),
    ([{'is_private_account': False, 'requires_follow_approval': True}], 'request', 'requested'),
    ([{'is_private_account': True, 'requires_follow_approval': False}], 'link', 'followed'),
    ([], 'link', 'followed'),
])
def test_verified_private_public_and_missing_row_preserve_policy(monkeypatch, rows, kind, result):
    work, writes = follow(monkeypatch, httpx.Response(200, json=rows))
    response = asyncio.run(work)
    assert response.result == result
    assert [write[0] for write in writes] == [kind]


def test_account_choice_reaches_normal_follow_and_pending_approval_routes(monkeypatch):
    settings = {'user_id': 'owner', 'is_private_account': True, 'is_friend_code_public': False}
    pending = {}
    links = set()

    async def resolve(token):
        return token

    async def contact_available(*_):
        return None

    monkeypatch.setattr(graph, "require_contact_available", contact_available)

    async def get_settings(uid):
        return settings if uid == 'owner' else {}

    async def update_settings(path, *, json, prefer):
        assert path == '/rest/v1/account_visibility_settings'
        assert prefer == 'resolution=merge-duplicates,return=representation'
        assert set(json) == {'user_id', 'requires_follow_approval'}
        assert json['user_id'] == 'owner'
        settings.update(json)
        return httpx.Response(201, json=[settings])

    async def visibility_rows(path, *, params):
        assert path == '/rest/v1/account_visibility_settings'
        assert params['user_id'] == 'eq.owner'
        return httpx.Response(200, json=[settings])

    async def pending_rows(path, *, params):
        assert path == '/rest/v1/follow_requests'
        keys = {'target_user_id', 'requester_user_id'} & params.keys()
        return httpx.Response(200, json=[r for r in pending.values() if all(
            params[key] == f'eq.{r[key]}' for key in keys
        )])

    async def request_id(requester, target):
        return next((r['id'] for r in pending.values() if
                     (r['requester_user_id'], r['target_user_id']) == (requester, target)), None)

    async def insert_request(requester, target):
        pending['request'] = {'id': 'request', 'requester_user_id': requester, 'target_user_id': target}
        return 'request'

    async def read_request(rid):
        return pending.get(rid)

    async def remove_request(rid):
        pending.pop(rid)

    async def is_linked(requester, target):
        return (requester, target) in links

    notices = []
    async def rpc(fn, *, payload):
        assert fn == "emlis_direct_follow"
        pair = (payload["p_viewer"], payload["p_owner"])
        assert not settings["requires_follow_approval"]
        notices.append(pair)
        links.add(pair)
        return httpx.Response(200, json=True)

    monkeypatch.setattr(graph, "_sb_post_rpc", rpc)

    async def link(requester, target):
        links.add((requester, target))

    async def noop(*args):
        return {}

    monkeypatch.setenv('FOLLOWER_SHARING_ENABLED', 'true')
    monkeypatch.setattr(account, '_resolve_user_id_from_token', resolve)
    monkeypatch.setattr(account, '_get_or_create_settings', get_settings)
    monkeypatch.setattr(account, '_sb_post', update_settings)
    monkeypatch.setattr(owner, '_sb_get', visibility_rows)
    monkeypatch.setattr(graph, '_sb_get', pending_rows)
    monkeypatch.setattr(graph, '_resolve_user_id_from_token', resolve)
    monkeypatch.setattr(graph, '_is_already_registered', is_linked)
    monkeypatch.setattr(graph, '_find_existing_follow_request_id', request_id)
    monkeypatch.setattr(graph, '_insert_follow_request', insert_request)
    monkeypatch.setattr(graph, '_get_follow_request_by_id', read_request)
    monkeypatch.setattr(graph, '_delete_follow_request_by_id', remove_request)
    monkeypatch.setattr(graph, '_delete_follow_request_pair', noop)
    monkeypatch.setattr(graph, '_fetch_profiles_basic_map', noop)
    monkeypatch.setattr(graph, '_insert_myprofile_link', link)

    app = FastAPI()
    account.register_account_visibility_routes(app)
    graph.register_follow_graph_routes(app)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            headers = {who: {'Authorization': f'Bearer {who}'} for who in ('owner', 'sender', 'other')}
            setting_path = '/account/visibility/me'
            read = await client.get(setting_path, headers=headers['owner'])
            assert read.json()['requires_follow_approval'] is True
            blocked = await client.patch(setting_path, headers=headers['owner'], json={
                'requires_follow_approval': False, 'is_share_code_public': True,
            })
            assert blocked.status_code == 400

            saved = await client.patch(setting_path, headers=headers['owner'],
                                       json={'requires_follow_approval': True})
            assert saved.status_code == 200
            assert saved.json()['is_share_code_public'] is False
            assert links == set()
            created = await client.post('/follow/create', headers=headers['sender'],
                                        json={'owner_user_id': 'owner'})
            assert created.json()['result'] == 'requested'
            duplicate = await client.post('/follow/create', headers=headers['sender'],
                                          json={'owner_user_id': 'owner'})
            assert duplicate.json()['result'] == 'requested'
            incoming = await client.get('/follow/requests/incoming', headers=headers['owner'])
            outgoing = await client.get('/follow/requests/outgoing', headers=headers['sender'])
            assert [r['request_id'] for r in incoming.json()['requests']] == ['request']
            assert [r['request_id'] for r in outgoing.json()['requests']] == ['request']
            outsider = await client.post('/follow/requests/approve', headers=headers['other'],
                                         json={'request_id': 'request'})
            assert outsider.status_code == 403
            assert links == set()
            accepted = await client.post('/follow/requests/approve', headers=headers['owner'],
                                          json={'request_id': 'request'})
            assert accepted.json()['result'] == 'approved'
            assert notices == []
            after = await client.get('/follow/requests/incoming', headers=headers['owner'])
            assert after.json()['requests'] == []
            assert links == {('sender', 'owner')}

            saved = await client.patch(setting_path, headers=headers['owner'],
                                       json={'requires_follow_approval': False})
            assert saved.json()['requires_follow_approval'] is False
            assert saved.json()['is_private_account'] is True
            assert saved.json()['is_share_code_public'] is False
            followed = await client.post('/follow/create', headers=headers['other'],
                                         json={'owner_user_id': 'owner'})
            assert followed.json()['result'] == 'followed'
            for who in ('other', 'sender'):
                repeat = await client.post('/follow/create', headers=headers[who], json={'owner_user_id': 'owner'})
                assert repeat.json()['result'] == 'followed'
            assert notices == [('other', 'owner')]
            assert links == {('sender', 'owner'), ('other', 'owner')}

    asyncio.run(exercise())
