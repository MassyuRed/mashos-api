"""Request-private model sharing and cancellation, without provider or SQL.

The real preview owner runs against existing synthetic saved-control seams.
No test implies a persisted reservation or exactly-once generation across
different server processes, completed acquisitions or database transactions.
"""
import asyncio

import pytest

from piece_v2_contract import PieceContractError
import piece_v2_preview_service as preview


@pytest.fixture(autouse=True)
def no_retained_acquisitions():
    assert not preview._MODEL_INFLIGHT
    yield
    assert not preview._MODEL_INFLIGHT


def test_same_owner_key_fingerprint_and_callable_share_one_pending_acquisition():
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        calls, receipt, prepared = [], object(), object()
        async def source(value):
            calls.append(value); entered.set(); await release.wait(); return receipt
        first = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, prepared))
        await asyncio.wait_for(entered.wait(), 1)
        second = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, prepared))
        await asyncio.sleep(0)
        assert calls == [prepared]
        release.set()
        assert await first is receipt and await second is receipt
        assert not preview._MODEL_INFLIGHT
        # Completion is not a permanent result cache. Persisted replay is
        # handled before this helper by the existing preview record owner.
        assert await preview._shared_model_receipt('owner', 'key', 'same', source, prepared) is receipt
        assert calls == [prepared, prepared]
    asyncio.run(run())


def test_preview_overlaps_read_only_gates_but_never_generates_before_quota(monkeypatch):
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter(tier='free')

    async def run():
        quota_started = asyncio.Event()
        source_started = asyncio.Event()

        async def quota():
            quota_started.set()
            await asyncio.wait_for(source_started.wait(), 1)
            raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')

        async def resolve(_authorization, _saved_input_id):
            source_started.set()
            await asyncio.wait_for(quota_started.wait(), 1)
            return adapter.handoff

        async def forbidden(*_args, **_kwargs):
            pytest.fail('Failed quota must stop before any probe, generation or write')

        monkeypatch.setattr(adapter, 'resolve_original_handoff', resolve)
        service = preview.PiecePreviewService(source_adapter=adapter, model_source=forbidden)
        with pytest.raises(PieceContractError) as failure:
            await service.issue_original(None, request(adapter.handoff),
                idempotency_key='parallel-preview-gates', ttl_seconds=600,
                renderer_version='synthetic-renderer.v1', load_record=forbidden,
                rpc=forbidden, read_subscription_tier=quota)
        assert failure.value.code == 'PIECE_TEMPORARILY_UNAVAILABLE'
        assert quota_started.is_set() and source_started.is_set()

    asyncio.run(run())


@pytest.mark.parametrize('outcome,expected', [
    ('first', 'PIECE_SOURCE_NOT_ELIGIBLE'),
    ('replay', None),
    ('lookup_error', 'PIECE_TEMPORARILY_UNAVAILABLE'),
    ('source_and_lookup_error', 'PIECE_SOURCE_NOT_FOUND'),
    ('quota_and_source_error', 'PIECE_VISUAL_SELECTION_NOT_ALLOWED'),
    ('owner_mismatch', 'PIECE_AUTH_REQUIRED'),
    ('caller_cancelled', None),
])
def test_http_owner_overlaps_owned_replay_probe_without_admitting_body_early(monkeypatch, outcome, expected):
    from piece_v2_store import _key_hash
    from test_b05b_piece_visual_change import Adapter, OWNER, request

    adapter = Adapter(tier='free')
    route_owner = ('40000000-0000-4000-8000-000000000002' if outcome == 'owner_mismatch' else OWNER)
    key = 'parallel-owner-preview'

    async def run():
        quota_started, source_started, lookup_started, release = (asyncio.Event() for _ in range(4))
        lookup_cancelled = asyncio.Event()
        seen = []

        async def quota():
            quota_started.set()
            await release.wait()
            if outcome == 'quota_and_source_error':
                raise PieceContractError('PIECE_VISUAL_SELECTION_NOT_ALLOWED')
            return 'free'

        async def handoff(_authorization, _saved_input_id):
            source_started.set()
            await release.wait()
            if outcome in ('source_and_lookup_error', 'quota_and_source_error'):
                raise PieceContractError('PIECE_SOURCE_NOT_FOUND')
            return adapter.handoff

        async def lookup(owner, preview_id):
            assert owner == route_owner
            assert preview_id == preview._preview_id_for_owner_key(owner, _key_hash(key))
            lookup_started.set()
            try:
                await release.wait()
                if outcome in ('lookup_error', 'source_and_lookup_error'):
                    raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
                if outcome in ('quota_and_source_error', 'owner_mismatch'):
                    await asyncio.Event().wait()
            except asyncio.CancelledError:
                lookup_cancelled.set()
                raise
            return {} if outcome == 'replay' else None

        async def model(_prepared):
            seen.append('model')
            raise PieceContractError('PIECE_SOURCE_NOT_ELIGIBLE')

        async def replay(*_args, **options):
            assert options['load_record'] is lookup
            assert options['expected_subscription_tier'] == 'free'
            seen.append('read_original_preview')
            return {'replayed': True}

        async def forbidden(*_args):
            pytest.fail('No case may write a preview')

        monkeypatch.setattr(adapter, 'resolve_original_handoff', handoff)
        service = preview.PiecePreviewService(source_adapter=adapter, model_source=model)
        monkeypatch.setattr(service, 'read_original_preview', replay)
        pending = asyncio.create_task(service.issue_original(None, request(adapter.handoff),
            idempotency_key=key, ttl_seconds=600, renderer_version='synthetic-renderer.v1',
            load_record=lookup, rpc=forbidden, read_subscription_tier=quota,
            authenticated_owner_id=route_owner))
        await asyncio.wait_for(asyncio.gather(quota_started.wait(), source_started.wait(), lookup_started.wait()), 1)
        assert not seen
        if outcome == 'caller_cancelled':
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        elif expected is not None:
            release.set()
            with pytest.raises(PieceContractError) as failure:
                await asyncio.wait_for(pending, 1)
            assert failure.value.code == expected
        else:
            release.set()
            assert await pending == {'replayed': True}
        assert seen == {'first': ['model'], 'replay': ['read_original_preview']}.get(outcome, [])
        assert lookup_cancelled.is_set() == (
            outcome in ('caller_cancelled', 'quota_and_source_error', 'owner_mismatch'))

    asyncio.run(run())


def test_inflight_preview_keeps_later_persisted_replay_check(monkeypatch):
    from piece_v2_store import _key_hash
    from test_b05b_piece_visual_change import Adapter, OWNER, request

    adapter = Adapter(tier='free')

    async def run():
        active, complete = asyncio.Event(), asyncio.Event()
        seen = []

        async def original_model(_prepared):
            active.set()
            await complete.wait()

        async def quota():
            assert active.is_set()
            complete.set()
            await initial
            return 'free'

        async def read_record(owner, _preview_id):
            assert owner == OWNER and complete.is_set()
            seen.append('read persisted preview')
            return {}

        async def replay(*_args, **_options):
            seen.append('return existing preview')
            return {'replayed': True}

        async def forbidden(*_args):
            pytest.fail('Existing preview must not generate or write again')

        key = 'pending-acknowledgement'
        initial = asyncio.create_task(
            preview._shared_model_receipt(OWNER, _key_hash(key), 'existing', original_model, None))
        await asyncio.wait_for(active.wait(), 1)
        service = preview.PiecePreviewService(source_adapter=adapter, model_source=forbidden)
        monkeypatch.setattr(service, 'read_original_preview', replay)
        result = await service.issue_original(None, request(adapter.handoff),
            idempotency_key=key, ttl_seconds=600, renderer_version='synthetic-renderer.v1',
            load_record=read_record, rpc=forbidden, read_subscription_tier=quota,
            authenticated_owner_id=OWNER)
        assert result == {'replayed': True}
        assert seen == ['read persisted preview', 'return existing preview']

    asyncio.run(run())


def test_local_preview_review_uses_one_live_read_before_atomic_fence(monkeypatch):
    import piece_v2_store
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter(tier='free')
    service = preview.PiecePreviewService(source_adapter=adapter, model_source=None)
    writes = []

    async def load_record(*_args):
        return None

    async def issue(**kwargs):
        writes.append(kwargs)
        return {'renderer_version': 'synthetic-renderer.v1'}

    async def unexpected_rpc(*_args):
        pytest.fail('The store mock owns the atomic fence arguments')

    monkeypatch.setattr(piece_v2_store, 'issue_piece_preview', issue)
    asyncio.run(service.issue_original(None, request(adapter.handoff),
        idempotency_key='single-preview-read', ttl_seconds=600, renderer_version='synthetic-renderer.v1',
        load_record=load_record, rpc=unexpected_rpc, expected_subscription_tier='free'))
    assert adapter.checks == 1
    assert len(writes) == 1
    assert writes[0]['expected_source_state']['thread_revision'] == adapter.handoff.thread_revision
    assert writes[0]['expected_subscription_tier'] == 'free'


@pytest.mark.parametrize('changed', ['fingerprint', 'callable'])
def test_a_pending_key_cannot_accept_a_different_request_or_model_callable(changed):
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []
        async def source(value):
            calls.append(('first', value)); entered.set(); await release.wait(); return 'first-receipt'
        async def other(value):
            calls.append(('other', value)); return 'other-receipt'
        first = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'prepared'))
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(PieceContractError) as error:
            await preview._shared_model_receipt('owner', 'key',
                'different' if changed == 'fingerprint' else 'same',
                other if changed == 'callable' else source, 'other-prepared')
        assert error.value.code == 'PIECE_CONFLICT'
        assert calls == [('first', 'prepared')]
        release.set(); assert await first == 'first-receipt'
    asyncio.run(run())


@pytest.mark.parametrize('second_owner,second_key', [('another-owner', 'key'), ('owner', 'another-key')])
def test_different_owners_or_keys_never_share_source_material(second_owner, second_key):
    async def run():
        release = asyncio.Event(); calls = []
        async def source(value):
            calls.append(value); await release.wait(); return value
        first = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'first-material'))
        second = asyncio.create_task(preview._shared_model_receipt(second_owner, second_key, 'same', source, 'second-material'))
        await asyncio.sleep(0); await asyncio.sleep(0)
        assert sorted(calls) == ['first-material', 'second-material']
        release.set()
        assert await first == 'first-material' and await second == 'second-material'
    asyncio.run(run())


def test_cancelling_one_waiter_keeps_the_other_waiter_and_provider_alive():
    async def run():
        entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
        calls = []
        async def source(value):
            calls.append(value); entered.set()
            try: await release.wait()
            except asyncio.CancelledError: cancelled.set(); raise
            return 'shared-receipt'
        first = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'material'))
        await asyncio.wait_for(entered.wait(), 1)
        second = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'material'))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError): await first
        assert not cancelled.is_set() and not second.done()
        assert calls == ['material']
        release.set(); assert await second == 'shared-receipt'
    asyncio.run(run())


def test_all_cancelled_waiters_cancel_provider_and_release_the_slot():
    async def run():
        entered, cancelled = asyncio.Event(), asyncio.Event()
        calls = []
        async def source(value):
            calls.append(value); entered.set()
            try: await asyncio.Event().wait()
            except asyncio.CancelledError: cancelled.set(); raise
        first = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'material'))
        await asyncio.wait_for(entered.wait(), 1)
        second = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'material'))
        await asyncio.sleep(0)
        first.cancel(); second.cancel()
        results = await asyncio.gather(first, second, return_exceptions=True)
        assert all(isinstance(result, asyncio.CancelledError) for result in results)
        await asyncio.wait_for(cancelled.wait(), 1)
        assert calls == ['material'] and not preview._MODEL_INFLIGHT
    asyncio.run(run())


def test_provider_failure_releases_the_slot_and_is_not_retried_automatically():
    async def run():
        calls = []
        async def source(value):
            calls.append(value); raise RuntimeError('synthetic-provider-failure')
        with pytest.raises(RuntimeError):
            await preview._shared_model_receipt('owner', 'key', 'same', source, 'material')
        assert calls == ['material'] and not preview._MODEL_INFLIGHT
        with pytest.raises(RuntimeError):
            await preview._shared_model_receipt('owner', 'key', 'same', source, 'material')
        assert calls == ['material', 'material']
    asyncio.run(run())


def test_capacity_rejection_does_not_start_another_provider(monkeypatch):
    monkeypatch.setattr(preview, '_MAX_MODEL_INFLIGHT', 1)
    async def run():
        entered, release = asyncio.Event(), asyncio.Event(); calls = []
        async def source(value):
            calls.append(value); entered.set(); await release.wait(); return value
        first = asyncio.create_task(preview._shared_model_receipt('owner', 'key', 'same', source, 'first'))
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(PieceContractError) as error:
            await preview._shared_model_receipt('owner', 'second-key', 'same', source, 'second')
        assert error.value.code == 'PIECE_TEMPORARILY_UNAVAILABLE'
        assert calls == ['first']
        release.set(); assert await first == 'first'
    asyncio.run(run())


@pytest.mark.parametrize('boundary', ['runtime', 'cancel', 'cancel-ignored'])
def test_late_candidate_after_runtime_stop_or_request_cancellation_never_reaches_issuance(monkeypatch, boundary):
    from test_b05b_piece_visual_change import Adapter, request
    adapter = Adapter(tier='free')
    async def run():
        entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
        enabled = True; calls = {'model': 0, 'prepare': 0, 'rpc': 0}
        async def source(prepared):
            calls['model'] += 1; entered.set()
            try: await release.wait()
            except asyncio.CancelledError:
                cancelled.set()
                if boundary != 'cancel-ignored': raise
            return object()  # No cancelled/stopped result may reach adoption.
        async def load_record(*args): return None
        async def rpc(*args): calls['rpc'] += 1; pytest.fail('late candidate attempted a preview write')
        def prepare(*args, **kwargs):
            calls['prepare'] += 1; pytest.fail('late candidate entered body adoption')
        def require_current():
            if not enabled: raise PieceContractError('PIECE_FEATURE_DISABLED')
        service = preview.PiecePreviewService(source_adapter=adapter, model_source=source)
        monkeypatch.setattr(service, '_assemble_original', prepare)
        task = asyncio.create_task(service.issue_original(None, request(adapter.handoff),
            idempotency_key='independent-model-boundary', ttl_seconds=600,
            renderer_version='synthetic-renderer.v1', allowed_renderers=('synthetic-renderer.v1',),
            expected_subscription_tier='free', load_record=load_record, rpc=rpc,
            require_current=require_current))
        await asyncio.wait_for(entered.wait(), 1)
        if boundary == 'runtime':
            enabled = False; release.set()
            with pytest.raises(PieceContractError): await task
        else:
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
            await asyncio.wait_for(cancelled.wait(), 1)
        await asyncio.sleep(0)
        assert calls == {'model': 1, 'prepare': 0, 'rpc': 0}
        assert not preview._MODEL_INFLIGHT
    asyncio.run(run())


@pytest.mark.parametrize('change,status,code', [
    ('ttl', 409, 'PIECE_CONFLICT'),
    ('renderer', 409, 'PIECE_CONFLICT'),
    ('feature', 503, 'PIECE_FEATURE_DISABLED'),
])
def test_http_runtime_change_while_model_is_pending_prevents_rpc_dispatch(monkeypatch, change, status, code):
    import httpx
    from fastapi import FastAPI
    import api_piece_v2 as api
    import supabase_client
    from test_b05b_piece_visual_change import Adapter, request
    adapter = Adapter(tier='free')
    owner = adapter.handoff.original.authenticated_owner_id
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        calls = {'model': 0, 'quota': 0, 'prepare': 0, 'rpc': 0}
        async def source(prepared):
            calls['model'] += 1; entered.set(); await release.wait(); return object()
        async def load_record(*args): return None
        async def verify(authorization):
            assert authorization == 'Bearer independent-http-owner'
            return owner
        async def quota_rpc(name, args, *, timeout):
            assert name == 'piece_read_quota_v2' and args == {'p_owner_user_id': owner}
            calls['quota'] += 1
            return httpx.Response(200, json=dict(subscription_tier='free', saved_count=0,
                server_now='2026-11-09T00:00:00+00:00'))
        async def rpc(*args):
            calls['rpc'] += 1; pytest.fail('runtime-changed HTTP dispatched a preview RPC')
        def prepare(*args, **kwargs):
            calls['prepare'] += 1; pytest.fail('runtime-changed HTTP adopted a late body')
        service = preview.PiecePreviewService(source_adapter=adapter, model_source=source)
        original_issue = service.issue_original
        async def issue(*args, **kwargs):
            return await original_issue(*args, **kwargs, load_record=load_record)
        monkeypatch.setattr(service, 'issue_original', issue)
        monkeypatch.setattr(service, '_assemble_original', prepare)
        monkeypatch.setattr(preview, 'PiecePreviewService', lambda: service)
        monkeypatch.setattr(api, '_verify_bearer', verify)
        monkeypatch.setattr(api, '_preview_rpc', rpc)
        monkeypatch.setattr(supabase_client, 'sb_post_rpc', quota_rpc)
        app = FastAPI()
        app.state.piece_v2_runtime = dict(requested=dict(piece_v2_preview_enabled=True),
                                        ready=dict(piece_v2_preview_enabled=True))
        app.state.piece_preview_runtime = dict(ttl_seconds=600, renderer_version='synthetic-renderer.v1')
        app.include_router(api.router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://isolated') as client:
            pending = asyncio.create_task(client.post('/emotion/piece/preview', json=request(adapter.handoff),
                headers={'Authorization': 'Bearer independent-http-owner', 'Idempotency-Key': 'same-http-key'}))
            await asyncio.wait_for(entered.wait(), 1)
            if change == 'ttl': app.state.piece_preview_runtime['ttl_seconds'] = 601
            elif change == 'renderer': app.state.piece_preview_runtime['renderer_version'] = 'another-renderer.v2'
            else: app.state.piece_v2_runtime['requested']['piece_v2_preview_enabled'] = False
            release.set()
            response = await pending
        assert response.status_code == status and response.json() == {'code': code}
        assert response.headers['cache-control'] == 'no-store'
        assert calls == {'model': 1, 'quota': 1, 'prepare': 0, 'rpc': 0}
        assert not preview._MODEL_INFLIGHT
    asyncio.run(run())


def test_completed_acquisition_is_shared_until_the_first_issuance_acknowledgement(monkeypatch):
    """Simulated SQL ACK wait; actual service lifetime, not SQL atomicity."""
    from test_b05b_piece_visual_change import Adapter, request
    adapter = Adapter(tier='free')
    async def run():
        first_rpc, second_rpc, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        receipt = object(); calls = {'model': 0, 'rpc': 0, 'prepare': 0}
        async def source(prepared): calls['model'] += 1; return receipt
        async def load_record(*args): return None  # No committed row yet.
        def prepare(handoff, value, model_input, **visual_policy):
            calls['prepare'] += 1
            assert handoff == adapter.handoff and model_input.receipt is receipt
            assert not any(visual_policy.values())
            return preview.PreparedPiecePreview(adapter.handoff, b'{}')
        async def rpc(name, args):
            assert name == 'piece_issue_preview_v2'
            calls['rpc'] += 1
            (first_rpc if calls['rpc'] == 1 else second_rpc).set()
            await release.wait()
            return {'synthetic_ack': True}
        async def issue_prepared(authorization, value, prepared, **options):
            # Preserve the real service's guarded dispatch callback; only the
            # downstream persistence/record projection is replaced here.
            return await options['rpc']('piece_issue_preview_v2', {})
        services = [preview.PiecePreviewService(source_adapter=adapter, model_source=source) for _ in range(2)]
        for service in services:
            monkeypatch.setattr(service, '_assemble_original', prepare)
            monkeypatch.setattr(service, 'issue_prepared_original', issue_prepared)
        options = dict(idempotency_key='same-acquisition-and-issuance', ttl_seconds=600,
            renderer_version='synthetic-renderer.v1', allowed_renderers=('synthetic-renderer.v1',),
            expected_subscription_tier='free', load_record=load_record, rpc=rpc)
        first = asyncio.create_task(services[0].issue_original(None, request(adapter.handoff), **options))
        await asyncio.wait_for(first_rpc.wait(), 1)
        assert calls == {'model': 1, 'rpc': 1, 'prepare': 1}
        second = asyncio.create_task(services[1].issue_original(None, request(adapter.handoff), **options))
        await asyncio.wait_for(second_rpc.wait(), 1)
        assert calls == {'model': 1, 'rpc': 2, 'prepare': 2}
        release.set()
        assert await first == await second == {'synthetic_ack': True}
        assert not preview._MODEL_INFLIGHT
    asyncio.run(run())


def test_hundred_owners_queue_once_and_cancel_without_crossing_the_provider_limit():
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        calls = []
        async def source(item):
            calls.append(item)
            if len(calls) == 32:
                started.set()
            await release.wait()
            return item
        def submit(i):
            return asyncio.create_task(preview._shared_model_receipt(str(i), 'key', 'same', source, i))
        requests = [submit(i) for i in range(100)]
        await asyncio.wait_for(started.wait(), 2)
        retry = submit(99)
        await asyncio.sleep(0)
        assert len(calls) == 32
        with pytest.raises(PieceContractError) as full:
            await submit(100)
        assert full.value.code == 'PIECE_TEMPORARILY_UNAVAILABLE'
        requests[98].cancel()
        with pytest.raises(asyncio.CancelledError):
            await requests[98]
        release.set()
        assert await asyncio.gather(*requests[:98], requests[99], retry) == [*range(98), 99, 99]
        assert sorted(calls) == [*range(98), 99]
        assert not preview._MODEL_INFLIGHT
    asyncio.run(run())
