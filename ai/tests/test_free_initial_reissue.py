"""The old failure and its call remain in history. Only a new explicit permit is usable."""
import copy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

import emlis_thread_store
from emlis_thread_service import ThreadStoreError
from test_emlis_receiving_news import _replay, _input, natural_questions, qdb, run  # noqa: F401


def test_reissue_one_failed_free_initial_only(monkeypatch, natural_questions, qdb):
    u, key = _input(natural_questions, qdb, 'free', 'やっと一人でできた。', 'パンを焼いた。', ['生活'], '喜び', 'strong')
    lease, new, attempt = [str(uuid4()) for _ in range(3)]
    calls = []
    service = _replay(monkeypatch, '一人でパンを焼けたんですね。', calls)
    async def rpc(name, payload, **kwargs):
        if name == 'emlis_cloud_commit':
            payload = dict(payload)
            assert payload.pop('p_lease_token') == lease
            name = 'emlis_thread_commit'
        return await qdb.rpc(name, payload, **kwargs)
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    with monkeypatch.context() as patch:
        async def unavailable(*args, **kwargs):
            return httpx.Response(503)
        patch.setattr(httpx.MockTransport, 'handle_async_request', unavailable)
        failed = run(service.start(u, key))
    assert failed['state'] == 'RESPONSE_FAILED' and not failed['can_retry']
    snapshot = run(service.store.read(u, input_id=key))
    t = copy.deepcopy(snapshot['thread'])
    assert t['revision'] == 3 and t['data']['failure_code'] == 'natural_reply_unavailable'
    def submit():
        return run(service.run_initial_job(u, key, lease_token=lease, expected_attempt_id=attempt))
    with pytest.raises(ThreadStoreError):
        submit()
    t.update(state='INITIALIZING', active_attempt_id=attempt, active_operation_id=new,
             processing_deadline_at=(datetime.now(timezone.utc)+timedelta(seconds=270)).isoformat())
    t['data'].update(operation_id=new, attempt_id=attempt, failure_code=None)
    event = dict(id=str(uuid4()), kind='OPERATION', round_index=0, attempt_id=attempt, operation_id=new,
                 idempotency_key='free-initial-reissue-20261225',
                 payload=dict(stage='FREE_INITIAL_REISSUE', status='RUNNING'))
    result = run(service._commit(u, snapshot, t, [event], finishing_attempt=None))
    assert result['thread']['revision'] == 4
    from emlis_thread_service import _free_initial_replacement
    assert _free_initial_replacement(result)
    for index, field, value in [(2, 'payload', {'status':'RESPONSE_FAILED','failure_code':'natural_reply_result_unknown'}),
                                (1, 'payload', {'stage':'NATURAL_REPLY_RECEIVED'}),
                                (3, 'idempotency_key', 'initial'), (0, 'attempt_id', attempt)]:
        bad = copy.deepcopy(result)
        bad['events'][index][field] = value
        assert not _free_initial_replacement(bad)
    assert not _free_initial_replacement({**result, 'tier':'plus'})
    with pytest.raises(ThreadStoreError):
        submit()
    # Reproduce the previous settled dispatch under a distinct operation.
    with monkeypatch.context() as patch:
        patch.setattr(httpx.MockTransport, 'handle_async_request', unavailable)
        run(service._process(u, {**result, 'events':result['events'][3:]}))
    snapshot = run(service.store.read(u, input_id=key))
    assert snapshot['thread']['revision']==6
    # Original attempt predated the brief writer.
    assert 'code' not in qdb.query(
        "update public.emlis_thread_events set payload=payload-'free_turn' where thread_id=$1 and seq=5",
        [t['id']])
    snapshot = run(service.store.read(u, input_id=key))
    new, attempt = str(uuid4()), str(uuid4())
    t.update(active_attempt_id=attempt,active_operation_id=new)
    t['data'].update(operation_id=new,attempt_id=attempt)
    event.update(id=str(uuid4()),attempt_id=attempt,operation_id=new,
        idempotency_key='free-brief-reissue-20261225', payload=dict(stage='FREE_BRIEF_REISSUE',status='RUNNING'))
    result=run(service._commit(u,snapshot,t,[event],finishing_attempt=None))
    assert result['thread']['revision']==7 and _free_initial_replacement(result)
    submit()
    saved = run(service.store.read(u, input_id=key))
    assert saved['events'][:7] == result['events'] and saved['thread']['state'] == 'COMPLETED'
    with pytest.raises(ThreadStoreError):
        submit()
    assert saved['events'][7]['payload']['free_turn'] == 'brief.v1'
    assert len(calls) == 1 and sum(e['kind']=='OBSERVATION' for e in saved['events']) == 1
