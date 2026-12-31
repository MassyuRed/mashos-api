"""The wire profile and actual backend are independent; only the latter is stored."""
import asyncio
import json

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine import natural_reply as nr
from test_emlis_diary_resume import _ACTION, _BODY, _MEMO
from test_emlis_natural_reply_application import (
    _active_application_owner, _direct_provider_consent, _piece_adapter, natural_case, qdb)
from test_emlis_q2_application import run

ALIAS = nr.QWEN_9B_NATURAL_ALIAS
GEMMA = 'gemma-4-26B-A4B-it-Q4_0'
HEADER = 'X-Emlis-Backend'


def _source(transport, alias=ALIAS):
    return nr.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=alias,
        api_key='synthetic-only', transport=httpx.MockTransport(transport))


def _result(ids=(), text=_BODY, model=ALIAS, finish='stop', **metadata):
    return httpx.Response(200, headers=[(HEADER, value) for value in ids],
        json=dict(model=model, **metadata, choices=[dict(finish_reason=finish,
            message=dict(role='assistant', content=text))]))


@pytest.mark.usefixtures('_direct_provider_consent')
@pytest.mark.parametrize('ids,alias,model,finish', [
    (('PRIVATE_VALUE',), ALIAS, ALIAS, 'stop'),
    (('',), ALIAS, ALIAS, 'stop'),
    ((GEMMA, GEMMA), ALIAS, ALIAS, 'stop'),
    ((GEMMA,), ALIAS, GEMMA, 'stop'),
    ((GEMMA,), 'other', 'other', 'stop'),
    ((GEMMA,), ALIAS, ALIAS, 'length'),
])
def test_unknown_ambiguous_or_incomplete_identity_fails_closed(ids, alias, model, finish, caplog):
    calls = []
    def handle(request):
        calls.append(request.url.host)
        return _result(ids, model=model, finish=finish)
    source = _source(handle, alias)
    with pytest.raises(nr.NaturalReplyError, match='natural_reply_provider_contract'):
        run(source(nr.NaturalReplyInput('private', '{"current":{"memo":"架空の入力"}}')))
    assert calls == ['model.invalid']
    assert 'PRIVATE_VALUE' not in caplog.text and _BODY not in caplog.text


@pytest.mark.usefixtures('_direct_provider_consent')
def test_concurrent_rollback_does_not_relabel_another_response():
    async def handle(request):
        if '移行前' in request.content.decode():
            await asyncio.sleep(.01)
            return _result()
        return _result([GEMMA], inference_backend=GEMMA)
    source = _source(handle)
    async def parallel():
        return await asyncio.gather(*(source(nr.NaturalReplyInput(
            key, json.dumps({'current': {'memo': key}}, ensure_ascii=False))) for key in ('移行前', '移行後')))
    old, new = run(parallel())
    assert old.model == new.model == source.model == ALIAS
    assert old.stored_model == ALIAS and new.stored_model == GEMMA
    assert old.source_prefix_ref == '移行前' and new.source_prefix_ref == '移行後'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('backend', [None, GEMMA])
def test_private_model_survives_save_retry_and_public_read(
        natural_case, qdb, monkeypatch, tier, backend):
    user, entry, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,memo_action=$3,category=array['生活'] where id=$1",
        [entry, _MEMO, _ACTION])
    calls = []
    def handle(request):
        calls.append(json.loads(request.content)['model'])
        return _result(inference_backend=backend) if backend else _result()
    interrupted = False
    async def fail_once(name, payload, **kwargs):
        nonlocal interrupted
        if not interrupted and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', ())):
            interrupted = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as first:
        first.setattr(emlis_thread_store, 'sb_post_rpc', fail_once)
        service = _active_application_owner(first, _source(handle), 'paid')
        service.kokoro_comparison_source = None
        pending = run(service.start(user, entry))
        before = run(service.store.read(user, input_id=entry))
    assert interrupted and pending['can_retry'] and calls == [ALIAS]
    receipt, = [e['payload'] for e in before['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    expected = backend or ALIAS
    assert receipt['reply']['model'] == expected
    other = _source(lambda _: pytest.fail('A saved receipt must not call the provider again'))
    owner = _active_application_owner(monkeypatch, other, 'paid')
    owner.kokoro_comparison_source = None
    result = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-once',
        operation_id=pending['operation_id']))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, entry)) == result
    assert expected not in str(result) and 'backend_model' not in str(result)
    after = run(owner.store.read(user, input_id=entry))
    assert before['original'] == after['original']
    observation, = [e['payload'] for e in after['events'] if e['kind'] == 'OBSERVATION']
    artifact = observation['artifact']
    assert artifact['model'] == expected
    assert artifact['writer_messages_sha256'] == receipt['writer_messages_sha256']
    # Piece and tier-change eligibility require this exact receipt shape.
    assert receipt['reply'] == dict(model=artifact['model'], text=observation['text'],
        schema_version=artifact['schema_version'], source_prefix_ref=observation['source_prefix_ref'])
    adapter = _piece_adapter(user, owner, monkeypatch)
    ref = run(adapter.resolve_original_source_ref('Bearer synthetic', entry))
    assert ref['emlis_observation_result_identity'] == result['current_observation']['event_id']
    changed = 'plus' if tier == 'free' else 'free'
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, changed])
    reopened = run(owner.get(user, entry))
    assert reopened['current_observation'] == result['current_observation']
    assert reopened['saved_original_piece_available'] and not reopened['can_correct']
    source = run(adapter.resolve_original_handoff('Bearer synthetic', entry))
    assert source.lineage_payload()['semantic_source_roles'] == ['original_input']


def test_rejected_model_draft_retains_backend_on_cmee_recomposition(natural_case, qdb, monkeypatch):
    user, entry, _, _ = natural_case
    event = '引っ越し前の晩に会って、改札で別れた。'
    memo = '今になってさみしくてしょうがない。来週あたり普通に「今日うちで鍋しない？」とか送っちゃいそう。'
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,memo_action=$3,category=array['人間関係'],"
        "emotions=array['悲しみ'],emotion_details=$4 where id=$1",
        [entry, memo, event, json.dumps([dict(type='悲しみ', strength='medium')])])
    source = _source(lambda _: _result([GEMMA], 'いつ送ってみたいですか？'))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    result = run(owner.start(user, entry))
    assert result['state'] == 'COMPLETED' and result == run(owner.get(user, entry))
    stored = run(owner.store.read(user, input_id=entry))
    receipt, = [e['payload'] for e in stored['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    observed, = [e['payload'] for e in stored['events'] if e['kind'] == 'OBSERVATION']
    assert receipt['reply']['model'] == observed['artifact']['model'] == GEMMA
    assert '来週' in observed['text'] and 'いつ送ってみたいですか' not in str(stored)


@pytest.mark.usefixtures('_direct_provider_consent')
@pytest.mark.parametrize('ids,body', [
    ((), None), ((), ''), ((), False), ((), [GEMMA]), ((), 'unknown'),
    ((GEMMA,), None), ((GEMMA,), ALIAS), ((ALIAS,), GEMMA), ((GEMMA, GEMMA), GEMMA),
])
def test_present_but_invalid_metadata_never_falls_back_to_alias(ids, body):
    source = _source(lambda _: _result(ids, inference_backend=body))
    with pytest.raises(nr.NaturalReplyError, match='natural_reply_provider_contract'):
        run(source(nr.NaturalReplyInput('private', '{"current":{"memo":"架空の入力"}}')))


@pytest.mark.usefixtures('_direct_provider_consent')
def test_duplicate_backend_in_body_is_rejected():
    data = _result(inference_backend=GEMMA).content
    source = _source(lambda _: httpx.Response(200, content=b'{"inference_backend":null,' + data[1:]))
    with pytest.raises(nr.NaturalReplyError, match='natural_reply_provider_contract'):
        run(source(nr.NaturalReplyInput('private', '{"current":{"memo":"架空の入力"}}')))
