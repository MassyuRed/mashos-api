"""The final three POSTs can use the remaining history budget without resetting it."""
import asyncio
import json

import httpx
import pytest

import analysis_cumulative_service as service
import analysis_model_source as sources
from test_analysis_merge_response_parser import exchange, planned


@pytest.mark.parametrize('history_seconds, expected_final', [(None, 22), (243, 45), (210, 12)])
def test_history_merge_shares_remaining_time_across_provider_posts(monkeypatch, history_seconds, expected_final):
    stage, _ = planned()
    messages_and_replies = [exchange(phase) for phase in ('PLAN', 'NODES')]
    budgets = []
    model = 'test-model'
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')

    async def scenario():
        clock = asyncio.get_running_loop()
        real_time = clock.time
        elapsed = 0
        monkeypatch.setattr(clock, 'time', lambda: real_time() + elapsed)
        async def handler(request):
            nonlocal elapsed
            body = json.loads(request.content)
            budgets.append(body['generation_seconds'])
            assert request.extensions['timeout']['read'] <= sources.SEMANTIC_HTTP_TIMEOUT_SECONDS
            if len(budgets) == 3:
                raise asyncio.CancelledError
            messages, _, reply, _ = messages_and_replies[len(budgets)-1]
            assert body['messages'] == messages
            # Close to B57's sequential PLAN + NODES time including transport/admission.
            elapsed += (75, 118)[len(budgets)-1]
            return httpx.Response(200, json={'model': model, 'usage': {'completion_tokens': 20},
                'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant',
                    'content': json.dumps(reply, ensure_ascii=False)}}]})

        transport = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
            api_key='test', model=model, semantic_prompt_version=stage.prompt_version,
            transport=httpx.MockTransport(handler))
        end = clock.time() + history_seconds if history_seconds is not None else None
        with pytest.raises(asyncio.CancelledError):
            await service._model_response(transport, stage, merge_deadline=end)

    asyncio.run(scenario())
    assert len(budgets) == 3
    assert budgets[0] <= 210
    assert expected_final - 2 < budgets[2] <= expected_final


def test_late_phase_response_is_rejected_even_when_whole_history_has_time(monkeypatch):
    stage, _ = planned()
    _, _, plan, _ = exchange('PLAN')
    calls = []
    model = 'test-model'
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')

    async def scenario():
        clock = asyncio.get_running_loop()
        real_time = clock.time
        elapsed = 0
        monkeypatch.setattr(clock, 'time', lambda: real_time() + elapsed)

        async def late_reply(request):
            nonlocal elapsed
            calls.append(request)
            # A transport may return before the event loop delivers its cancellation.
            elapsed = sources.SEMANTIC_HTTP_TIMEOUT_SECONDS + 1
            return httpx.Response(200, json={'model': model, 'usage': {'completion_tokens': 20},
                'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant',
                    'content': json.dumps(plan, ensure_ascii=False)}}]})

        transport = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
            api_key='test', model=model, semantic_prompt_version=stage.prompt_version,
            transport=httpx.MockTransport(late_reply))
        with pytest.raises(TimeoutError, match='analysis_model_source_timeout'):
            await transport(stage, pipeline_deadline=clock.time() + 500)

    asyncio.run(scenario())
    assert len(calls) == 1


@pytest.mark.parametrize('body, content_type, declared_length, stall, expected_reason, should_read', [
    (b'{"error": "busy"}', 'application/json', None, False, 'provider_busy', True),
    (b'{"error": "probe_limit"}', 'application/json', None, False, 'provider_probe_limit', True),
    (b'{"error": "busy", "value": "private-value"}', 'application/json', None, False, None, True),
    (b'{"error": "other", "error": "busy"}', 'application/json', None, False, None, True),
    (b'{"error": "busy"}', 'application/json', '1000', False, None, False),
    (b'{"error": "busy"}', 'text/html', None, False, None, False),
    (b'{"error": "busy"}private-value', 'application/json', '17', False, None, True),
    (b'{"error": "busy"}', 'application/json', None, True, None, True),
])
def test_merge_429_logs_only_bounded_provider_reason_and_keeps_retry(
        monkeypatch, caplog, body, content_type, declared_length, stall, expected_reason, should_read):
    stage, _ = planned()
    calls = []
    read = False
    closed = False
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')

    class ErrorStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal read
            read = True
            if stall:
                await asyncio.Future()
            yield body[:5]
            yield body[5:]

        async def aclose(self):
            nonlocal closed
            closed = True

    async def scenario():
        async def handler(request):
            calls.append(request)
            return httpx.Response(429, stream=ErrorStream(), headers={'Retry-After': '180',
                'Content-Type': content_type, 'Content-Length': declared_length or str(len(body))})

        source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
            api_key='synthetic', model='test-model', semantic_prompt_version=stage.prompt_version,
            transport=httpx.MockTransport(handler))
        with pytest.raises(sources.AnalysisModelRateLimited, match='analysis_model_rate_limited') as error:
            await asyncio.wait_for(source(stage), timeout=1)
        assert error.value.retry_after == 180
        assert error.value.provider_busy is (expected_reason == 'provider_busy')

    asyncio.run(scenario())
    assert len(calls) == 1 and read is should_read and closed
    assert f'phase=PLAN stage=http_status http_status=429 reason={expected_reason} ' in caplog.text
    assert 'private-value' not in caplog.text


@pytest.mark.parametrize('body, expected_error', [
    ({'error': 'busy'}, service.AnalysisMapProviderBusy),
    ({'error': 'probe_limit'}, service.HTTPException),
    ({'error': 'busy', 'extra': True}, service.HTTPException),
])
def test_native_capacity_error_keeps_the_map_http_contract(monkeypatch, body, expected_error):
    stage, _ = planned()
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')

    async def scenario():
        async def handler(_request):
            return httpx.Response(429, json=body, headers={'Retry-After': '5'})

        source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
            api_key='synthetic', model='test-model', semantic_prompt_version=stage.prompt_version,
            transport=httpx.MockTransport(handler))
        with pytest.raises(expected_error) as captured:
            await service._model_response(source, stage)
        error = captured.value
        assert type(error) is expected_error
        assert (error.status_code, error.detail, error.headers) == (
            429, 'analysis_model_rate_limited', {'Retry-After': '5'})

    asyncio.run(scenario())
