"""Shared API cutover preparation; no listener, live Auth/DB or RN device.

Exercise the real shared composition, submit handler, middleware and existing
preview handlers. Reuse B14's synthetic bearer/source/service/RPC/projection;
keep the real v2 request validator so old input DTOs cannot pass this seam.
"""
import asyncio
from collections import Counter
import copy
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.routing import APIRoute, iter_route_contexts

_AI_ROOT = Path(__file__).resolve().parents[2]
for _path in (_AI_ROOT, _AI_ROOT / 'services', _AI_ROOT / 'services' / 'ai_inference'):
    sys.path.insert(0, str(_path))

import app as shared
import api_app_bootstrap as bootstrap
import api_emotion_submit as submit
import api_piece_v2 as preview_api
import middleware_active_user_touch as active_touch
import piece_v2_preview_service as real_preview_service
import piece_v2_runtime_control as runtime
import piece_v2_source_ref_http as source_api
# Save imports its typed handoff before wire installs its source-only stub.
import piece_v2_save_service  # noqa: F401
from api_contract_registry import get_contract_entry, iter_public_api_contracts
from piece_v2_contract import PieceContractError
import test_b14a_piece_v2_runtime_control as runtime_cases
from test_b14a_piece_v2_runtime_control import (
    AUTH, DISABLED, FLAGS, INPUT, OWNER, PREVIEW, PREVIEW_PATH, SOURCE_PATH,
    preview_request, refs,
)

# Expose the shared pytest fixture by name.
wire = runtime_cases.wire

_REAL_REQUEST_SNAPSHOT = real_preview_service._request_snapshot
_REAL_VISUAL_SNAPSHOT = real_preview_service._visual_mutation_snapshot
_REAL_PREVIEW_LOAD = real_preview_service._load_owned_preview_for_replay
_RUNTIME = {'ttl_seconds': 600, 'renderer_version': 'synthetic-renderer.v1'}
VISUAL_ROUTE = '/emotion/piece/preview/{preview_id}'
VISUAL_PATH = PREVIEW_PATH + '/' + INPUT
SAVE_PATH = '/emotion/piece/save'
LEGACY_DRAFT_WRITES = (
    '/emotion/piece/publish', '/emotion/piece/cancel',
    '/emotion/reflection/publish', '/emotion/reflection/cancel',
)


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_save_candidate_requires_independent_strict_pair_and_effective_preview(shared_env, kind):
    settings = dict(preview_requested=True, preview_ready=True, preview_runtime=_RUNTIME,
                    save_requested=True, save_ready=True)
    def build(options):
        return (shared.create_application(piece_preview_configuration=options)
                if kind == 'shared' else runtime.create_piece_preview_application(**options))
    app = build(settings)
    assert runtime.piece_feature_flags_for_app(app) == {
        name: name in (PREVIEW, 'piece_v2_save_enabled') for name in FLAGS}
    assert next(r.endpoint for m, p, r in routes(app)
                if (m, p) == ('POST', SAVE_PATH)) is preview_api.save_preview
    published = send(app, 'GET', '/app/bootstrap')
    assert published.status_code == 200
    assert {k: published.json()['feature_flags'][k] for k in FLAGS} == runtime.piece_feature_flags_for_app(app)
    for name in ('save_requested', 'save_ready', 'preview_requested', 'preview_ready'):
        for value in (None, False, 1, 'true', [], {}):
            denied = send(build(dict(settings, **{name: value})), 'POST', SAVE_PATH,
                          content=b'SYNTHETIC PRIVATE INVALID JSON')
            assert denied.status_code == 503 and denied.json() == DISABLED
            assert denied.headers['cache-control'] == 'no-store'
            if kind == 'shared':
                assert denied.headers['x-cocolon-contract-id'] == 'emotion.piece.save.v2'
    # The candidate contract does not alter the default application's registry.
    assert get_contract_entry(method='POST', path=SAVE_PATH) is None
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


def candidate(**changes):
    settings = {'preview_requested': True, 'preview_ready': True,
                'preview_runtime': copy.deepcopy(_RUNTIME)}
    settings.update(changes)
    return shared.create_application(piece_preview_configuration=settings)


def routes(app):
    return [(method, context.path, context.original_route)
            for context in iter_route_contexts(app.router.routes)
            if isinstance(context.original_route, APIRoute)
            for method in context.original_route.methods]


def send(app, method, path, **kwargs):
    async def run():
        headers = kwargs.pop('headers', {'Authorization': AUTH,
                                        'Idempotency-Key': 'same-synthetic-key'})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                    base_url='http://shared-test.invalid') as client:
            return await client.request(method, path, headers=headers, **kwargs)
    return asyncio.run(run())


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []
    def denied(*args, **kwargs):
        attempts.append(True)
        raise AssertionError('This composition test must not make network connections')
    monkeypatch.setattr(socket.socket, 'connect', denied)
    yield
    assert attempts == []


def synthetic_consent(monkeypatch, sessions):
    # Keep the real account-bound middleware; provide only its remote lookups.
    import health_consent_middleware as gate

    async def resolve(token):
        return sessions.get(token)

    async def receipt(user_id):
        assert user_id in sessions.values()
        return {'version': 'fixture', 'revision': 1}

    monkeypatch.setattr(gate, 'resolve_user_id_verified_fresh', resolve)
    monkeypatch.setattr(gate, 'require_consent', receipt)


def assert_missing_auth(response, kind='shared'):
    assert response.status_code == 401
    if kind == 'shared':
        assert response.json() == {'detail': 'Unauthorized'}
        assert response.headers['cache-control'] == 'private, no-store'
        assert 'x-cocolon-contract-id' not in response.headers
    else:
        assert response.json() == {'code': 'PIECE_AUTH_REQUIRED'}
        assert response.headers['www-authenticate'] == 'Bearer'


@pytest.fixture
def shared_env(monkeypatch, wire):
    synthetic_consent(monkeypatch, {AUTH.removeprefix('Bearer '): OWNER})
    async def no_active_user(_token):
        return None
    monkeypatch.setattr(active_touch, 'resolve_user_id_verified_cached', no_active_user)
    wire['submit'] = 0
    async def verified(_token):
        return OWNER
    async def execute(name, **options):
        assert name == 'emotion.submit' and options['user_id'] == OWNER
        assert options['source'] == 'emotion.submit.route'
        wire['submit'] += 1
        return SimpleNamespace(result=SimpleNamespace(data={
            'inserted': {'id': INPUT}, 'created_at': '2026-10-10T00:00:00+00:00'}))
    monkeypatch.setattr(submit, '_resolve_user_id_from_token', verified)
    monkeypatch.setattr(submit, 'execute_home_command', execute)
    monkeypatch.setattr(bootstrap, '_resolve_user_id_from_token', verified)
    monkeypatch.setattr(sys.modules['piece_v2_preview_service'],
                        '_request_snapshot', _REAL_REQUEST_SNAPSHOT)
    monkeypatch.setattr(sys.modules['piece_v2_preview_service'],
                        '_visual_mutation_snapshot', _REAL_VISUAL_SNAPSHOT, raising=False)
    monkeypatch.setattr(sys.modules['piece_v2_preview_service'],
                        '_load_owned_preview_for_replay', _REAL_PREVIEW_LOAD, raising=False)
    return wire


def test_candidate_reuses_factory_without_changing_default_routes_or_registry(shared_env):
    default_routes = [(m, p, r.endpoint) for m, p, r in routes(shared.app)]
    registry = iter_public_api_contracts()
    app = candidate()
    counts = Counter((m, p) for m, p, _ in routes(app))
    for key in [('POST', '/emotion/submit'), ('GET', '/app/bootstrap'),
                ('GET', '/app/startup'), ('GET', '/emotion/piece/source-ref/{saved_input_id}'),
                ('POST', PREVIEW_PATH), ('PATCH', VISUAL_ROUTE), ('DELETE', VISUAL_ROUTE)]:
        assert counts[key] == 1
    assert next(r.endpoint for m, p, r in routes(app) if (m, p) == ('POST', PREVIEW_PATH)) is preview_api.create_preview
    assert next(r.endpoint for m, p, r in routes(app) if (m, p) == ('PATCH', VISUAL_ROUTE)) is preview_api.mutate_preview_visual
    assert next(r.endpoint for m, p, r in routes(app) if (m, p) == ('DELETE', VISUAL_ROUTE)) is preview_api.cancel_preview
    assert next(r.endpoint for m, p, r in routes(app) if 'source-ref/' in p) is source_api.read_original_source_ref
    # Shared routes retain one quota endpoint; old preview/quota aliases are absent.
    before = Counter((m, p) for m, p, _ in routes(shared.app))
    expected = before.copy()
    del expected[('POST', '/emotion/reflection/preview')]
    del expected[('GET', '/emotion/reflection/quota')]
    for path in LEGACY_DRAFT_WRITES:
        del expected[('POST', path)]
    expected[('GET', '/emotion/piece/source-ref/{saved_input_id}')] = 1
    expected[('PATCH', VISUAL_ROUTE)] = 1
    expected[('DELETE', VISUAL_ROUTE)] = 1
    expected[('POST', '/emotion/piece/save')] = 1
    expected[('GET', '/emotion/piece/history')] = 1
    expected[('GET', '/emotion/piece/{piece_id}/export')] = 1
    expected[('POST', '/emotion/piece/{piece_id}/export-receipt')] = 1
    expected[('POST', '/emotion/piece/{piece_id}/image-use')] = 1
    expected[('GET', '/emotion/piece/{piece_id}/appearance')] = 1
    expected[('PATCH', '/emotion/piece/{piece_id}/appearance')] = 1
    expected[('GET', '/emotion/piece/{piece_id}')] = 1
    expected[('DELETE', '/emotion/piece/{piece_id}')] = 1
    expected[('PATCH', '/emotion/piece/{piece_id}/visibility')] = 1
    assert counts == expected
    assert [(m, p, r.endpoint) for m, p, r in routes(shared.app)] == default_routes
    assert iter_public_api_contracts() is registry
    assert app.router.on_shutdown == shared.app.router.on_shutdown == []
    assert [m.cls for m in app.user_middleware] == [m.cls for m in shared.app.user_middleware]
    assert not any(runtime.piece_feature_flags_for_app(shared.app).values())


@pytest.mark.parametrize('configuration', ['off', 'preview', 'owner_only'])
def test_candidate_retires_legacy_draft_writes_without_delegation(shared_env, monkeypatch, configuration):
    import api_emotion_piece as legacy
    import api_piece_compat as compat
    def forbidden(*args, **kwargs):
        pytest.fail('retired draft writes must not reach legacy auth or compatibility delegation')
    monkeypatch.setattr(legacy, 'ResolveEmotionPieceAuthenticatedUserId', forbidden)
    monkeypatch.setattr(compat, 'call_registered_route_json', forbidden)
    settings = (dict(owner_read_requested=True, owner_read_ready=True)
                if configuration == 'owner_only' else {})
    app = (candidate() if configuration == 'preview'
           else shared.create_application(piece_preview_configuration=settings))
    keys = {(method, path) for method, path, _ in routes(app)}
    schema = app.openapi()['paths']
    for path in LEGACY_DRAFT_WRITES:
        assert ('POST', path) not in keys
        assert 'post' not in schema.get(path, {})
        assert get_contract_entry(method='POST', path=path, piece_preview=True) is None
    # Feature shutdown cannot restore a legacy endpoint or parse its old body.
    for stopped in (False, True):
        if stopped:
            app.state.piece_v2_runtime = {}
        for path in LEGACY_DRAFT_WRITES:
            for headers in ({}, {'Authorization': AUTH}):
                result = send(app, 'POST', path, headers=headers,
                              content=b'SYNTHETIC PRIVATE INVALID JSON')
                # A generic owner-ID GET/DELETE may yield 405 rather than 404;
                # neither response dispatches a legacy or v2 write handler.
                if headers:
                    assert result.status_code in (404, 405)
                else:
                    assert_missing_auth(result)
                assert 'x-cocolon-contract-id' not in result.headers
                assert 'SYNTHETIC PRIVATE' not in result.text
    assert shared_env['auth'] == shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0
    assert shared_env['quota_calls'] == shared_env['submit'] == 0


def test_default_factory_keeps_registered_writes_with_retired_reflection_contracts(shared_env):
    before = [(m, p, r.endpoint) for m, p, r in routes(shared.app)]
    registry = iter_public_api_contracts()
    candidate()
    for default in (shared.app, shared.create_application(),
                    shared.create_application(piece_preview_configuration=None)):
        keys = Counter((method, path) for method, path, _ in routes(default))
        schema = default.openapi()['paths']
        for path in LEGACY_DRAFT_WRITES:
            # Retired reflection aliases survive only as registry metadata.
            registered = path.startswith('/emotion/piece/')
            assert keys[('POST', path)] == int(registered)
            assert ('post' in schema.get(path, {})) is registered
            entry = get_contract_entry(method='POST', path=path)
            assert entry is not None and entry.contract_id.endswith('.v1')
        assert not any(runtime.piece_feature_flags_for_app(default).values())
    assert [(m, p, r.endpoint) for m, p, r in routes(shared.app)] == before
    assert iter_public_api_contracts() is registry


def test_publication_flags_require_ready_runtime_and_current_client(shared_env, monkeypatch):
    import startup_snapshot_store

    async def snapshot(*args, **kwargs):
        return {}

    monkeypatch.setattr(startup_snapshot_store, 'get_startup_snapshot', snapshot)
    monkeypatch.setenv('PIECE_V2_PUBLICATION_ENABLED', 'true')
    monkeypatch.delenv('PIECE_V2_PUBLICATION_READY', raising=False)
    current = {'Authorization': AUTH, 'X-Piece-Publication': '1'}
    private = dict(save_requested=True, save_ready=True, owner_read_requested=True, owner_read_ready=True)
    public_flags = runtime.PIECE_PUBLICATION_FEATURES
    staged = candidate(**private)
    assert not any(send(staged, 'GET', '/app/bootstrap', headers=current).json()['feature_flags'][key]
                   for key in public_flags)

    monkeypatch.setenv('PIECE_V2_PUBLICATION_READY', 'true')
    active = candidate(**private)
    for path in ('/app/bootstrap', '/app/startup'):
        for headers, enabled in ((current, True), ({'Authorization': AUTH}, False),
                                 ({'Authorization': AUTH, 'X-Piece-Publication': '2'}, False)):
            response = send(active, 'GET', path, headers=headers)
            assert response.status_code == 200
            flags = response.json()['feature_flags']
            assert all(flags[key] is enabled for key in public_flags)
            assert flags['piece_v2_owner_read_enabled'] is True
            assert 'x-piece-publication' in response.headers['vary'].lower()

    absent = send(active, 'PATCH', '/emotion/piece/' + INPUT + '/visibility',
                  headers={'Authorization': AUTH}, json={'expected_row_version': 2, 'visibility_scope': 'public'})
    assert absent.status_code == 503 and absent.json() == DISABLED
    assert get_contract_entry(method='PATCH', path='/emotion/piece/{piece_id}/visibility') is None
    assert not any(runtime.piece_feature_flags_for_app(shared.create_application()).values())
    explicit_off = candidate(**private, public_read_requested=False)
    assert not any(runtime.piece_feature_flags_for_app(explicit_off)[key] for key in public_flags)


def test_same_api_base_serves_submit_bootstrap_source_then_explicit_preview(shared_env):
    app = candidate()
    saved = send(app, 'POST', '/emotion/submit', json={'emotions': ['Calm']})
    assert saved.status_code == 200 and saved.json()['id'] == INPUT
    assert saved.headers['x-cocolon-contract-id'] == 'emotion.submit.v1'
    flags = send(app, 'GET', '/app/bootstrap')
    assert flags.status_code == 200
    assert flags.headers['x-cocolon-contract-id'] == 'app.bootstrap.v1'
    assert {k: flags.json()['feature_flags'][k] for k in FLAGS} == {k: k == PREVIEW for k in FLAGS}
    reference = send(app, 'GET', '/emotion/piece/source-ref/' + saved.json()['id'])
    assert reference.status_code == 200 and reference.json() == refs()
    assert reference.headers['x-cocolon-contract-id'] == 'emotion.piece.source_ref.v2'
    assert shared_env['source'] == 1 and shared_env['service'] == shared_env['rpc'] == 0
    value = preview_request()
    value['source_ref'] = reference.json()
    result = send(app, 'POST', PREVIEW_PATH, json=value)
    assert result.status_code == 200 and result.json() == shared_env['preview']
    assert result.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.v2'
    assert result.headers['cache-control'] == reference.headers['cache-control'] == 'no-store'
    assert shared_env['submit'] == shared_env['service'] == shared_env['rpc'] == 1


def test_contract_selection_is_per_app_even_when_runtime_is_switched_off(shared_env):
    app = candidate()
    for selected, version in [(shared.app, 'v1'), (app, 'v2'),
                              (shared.create_application(), 'v1')]:
        result = send(selected, 'POST', PREVIEW_PATH, json={'unexpected': 'invalid'})
        assert result.status_code == (400 if version == 'v2' else 422)
        assert result.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.' + version
    app.state.piece_v2_runtime = {}
    stopped = send(app, 'POST', PREVIEW_PATH, json=preview_request())
    assert stopped.json() == DISABLED
    assert stopped.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.v2'
    assert get_contract_entry(method='POST', path=PREVIEW_PATH).contract_id == 'emotion.piece.preview.v1'


def test_candidate_does_not_delegate_old_preview_alias_to_new_dto(shared_env):
    app = candidate()
    old = {'emotions': ['Calm'], 'memo': 'synthetic old input'}
    result = send(app, 'POST', '/emotion/reflection/preview', json=old)
    assert result.status_code == 404
    assert 'x-cocolon-contract-id' not in result.headers
    assert shared_env['auth'] == shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0
    assert get_contract_entry(method='POST', path='/emotion/reflection/preview') is not None
    assert get_contract_entry(method='POST', path='/emotion/reflection/preview', piece_preview=True) is None
    assert any((m, p) == ('POST', '/emotion/reflection/preview') for m, p, _ in routes(shared.app))


def test_new_handler_rejects_old_raw_input_without_legacy_fallback(shared_env):
    result = send(candidate(), 'POST', PREVIEW_PATH,
                  json={'emotions': ['Calm'], 'memo': 'synthetic old input'})
    assert result.status_code == 400 and result.json() == {'code': 'PIECE_REQUEST_INVALID'}
    assert 'synthetic old input' not in result.text
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


@pytest.mark.parametrize('method,path', [('GET', SOURCE_PATH), ('POST', PREVIEW_PATH), ('PATCH', VISUAL_PATH)])
def test_explicit_empty_candidate_is_off_and_does_not_parse_private_body(shared_env, method, path):
    app = shared.create_application(piece_preview_configuration={})
    result = send(app, method, path, content=b'SYNTHETIC INVALID PRIVATE BODY')
    assert result.status_code == 503 and result.json() == DISABLED
    assert result.headers['cache-control'] == 'no-store'
    assert not any(runtime.piece_feature_flags_for_app(app).values())
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


@pytest.mark.parametrize('method,path', [('GET', SOURCE_PATH), ('POST', PREVIEW_PATH), ('PATCH', VISUAL_PATH)])
def test_shared_candidate_preserves_auth_before_feature_checks(shared_env, method, path):
    result = send(candidate(preview_ready=False), method, path, headers={}, json={})
    assert_missing_auth(result)
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


@pytest.mark.parametrize('runtime_value', [None, {},
    {'ttl_seconds': 0, 'renderer_version': 'v1'},
    {'ttl_seconds': 600, 'renderer_version': 'bad/name'}])
def test_bad_enabled_configuration_stops_before_shared_route_registration(shared_env, monkeypatch, runtime_value):
    def no_registration(_app):
        raise AssertionError('Invalid candidate must fail before registering shared routes')
    monkeypatch.setattr(shared, 'register_emotion_submit_routes', no_registration)
    with pytest.raises(PieceContractError) as exc:
        candidate(preview_runtime=runtime_value)
    assert exc.value.code == 'PIECE_TEMPORARILY_UNAVAILABLE'
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


def test_candidate_configuration_and_flags_do_not_leak_between_apps(shared_env):
    first = candidate()
    second = shared.create_application(piece_preview_configuration={})
    first.state.piece_v2_runtime['ready'][PREVIEW] = False
    first.state.piece_preview_runtime['ttl_seconds'] = 1
    assert not any(runtime.piece_feature_flags_for_app(second).values())
    assert not hasattr(second.state, 'piece_preview_runtime')
    third = candidate()
    assert runtime.piece_feature_flags_for_app(third)[PREVIEW] is True
    assert third.state.piece_preview_runtime == _RUNTIME
    assert not hasattr(shared.app.state, 'piece_preview_runtime')


def test_candidate_registry_matches_actual_routes_without_duplicate_ids(shared_env):
    app = candidate()
    keys = Counter((m, p) for m, p, _ in routes(app))
    entries = iter_public_api_contracts(piece_preview=True)
    assert len(entries) == len({e.contract_id for e in entries})
    assert len(entries) == len({(e.method, e.path) for e in entries})
    assert all(keys[(e.method, e.path)] == 1 for e in entries)


def test_shared_local_endpoints_remain_directly_registered(shared_env):
    for app in (shared.app, candidate()):
        assert send(app, 'GET', '/healthz', headers={}).status_code == 200
        assert any(getattr(r, 'path', None) == '/mymodel/infer' for r in app.router.routes)


@pytest.mark.parametrize("aborted", [False, True])
def test_shared_lifespan_closes_client_once_even_on_error(shared_env, monkeypatch, aborted):
    async def check(app):
        close = AsyncMock()
        monkeypatch.setattr(shared, "aclose_async_client", close)
        async def serve():
            async with app.router.lifespan_context(app):
                close.assert_not_awaited()
                if aborted:
                    raise RuntimeError("test shutdown")
        if aborted:
            with pytest.raises(RuntimeError, match="test shutdown"):
                await serve()
        else:
            await serve()
        close.assert_awaited_once_with()

    for app in (shared.app, candidate()):
        asyncio.run(check(app))


def test_visual_contract_is_selected_only_by_explicit_candidate(shared_env):
    for app in (shared.app, shared.create_application()):
        result = send(app, 'PATCH', VISUAL_PATH)
        assert result.status_code == 404
        assert 'x-cocolon-contract-id' not in result.headers
    assert get_contract_entry(method='PATCH', path=VISUAL_ROUTE) is None
    entry = get_contract_entry(method='PATCH', path=VISUAL_ROUTE, piece_preview=True)
    assert entry.contract_id == 'emotion.piece.preview.visual.v2'
    app = candidate(preview_ready=False)
    body = b'SYNTHETIC INVALID PRIVATE BODY'
    assert_missing_auth(send(app, 'PATCH', VISUAL_PATH, headers={}, content=body))
    result = send(app, 'PATCH', VISUAL_PATH, headers={'Authorization': AUTH}, content=body)
    assert result.status_code == 503 and result.json() == DISABLED
    assert result.headers['x-cocolon-contract-id'] == entry.contract_id
    assert result.headers['cache-control'] == 'no-store'
    assert shared_env['quota_calls'] == shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


def test_cancel_contract_is_candidate_only_and_keeps_cleanup_after_preview_stop(shared_env, monkeypatch):
    for app in (shared.app, shared.create_application()):
        result = send(app, 'DELETE', VISUAL_PATH)
        assert result.status_code == 404
        assert 'x-cocolon-contract-id' not in result.headers
    assert get_contract_entry(method='DELETE', path=VISUAL_ROUTE) is None
    entry = get_contract_entry(method='DELETE', path=VISUAL_ROUTE, piece_preview=True)
    assert entry.contract_id == 'emotion.piece.preview.cancel.v2'
    calls = []
    async def rpc(name, args):
        calls.append(args)
        return dict(preview_id=INPUT, preview_revision=1, row_version=2,
                    lifecycle_status='cancelled', idempotency_replayed=False)
    monkeypatch.setattr(preview_api, '_cancel_rpc', rpc)
    app = candidate(preview_ready=False)
    unauth = send(app, 'DELETE', VISUAL_PATH, headers={}, content=b'SYNTHETIC PRIVATE BODY')
    assert unauth.status_code == 401 and calls == []
    result = send(app, 'DELETE', VISUAL_PATH, headers={'Authorization': AUTH},
                  json={'expected_preview_revision': 1})
    assert result.status_code == 200 and result.json()['lifecycle_status'] == 'cancelled'
    assert result.headers['x-cocolon-contract-id'] == entry.contract_id
    assert result.headers['cache-control'] == 'no-store' and len(calls) == 1
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


# Reuse the existing saved-artifact fixture and closed owner projection. These
# calls replace only Auth and the PostgREST response, never the owner handler.
@pytest.fixture
def owner_env(monkeypatch):
    import runpy
    import supabase_client
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    from piece_v2_source_adapter import PieceSavedSourceAdapter
    helper = runpy.run_path(str(Path(__file__).with_name('test_b07_piece_v2_owner_api.py')))
    synthetic_consent(monkeypatch, {'synthetic-owner': helper['OWNER'], 'synthetic-viewer': helper['VIEWER']})
    state = {'rows': [helper['_row']()], 'reads': [], 'after_read': None,
             'helper': helper}
    async def verified(authorization):
        assert authorization in ('Bearer synthetic-owner', 'Bearer synthetic-viewer')
        return helper['VIEWER'] if authorization.endswith('viewer') else helper['OWNER']
    async def no_active_user(_token):
        return None
    async def load(path, *, params, timeout):
        assert path == '/rest/v1/piece_records' and timeout == 8.0
        assert params['owner_user_id'].startswith('eq.')
        assert params['lifecycle_status'] == 'eq.saved'
        assert not (helper['_FORBIDDEN_SELECT'] & set(params['select'].split(',')))
        state['reads'].append(copy.deepcopy(params))
        rows = helper['_memory_rows'](state['rows'], params)
        if state['after_read']:
            state['after_read']()
        return httpx.Response(200, json=rows)
    def forbidden(*args, **kwargs):
        pytest.fail('owner read must not generate, read source/tier or write')
    monkeypatch.setattr(preview_api, '_verify_bearer', verified)
    monkeypatch.setattr(active_touch, 'resolve_user_id_verified_cached', no_active_user)
    monkeypatch.setattr(supabase_client, 'sb_get', load)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', forbidden)
    monkeypatch.setattr(MeaningExperienceEngine, 'generate', forbidden)
    monkeypatch.setattr(PieceSavedSourceAdapter, 'resolve_original_handoff', forbidden)
    return state


def owner_candidate(kind, **changes):
    settings = dict(owner_read_requested=True, owner_read_ready=True)
    settings.update(changes)
    if kind == 'shared':
        return shared.create_application(piece_preview_configuration=settings)
    return runtime.create_piece_preview_application(**settings)


def owner_get(app, path='history', **options):
    options.setdefault('headers', {'Authorization': 'Bearer synthetic-owner'})
    return send(app, 'GET', '/emotion/piece/' + path, **options)


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('side', ['export_requested', 'export_ready', 'owner_read_requested', 'owner_read_ready'])
@pytest.mark.parametrize('value', [False, None, 1, 'true'])
def test_export_requires_independent_strict_permission_and_owner_read(owner_env, kind, side, value):
    settings = dict(export_requested=True, export_ready=True)
    settings[side] = value
    app = owner_candidate(kind, **settings)
    row = owner_env['rows'][0]
    result = owner_get(app, row['id'] + '/export')
    assert result.status_code == 503 and result.json() == DISABLED
    assert result.headers['cache-control'] == 'no-store'
    assert owner_env['reads'] == []
    if side.startswith('export'):
        assert owner_get(app, row['id']).status_code == 200


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_export_reads_exact_saved_artifact_without_generation_or_writes(owner_env, kind):
    app = owner_candidate(kind, export_requested=True, export_ready=True)
    row = owner_env['rows'][0]
    before = copy.deepcopy(row)
    result = owner_get(app, row['id'] + '/export')
    assert result.status_code == 200
    owner_env['helper']['_detail'](result.json(), row)
    assert result.headers['cache-control'] == 'no-store'
    if kind == 'shared':
        assert result.headers['x-cocolon-contract-id'] == 'emotion.piece.export.v2'
    assert row == before and len(owner_env['reads']) == 1


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('cause', ['unauthenticated', 'other_owner', 'deleted', 'stop_during_read', 'owner_read_stop'])
def test_export_rejects_missing_owner_or_stopped_operation(owner_env, kind, cause):
    app = owner_candidate(kind, export_requested=True, export_ready=True)
    row = owner_env['rows'][0]
    options = {}
    if cause == 'unauthenticated':
        options['headers'] = {}
    elif cause == 'other_owner':
        options['headers'] = {'Authorization': 'Bearer synthetic-viewer'}
    elif cause == 'deleted':
        row['lifecycle_status'] = 'deleted'
    else:
        flag = 'piece_v2_owner_read_enabled' if cause == 'owner_read_stop' else 'piece_v2_export_enabled'
        owner_env['after_read'] = lambda: app.state.piece_v2_runtime['ready'].update({flag: False})
    result = owner_get(app, row['id'] + '/export', **options)
    assert result.status_code == (401 if cause == 'unauthenticated' else
        404 if cause in ('other_owner', 'deleted') else 503)
    assert row['piece_text'] not in result.text


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_owner_history_detail_preserve_artifact_with_generation_off(owner_env, kind):
    app = owner_candidate(kind)
    h = owner_env['helper']
    private = owner_env['rows'][0]
    public = h['_row'](stamp='2026-10-05T00:00:00+00:00')
    public['visibility_scope'] = 'public'
    owner_env['rows'] += [public, h['_row'](owner=h['VIEWER']), h['_row'](state='preview_draft')]
    before = copy.deepcopy(owner_env['rows'])
    assert runtime.piece_feature_flags_for_app(app) == {
        name: name == 'piece_v2_owner_read_enabled' for name in FLAGS}
    assert not hasattr(app.state, 'piece_preview_runtime')
    page = owner_get(app)
    assert page.status_code == 200 and len(page.json()['items']) == 2
    for item, row in zip(page.json()['items'], [private, public]):
        h['_detail'](item, row)
        # Both existing ID representations must reach the same saved artifact.
        for identity in (row['id'], row['public_id']):
            result = owner_get(app, identity)
            assert result.status_code == 200
            h['_detail'](result.json(), row)
            assert result.headers['cache-control'] == 'no-store'
            if kind == 'shared':
                assert result.headers['x-cocolon-contract-id'] == 'emotion.piece.detail.v2'
    if kind == 'shared':
        assert page.headers['x-cocolon-contract-id'] == 'emotion.piece.history.v2'
    denied = owner_get(app, private['id'], headers={'Authorization': 'Bearer synthetic-viewer'})
    assert denied.status_code == 404 and denied.json() == {'code': 'PIECE_NOT_FOUND'}
    assert private['piece_text'] not in denied.text
    assert owner_env['rows'] == before
    # Reading never opens save, deletion, public visibility or export.
    denied_save = send(app, 'POST', '/emotion/piece/save',
                       headers={'Authorization': 'Bearer synthetic-owner'})
    assert denied_save.status_code == 503 and denied_save.json() == DISABLED
    blocked = send(app, 'PATCH', '/emotion/piece/' + private['id'] + '/visibility',
                   headers={'Authorization': 'Bearer synthetic-owner', 'X-Piece-Publication': '1'})
    assert blocked.status_code == 503 and blocked.json() == DISABLED
    denied_delete = send(app, 'DELETE', '/emotion/piece/' + private['id'],
                         headers={'Authorization': 'Bearer synthetic-owner'})
    assert denied_delete.status_code == 503 and denied_delete.json() == DISABLED


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('side', ['owner_read_requested', 'owner_read_ready'])
@pytest.mark.parametrize('value', [False, None, 1, 'true', [], {}])
def test_owner_candidate_requires_both_explicit_booleans_before_any_read(owner_env, kind, side, value):
    app = owner_candidate(kind, **{side: value})
    assert not any(runtime.piece_feature_flags_for_app(app).values())
    for path in ('history', owner_env['rows'][0]['id']):
        # Auth precedes OFF, which precedes untrusted query/body parsing.
        result = owner_get(app, path, headers={}, content=b'SYNTHETIC INVALID BODY')
        assert_missing_auth(result, kind)
        result = owner_get(app, path, params={'owner': 'SYNTHETIC PRIVATE'})
        assert result.status_code == 503 and result.json() == DISABLED
        assert result.headers['cache-control'] == 'no-store'
    assert owner_env['reads'] == []


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('path_kind', ['history', 'detail'])
@pytest.mark.parametrize('cause', ['stop_during_read', 'hash_corruption'])
def test_owner_candidate_never_returns_stopped_or_corrupt_saved_body(owner_env, kind, path_kind, cause):
    app = owner_candidate(kind)
    row = owner_env['rows'][0]
    if cause == 'hash_corruption':
        row['piece_text_hash'] = '0' * 64
    else:
        owner_env['after_read'] = lambda: app.state.piece_v2_runtime['ready'].update(
            piece_v2_owner_read_enabled=False)
    result = owner_get(app, 'history' if path_kind == 'history' else row['id'])
    assert result.status_code == 503
    assert result.json() == {'code': 'PIECE_FEATURE_DISABLED' if cause == 'stop_during_read'
                             else 'PIECE_TEMPORARILY_UNAVAILABLE'}
    assert row['piece_text'] not in result.text and len(owner_env['reads']) == 1


def test_owner_flags_are_independent_and_project_only_effective_state(shared_env):
    app = owner_candidate('shared')
    flags = send(app, 'GET', '/app/bootstrap').json()['feature_flags']
    assert {name: flags[name] for name in FLAGS} == {
        name: name == 'piece_v2_owner_read_enabled' for name in FLAGS}
    app.state.piece_v2_runtime['ready']['piece_v2_owner_read_enabled'] = False
    assert not any(send(app, 'GET', '/app/bootstrap').json()['feature_flags'][name] for name in FLAGS)
    assert not any(runtime.piece_feature_flags_for_app(shared.app).values())
    assert not any(runtime.piece_feature_flags_for_app(runtime.create_piece_preview_application()).values())


def test_shared_owner_detail_does_not_shadow_existing_static_quota(shared_env, monkeypatch):
    import api_emotion_piece as old
    monkeypatch.setattr(old, 'ResolveEmotionPieceAuthenticatedUserId', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(old, 'BuildEmotionPieceQuotaStatus', AsyncMock(return_value=dict(
        subscription_tier='free', month_key='2026-10', published_count=0, can_publish=True)))
    app = owner_candidate('shared')
    default = send(shared.app, 'GET', '/emotion/piece/quota')
    assert default.status_code == 200
    candidate_response = send(app, 'GET', '/emotion/piece/quota')
    assert candidate_response.status_code == 503
    assert candidate_response.json() == DISABLED
    assert default.headers['x-cocolon-contract-id'] == 'emotion.piece.quota.v1'
    assert candidate_response.headers['x-cocolon-contract-id'] == 'emotion.piece.quota.v2'
    counts = Counter((method, path) for method, path, _ in routes(app))
    for path in ('/emotion/piece/history', '/emotion/piece/{piece_id}'):
        assert counts[('GET', path)] == 1
        assert get_contract_entry(method='GET', path=path) is None
    for path in ('history', INPUT):
        result = send(shared.app, 'GET', '/emotion/piece/' + path)
        assert result.status_code == 404
        assert 'x-cocolon-contract-id' not in result.headers


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('side', ['owner_delete_requested', 'owner_delete_ready',
                                  'owner_read_requested', 'owner_read_ready'])
@pytest.mark.parametrize('value', [False, None, 1, 'true'])
def test_owner_delete_requires_explicit_read_and_delete_readiness(owner_env, kind, side, value):
    options = dict(owner_delete_requested=True, owner_delete_ready=True)
    options[side] = value
    app = owner_candidate(kind, **options)
    path = '/emotion/piece/' + owner_env['rows'][0]['id']
    assert runtime.piece_feature_flags_for_app(app)['piece_v2_delete_enabled'] is False
    unauth = send(app, 'DELETE', path, headers={}, content=b'SYNTHETIC PRIVATE INVALID JSON')
    assert_missing_auth(unauth, kind)
    stopped = send(app, 'DELETE', path, headers={'Authorization': 'Bearer synthetic-owner'},
                   content=b'SYNTHETIC PRIVATE INVALID JSON')
    assert stopped.status_code == 503 and stopped.json() == DISABLED
    assert stopped.headers['cache-control'] == 'no-store'
    assert owner_env['reads'] == []  # RPC/generation also forbidden by the fixture.


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('prefixed', [False, True])
def test_owner_recovery_delete_reuses_terminal_without_source_or_artifact_read(
        owner_env, monkeypatch, kind, prefixed):
    import hashlib
    import supabase_client
    row = owner_env['rows'][0]
    calls = []
    receipt = dict(piece_id=row['id'], receipt_id=INPUT, outcome='succeeded',
                   idempotency_replayed=False)
    async def rpc(name, args, *, timeout):
        calls.append((name, copy.deepcopy(args), timeout))
        return httpx.Response(200, json=dict(receipt, idempotency_replayed=len(calls) > 1))
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', rpc)
    app = owner_candidate(kind, owner_delete_requested=True, owner_delete_ready=True)
    assert runtime.piece_feature_flags_for_app(app) == {
        name: name in ('piece_v2_owner_read_enabled', 'piece_v2_delete_enabled') for name in FLAGS}
    assert not hasattr(app.state, 'piece_preview_runtime')
    path = '/emotion/piece/' + ('piece:' if prefixed else '') + row['id']
    options = dict(headers={'Authorization': 'Bearer synthetic-owner',
                            'Idempotency-Key': 'synthetic-recovery-delete'},
                   json={'expected_row_version': row['row_version']})
    first = send(app, 'DELETE', path, **options)
    assert first.status_code == 200 and first.json() == receipt
    again = send(app, 'DELETE', path, **options)
    assert again.json() == dict(receipt, idempotency_replayed=True)
    assert first.headers['cache-control'] == 'no-store'
    assert calls == [('piece_delete_v2', dict(p_owner_user_id=owner_env['helper']['OWNER'],
        p_piece_id=row['id'], p_expected_row_version=row['row_version'],
        p_idempotency_key_hash=hashlib.sha256(b'synthetic-recovery-delete').hexdigest()), 8.0)] * 2
    assert owner_env['reads'] == []
    if kind == 'shared':
        assert first.headers['x-cocolon-contract-id'] == 'emotion.piece.delete.v2'
        assert next(r.endpoint for m, p, r in routes(app)
                    if (m, p) == ('DELETE', '/emotion/piece/{piece_id}')) is preview_api.owner_delete
    assert get_contract_entry(method='DELETE', path='/emotion/piece/{piece_id}') is None
    assert not any(runtime.piece_feature_flags_for_app(shared.app).values())


def test_owner_recovery_bootstrap_projects_deletion_and_dependency_stop(shared_env, monkeypatch):
    import startup_snapshot_store
    monkeypatch.setattr(startup_snapshot_store, 'get_startup_snapshot', AsyncMock(return_value={}))
    app = owner_candidate('shared', owner_delete_requested=True, owner_delete_ready=True)
    for path in ('/app/bootstrap', '/app/startup'):
        response = send(app, 'GET', path)
        assert response.status_code == 200
        assert {name: response.json()['feature_flags'][name] for name in FLAGS} == {
            name: name in ('piece_v2_owner_read_enabled', 'piece_v2_delete_enabled') for name in FLAGS}
        assert not any(word in response.text for word in ('requested', 'ready', 'renderer_version'))
    app.state.piece_v2_runtime['ready']['piece_v2_owner_read_enabled'] = False
    assert not any(send(app, 'GET', '/app/bootstrap').json()['feature_flags'][name] for name in FLAGS)


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_quota_is_preview_gated_and_auth_precedes_body(shared_env, kind):
    settings = dict(owner_read_requested=True, owner_read_ready=True)
    app = (shared.create_application(piece_preview_configuration=settings) if kind == 'shared'
           else runtime.create_piece_preview_application(**settings))
    path = '/emotion/piece/quota'
    unauth = send(app, 'GET', path, headers={}, content=b'SYNTHETIC PRIVATE BODY')
    assert_missing_auth(unauth, kind)
    off = send(app, 'GET', path, content=b'SYNTHETIC PRIVATE BODY')
    assert off.status_code == 503 and off.json() == DISABLED
    assert off.headers['cache-control'] == 'no-store'
    assert shared_env['quota_calls'] == shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_quota_uses_saved_usage_and_keeps_save_off(shared_env, kind):
    app = candidate() if kind == 'shared' else runtime.create_piece_preview_application(
        preview_requested=True, preview_ready=True, preview_runtime=dict(_RUNTIME))
    path = '/emotion/piece/quota'
    response = send(app, 'GET', path)
    assert response.status_code == 200 and response.json() == shared_env['preview']['quota']
    assert response.headers['cache-control'] == 'no-store'
    assert shared_env['quota_calls'] == 1
    assert runtime.piece_feature_flags_for_app(app)['piece_v2_save_enabled'] is False
    assert next(r.endpoint for m, p, r in routes(app) if (m, p) == ('GET', path)) is preview_api.read_quota
    if kind == 'shared':
        assert response.headers['x-cocolon-contract-id'] == 'emotion.piece.quota.v2'
    for changes in ({'params': {'owner_user_id': INPUT}}, {'content': b'SYNTHETIC PRIVATE BODY'}):
        invalid = send(app, 'GET', path, **changes)
        assert invalid.status_code == 400 and invalid.json() == {'code': 'PIECE_REQUEST_INVALID'}
    assert shared_env['quota_calls'] == 1
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_quota_stop_after_read_suppresses_snapshot(shared_env, monkeypatch, kind):
    import supabase_client
    app = candidate() if kind == 'shared' else runtime.create_piece_preview_application(
        preview_requested=True, preview_ready=True, preview_runtime=dict(_RUNTIME))
    previous = supabase_client.sb_post_rpc
    async def stop(name, args, **options):
        result = await previous(name, args, **options)
        app.state.piece_v2_runtime = {}
        return result
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', stop)
    for _ in range(2):
        response = send(app, 'GET', '/emotion/piece/quota')
        assert response.status_code == 503 and response.json() == DISABLED
        assert response.headers['cache-control'] == 'no-store'
    assert shared_env['quota_calls'] == 1


def test_default_quota_and_legacy_alias_keep_old_dto_only(shared_env, monkeypatch):
    import api_emotion_piece as old
    calls = []
    async def verify(**kwargs):
        assert kwargs['authorization'] == AUTH
        return OWNER
    async def quota(owner):
        assert owner == OWNER
        calls.append(owner)
        return dict(status='ok', subscription_tier='free', month_key='2026-10',
                    publish_limit=5, published_count=3, remaining_count=2, can_publish=True)
    monkeypatch.setattr(old, 'ResolveEmotionPieceAuthenticatedUserId', verify)
    monkeypatch.setattr(old, 'BuildEmotionPieceQuotaStatus', quota)
    for default in (shared.app, shared.create_application()):
        for path, contract in [('/emotion/piece/quota', 'emotion.piece.quota.v1'),
                               ('/emotion/reflection/quota', 'emotion.reflection.quota.v1')]:
            response = send(default, 'GET', path)
            assert response.status_code == 200 and response.json()['published_count'] == 3
            assert 'saved_count' not in response.json()
            assert response.headers['x-cocolon-contract-id'] == contract
    assert len(calls) == 4 and shared_env['quota_calls'] == 0
    app = candidate()
    absent = send(app, 'GET', '/emotion/reflection/quota')
    assert absent.status_code == 404 and 'x-cocolon-contract-id' not in absent.headers
    assert get_contract_entry(method='GET', path='/emotion/reflection/quota', piece_preview=True) is None
    assert len(calls) == 4 and shared_env['quota_calls'] == 0
    selected = [entry for entry in iter_public_api_contracts(piece_preview=True)
                if entry.method == 'GET' and entry.path == '/emotion/piece/quota']
    assert len(selected) == 1 and selected[0].contract_id == 'emotion.piece.quota.v2'

# Existing PCE-7 privacy boundary on the actual request-performance sink.
# These synthetic URLs must never become request-metric or serialized-log IDs.
@pytest.mark.parametrize('case,method,path,expected,status', [
    ('detail', 'GET', '/emotion/piece/synthetic-sensitive-record', '/emotion/piece/{piece_id}', 200),
    ('source', 'GET', '/emotion/piece/source-ref/synthetic-sensitive-source', '/emotion/piece/source-ref/{saved_input_id}', 200),
    ('preview', 'PATCH', '/emotion/piece/preview/synthetic-sensitive-preview', '/emotion/piece/preview/{preview_id}', 200),
    ('missing', 'GET', '/emotion/piece/synthetic-sensitive-missing/extra', '/emotion/piece/{route}', 404),
    ('method', 'POST', '/emotion/piece/synthetic-sensitive-method', '/emotion/piece/{piece_id}', 405),
    ('error', 'GET', '/emotion/piece/synthetic-sensitive-error', '/emotion/piece/{piece_id}', 500),
    ('early', 'GET', '/emotion/piece/synthetic-sensitive-early', '/emotion/piece/{route}', 500),
    ('slow', 'GET', '/emotion/piece/synthetic-sensitive-slow', '/emotion/piece/{piece_id}', 200),
    ('override', 'GET', '/emotion/piece/synthetic-sensitive-override', '/emotion/piece/{piece_id}', 200),
    ('query', 'GET', '/emotion/piece/synthetic-sensitive-query?private=synthetic-sensitive-param', '/emotion/piece/{piece_id}', 200),
    ('encoded', 'GET', '/emotion/piece/synthetic-sensitive-encoded%2Fextra', '/emotion/piece/{route}', 404),
    ('other', 'GET', '/ordinary/synthetic-sensitive-control', '/ordinary/synthetic-sensitive-control', 200),
])
def test_piece_request_performance_metrics_and_serialized_logs_omit_url_identifiers(
        monkeypatch, caplog, case, method, path, expected, status):
    import json
    import logging
    from fastapi import FastAPI, Request
    import middleware_request_perf as perf
    import observability
    from request_metrics import snapshot_request_metrics, set_metric

    app = FastAPI()
    observed = []

    @app.get('/emotion/piece/{piece_id}')
    async def detail(request: Request, piece_id: str):
        observed.append(snapshot_request_metrics())
        if case == 'error':
            raise RuntimeError('synthetic failure')
        if case == 'override':
            # A later metric cannot overwrite the final code-owned log path.
            set_metric('path', request.url.path)
        return {'ok': True}

    @app.get('/emotion/piece/source-ref/{saved_input_id}')
    async def source(saved_input_id: str):
        observed.append(snapshot_request_metrics())
        return {'ok': True}

    @app.patch('/emotion/piece/preview/{preview_id}')
    async def visual(preview_id: str):
        observed.append(snapshot_request_metrics())
        return {'ok': True}

    @app.get('/ordinary/{item}')
    async def ordinary(item: str):
        observed.append(snapshot_request_metrics())
        return {'ok': True}

    @app.middleware('http')
    async def reject_before_routing(request, call_next):
        if case == 'early':
            observed.append(snapshot_request_metrics())
            raise RuntimeError('synthetic early failure')
        return await call_next(request)

    monkeypatch.setattr(perf, 'LOG_ALL_REQUESTS', case not in ('slow', 'error', 'early'))
    monkeypatch.setattr(perf, 'REQUEST_SLOW_LOG_THRESHOLD_MS', 0.0 if case == 'slow' else 10**12)
    monkeypatch.setattr(observability, 'OBS_LOG_JSON', True)
    perf.install_request_perf_middleware(app)

    async def execute():
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                base_url='http://private-monitoring.invalid') as client:
            return await client.request(method, path)

    with caplog.at_level(logging.INFO, logger='request_perf'):
        response = asyncio.run(execute())
    assert response.status_code == status
    records = [r.getMessage() for r in caplog.records if r.name == 'request_perf']
    assert len(records) == 1
    payload = json.loads(records[0])
    assert payload['event'] == 'http_request_perf'
    assert payload['status_code'] == status
    assert payload['path'] in (expected, '/emotion/piece/{route}') if case == 'method' else payload['path'] == expected
    if case == 'other':
        # Non-Piece metrics retain their previous per-request raw URL behavior.
        assert observed[0]['path'] == '/ordinary/synthetic-sensitive-control'
    else:
        assert 'synthetic-sensitive' not in records[0]
        assert all(snapshot['path'] == '/emotion/piece/{route}' for snapshot in observed)
        assert all('synthetic-sensitive' not in json.dumps(snapshot) for snapshot in observed)



@pytest.mark.parametrize('path', [PREVIEW_PATH, SAVE_PATH])
def test_no_consent_stops_piece_before_body_or_generation(shared_env, monkeypatch, path):
    import health_consent_middleware as gate

    check = AsyncMock(side_effect=gate.ConsentRequired())
    monkeypatch.setattr(gate, 'require_consent', check)
    app = candidate(save_requested=True, save_ready=True)
    result = send(app, 'POST', path, content=b'SYNTHETIC PRIVATE INVALID JSON')
    check.assert_awaited_once_with(OWNER)
    assert result.status_code == 403 and result.json() == {'detail': 'health_consent_required'}
    assert result.headers['cache-control'] == 'private, no-store'
    assert 'x-cocolon-contract-id' not in result.headers
    assert shared_env['source'] == shared_env['service'] == shared_env['rpc'] == 0
