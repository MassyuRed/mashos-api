"""Formerly consented users can manage saved items, never start processing."""
import sys
from pathlib import Path
from unittest.mock import AsyncMock
import httpx
import pytest
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'services' / 'ai_inference'))
import health_consent_guard as guard
import health_consent_middleware as middleware
import api_emotion_history_search as search
import api_emotion_history_manage as manage

OWNER = 'fe359b58-8a1a-4e1e-b788-e2e7e1c683f7'
ITEM = '00000000-0000-0000-0000-000000000023'
VERSION = 'emlis-20261223-v2'
HEADERS = {'Authorization': 'Bearer synthetic'}


def receipt(granted=False, revision=2):
    return httpx.Response(200, json={'version': VERSION, 'revision': revision, 'granted': granted})


def withdrawn(value=True, revision=2):
    return httpx.Response(200, json={'version': VERSION, 'revision': revision, 'withdrawn': value})


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(middleware, 'resolve_user_id_verified_fresh', AsyncMock(return_value=OWNER))
    mock = AsyncMock()
    monkeypatch.setattr(guard, 'sb_post_rpc', mock)
    return mock


@pytest.mark.anyio
async def test_withdrawal_only_exact_management_routes_and_no_processing(db):
    async def route(scope, receive, send):
        assert guard.withdrawal_limited()
        # An accidentally called generation helper cannot obtain a grant,
        # even if reconsent wins the race during this request.
        with pytest.raises(guard.ConsentRequired):
            await guard.require_consent(OWNER)
        with pytest.raises(guard.ConsentRequired):
            await guard.require_bound_consent(OWNER)
        with pytest.raises(guard.ConsentRequired):
            guard.bind_owner(OWNER, VERSION, 3)
        await send({'type': 'http.response.start', 'status': 204, 'headers': []})
        await send({'type': 'http.response.body', 'body': b''})

    async def rpc(name, payload, **kwargs):
        assert payload == {'p_user_id': OWNER}
        if name == 'emlis_server_health_consent':
            return receipt()
        assert name == 'emlis_server_withdrawn_access'
        return withdrawn()

    db.side_effect = rpc
    app = middleware.HealthConsentMiddleware(route)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        for method, path in (
            ('GET', '/emotion/history/search'), ('POST', '/emotion/history/search'),
            ('DELETE', '/emotion/history/' + ITEM),
            ('GET', '/emlis/threads/by-input/' + ITEM),
            ('GET', '/emotion/piece/history'), ('GET', '/emotion/piece/' + ITEM),
            ('DELETE', '/emotion/piece/piece:' + ITEM),
        ):
            assert (await client.request(method, path, headers=HEADERS)).status_code == 204
            assert not guard.withdrawal_limited()
        for method, path in (
            ('POST', '/emotion/submit'), ('POST', '/emotion/history/' + ITEM),
            ('PATCH', '/emotion/history/' + ITEM), ('DELETE', '/emotion/history/not-id'),
            ('POST', '/emlis/threads/by-input/' + ITEM),
            ('POST', '/emlis/threads/' + ITEM + '/answers'),
            ('GET', '/emotion/piece/' + ITEM + '/export'),
            ('PATCH', '/emotion/piece/' + ITEM + '/visibility'),
            ('POST', '/emotion/piece/preview'), ('GET', '/analysis/watashi-map'),
            ('POST', '/subscription/web/checkout'), ('GET', '/emotion/feed'),
        ):
            assert (await client.request(method, path, headers=HEADERS)).status_code == 403
        assert (await client.get('/emotion/piece/history')).status_code == 401


@pytest.mark.anyio
async def test_pending_or_malformed_withdrawal_receipt_cannot_manage(db):
    async def forbidden(*args):
        pytest.fail('handler reached without verified grant or withdrawal')
    app = middleware.HealthConsentMiddleware(forbidden)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        for result, status in (
            (withdrawn(False, 0), 403),
            (withdrawn(False, 1), 403),
            (withdrawn(True, 1), 503),
            (withdrawn(True, True), 503),
            (httpx.Response(200, json={'withdrawn': True}), 503),
            (httpx.Response(500), 503),
        ):
            db.side_effect = [receipt(False, 0), result]
            assert (await client.get('/emotion/piece/history', headers=HEADERS)).status_code == status
            assert not guard.withdrawal_limited()
        db.side_effect = [httpx.Response(503)]
        assert (await client.get('/emotion/piece/history', headers=HEADERS)).status_code == 503


@pytest.mark.anyio
async def test_history_read_only_filters_owner_and_rejects_free_text(db, monkeypatch):
    async def rpc(name, payload, **kwargs):
        return receipt() if name == 'emlis_server_health_consent' else withdrawn()
    db.side_effect = rpc
    monkeypatch.setattr(search, '_resolve_user_id_from_token', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(search, '_resolve_history_tier_str_async', AsyncMock(return_value='premium'))
    query = AsyncMock(return_value=httpx.Response(200, json=[{'id': ITEM, 'memo': 'existing only'}]))
    monkeypatch.setattr(search, '_sb_get_emotions', query)
    app = FastAPI()
    search.register_emotion_history_search_routes(app)
    app.add_middleware(middleware.HealthConsentMiddleware)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        ok = await client.post('/emotion/history/search', headers=HEADERS,
                               json={'query': '', 'order': 'asc', 'offset': 3, 'limit': 25})
        assert ok.status_code == 200 and ok.json()['items'][0]['id'] == ITEM
        params = query.await_args.kwargs['params']
        assert ('user_id', 'eq.' + OWNER) in params and ('offset', '3') in params
        assert not any(key == 'and' for key, _ in params)
        assert (await client.post('/emotion/history/search', headers=HEADERS, json={'query': 'new text'})).status_code == 403
        assert (await client.get('/emotion/history/search?query=new', headers=HEADERS)).status_code == 403
        assert (await client.get('/emotion/history/search?secret_filter=public', headers=HEADERS)).status_code == 403
        assert query.await_count == 1


@pytest.mark.anyio
@pytest.mark.parametrize('state', ['withdrawn', 'consent-lost', 'consent-outage'])
async def test_owner_delete_never_regenerates_without_consent(db, monkeypatch, state):
    if state == 'withdrawn':
        db.side_effect = [receipt(), withdrawn()]
    elif state == 'consent-lost':
        db.side_effect = [receipt(True, 1), receipt(False, 2)]
    else:
        db.side_effect = [receipt(True, 1), httpx.Response(503)]
    monkeypatch.setattr(manage, '_require_user_id', AsyncMock(return_value=OWNER))
    delete = AsyncMock(return_value=httpx.Response(200, json=[{'id': ITEM, 'created_at': '2026-12-23T00:00:00Z'}]))
    global_refresh = AsyncMock()
    map_refresh = AsyncMock()
    monkeypatch.setattr(manage, 'sb_delete', delete)
    monkeypatch.setattr(manage, 'enqueue_global_summary_refresh', global_refresh)
    monkeypatch.setattr(manage, '_request_map_refresh_after_delete', map_refresh)
    app = FastAPI()
    manage.register_emotion_history_manage_routes(app)
    app.add_middleware(middleware.HealthConsentMiddleware)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        result = await client.delete('/emotion/history/' + ITEM, headers=HEADERS)
        assert result.status_code == 200
        assert result.json()['deleted']
    assert delete.await_args.kwargs['params']['user_id'] == 'eq.' + OWNER
    assert delete.await_args.kwargs['params']['id'] == 'eq.' + ITEM
    global_refresh.assert_not_awaited()
    map_refresh.assert_not_awaited()
