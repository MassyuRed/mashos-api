"""Private diagnostics, recovery and explicit regeneration through the SQL store."""
import copy
import json
from uuid import uuid4

import httpx
import pytest

import emlis_cloud_events as events
import emlis_thread_store
from emlis_thread_store import ThreadStoreError
from test_emlis_natural_reply_application import _piece_adapter
from test_emlis_receiving_news import _start, run, natural_questions, qdb

_FIELDS = dict(memo='朝まで立ち通しやったから、ふわっとした毛布があったかくて幸せ。やっと体がゆるんだ感じ。',
               memo_action='夜勤を終えて帰宅。シャワーを浴びて、買ったばかりの毛布にくるまった。',
               category=['生活'], emotions=['喜び'], emotion_details=[dict(type='喜び', strength='medium')])
_GOOD = 'ずっと立ち通しだった体に、毛布のぬくもりがうれしかったんですね。'


def _mock(monkeypatch, *outcomes):
    calls = []

    async def send(self, request):
        assert request.url.host == 'model.invalid'
        body = json.loads(request.content)
        outcome = outcomes[len(calls)]
        calls.append(body['messages'])
        if outcome == 'lost':
            raise httpx.ReadError('PRIVATE_NETWORK', request=request)
        if outcome == 'timeout':
            raise httpx.ReadTimeout('PRIVATE_TIMEOUT', request=request)
        if outcome == 'busy':
            return httpx.Response(429, text='PRIVATE_BODY')
        if outcome == 'truncated':
            return httpx.Response(200, json={'model': body['model'], 'choices': [{'finish_reason': 'length'}]})
        return httpx.Response(200, json={'model': body['model'], 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': outcome}}]})

    monkeypatch.setattr(httpx.MockTransport, 'handle_async_request', send)
    return calls


def _retry(owner, user, failed, key='explicit-retry'):
    return owner.action(user, failed['thread_id'], action='retry_response', operation_id=failed['operation_id'],
                        expected_revision=failed['revision'], idempotency_key=key)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_saved_failure_before_diagnostics_can_be_retried_only_by_owner(natural_questions, qdb, monkeypatch, tier):
    calls = _mock(monkeypatch, 'lost', _GOOD)
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, tier, _FIELDS)
    assert failed['failure_code'] == 'natural_reply_unavailable' and failed['can_retry']
    previous = run(owner.store.read(user, input_id=original))
    end = previous['events'][-1]
    assert end['payload']['reply_diagnostic'] == dict(stage='transport', http_status=None, reason=None, outcome='failed')
    assert 'code' not in qdb.query(
        "update public.emlis_thread_events set payload=payload-'reply_diagnostic' where id=$1", [end['id']])
    assert run(owner.get(user, original)) == run(owner.start(user, original)) == failed
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, str(uuid4()), failed))
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, dict(failed, operation_id=str(uuid4()))))
    assert len(calls) == 1
    done = run(_retry(owner, user, failed))
    assert done['state'] == 'COMPLETED' and not done['can_retry'] and not done['pending_question']
    assert done['current_observation'] and done['original'] == failed['original']
    assert done['operation_id'] == failed['operation_id'] and done['attempt_id'] != failed['attempt_id']
    assert run(owner.get(user, original)) == done
    assert run(_retry(owner, user, failed))['current_observation'] == done['current_observation']
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, failed, 'stale-page'))
    assert len(calls) == 2 and calls[0][0] != calls[1][0] and calls[0][1:] == calls[1][1:]
    saved = run(owner.store.read(user, input_id=original))
    assert len([e for e in saved['events'] if e['kind'] == 'OBSERVATION']) == 1
    assert 'PRIVATE_NETWORK' not in json.dumps(saved)
    ref = run(_piece_adapter(user, owner, monkeypatch).resolve_original_source_ref('Bearer synthetic', original))
    assert ref['emlis_observation_result_identity'] == done['current_observation']['event_id']


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('draft,reason', [('PRIVATE_本当に楽しいですか？', 'question_marker'), ('', 'empty_reply')])
def test_recompose_once_without_saving_draft(natural_questions, qdb, monkeypatch, tier, draft, reason):
    calls = _mock(monkeypatch, draft)
    user, original, owner, done = _start(qdb, natural_questions, monkeypatch, tier, _FIELDS)
    saved = run(owner.store.read(user, input_id=original))
    assert done['state'] == 'COMPLETED' and not done['can_retry']
    assert '毛布' in done['current_observation']['text'] and 'PRIVATE_' not in json.dumps(saved)
    assert run(owner.get(user, original)) == done and len(calls) == 1
    records = [e['payload']['reply_diagnostic'] for e in saved['events'] if 'reply_diagnostic' in e['payload']]
    assert records == [dict(stage='reply_validation', http_status=200, reason=reason, outcome='recomposed')]
    assert 'reply_diagnostic' not in json.dumps(done)
    ref = run(_piece_adapter(user, owner, monkeypatch).resolve_original_source_ref('Bearer synthetic', original))
    assert ref['emlis_observation_result_identity'] == done['current_observation']['event_id']


def test_repeat_failures_and_lost_save_reuse_one_receipt(natural_questions, qdb, monkeypatch):
    calls = _mock(monkeypatch, 'busy', 'timeout', 'truncated', _GOOD)
    user, original, owner, result = _start(qdb, natural_questions, monkeypatch, 'free', _FIELDS)
    for n, (stage, status) in enumerate([('http_status', 429), ('transport_timeout', None), ('generation_length', 200)]):
        snap = run(owner.store.read(user, input_id=original))
        info = snap['events'][-1]['payload']['reply_diagnostic']
        assert info == dict(stage=stage, http_status=status, reason=None, outcome='failed')
        assert result['can_retry'] and len(calls) == n+1
        if n < 2:
            result = run(_retry(owner, user, result, 'retry-' + str(n)))

    async def interrupted(name, payload, **kwargs):
        if any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', ())):
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(emlis_thread_store, 'sb_post_rpc', interrupted)
        pending = run(_retry(owner, user, result, 'retry-receipt'))
    assert pending['can_retry'] and pending['failure_code'] == 'storage_temporarily_unavailable'
    final = run(_retry(owner, user, pending, 'reuse-receipt'))
    assert final['state'] == 'COMPLETED' and len(calls) == 4
    assert run(owner.get(user, original)) == final


def test_unknown_results_and_changed_source_do_not_regenerate(natural_questions, qdb, monkeypatch):
    calls = _mock(monkeypatch, 'lost')
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, 'free', _FIELDS)
    snap = run(owner.store.read(user, input_id=original))
    assert failed['can_retry']
    for key, value in [('state','INITIALIZING'), ('issued_count',1), ('active_attempt_id', str(uuid4())),
                       ('source_prefix_ref','changed'), ('last_observation_event_id',str(uuid4()))]:
        bad = copy.deepcopy(snap)
        bad['thread'][key] = value
        if key == "active_attempt_id":
            bad["thread"]["processing_deadline_at"] = snap["now"]
        assert not owner._dto(bad)['can_retry']
    for code in ('natural_reply_result_unknown', 'save_result_unknown', 'separate_safety_owner_required'):
        bad = copy.deepcopy(snap)
        bad['thread']['data']['failure_code'] = code
        assert not owner._dto(bad)['can_retry']
    for field in ('context_ref','source_prefix_ref','response_stage','stage'):
        bad = copy.deepcopy(snap)
        bad['events'][1]['payload'][field] = 'changed'
        assert not owner._dto(bad)['can_retry']
    assert 'code' not in qdb.query('update public.emotions set memo=$2 where id=$1', [original, '別の記録'])
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, failed))
    assert len(calls) == 1


def test_consent_rechecked_before_retry(natural_questions, qdb, monkeypatch):
    calls = _mock(monkeypatch, 'busy')
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, 'free', _FIELDS)

    async def withdrawn(*a, **kw):
        return httpx.Response(200, json={'version': 'synthetic', 'revision': 2, 'granted': False})

    monkeypatch.setattr('health_consent_guard.sb_post_rpc', withdrawn)
    again = run(_retry(owner, user, failed))
    assert not again['current_observation'] and len(calls) == 1
    assert run(owner.store.read(user, input_id=original))['events'][-1]['payload']['reply_diagnostic']['stage'] == 'consent'


def test_diagnostic_boundary(monkeypatch):
    sink = []
    monkeypatch.setattr(events, '_sink', 99)
    monkeypatch.setattr(events, '_role', 'worker')
    monkeypatch.setattr(events.os, 'write', lambda fd, value: sink.append(json.loads(value)))
    raw = 'PRIVATE_SOURCE'
    assert events.reply_diagnostic(raw, raw, raw, recovered=raw) == dict(
        stage='internal', http_status=None, reason=None, outcome='failed')
    events.reply_diagnostic('reply_validation', 200, 'question_marker', recovered=True)
    assert len(sink) == 2 and raw not in json.dumps(sink)
    assert sink[-1] == dict(event='reply_issue', role='worker', severity='WARNING',
                            stage='reply_validation', http_status=200, reason='question_marker', outcome='recomposed')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_unissued_question_rebuilt_as_open_choice(natural_questions, qdb, monkeypatch, tier):
    calls = _mock(monkeypatch, '異動を決めたのですね。どうしてそう思うのでしょうか。もう少し、その考えについて知りたいです。')
    fields = dict(memo='今の職場で続けたい気持ちもある。どちらを選ぶか考えたい。',
                  memo_action='異動の話があった。', category=['人生'], emotions=['自己理解'],
                  emotion_details=[dict(type='自己理解', strength='medium')])
    user, original, owner, done = _start(qdb, natural_questions, monkeypatch, tier, fields)
    assert done['state'] == 'COMPLETED' and not done['pending_question']
    response = done['current_observation']['text']
    assert '今の職場で続けたい' in response and 'どちらを選ぶか' in response and '決めた' not in response
    assert run(owner.get(user, original)) == done and len(calls) == 1


@pytest.mark.parametrize('persist_marker', [False, True])
def test_interrupted_regeneration_only_retryable_before_dispatch(natural_questions, qdb, monkeypatch, persist_marker):
    calls = _mock(monkeypatch, 'busy', _GOOD)
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, 'free', _FIELDS)
    commit = owner._commit

    async def stop(user_id, snap, state, rows, **kw):
        if any(e['payload'].get('stage') == 'NATURAL_REPLY_CALL_STARTED' for e in rows):
            if persist_marker:
                await commit(user_id, snap, state, rows, **kw)
            raise ThreadStoreError('storage_temporarily_unavailable', transient=True)
        return await commit(user_id, snap, state, rows, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(owner, '_commit', stop)
        paused = run(_retry(owner, user, failed))
    assert len(calls) == 1 and paused['can_retry'] == (not persist_marker)
    if persist_marker:
        with pytest.raises(ThreadStoreError):
            run(_retry(owner, user, paused, 'uncertain-retry'))
        assert len(calls) == 1
    else:
        done = run(_retry(owner, user, paused, 'unsent-retry'))
        assert run(owner.get(user, original)) == done and done['state'] == 'COMPLETED'
        assert len(calls) == 2
