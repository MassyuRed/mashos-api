"""Public ASGI responses must not disclose a profile after visibility failure."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api_account_visibility as account
import api_public_profile as api


def read_profile(monkeypatch, visibility_status, visibility):
    actual_client = httpx.AsyncClient
    reads = []
    def upstream(request):
        reads.append(request.url.path)
        if request.url.path.endswith('/profiles'):
            return httpx.Response(200, json=[dict(id='synthetic-owner', display_name='PRIVATE_NAME',
                friend_code='synthetic-share', myprofile_code='PRIVATE_CONNECT')])
        assert request.url.path.endswith('/account_visibility_settings')
        return httpx.Response(visibility_status, json=visibility)
    monkeypatch.setattr(api, 'SUPABASE_URL', 'https://supabase.invalid')
    monkeypatch.setattr(api, 'SUPABASE_SERVICE_ROLE_KEY', 'synthetic-only')
    monkeypatch.setattr(api, 'httpx', SimpleNamespace(AsyncClient=lambda **kw:
        actual_client(transport=httpx.MockTransport(upstream), **kw)))
    app = FastAPI()
    api.register_public_profile_routes(app)
    async def run():
        async with actual_client(transport=httpx.ASGITransport(app=app), base_url='https://test.invalid') as client:
            return await client.get('/public/profile/by-share-code', params={'code': 'synthetic-share'})
    return asyncio.run(run()), reads


@pytest.mark.parametrize('status', [300, 401, 403, 404, 429, 500, 503])
def test_failed_visibility_lookup_does_not_return_public_defaults(monkeypatch, status):
    response, reads = read_profile(monkeypatch, status, {'message': 'PRIVATE_UPSTREAM'})
    assert response.status_code == 502
    assert 'PRIVATE_' not in response.text
    assert len(reads) == 2


@pytest.mark.parametrize('settings,expected', [
    ([], {'display_name': 'PRIVATE_NAME', 'is_private_account': False}),
    ([{'is_private_account': True, 'is_friend_code_public': True}],
     {'display_name': None, 'connect_code': None, 'is_private_account': True}),
])
def test_successful_missing_or_private_settings_preserve_existing_policy(monkeypatch, settings, expected):
    response, _ = read_profile(monkeypatch, 200, settings)
    assert response.status_code == 200
    for key, value in expected.items():
        assert response.json()[key] == value


def test_disabled_public_share_code_remains_not_found(monkeypatch):
    response, _ = read_profile(monkeypatch, 200, [{'is_friend_code_public': False}])
    assert response.status_code == 404
    assert 'PRIVATE_' not in response.text


@pytest.fixture
def account_id_search(monkeypatch):
    calls = []

    async def resolve(token):
        if token != "synthetic-viewer":
            raise HTTPException(status_code=401)
        return "00000000-0000-4000-8000-000000000001"

    async def read(path, *, params):
        calls.append((path, params))
        if params["friend_code"] == "eq.ABC12DEF34":
            return httpx.Response(200, json=[{
                "id": "00000000-0000-4000-8000-000000000002",
                "display_name": "検索対象",
                "friend_code": "ABC12DEF34",
                "myprofile_code": "INTERNAL_CODE",
                "is_friend_code_public": False,
                "is_private_account": True,
            }])
        if params["friend_code"] == "eq.ABC12DEF36":
            return httpx.Response(503, json={"internal": "do not copy"})
        return httpx.Response(200, json=[])

    async def read_moderation(name, arguments, *, timeout):
        assert name == "moderation_blocked_user_ids_v1"
        assert arguments == {
            "p_user_id": "00000000-0000-4000-8000-000000000001",
            "p_target_user_id": "00000000-0000-4000-8000-000000000002",
        }
        return httpx.Response(200, json=[])

    monkeypatch.setattr("moderation_store.sb_post_rpc", read_moderation)
    monkeypatch.setattr(account, "_resolve_user_id_from_token", resolve)
    monkeypatch.setattr(account, "_sb_get", read)
    app = FastAPI()
    account.register_account_visibility_routes(app)
    return TestClient(app), calls


@pytest.mark.parametrize("code", ["ABC12DEF34", "　ａｂｃ１２ｄｅｆ３４　"])
def test_signed_in_id_search_finds_private_profile_with_hidden_share_code(account_id_search, code):
    client, calls = account_id_search
    response = client.get("/account/id-search", params={"code": code},
                          headers={"Authorization": "Bearer synthetic-viewer"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json() == {"user_id": "00000000-0000-4000-8000-000000000002", "display_name": "検索対象"}
    assert calls == [("/rest/v1/profiles", {"select": "id,display_name", "friend_code": "eq.ABC12DEF34", "limit": "1"})]


def test_id_search_requires_auth_and_distinguishes_no_result_from_failure(account_id_search):
    client, calls = account_id_search
    assert client.get("/account/id-search", params={"code": "ABC12DEF34"}).status_code == 401
    assert client.get("/account/id-search", params={"code": "ABC12DEF34"},
                      headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert calls == []
    headers = {"Authorization": "Bearer synthetic-viewer"}
    assert client.get("/account/id-search", params={"code": "ABC12DEF35"}, headers=headers).status_code == 404
    assert client.get("/account/id-search", params={"code": "ABC12DEF36"}, headers=headers).status_code == 502
    assert client.get("/account/id-search", params={"code": "ABC"}, headers=headers).status_code == 404
    assert len(calls) == 2
