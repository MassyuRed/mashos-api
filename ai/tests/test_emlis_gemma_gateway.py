"""Candidate contract tests. No GPU, credentials or external HTTP."""
import json
from pathlib import Path
import threading
import time

import httpx
import pytest


@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'tools'))
    import serve_emlis_gemma_candidate as c
    return c


def response(g):
    return dict(model=g.MODEL, usage=dict(prompt_tokens=15, completion_tokens=7),
                choices=[dict(finish_reason='stop', message=dict(role='assistant', content='お疲れさまです。'))])


def messages():
    return [dict(role='system', content='応答を作る。'), dict(role='user', content='歩いた。')]


@pytest.mark.parametrize('error', ['model', 'choice', 'role', 'truncated', 'empty', 'over', 'usage',
                                  'tool', 'reasoning', 'context', 'late'])
def test_reject_unbound_partial_or_late_output(gateway, error):
    g = gateway
    b = g.Gemma('x' * 32)
    result = response(g)
    choice = result['choices'][0]
    if error == 'model':
        result['model'] = g.wire.QWEN_9B_NATURAL_ALIAS
    if error == 'choice':
        result['choices'].append(choice)
    if error == 'role':
        choice['message']['role'] = 'system'
    if error == 'truncated':
        choice['finish_reason'] = 'length'
    if error == 'empty':
        choice['message']['content'] = ' '
    if error == 'over':
        result['usage']['completion_tokens'] = 2049
    if error == 'usage':
        result['usage']['completion_tokens'] = True
    if error == 'context':
        result['usage']['prompt_tokens'] = 16384
    if error == 'tool':
        choice['message']['tool_calls'] = ['invalid']
    if error == 'reasoning':
        choice['message']['reasoning_content'] = 'extra'
    b.call = lambda *args: result
    deadline = time.monotonic() + (-1 if error == 'late' else 5)
    with pytest.raises((ValueError, TimeoutError)):
        b(messages(), deadline, profile='natural')


def test_separate_keys_and_legacy_queue(gateway):
    g = gateway
    for other in ('short', 'x' * 32, 'y' * 32):
        with pytest.raises(ValueError):
            g.handler(g.Gemma('x' * 32), 'y' * 32, other)
    for n in (True, -1, 0, 9, 2.5):
        with pytest.raises(ValueError):
            g.wire.make_handler(None, api_key='', model_name='', deadline=1, max_requests=0, parallel_slots=n)
    with pytest.raises(ValueError):
        g.wire.make_handler(None, api_key='', model_name='', deadline=1,
                            max_requests=0, parallel_slots=4, map_phase_wait_seconds=20)


def test_existing_client_protocol_on_loopback(gateway, capsys):
    g = gateway
    b = g.Gemma('x' * 32)
    calls = []
    def send(path, end, body):
        calls.append(body)
        assert path == '/v1/chat/completions'
        return response(g)
    b.call = send
    b.ready = lambda: False
    srv = g.PrivateServer((g.HOST, 0), g.handler(b, 'y' * 32, 'z' * 32))
    worker = threading.Thread(target=srv.serve_forever, daemon=True)
    worker.start()
    try:
        with httpx.Client(base_url='http://%s:%s' % srv.server_address, trust_env=False) as c:
            assert c.get('/healthz').status_code == 503
            b.ready = lambda: True
            assert c.get('/healthz').status_code == 200
            body = dict(model=g.wire.QWEN_9B_NATURAL_ALIAS, messages=messages(), stream=False,
                        temperature=0, max_tokens=2048, chat_template_kwargs={'enable_thinking': False})
            body['messages'][0]['extra'] = 'private'
            path = '/v1/chat/completions'
            assert c.post(path, json=body).status_code == 401
            c.headers['Authorization'] = 'Bearer ' + 'z' * 32
            assert c.post(path, json=body).status_code == 400
            c.headers['Authorization'] = 'Bearer ' + 'y' * 32
            for patch in (dict(deadline_seconds=0), dict(model='other'), dict(max_tokens=3),
                          dict(stream=True), dict(temperature=1), dict(candidate_format='invalid')):
                assert c.post(path, json=dict(body, **patch)).status_code == 400
            assert not calls
            reply = c.post(path, json=dict(body, tools=['ignored'], grammar='ignored', cache_prompt=True))
            assert reply.status_code == 200 and reply.headers['X-Emlis-Backend'] == g.MODEL
            assert reply.headers['Cache-Control'] == 'no-store'
            assert reply.json()['model'] == body['model']
            assert len(calls) == 1 and calls[0]['model'] == g.MODEL
            assert calls[0]['messages'] == messages()
            assert not calls[0]['cache_prompt'] and 'tools' not in calls[0] and 'grammar' not in calls[0]
            b.call = lambda *a: (_ for _ in ()).throw(ValueError('private'))
            failed = c.post(path, json=body)
            assert failed.status_code == 503 and failed.json() == {'error': 'generation_unavailable'}
    finally:
        srv.shutdown()
        srv.server_close()
        worker.join(3)
    output = ''.join(capsys.readouterr())
    assert not any(term in output for term in ('private', '歩いた', 'お疲れさま', 'y' * 32))


def test_schema_only_allows_bound_piece_slots(gateway):
    g = gateway
    b = g.Gemma('x' * 32)
    material = dict(core='piece', task='PIECE_MODEL_BODY', control={'field_slots': {'memo_0': {}}})
    turns = messages()
    turns[1]['content'] = json.dumps(material)
    result = response(g)
    b.call = lambda *args: result
    for fields in ({}, {'memo_0': ' '}, {'memo_0': 'a', 'memo_1': 'b'}, {'memo_0': 42}):
        result['choices'][0]['message']['content'] = json.dumps(dict(field_blocks=fields))
        with pytest.raises(ValueError):
            b(turns, time.monotonic() + 1, profile='piece')
    result['choices'][0]['message']['content'] = json.dumps(dict(field_blocks=dict(memo_0='歩いた')))
    assert b(turns, time.monotonic() + 1, profile='piece')[1] == 'stop'


def test_saturated_maps_wait_and_leave_a_diary_slot(gateway):
    gate = gateway.wire._ParallelAdmission(2)
    assert gate.acquire(timeout=1, analysis=True)
    entered = threading.Event()
    def waiting():
        if gate.acquire(timeout=1, analysis=True):
            entered.set()
            gate.release()
    worker = threading.Thread(target=waiting)
    worker.start()
    def diary():
        if gate.acquire(timeout=.5, analysis=False):
            gate.release()
            return True
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(diary).result()
        assert not entered.is_set()
        assert not pool.submit(gate.acquire, timeout=.01, analysis=True).result()
    gate.release()
    worker.join(2)
    assert entered.is_set()
    assert not gate._waiting and not gate._active


def test_comparison_guidance_is_scoped(gateway):
    base = dict(author_phase='RELATIONS', candidate_nodes=[{}, {}])
    assert '関係が読み取れない組に線は引きません' in gateway.relation_hint(base)
    for patch in (dict(author_phase='NODES'), dict(candidate_nodes=[{}]),
                  dict(primary_structure_reading='karen.v3'), dict(merge_wire_version='other')):
        assert gateway.relation_hint(dict(base, **patch)) == ''
