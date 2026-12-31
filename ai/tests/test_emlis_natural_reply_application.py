"""Recipient reply over the actual Q3 SQL/RPC; provider calls are synthetic.

These checks prove storage/lifecycle behavior, never real-model quality.
"""
import asyncio
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
import json
import re
import time
from uuid import uuid4

import httpx
import pytest

from test_emlis_q2_application import run
from test_emlis_q3_application import qdb as qdb  # noqa: PLC0414
import emlis_thread_store
from emlis_thread_service import EmlisThreadService, Q3_PROFILE
from emlis_thread_store import ThreadStoreError
from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyError, NaturalReplyInput, SelfHostedNaturalReplySource)

BODY = "会議を終えて、少し安心できたのですね。\n\n資料を読み直したことも、今日の記録に残っています。"


def _active_application_owner(monkeypatch, provider, context_mode, *, initial_follow=False,
                              display_name=None, profile_gets=None):
    from emlis_thread_factory import application_thread_service

    async def read_profile(path, *, params, timeout):
        if profile_gets is not None:
            profile_gets.append((path, params))
        return httpx.Response(200, json=[{'display_name': display_name}])

    # This Q3 fixture predates EIUS. Respond as an account without comments
    # at the RPC boundary. Keep the real consent, selection and writer logic.
    async def no_comments(name, payload, **kwargs):
        assert name == 'emlis_interpretation_update' and payload['p_action'] == 'context'
        return httpx.Response(200, json={'items': []})

    monkeypatch.setattr('emlis_interpretation_updates.sb_post_rpc', no_comments)
    monkeypatch.setattr('emlis_ai_context_service.sb_get', read_profile)
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "active")
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_RELEASE_APPROVED", "true")
    monkeypatch.setenv("EMLIS_AI_RESPONSE_PROFILE", "natural_reply.v1")
    monkeypatch.setenv("COCOLON_EMLIS_INITIAL_OBSERVATION_FOLLOW", "true" if initial_follow else "")
    if context_mode is None:
        monkeypatch.delenv("COCOLON_EMLIS_CONTEXT_UPDATE", raising=False)
    else:
        monkeypatch.setenv("COCOLON_EMLIS_CONTEXT_UPDATE", context_mode)
    owner = application_thread_service()
    owner.natural_reply_source = provider
    return owner


def _pre_rollout_application_owner(monkeypatch, provider, context_mode, **kwargs):
    """Replay pre-rollout captures with the original persisted thread format.

    These captures include an opening reply and its writer receipt. Keep all
    production policy, source checks and storage, changing only the format
    persisted at thread creation. New threads must use _active_application_owner.
    """
    owner = _active_application_owner(monkeypatch, provider, context_mode, **kwargs)
    begin = owner._begin

    def start_old_thread(thread, snapshot, *args, **kwargs):
        if thread['state'] == 'INITIALIZING' and not thread.get('revision'):
            thread['data'].pop('question_first', None)
        return begin(thread, snapshot, *args, **kwargs)

    monkeypatch.setattr(owner, '_begin', start_old_thread)
    _use_archived_question_wording(monkeypatch, owner)
    return owner


def _use_archived_question_wording(monkeypatch, owner):
    """Preserve the exact original prompts used by archived writer receipts."""
    from cocolon_meaning_experience_engine.emlis_question import legacy_question_prompt
    prepare = owner._prepare_natural_question

    async def previous_prompt(*args, **kwargs):
        state, question, meaning = await prepare(*args, **kwargs)
        if question is not None:
            question = replace(question, prompt_private=legacy_question_prompt(question.prompt_private))
        return state, question, meaning

    monkeypatch.setattr(owner, '_prepare_natural_question', previous_prompt)


def _archived_text(owner, user, input_id, dto):
    # The old writer output must still be verifiable in storage, but must not
    # appear in either the current body or the timeline while awaiting input.
    if dto['state'] not in {'AWAITING_ANSWER', 'AWAITING_CONTINUE'}:
        return dto['current_observation']['text']
    assert dto['current_observation'] is None
    assert not any(row['kind'] == 'OBSERVATION' for row in dto['timeline'])
    from emlis_thread_service import _observation_text
    saved = run(owner.store.read(user, input_id=input_id))
    saved = run(owner._hydrate(user, saved))
    assert 'question_first' not in saved['thread']['data']
    event, = [row for row in saved['events'] if row['id'] == saved['thread']['last_observation_event_id']]
    assert event['kind'] == 'OBSERVATION'
    return _observation_text(saved, event['payload'], include_recipient_context=True)


def test_finite_source_is_compared_without_changing_normal_prompt_and_review_stays_private(natural_case, qdb, monkeypatch):
    user, parent, service, calls = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1",
              [parent, "私は友人に頼まれた。"])

    async def reply(material):
        calls.append(material)
        assert 'source_meaning_support' not in json.loads(material.material_json)
        return NaturalReply("あなたは友人に頼まれたのですね。", "synthetic-4b", material.source_prefix_ref)

    service.natural_reply_source = reply
    dto = run(service.start(user, parent))
    snapshot = run(service.store.read(user, input_id=parent))
    event = next(e for e in snapshot['events'] if e['kind'] == 'OBSERVATION')
    report = event['payload']['artifact']['meaning_comparison']
    assert report['verdict'] == 'NO_CONFLICT_IN_CHECKED_SCOPE'
    assert report['checked_reply_count'] == 1 and not report['full_reply_semantic_coverage']
    assert snapshot['thread']['data']['analysis_state'] == 'NOT_GENERATED'
    assert event['payload']['artifact']['analysis_state'] == 'NOT_GENERATED'
    assert len(calls) == 1
    public = json.dumps(dto, ensure_ascii=False)
    assert 'meaning_comparison' not in public and 'source_meaning_support' not in public
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply
    from emlis_thread_service import _request
    research, safety = prepare_natural_reply(_request(snapshot), use_meaning_support=True)
    assert safety.normal_observation_allowed
    assert research.source_prefix_ref == calls[0].source_prefix_ref
    # Generic v1 hints regressed actual responses and stay withdrawn even in
    # the explicit research path; their independent comparison still works.
    assert json.loads(research.material_json) == json.loads(calls[0].material_json)

    def never_read_again(*args):
        raise AssertionError('saved GET never reruns the meaning reader')

    import cocolon_meaning_experience_engine.natural_reply_meaning as meaning
    monkeypatch.setattr(meaning, 'compare_reply_meaning', never_read_again)
    for _ in range(2):
        assert run(service.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1


def test_explicit_focus_research_hint_uses_the_same_saved_source_without_public_report(natural_case, qdb):
    user, parent, service, calls = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1",
              [parent, "姉が呼び止めたのは先生だった。"])

    async def reply(material):
        calls.append(material)
        assert 'source_meaning_support' not in json.loads(material.material_json)
        return NaturalReply("姉は先生を呼び止めたのですね。", "synthetic-4b", material.source_prefix_ref)

    service.natural_reply_source = reply
    dto = run(service.start(user, parent))
    snapshot = run(service.store.read(user, input_id=parent))
    report = next(e for e in snapshot['events'] if e['kind']=='OBSERVATION')['payload']['artifact']['meaning_comparison']
    assert report['verdict']=='NO_CONFLICT_IN_CHECKED_SCOPE' and report['checked_reply_count']==1
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply
    from emlis_thread_service import _request
    research, safety = prepare_natural_reply(_request(snapshot), use_meaning_support=True)
    assert safety.normal_observation_allowed and research.source_prefix_ref==calls[0].source_prefix_ref
    candidate = json.loads(research.material_json)
    hint = candidate.pop('source_meaning_support')['witnesses'][0]
    assert hint['行為者']=='原文の人物表記：姉'
    assert hint['明記された格']==[{'格':'を','原文':'先生'}]
    assert candidate==json.loads(calls[0].material_json)
    assert len(calls)==1 and 'meaning_comparison' not in json.dumps(dto)


def test_initial_scoped_conflict_report_does_not_rewrite_or_retry_provider(natural_case, qdb):
    user, parent, service, calls = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1",
              [parent, "私は友人に頼まれた。"])

    async def reversed_reply(material):
        calls.append(material)
        return NaturalReply("あなたは友人に頼んだのですね。", "synthetic-4b", material.source_prefix_ref)

    service.natural_reply_source = reversed_reply
    dto = run(service.start(user, parent))
    snapshot = run(service.store.read(user, input_id=parent))
    event = next(e for e in snapshot['events'] if e['kind'] == 'OBSERVATION')
    assert event['payload']['artifact']['meaning_comparison']['verdict'] == 'CONFLICT'
    assert dto['current_observation']['text'] == "あなたは友人に頼んだのですね。"
    assert len(calls) == 1


def test_reader_bug_is_private_unassessed_and_not_source_error(natural_case, monkeypatch):
    user, parent, service, calls = natural_case
    import cocolon_meaning_experience_engine.natural_reply_meaning as meaning

    def broken(*args):
        raise RuntimeError('never expose internal prose from a reader error')

    monkeypatch.setattr(meaning, 'compare_reply_meaning', broken)
    dto = run(service.start(user, parent))
    snapshot = run(service.store.read(user, input_id=parent))
    event = next(e for e in snapshot['events'] if e['kind'] == 'OBSERVATION')
    report = event['payload']['artifact']['meaning_comparison']
    assert report['verdict'] == 'UNASSESSED' and report['reason_codes'] == ['CHECKER_ERROR']
    import hashlib
    assert report['material_sha256'] == hashlib.sha256(calls[0].material_json.encode('utf-8')).hexdigest()
    assert report['reply_sha256'] == hashlib.sha256(dto['current_observation']['text'].encode('utf-8')).hexdigest()
    assert not report['full_reply_semantic_coverage']
    assert 'never expose' not in json.dumps(snapshot)
    assert dto['body_state'] == 'FINAL' and len(calls) == 1


def test_source_integrity_failure_is_not_swallowed_as_reader_unknown(natural_case, monkeypatch):
    user, parent, service, calls = natural_case
    import cocolon_meaning_experience_engine.natural_reply_meaning as meaning

    def invalid(*args):
        raise ValueError('natural_meaning_material_invalid')

    monkeypatch.setattr(meaning, 'compare_reply_meaning', invalid)
    dto = run(service.start(user, parent))
    snapshot = run(service.store.read(user, input_id=parent))
    assert dto['state'] == 'RESPONSE_FAILED'
    assert not any(e['kind'] == 'OBSERVATION' for e in snapshot['events'])
    assert len(calls) == 1


def _natural_failure_diagnostics(service, owner, parent, dto, calls, phases, *, phase, case_id, tier, rounds, stopped, snapshot=None):
    """Body-free failure context; a successful helper performs no extra read."""
    diagnostic = dict(phase=phase, case_id=case_id, tier=tier, rounds=rounds, stopped=stopped,
        provider_calls=len(calls), natural_phases=phases,
        dto={key: dto.get(key) for key in ('state', 'body_state', 'failure_code', 'issued_count',
            'revision', 'answer_assessment', 'meaning_updated', 'processing_deadline_at')})
    try:
        if snapshot is None:
            snapshot = run(service.store.read(owner, input_id=parent))
        thread = snapshot.get('thread') or {}
        data = thread.get('data') or {}
        diagnostic['snapshot_now'] = snapshot.get('now')
        diagnostic['source_clock'] = dict(created_at=snapshot.get('original', {}).get('created_at'),
            natural_meaning_as_of=data.get('natural_meaning_as_of'), snapshot_now=snapshot.get('now'))
        diagnostic['saved_thread'] = dict(state=thread.get('state'), revision=thread.get('revision'),
            issued_count=thread.get('issued_count'), processing_deadline_at=thread.get('processing_deadline_at'),
            active_attempt=bool(thread.get('active_attempt_id')), active_operation=bool(thread.get('active_operation_id')),
            body_state=data.get('body_state'), failure_code=data.get('failure_code'),
            response_profile=data.get('response_profile'), response_stage=data.get('natural_response_stage'))
        diagnostic['event_phases'] = [dict(kind=event.get('kind'), round_index=event.get('round_index'),
            **{key: event.get('payload', {}).get(key) for key in ('stage', 'status', 'failure_code')
               if key in event.get('payload', {})}) for event in snapshot.get('events', [])]
    except Exception as exc:
        diagnostic['diagnostic_read_error'] = type(exc).__name__
    return diagnostic



def _observe_initial_natural_failures(service, monkeypatch, calls):
    """Observe a fictional fixture without changing acquisition or clock behavior."""
    phases = []
    process_natural, start = service._process_natural, service.start
    count = calls if callable(calls) else lambda: len(calls)

    async def observed_natural(user_id, snapshot):
        began = time.monotonic()
        phases.append(dict(phase='_process_natural', event='ENTER',
            created_at=snapshot['original']['created_at'], snapshot_now=snapshot['now'],
            natural_meaning_as_of=snapshot['thread']['data'].get('natural_meaning_as_of')))
        try:
            dto = await process_natural(user_id, snapshot)
        except asyncio.CancelledError:
            phases.append(dict(phase='_process_natural', event='CANCELLED',
                elapsed_seconds=time.monotonic()-began, exception_type='CancelledError', code=None))
            raise
        except Exception as exc:
            code = getattr(exc, 'code', None) or str(exc)
            if not isinstance(code, str) or not re.fullmatch(
                    r'(?:natural_|thread_|analysis_|emlis_|semantic_|source_|safe_state_|separate_safety_|meaning_)[a-z0-9_]{1,120}', code):
                code = None
            phases.append(dict(phase='_process_natural', event='EXCEPTION',
                elapsed_seconds=time.monotonic()-began, exception_type=type(exc).__name__, code=code))
            raise
        phases.append(dict(phase='_process_natural', event='RETURN', elapsed_seconds=time.monotonic()-began,
            state=dto.get('state'), failure_code=dto.get('failure_code')))
        return dto

    async def observed_start(user_id, input_id):
        owner, parent = user_id, input_id
        began, first_phase, before_calls = time.monotonic(), len(phases), count()
        dto = await start(owner, parent)
        if dto.get('state') == 'RESPONSE_FAILED':
            try:
                snapshot = await service.store.read(owner, input_id=parent)
                diagnostic = _natural_failure_diagnostics(service, owner, parent, dto,
                    [None] * count(), phases[first_phase:], phase='initial_start',
                    case_id='saved-natural-fixture', tier=snapshot.get('tier'), rounds=1,
                    stopped=False, snapshot=snapshot)
                diagnostic.update(elapsed_seconds=time.monotonic()-began,
                    provider_calls_this_start=count()-before_calls)
            except Exception as exc:
                diagnostic = dict(phase='initial_start', state=dto.get('state'),
                    failure_code=dto.get('failure_code'), diagnostic_read_error=type(exc).__name__)
            print('SAVED_NATURAL_INITIAL_FAILURE ' + json.dumps(diagnostic, ensure_ascii=False))
        return dto

    monkeypatch.setattr(service, '_process_natural', observed_natural)
    monkeypatch.setattr(service, 'start', observed_start)
    return phases


@contextmanager
def _synthetic_provider_consent(user, monkeypatch):
    """Give the synthetic owner a receipt. Keep the real per-request check."""
    import health_consent_guard as guard

    async def receipt(name, payload, **kwargs):
        assert name == 'emlis_server_health_consent' and payload == {'p_user_id': user}
        return httpx.Response(200, json=dict(version='synthetic', revision=1, granted=True))

    monkeypatch.setattr(guard, 'sb_post_rpc', receipt)
    token = guard.bind_owner(user, 'synthetic', 1)
    try:
        yield
    finally:
        guard.reset_owner(token)


@pytest.fixture
def _direct_provider_consent(monkeypatch):
    # Provider-only tests do not create a SQL profile or a thread.
    with _synthetic_provider_consent(str(uuid4()), monkeypatch):
        yield


@pytest.fixture
def natural_case(qdb, monkeypatch):
    user, parent = str(uuid4()), str(uuid4())
    qdb.query("insert into auth.users values ($1)", [user])
    qdb.query("insert into public.profiles values ($1,'free')", [user])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
        [parent, user, "会議の資料を読み直した。終わって少し安心した。",
         json.dumps([dict(type="平穏", strength="medium")], ensure_ascii=False)])
    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", qdb.rpc)
    calls = []

    async def source(material):
        snapshot = await service.store.read(user, input_id=parent)
        assert any(e["payload"].get("stage") == "NATURAL_REPLY_CALL_STARTED" for e in snapshot["events"])
        calls.append(material)
        return NaturalReply(BODY, "self-hosted-test-4b", material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=source)
    _observe_initial_natural_failures(service, monkeypatch, calls)
    with _synthetic_provider_consent(user, monkeypatch):
        yield user, parent, service, calls


def test_saved_reply_reopens_without_provider_or_meaning_generation(natural_case):
    user, parent, service, calls = natural_case
    dto = run(service.start(user, parent))
    assert dto["state"] == "COMPLETED" and dto["body_state"] == "FINAL", dto
    assert dto["current_observation"]["text"] == BODY
    assert dto["pending_question"] is None and not dto["meaning_updated"]
    snapshot = run(service.store.read(user, input_id=parent))
    assert snapshot["thread"]["data"]["analysis_state"] == "NOT_GENERATED"
    assert snapshot["thread"]["current_meaning_event_id"] is None
    assert not any(e["kind"] == "MEANING_UPDATE" for e in snapshot["events"])
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE)
    for _ in range(2):
        read = run(restarted.get(user, parent))
        assert read["current_observation"] == dto["current_observation"]
        assert read["can_write"] is False
    assert len(calls) == 1
    public = json.dumps(dto, ensure_ascii=False)
    assert all(x not in public for x in ("source_prefix_ref", "material_json", "NATURAL_REPLY", "self-hosted-test-4b"))


@pytest.mark.parametrize(('variant', 'tier'), [
    ('stored-replay', 'free'), ('another-pair', 'free'), ('authored', 'free'),
    ('quoted', 'free'), ('tempered', 'free'), ('old-receipt', 'free'),
    ('unequal-strengths', 'free'), ('unequal-strengths', 'plus'),
])
def test_initial_shared_strength_uses_the_authored_feelings_without_reading_the_scale(
        natural_case, qdb, monkeypatch, variant, tier):
    from cocolon_meaning_experience_engine import natural_reply
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    memo = '祖父が使っていた木の定規を見つけました。懐かしくて嬉しいのに、もう話せないと思うと寂しくもなりました。'
    raw = ('祖父が使っていた木の定規を見つけ、懐かしさと喜びを感じたその瞬間、Emlisもその温かさに触れたようです。'
           'でも、同時に「もう話せない」という寂しさも、その定規の重みと共に確かにありましたね。'
           '喜びと悲しみ、どちらも中程度の強さで交錯するその気持ち、Emlisはよく分かります。')
    expected = raw.replace('喜びと悲しみ、どちらも中程度の強さで', '喜びと悲しみが')
    emotions = ['喜び', '悲しみ']
    if variant == 'another-pair':
        memo = '発表の順番が決まって少し不安でした。やることが分かるとほっとする気持ちもありました。'
        raw = '発表の順番が決まったのですね。不安と平穏、いずれも中程度の強度で重なっていたと伝わりました。'
        expected = '発表の順番が決まったのですね。不安と平穏が重なっていたと伝わりました。'
        emotions = ['不安', '平穏']
    elif variant == 'authored':
        memo += '喜びと悲しみはどちらも中程度の強さで交錯していました。'
        expected = raw
    elif variant == 'quoted':
        raw = '「喜びと悲しみ、どちらも中程度の強さで交錯する」と表現していたのですね。'
        expected = raw
    elif variant == 'tempered':
        raw = 'どうしても懐かしく、同時に少し寂しくなったのですね。Emlisも、その両方を大切に受け止めたいです。'
        expected = raw
    elif variant == 'old-receipt':
        expected = raw

    user, parent, _, _ = natural_case
    strengths = ('weak', 'strong') if variant == 'unequal-strengths' else ('medium', 'medium')
    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    qdb.query("update public.emotions set memo=$2,memo_action='',emotions=$3,emotion_details=$4 where id=$1", [
        parent, memo, emotions, json.dumps([dict(type=label, strength=strength)
                                           for label, strength in zip(emotions, strengths, strict=True)])])
    sent = []

    def transport(request):
        sent.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=variant == 'unequal-strengths')

    async def rpc(name, payload, **kwargs):
        if any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as previous_operation:
        if variant == 'old-receipt':
            previous_operation.setattr(natural_reply, '_INITIAL_SHARED_STRENGTH_READOUT', re.compile(r'(?!)'))
            previous_operation.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
        result = run(owner.start(user, parent))
    if variant == 'old-receipt':
        assert result['can_retry']
        result = run(owner.action(user, result['thread_id'], action='retry_response', expected_revision=result['revision'],
            idempotency_key='finish-saved-strength-receipt', operation_id=result['operation_id']))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    saved = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(sent) == 1


@pytest.mark.parametrize('tier,memo,action,emotions,raw,expected', [
    ('free', '返却棚の青い札を今日中に戻せたので、閉館に間に合ってほっとした。',
     '返却棚に青い札を戻した。由衣さんには、戻した場所だけ伝えた。', ['平穏'],
     '閉館に間に合ってほっとしたんですね。返却棚の青い札を今日中に戻せたので、その安心感が伝わってきます。由衣さんには戻した場所だけ伝えたとのこと、そのやり取りもスムーズだったようです。',
     '返却棚の青い札を今日中に戻せて、閉館に間に合ったんですね。ほっとできたと聞いて、Emlisも安心しました。'),
    ('free', '受付で、隣の方に案内表も頼まれた。少し不安だった。', '午前中までならできると答えた。',
     ['不安'], '隣の方に案内表を任されたんですね。少し不安だったね。午前中までならできると答えたんだ。',
     '隣の方に案内表も頼まれたんですね。少し不安だったんですね。午前中までならできると答えたんですね。'),
    ('free', '本棚当番で、由衣さんに読み聞かせの準備も頼まれた。返事をする前、少し不安だった。',
     'いつまでにどこまでできればよいか聞いた。貸出表までならできる、と答えた。', ['不安'],
     '読み聞かせの準備も頼まれて、返事をする前には少し不安だったね。範囲を聞いて、貸出表までならできると答えたんだ。',
     '読み聞かせの準備も頼まれて、返事をする前には少し不安だったんですね。範囲を聞いて、貸出表までならできると答えたんですね。'),
    ('free', '本棚当番で、由衣さんに読み聞かせの準備も頼まれた。返事をする前、少し不安だった。',
     'いつまでにどこまでできればよいか聞いた。貸出表までならできる、と答えた。', ['不安'],
     '由衣さんに読み聞かせの準備を任された本棚当番で、返事をする前には少し不安だったね。いつまでにどこまでできればよいか聞いて、貸出表までならできると答えたんだ。',
     '本棚当番で、由衣さんに読み聞かせの準備も頼まれて、返事をする前には少し不安だったんですね。いつまでにどこまでできればよいか聞いて、貸出表までならできると答えたんですね。'),
    ('free', '返事をしていないのに決まったようで腹が立った。', '今日は時間はあったけれど、名前を外してもらった。',
     ['怒り'], '返事をしていないのに決まってしまうことに腹が立ちましたね。その怒りは中程度だったようです。今日は時間を取って、名前を外してもらいました。',
     '返事をしていないのに決まったようで腹が立ちましたね。今日は時間はあったけれど、名前を外してもらいました。'),
    ('free', '連絡係の名前に私が先に載っていて、返事をしていないのに決まったようで腹が立った。名前を外せたので、そのあと少し落ち着いた。',
     '今日は時間はあったけれど、連絡係は引き受けていないと伝え、担当表の名前を外してもらった。',
     ['怒り', '平穏'], '連絡係の名前が先に載っていて、返事をしていないのに決まってしまうことに腹が立ちましたね。その怒りは中程度だったようです。でも、名前を外せたことで少し落ち着いたようです。今日は時間を取って、担当表から名前を外してもらった行動をとりました。',
     '返事をする前に連絡係に決まったようで、腹が立ったんですね。時間はあったけれど、引き受けていないと伝えて名前を外してもらったんですね。少し落ち着いたと聞いて、Emlisもほっとしました。'),
    ('free', '連絡係の名前に私が先に載っていて、返事をしていないのに決まったようで腹が立った。名前を外せたので、そのあと少し落ち着いた。',
     '今日は時間はあったけれど、連絡係は引き受けていないと伝え、担当表の名前を外してもらった。', ['怒り', '平穏'],
     '連絡係の名前が先に載っていて、返事をしていないのに決まってしまうことに腹が立ちましたね。その怒りが中程度だったようですが、名前を外せたことで少し落ち着いたようです。今日は時間があったので、引き受けていないと伝え、担当表から名前を外してもらえたのですね。Emlis には、その気持ちの変化が伝わってきます。',
     '連絡係の名前が先に載っていて、返事をしていないのに決まったようで腹が立ちましたね。でも、名前を外せたことで少し落ち着いたようです。今日は時間はあったけれど、引き受けていないと伝え、担当表から名前を外してもらえたのですね。Emlis には、その気持ちの変化が伝わってきます。'),
    ('plus', '書類の見直しを頼まれた。範囲を聞いてくれたのが嬉しかった。',
     '準備する時間は少なかったが、一頁だけを直すと伝えて引き受けた。',
     ['喜び'], '書類の見直しを任された時、嬉しかったですね。準備する時間が少なかったため、一頁だけを直して引き受けました。',
     '書類の見直しを頼まれた時、嬉しかったですね。準備する時間は少なかったが、一頁だけを直すと伝えて引き受けました。'),
    ('plus', '書斎の時計を見た。', '', ['不安'],
     '書斎の時計を見たこと、その瞬間に不安を感じたのですね。時計の音が怖かったのでしょう。',
     '書斎の時計を見たんですね。あわせて伝えてくださった不安も、Emlisは大切に受け止めています。'),
    ('plus', '', '青い紙を箱に戻した。', ['平穏'],
     '青い紙を箱に戻したその瞬間、平穏が広がったようですね。昨日と同じように心が整いましたね。',
     '青い紙を箱に戻したんですね。あわせて伝えてくださった穏やかな気持ちも、Emlisは大切に受け止めています。'),
    ('plus', '箱のふたを閉じた。', '', ['不安'],
     '箱のふたを閉じるという、小さな動作ですね。\nその時、「不安」を感じたのですね。前回から続く一連の流れですね。',
     '箱のふたを閉じたんですね。あわせて伝えてくださった不安も、Emlisは大切に受け止めています。'),
])
def test_initial_reply_preserves_request_qualifiers_through_save_and_reread(
        natural_case, qdb, tier, memo, action, emotions, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1', [
        parent, memo, action, emotions, json.dumps([dict(type=emotion, strength='medium') for emotion in emotions])])

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    saved = run(service.start(user, parent))
    assert saved['current_observation']['text'] == expected
    assert run(service.get(user, parent))['current_observation'] == saved['current_observation']
    receipt = next(e['payload'] for e in run(service.store.read(user, input_id=parent))['events']
                   if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['provider_reply_text'] == raw and receipt['reply']['text'] == expected and len(calls) == 1


def test_initial_relief_does_not_replace_the_authored_description_of_a_handoff():
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_mirrored_source,
    )

    original = dict(memo='書類を今日中に届けられたので、締切に間に合ってほっとした。',
                    memo_action='話はスムーズに進んだ。由衣さんには、届けた場所だけ伝えた。',
                    emotions=['平穏'])
    material = NaturalReplyInput('source', json.dumps(dict(current=original), ensure_ascii=False))
    reply = NaturalReply('締切に間に合ってほっとしたんですね。書類を今日中に届けられたので、その安心感が伝わってきます。由衣さんには届けた場所だけ伝えたとのこと、そのやり取りもスムーズだったようです。',
                         QWEN_9B_NATURAL_ALIAS, 'source')
    assert preserve_initial_mirrored_source(reply, material) == reply


@pytest.mark.parametrize('tier,memo,action,details,raw,expected', [
    ('free', '知人から受け取った封筒を、招待状だと思って少し嬉しくなりました。後から、同封されていたのは日程の確認だけだと分かりました。', '',
     {'喜び': 'weak', '不安': 'medium'},
     '知人から届いた封筒を見て、招待状だと思い込んで少し嬉しくなっていたんですね。でも、後から日程の確認だけだと分かって、その期待が少し薄れたような不安も感じられたようです。Emlis は、その一瞬の期待と、その後の少しの落胆をそのまま受け止めています。',
     '知人から届いた封筒を見て、招待状だと思って少し嬉しくなっていたんですね。でも、後から日程の確認だけだと分かったんですね。Emlisは、その一瞬の期待も、今回の不安も、大切に受け止めています。'),
    ('plus', '倉庫の当番に箱の向きが伝わっていなかったので、矢印をつけることにしました。',
     'そのため、段ボールの端に矢印を書きました。', {'平穏': 'medium'},
     '倉庫の当番で箱の向きが伝わらないという困った状況に直面し、それを解決するために段ボールの端に矢印を書き足したんですね。その「伝えるために手を動かした」という実感が、平穏な気持ちにつながっているように感じます。',
     '倉庫の当番で箱の向きが伝わらないという困った状況に直面し、それを解決するために段ボールの端に矢印を書き足したんですね。その工夫のお話も、今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('plus', '地域の配膳で並ぶ場所が伝わっていなかったので、入口に案内を出すことにしました。',
     'そのため、入口に案内を書きました。', {'平穏': 'weak'},
     '入口に案内を書いて、並ぶ場所が伝わるようにしたんですね。その案内を出したことが、穏やかな気持ちにつながっているように思います。',
     '入口に案内を書いて、並ぶ場所が伝わるようにしたんですね。その工夫のお話も、今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('plus', '並ぶ場所を入口に書き出すことにしました。見てくれる人がいて、ほっとしました。',
     '入口に案内を書きました。', {'平穏': 'medium'},
     '入口に案内を書いたんですね。見てくれた人がいたことが、穏やかな気持ちにつながっているように思います。',
     '入口に案内を書いたんですね。見てくれた人がいたことが、穏やかな気持ちにつながっているように思います。'),
    ('free', '集会所で傘立ての番号が分かりにくかったので、入口に案内を置くことにしました。',
     'そのため、片面に雨の日用の番号を書きました', {'平穏': 'medium'},
     '集会所の傘立ての番号が分かりにくかったこと、そしてそれを解決するために入口に案内を置くことまで考え、実際に雨の日用の番号を書き込んで行動したんですね。平穏な気持ちで、そんな小さなけれど大切な改善を成し遂げたことを Emlis は受け止めました。',
     '集会所の傘立ての番号が分かりにくかったこと、そしてそれを解決するために入口に案内を置くことまで考え、実際に雨の日用の番号を書き込んで行動したんですね。その工夫のお話も、今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('free', '上映順が確かめられたので、穏やかな気持ちで入口の案内を書きました。',
     'そのため、上映順の案内を書きました', {'平穏': 'medium'},
     '上映順を確かめて入口の案内を書いたんですね。穏やかな気持ちで、小さな準備をやり遂げたことを Emlis は受け止めました。',
     '上映順を確かめて入口の案内を書いたんですね。穏やかな気持ちで、小さな準備をやり遂げたことを Emlis は受け止めました。'),
    ('free', '文化祭の展示室に夕方の風が強く入り込んでいたので、紙の飾りが飛ばないようにしました。',
     'そのため、展示室の窓を閉めました', {'平穏': 'medium'},
     '夕方の風が強く吹き込んでいた文化祭の展示室で、紙の飾りが飛ばないように窓を閉めたんですね。その時、平穏な気持ちで過ごせたのですね。',
     '夕方の風が強く吹き込んでいた文化祭の展示室で、紙の飾りが飛ばないように窓を閉めたんですね。今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('plus', '朝の歩道に落ちた銀杏を掃き集めて、ごみ袋に入れました。', '', {'平穏': 'weak'},
     '歩道の銀杏を掃き集め、ごみ袋に入れたんですね。\nそのあと、穏やかさを感じたんですね。',
     '歩道の銀杏を掃き集め、ごみ袋に入れたんですね。\n今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('free', '明日の受付に使う名札を並べました。そのあと、お茶をいれてゆったりしました。', '',
     {'平穏': 'medium'},
     '明日の名札を並べてお茶をいれたんですね。そのあと、穏やかな気持ちで過ごせたのですね。',
     '明日の名札を並べてお茶をいれたんですね。そのあと、穏やかな気持ちで過ごせたのですね。'),
    ('free', '青い札を読み上げたら、親しい方が「その時、穏やかな気持ちで過ごせたのですね。」と声をかけてくれました。', '',
     {'平穏': 'medium'},
     '札を読んだお話だったんですね。「その時、穏やかな気持ちで過ごせたのですね。」と声をかけられたことも、Emlisには伝わりました。',
     '札を読んだお話だったんですね。「その時、穏やかな気持ちで過ごせたのですね。」と声をかけられたことも、Emlisには伝わりました。'),
    ('free', '市民ホールの階段に手袋が落ちていたので、案内係に届けました。',
     '案内係は、落とし物の係に回すと言いました。', {'平穏': 'weak'},
     '市民ホールの階段で見つけた手袋を、案内係の方へ届けてくださったんですね。案内係も落とし物の係に回すと言ってくれたので、その手袋がちゃんと届くよう安心しました。そんな小さなことでも、平穏な気持ちで過ごせたのですね。',
     '市民ホールの階段で見つけた手袋を、案内係の方へ届けてくださったんですね。案内係も落とし物の係に回すと言ってくれたので、その手袋がちゃんと届くよう安心しました。今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('plus', '水やりのために朝のうちにホースを出しました。', '', {'平穏': 'medium'},
     '朝のうちにホースを出したんですね。それだけで、ほっとできたのですね。',
     '朝のうちにホースを出したんですね。今回の穏やかな気持ちも、Emlisには伝わりました。'),
    ('free', '集合時刻を確認しただけで肩の力が抜けました。', '', {'平穏': 'medium'},
     '集合時刻を確かめたのですね。それだけで、ほっとできたのですね。',
     '集合時刻を確かめたのですね。それだけで、ほっとできたのですね。'),
])
def test_unstated_feeling_cause_preserves_written_facts_and_selected_feelings(
        natural_case, qdb, tier, memo, action, details, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1', [
        parent, memo, action, list(details), json.dumps(
            [dict(type=label, strength=strength) for label, strength in details.items()])])

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    result = run(service.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(service.get(user, parent))['current_observation'] == result['current_observation']
    saved = run(service.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(calls) == 1


@pytest.mark.parametrize('tier,memo,action,initial,follow,should_separate', [
    ('free', '商店街の通路に緑の傘が倒れていたので、通り道を空けるため傘を壁ぎわに移しました。', '',
     '商店街の通路で倒れていた緑の傘を、壁ぎわにそっと移して通り道を空けてくださったんですね。',
     'その小さな気遣いが、周囲に平穏な空気を広げてくれたようです。', True),
    ('free', '', '図書室の入口の案内板が傾いていたので、案内が読めるように向きを戻しました。',
     '入口の案内が読めるよう、傾いた案内板の向きを戻されたんですね。',
     'このひと手間が、まわりにも穏やかな雰囲気をもたらしてくれたようですね。', True),
    ('free', '休憩室の窓を閉めたら、近くにいた方たちがほっとして話し始めました。', '',
     '休憩室の窓を閉めたあと、近くの方たちがほっとして話し始めたんですね。',
     'その気遣いが、周囲に穏やかな空気を広げたようですね。', False),
    ('free', '近くの方が少し休めるように作業を中断しました。', '',
     '近くの方が少し休めるように、作業を止めたんですね。',
     '周りにも穏やかな空気が広がるといいですね。', False),
    ('free', '共有机の横に椅子を置きました。', '',
     '共有机の横に椅子を置いたんですね。「その工夫が、その場に穏やかな空気を広げたようです。」',
     'と声をかけられたお話も、Emlisには伝わりました。', False),
    ('free', '部屋を歩きやすいように椅子を少し離しました。', '',
     '部屋を歩きやすいよう、椅子を少し離したんですね。',
     'その工夫が、その場に穏やかな空気を広げたようです。Emlisも、そのひと手間を大切に受け止めたいです。', False),
    ('free', '窓の横に小さな鉢を移しました。', '',
     '窓の横に小さな鉢を移したんですね。',
     'その工夫が、その場に穏やかな空気を広げたようです。', False),
    ('plus', '用具を取りやすいように受け皿を棚に出しました。', '',
     '用具を取りやすいように受け皿を出したんですね。',
     'その工夫が、その場に穏やかな空気を広げたようです。', False),
], ids=['actual-umbrella', 'action-field', 'authored-outcome', 'authored-intent', 'reply-quotation',
        'separate-follow', 'bare-action', 'plus'])
def test_initial_free_observation_does_not_turn_selected_calm_into_public_outcome(
        natural_case, qdb, tier, memo, action, initial, follow, should_separate):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    raw = initial + follow
    expected = initial + 'その工夫のお話も、今回の穏やかな気持ちも、Emlisには伝わりました。' if should_separate else raw

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    result = run(service.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(service.get(user, parent))['current_observation'] == result['current_observation']
    saved = run(service.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if should_separate else None)
    assert len(calls) == 1


_PIANO_REQUEST_MEMO = ('昔は、ピアノの練習を聞かれるのが苦手でした。'
                      '今日は、自分から妹に一曲だけ聞いてほしいと頼めて嬉しかったです。')
_PIANO_REQUEST_RECEPTION = ('以前はピアノの練習を聞かれるのが苦手だったんですね。'
                           '今日は妹さんに自分から一曲だけ聞いてほしいと頼めたことが、嬉しかったんですね。')
_WHOLE_DAY_FROM_RECYCLING = '帰宅してから資源ごみをまとめるという、普段の生活も丁寧に過ごされた一日だったようです。'


@pytest.mark.parametrize('tier,memo,action,initial,follow,repaired', [
    ('free', _PIANO_REQUEST_MEMO, '帰宅してから資源ごみをまとめました。', _PIANO_REQUEST_RECEPTION,
     _WHOLE_DAY_FROM_RECYCLING, '帰宅してから資源ごみをまとめたんですね。'),
    ('free', '練習で間違えても、今日は自分からもう一度弾きたいと言えて嬉しかったです。', '夕食のあと洗濯物をたたみました。',
     '今日は自分からもう一度弾きたいと言えて嬉しかったんですね。',
     '\n\n夕食のあと洗濯物をたたむという、普段の生活も丁寧に過ごされた一日だったようですね。',
     '\n\n夕食のあと洗濯物をたたんだんですね。'),
    ('free', _PIANO_REQUEST_MEMO + '普段の生活も丁寧に過ごせた一日でした。',
     '帰宅してから資源ごみをまとめました。', _PIANO_REQUEST_RECEPTION, _WHOLE_DAY_FROM_RECYCLING, None),
    ('free', _PIANO_REQUEST_MEMO, '帰宅してから新聞をまとめました。',
     _PIANO_REQUEST_RECEPTION, _WHOLE_DAY_FROM_RECYCLING, None),
    ('free', _PIANO_REQUEST_MEMO, '帰宅してから資源ごみをまとめました。', _PIANO_REQUEST_RECEPTION,
     '「' + _WHOLE_DAY_FROM_RECYCLING + '」という言葉も残っていたんですね。', None),
    ('plus', _PIANO_REQUEST_MEMO, '帰宅してから資源ごみをまとめました。',
     _PIANO_REQUEST_RECEPTION, _WHOLE_DAY_FROM_RECYCLING, None),
], ids=['actual-recycling', 'laundry', 'authored-reflection', 'different-action', 'quoted-reply', 'plus'])
def test_initial_free_reception_keeps_separate_action_at_its_written_scope(
        natural_case, qdb, tier, memo, action, initial, follow, repaired):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1', [
        parent, memo, action, ['喜び'], json.dumps([dict(type='喜び', strength='medium')])])
    raw = initial + follow
    expected = initial + (repaired if repaired is not None else follow)

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    result = run(service.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(service.get(user, parent))['current_observation'] == result['current_observation']
    saved = run(service.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if repaired is not None else None)
    assert len(calls) == 1


_BIRD_TICKET_INSIGHT = '前から、切符に描かれた鳥の絵が好きだったんだと今日ふと気づきました。'
_BIRD_TICKET_RECEPTION = 'ふと気づいた「切符の鳥の絵」が、あなたにとって前から好きだったものだったんですね。'
_BIRD_TICKET_TIMED_RECEPTION = '切符に描かれた鳥の絵が前から好きだったと、今日ふと気づいたんですね。'
_BIRD_TICKET_ACTION = '帰りに封筒を一枚買いました。'
_BIRD_TICKET_ACTION_CAUSE = 'その気持ちから、帰りに封筒を一枚買ったという行動も、とても自然で素敵に感じます。'
_BIRD_TICKET_FOLLOW = 'Emlis も、あなたがそんな小さな発見や、その後の行動を大切に思っているのを感じて、一緒に喜んでいました。'
_PICTURE_BOOK_INSIGHT = '前から、古い絵本に描かれた猫の絵が好きだったんだと今日ふと気づきました。'
_PICTURE_BOOK_ACTION = '帰りにクリップを一箱買いました。'
_PICTURE_BOOK_OPENING = 'ふと気づいた「昔の絵本に描かれた猫の絵が好きだった」ということ'
_PICTURE_BOOK_TIMED_RECEPTION = '古い絵本に描かれた猫の絵が前から好きだったと、今日ふと気づいたことが、Emlisにも伝わりました。'
_PICTURE_BOOK_CAUSE = 'その気づきから、帰りにクリップを一箱買われたのですね。'
_PICTURE_BOOK_USE = '新しいクリップで、その好きな猫の絵を大切に飾ったり、新しい思い出を綴ったりできるかもしれません。'
_LIGHTHOUSE_INSIGHT = '前から、古い地図に描かれた灯台の絵が好きだったんだと今日ふと気づきました。'
_LIGHTHOUSE_ACTION = '帰りに便箋を一冊買いました。'
_LIGHTHOUSE_OPENING = 'ふと気づいた「古い地図に描かれた灯台の絵」が好きだったという気持ち、Emlis もとても温かく感じました。'
_LIGHTHOUSE_TIMED = '古い地図に描かれた灯台の絵が前から好きだったと、今日ふと気づいたと聞いて、Emlisもとても温かく感じました。'
_STATIONERY_RECEPTION = '帰りに便箋を一冊買ったんですね。'
_LIGHTHOUSE_FUTURE = '灯台の絵が描かれた新しい地図や便箋が、あなたの日常にどんな新しい景色をもたらしてくれるか、楽しみにしています。'


@pytest.mark.parametrize(('memo', 'action', 'opening', 'continuation', 'closing', 'expected_action'), [
    ('昔の写真を見て、庭の朝顔が前から好きだったと気づきました。', '休憩中に温かい麦茶を飲みました。',
     '庭の朝顔が前から好きだったことに気づいたんですね。',
     'それで、休憩中に温かい麦茶を飲んだんですね。', '写真の話を聞かせてくださり、ありがとうございます。',
     '休憩中に温かい麦茶を飲んだんですね。'),
    (_BIRD_TICKET_INSIGHT, 'その気持ちから、' + _BIRD_TICKET_ACTION, _BIRD_TICKET_RECEPTION,
     '\n' + _BIRD_TICKET_ACTION_CAUSE, '', None),
    (_BIRD_TICKET_INSIGHT + '切符を保存したくなったので封筒を買うことにしました。',
     _BIRD_TICKET_ACTION, _BIRD_TICKET_RECEPTION, '\n' + _BIRD_TICKET_ACTION_CAUSE, '', None),
    (_BIRD_TICKET_INSIGHT, _BIRD_TICKET_ACTION.replace('一枚', '二枚'), _BIRD_TICKET_RECEPTION,
     '\n' + _BIRD_TICKET_ACTION_CAUSE, '', None),
    (_BIRD_TICKET_INSIGHT, _BIRD_TICKET_ACTION, _BIRD_TICKET_RECEPTION,
     '\n帰りに封筒を一枚買ったんですね。', '', None),
    (_BIRD_TICKET_INSIGHT, _BIRD_TICKET_ACTION, _BIRD_TICKET_RECEPTION,
     '\n「' + _BIRD_TICKET_ACTION_CAUSE + '」という話も聞いたんですね。', '', None),
], ids=['other-scene', 'authored-action-cause', 'authored-memo-cause', 'different-action',
        'independent-action', 'quoted-cause'])
def test_free_initial_reply_preserves_independent_action_without_inventing_a_cause(
        natural_case, qdb, monkeypatch, memo, action, opening, continuation, closing, expected_action):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1", [
        parent, memo, action, ['喜び'], json.dumps([dict(type='喜び', strength='weak')], ensure_ascii=False)])
    raw = opening + continuation + closing
    expected_opening = _BIRD_TICKET_TIMED_RECEPTION if memo == _BIRD_TICKET_INSIGHT else opening
    expected = expected_opening + (expected_action or continuation) + closing
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    generated = run(owner.start(user, parent))
    assert generated['state'] == 'COMPLETED' and generated['issued_count'] == 0
    assert generated['current_observation']['text'] == expected
    reread = run(owner.get(user, parent))
    assert reread['revision'] == generated['revision']
    assert reread['current_observation'] == generated['current_observation']
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(calls) == 1


@pytest.mark.parametrize('variant', [
    'recorded-9b', 'other-scene', 'linked', 'separate', 'additional-follow', 'grade-alone', 'authored-grade',
])
def test_free_observation_keeps_authored_feeling_at_its_written_scene(
        natural_case, qdb, monkeypatch, variant):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    memo = '古い写真の余白に祖母の字を見つけて、思っていたより寂しくなった。'
    action = '帰宅してから靴のひもを替えた'
    opening = '古い写真の余白に祖母の字を見つけ、思っていたより寂しくなったとのこと、Emlis もその重みを感じます。'
    misplaced = 'という、そんな日常の小さな動きの中で、その寂しさが湧き上がってきたんですね。'
    grade = '中程度の強さの悲しみを抱えながら、その瞬間を過ごされたのですね。'
    emotion = '悲しみ'
    if variant == 'other-scene':
        memo = '古いノートに友人の書き込みを見つけて、予想より嬉しくなった。'
        action = '休憩中に袋のひもを結んだ'
        opening = '古いノートに友人の書き込みを見つけ、予想より嬉しくなったと聞いて、Emlisも嬉しいです。'
        misplaced = 'という、そんな休憩のひとときの中で、その嬉しさがこみ上げてきたんですね。'
        grade = '中程度の強度の喜びを抱えながら、その時を過ごされたのですね。'
        emotion = '喜び'
    elif variant == 'linked':
        memo += 'その写真を思い出したので、靴のひもを替えた。'
        grade = ''
    elif variant == 'separate':
        misplaced = 'んですね。'
        grade = ''
    elif variant == 'additional-follow':
        grade = 'そのときの寂しさも、Emlisは大切に受け止めています。'
    elif variant == 'grade-alone':
        misplaced = 'んですね。'
        grade = '中程度の強さの悲しみを抱えながら、書いてくださったことも、Emlisは受け止めています。'
    elif variant == 'authored-grade':
        memo += '中程度の強さの悲しみを抱えていました。'
        misplaced = 'んですね。'
    raw = opening + action + misplaced + grade
    if variant in {'linked', 'separate', 'authored-grade'}:
        expected = raw
    elif variant == 'grade-alone':
        expected = raw.replace('中程度の強さの', '')
    elif variant == 'additional-follow':
        expected = opening + grade
    else:
        expected = opening

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1", [
        parent, memo, action + '。', [emotion], json.dumps([dict(type=emotion, strength='medium')])])
    requests = []

    def mock_transport(request):
        requests.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(mock_transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    generated = run(owner.start(user, parent))
    assert generated['state'] == 'COMPLETED' and generated['issued_count'] == 0
    assert generated['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == generated['current_observation']
    assert len(requests) == 1


@pytest.mark.parametrize(('memo', 'action', 'emotion', 'raw', 'expected'), [
    (_PICTURE_BOOK_INSIGHT, _PICTURE_BOOK_ACTION, '喜び',
     _PICTURE_BOOK_OPENING + '、とても温かい気持ちですね。' + _PICTURE_BOOK_CAUSE + _PICTURE_BOOK_USE,
     _PICTURE_BOOK_TIMED_RECEPTION + '帰りにクリップを一箱買ったんですね。'),
    (_PICTURE_BOOK_INSIGHT, _PICTURE_BOOK_ACTION, '喜び',
     _PICTURE_BOOK_OPENING + 'が、Emlisにも伝わりました。帰りにクリップを一箱買ったんですね。',
     _PICTURE_BOOK_TIMED_RECEPTION + '帰りにクリップを一箱買ったんですね。'),
    (_PICTURE_BOOK_INSIGHT + 'その絵に気づいて、とても温かい気持ちになりました。',
     'その気づきから、' + _PICTURE_BOOK_ACTION + 'クリップで猫の絵を飾りたいです。', '喜び',
     _PICTURE_BOOK_OPENING + '、とても温かい気持ちですね。' + _PICTURE_BOOK_CAUSE + _PICTURE_BOOK_USE, None),
    (_PICTURE_BOOK_INSIGHT, _PICTURE_BOOK_ACTION + '買ったクリップで猫の絵を飾りたいです。', '喜び',
     _PICTURE_BOOK_OPENING + 'が、Emlisにも伝わりました。帰りにクリップを一箱買ったんですね。'
     + _PICTURE_BOOK_USE, _PICTURE_BOOK_TIMED_RECEPTION + '帰りにクリップを一箱買ったんですね。'
     + _PICTURE_BOOK_USE),
    ('駅の時計が以前から好きだったと昨日改めて気がつきました。', '切符の控えを整理しました。', '喜び',
     '駅の時計が好きだったことに、改めて気づいたんですね。切符の控えを整理したんですね。',
     '駅の時計が以前から好きだったと、昨日改めて気づいたんですね。切符の控えを整理したんですね。'),
    ('駅の時計が以前から好きだったと昨日改めて気がつきました。', '', '喜び',
     '駅の時計が以前から好きだったことに、昨日改めて気づいたんですね。'
     'その時計のお話を聞かせてもらえて、Emlisもうれしいです。', None),
    (_PICTURE_BOOK_INSIGHT, '', '喜び',
     'ふと気づいた「古い絵本に描かれた犬の絵が好きだった」ということが、Emlisにも伝わりました。', None),
    ('同僚が、昨日、前から駅の時計が好きだったと気づいたそうです。', '', '喜び',
     'ふと気づいた「駅の時計が好きだった」ということが、Emlisにも伝わりました。', None),
    (_PICTURE_BOOK_INSIGHT, '', '喜び', '妹が' + _PICTURE_BOOK_OPENING + 'が、Emlisにも伝わりました。', None),
    (_PICTURE_BOOK_INSIGHT.replace('前から、', ''), '', '喜び',
     _PICTURE_BOOK_OPENING + 'が、Emlisにも伝わりました。', None),
    (_LIGHTHOUSE_INSIGHT, _LIGHTHOUSE_ACTION, '喜び',
     _LIGHTHOUSE_OPENING + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE,
     _LIGHTHOUSE_TIMED + _STATIONERY_RECEPTION),
    ('以前から、古い暦に描かれた白い花の絵が好きだったと昨日改めて気づきました。',
     '昼休みに手帳を一冊買いました。', '喜び',
     '改めて気づいた「古い暦に描かれた白い花の絵」が好きだったという気持ち、Emlisも温かく感じました。'
     '昼休みに手帳を一冊買いましたね。白い花の絵が描かれた新しい暦や手帳が、毎日に何をもたらしてくれるか、楽しみにしています。',
     '古い暦に描かれた白い花の絵が以前から好きだったと、昨日改めて気づいたと聞いて、Emlisも温かく感じました。'
     '昼休みに手帳を一冊買いましたね。'),
    (_LIGHTHOUSE_INSIGHT, _LIGHTHOUSE_ACTION + '便箋に灯台の絵を描きたいです。', '喜び',
     _LIGHTHOUSE_OPENING + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE,
     _LIGHTHOUSE_TIMED + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE),
    (_LIGHTHOUSE_INSIGHT, _LIGHTHOUSE_ACTION.replace('一冊', '二冊'), '喜び',
     _LIGHTHOUSE_OPENING + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE,
     _LIGHTHOUSE_TIMED + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE),
    (_LIGHTHOUSE_INSIGHT, _LIGHTHOUSE_ACTION, '喜び',
     _LIGHTHOUSE_OPENING + _STATIONERY_RECEPTION + '「' + _LIGHTHOUSE_FUTURE + '」',
     _LIGHTHOUSE_TIMED + _STATIONERY_RECEPTION + '「' + _LIGHTHOUSE_FUTURE + '」'),
    (_LIGHTHOUSE_INSIGHT, _LIGHTHOUSE_ACTION, '喜び',
     _LIGHTHOUSE_OPENING.replace('ふと気づいた', '今日ふと気づいた').replace('が好きだった', 'が前から好きだった')
     + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE,
     _LIGHTHOUSE_OPENING.replace('ふと気づいた', '今日ふと気づいた').replace('が好きだった', 'が前から好きだった')
     + _STATIONERY_RECEPTION),
    (_LIGHTHOUSE_INSIGHT, _LIGHTHOUSE_ACTION, '喜び',
     _LIGHTHOUSE_OPENING.replace('灯台', '展望台') + _STATIONERY_RECEPTION + _LIGHTHOUSE_FUTURE, None),
    (_BIRD_TICKET_INSIGHT, _BIRD_TICKET_ACTION, '喜び',
     _BIRD_TICKET_RECEPTION + 'そのことに気づいて、嬉しくなりました。\n'
     + _BIRD_TICKET_ACTION_CAUSE + '\n' + _BIRD_TICKET_FOLLOW,
     _BIRD_TICKET_TIMED_RECEPTION
     + '\n帰りに封筒を一枚買ったんですね。\nこの気づきを聞かせてもらえて、Emlisもうれしいです。'),
    ('以前から、便箋に描かれた月の絵が好きだったと昨日改めて気づきました。', '', '喜び',
     '改めて気づいた「便箋の月の絵」が、あなたにとって好きだったものだったんですね。'
     '月の絵のお話を聞けて、Emlisもうれしいです。',
     '便箋に描かれた月の絵が以前から好きだったと、昨日改めて気づいたんですね。'
     '月の絵のお話を聞けて、Emlisもうれしいです。'),
    (_BIRD_TICKET_INSIGHT, '', '喜び', _BIRD_TICKET_RECEPTION.replace('鳥', '花'), None),
    (_BIRD_TICKET_INSIGHT, '', '喜び',
     _BIRD_TICKET_RECEPTION.replace('ふと気づいた', '今日ふと気づいた'), None),
    ('お店が静かだと気がついた。', '', '喜び',
     '静かなお店だったと気がついたんですね。このことに気がついたことで、少しうれしくなったんですね。'
     'お店のお話を聞かせてもらえて、Emlisもうれしいです。',
     '静かなお店だったと気がついたんですね。お店のお話を聞かせてもらえて、Emlisもうれしいです。'),
    ('図書館が近いと改めて気づきました。', '図書館の近さを大事に思っています。', '喜び',
     '図書館が近いと改めて気づいたんですね。それに気づいて、嬉しくなったんですね。'
     'Emlisは、あなたが図書館の近さを大事に思っていると感じて、うれしいです。',
     '図書館が近いと改めて気づいたんですね。'
     'Emlisは、あなたが図書館の近さを大事に思っていると感じて、うれしいです。'),
    ('図書館が近いと気づきました。そのことが嬉しかったです。', '', '喜び',
     '図書館が近いと気づいたんですね。そのことに気づいて、嬉しくなりました。'
     'Emlisも、あなたが図書館の近さを大切に思っているのを感じて、一緒に喜んでいました。',
     '図書館が近いと気づいたんですね。そのことに気づいて、嬉しくなりました。'
     'この気づきを聞かせてもらえて、Emlisもうれしいです。'),
    ('前より風が強いと気づいた。', '', '喜び',
     '前より風が強いと気づいたんですね。Emlisもその話を聞けて、うれしいです。', None),
    ('同僚から「風が強いと気づいた」と聞きました。', '', '喜び',
     '同僚のお話だったんですね。そのことに気づいて、嬉しくなりました。', None),
    ('何度も直した図が見やすいと気づきました。', '', '喜び',
     '図が見やすくなったと気づいたんですね。「そのことに気づいて、嬉しくなりました。」という表現もありますね。', None),
    ('駅の前に本屋さんができたと気づきました。', '近くに本屋さんができて、よかったです。', '喜び',
     '駅の前に本屋さんができたと気づいたんですね。そのことに気づいて、嬉しくなりました。', None),
], ids=['live-picture-book', 'prior-fixed-body', 'authored-warmth-cause-and-use', 'authored-use',
        'another-time-and-topic', 'already-grounded-dates', 'different-object', 'reported-preference',
        'different-knower', 'no-earlier-period', 'live-lighthouse', 'different-drawn-object-and-purchase',
        'authored-purchase-purpose', 'different-written-quantity', 'quoted-future', 'already-timed-future', 'different-drawing',
        'live-ticket', 'another-depicted-topic', 'different-depicted-topic', 'already-dated-depicted-topic',
        'new-scene-no-action', 'authored-value', 'authored-joy', 'emlis-own-joy',
        'reported-realization', 'quoted-generation', 'authored-positive-reaction'])
def test_free_saved_reply_keeps_realization_separate_from_inferred_joy_and_value(
        natural_case, qdb, monkeypatch, memo, action, emotion, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1", [
        parent, memo, action, [emotion], json.dumps([dict(type=emotion, strength='weak')], ensure_ascii=False)])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    generated = run(owner.start(user, parent))
    assert generated['state'] == 'COMPLETED' and generated['issued_count'] == 0
    assert generated['current_observation']['text'] == (expected or raw)
    reread = run(owner.get(user, parent))
    assert reread['revision'] == generated['revision']
    assert reread['current_observation'] == generated['current_observation']
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo and snapshot['original']['memo_action'] == action
    receipt = next(event['payload'] for event in snapshot['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['reply']['text'] == (expected or raw)
    assert receipt.get('provider_reply_text') == (raw if expected is not None else None)
    assert len(calls) == 1


_TRAIN_MEMO = '今朝、遠くの貨物列車の音を聞いて、以前からあの低い響きを聞くと落ち着いていたんだと分かりました。'
_TRAIN_ACTION = '帰りに乾電池を四本買いました。'
_TRAIN_JOINED_FINISH = (
    'その後に、帰りに乾電池を四本買われたことも記録されています。その行動と、列車の音から得た安心感が、'
    '今日を穏やかに彩ったように Emlis は感じます。')
_TRAIN_BEFORE = (
    '今朝、遠くで聞こえてきた貨物列車の低い響きについて、改めて「あの音が落ち着くんだ」と気づかれたんですね。'
    'その平穏な感覚が、弱くても確かに感じ取れていると Emlis は受け止めました。\n\n'
    + _TRAIN_JOINED_FINISH)
_TRAIN_AFTER = (
    '今朝、遠くで聞こえてきた貨物列車の低い響きについて、以前からそれが自分を落ち着かせていたことに気づかれたんですね。'
    'その平穏な気持ち、弱くても確かに感じ取れました。また、帰りに乾電池を四本購入されたことも受け取りました。')
_TRAIN_FLATTENED_STATE = '改めて「あの音が落ち着くんだ」と'
_TRAIN_WRITTEN_STATE = '以前からあの音を聞くと落ち着いていたことに'


@pytest.mark.parametrize('variant', ['baseline', 'candidate', 'other-feeling', 'authored-weak',
                                     'authored-mild', 'quoted', 'medium-selection', 'paid-history'])
def test_initial_free_keeps_weak_selection_out_of_the_saved_reply(variant, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo, action, emotion, strength = _TRAIN_MEMO, _TRAIN_ACTION, '平穏', 'weak'
    tier = 'plus' if variant == 'paid-history' else 'free'
    raw = _TRAIN_BEFORE if variant == 'baseline' else _TRAIN_AFTER
    recent = None
    if variant == 'other-feeling':
        memo, action, emotion = '町内会の展示で、紙の飾りが一つずつ違う形なのがうれしかったです。', '', '喜び'
        raw = '紙の飾りは一つずつ違う形だったんですね。その喜びの気持ち、弱くても確かに感じ取れました。'
    elif variant == 'authored-weak':
        memo += '弱くても確かに残る穏やかさです。'
    elif variant == 'authored-mild':
        memo = memo.replace('落ち着いていた', '少し落ち着いていた')
    elif variant == 'quoted':
        utterance = 'その平穏な気持ち、弱くても確かに感じ取れました。'
        raw = raw.replace(utterance, f'「{utterance}」という言い方もありますね。')
    elif variant == 'medium-selection':
        strength = 'medium'
    elif variant == 'paid-history':
        recent = insert_past(qdb, user, '貨物列車の低い響きで、少し落ち着いた。')
    expected = raw.replace('弱くても', '') if variant in {'baseline', 'candidate', 'other-feeling'} else raw
    if variant == 'quoted':
        # The invented quotation is not a statement by the author.
        expected = ('遠くの貨物列車のあの低い響きを聞くと、以前から落ち着いていたことに、今朝気づいたんですね。'
                    'どんな音なのか、Emlisも聞いてみたくなりました。')
    if variant == 'authored-weak':
        expected = ('遠くの貨物列車のあの低い響きを聞くと、以前から落ち着いていたんですね。'
                    '今朝気づいた、弱くても確かに残る穏やかさがEmlisにも伝わってきました。')
    if variant == 'baseline':
        expected = expected.replace(_TRAIN_FLATTENED_STATE, _TRAIN_WRITTEN_STATE).replace(
            _TRAIN_JOINED_FINISH, '帰りに乾電池を四本買ったんですね。')
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
              [parent, memo, action, [emotion], json.dumps([dict(type=emotion, strength=strength)])])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert receipt['reply']['text'] == expected and len(calls) == 1
    if recent:
        assert [item['input_id'] for item in json.loads(calls[0].material_json)['past_user_records']] == [recent]


@pytest.mark.parametrize('variant', ['same-perception', 'different-object', 'different-day', 'other-knower',
                                     'source-quotation', 'no-earlier-period', 'already-preserved'])
def test_free_recognition_keeps_the_earlier_reaction_in_its_own_time(variant, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '昨日、工房の窓の明かりを見て、前々からその柔らかな光を見るとほっとしていたと気づきました。'
    action = '庭の土をならしました。'
    raw = ('昨日、工房の窓の柔らかな光について、ふと「その明かりでほっとするんだ」と気づいたんですね。'
           '庭の土をならしたんですね。')
    if variant == 'different-object':
        raw = raw.replace('工房の窓', '学校の窓')
    elif variant == 'different-day':
        raw = raw.replace('昨日', '今朝')
    elif variant == 'other-knower':
        raw = raw.replace('昨日、', '昨日、妹が見た')
    elif variant == 'source-quotation':
        memo = '「' + memo + '」と同僚から聞きました。'
    elif variant == 'no-earlier-period':
        memo = memo.replace('前々から', '')
    elif variant == 'already-preserved':
        raw = raw.replace('ふと「その明かりでほっとするんだ」と', '前々からその明かりを見るとほっとしていたことに')
    expected = (raw.replace('ふと「その明かりでほっとするんだ」と',
                            '前々からその明かりを見るとほっとしていたことに') if variant == 'same-perception' else raw)
    if variant in {'different-object', 'different-day', 'other-knower'}:
        # A wrong day, speaker or place must never reach the saved reply.
        expected = ('工房の窓の柔らかな光を見ると、前々からほっとしていたことに、昨日気づいたんですね。'
                    'どんな明かりなのか、Emlisも見てみたくなりました。')
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=array['平穏'],emotion_details=$4 where id=$1",
              [parent, memo, action, json.dumps([dict(type='平穏', strength='medium')])])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(calls) == 1


@pytest.mark.parametrize('variant', ['separate-action', 'authored-connection', 'wrong-action', 'quoted-finish',
                                     'authored-feeling-missing', 'listener-follow', 'different-holder',
                                     'separate-action-with-listener-follow'])
def test_free_observed_reaction_keeps_an_independent_action_out_of_a_daily_feeling(
        variant, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '昨日、工房の窓の明かりを見て、前々からその柔らかな光を見るとほっとしていたと気づきました。'
    action = '玄関の棚を拭きました。'
    leading = '昨日、工房の窓の柔らかな光について、前々からその明かりを見るとほっとしていたことに気づいたんですね。'
    report = '玄関の棚を拭かれたことも記録されています。'
    joint = 'その行動と、窓の明かりから得た安心感が、一日を穏やかにしたようにEmlisは感じます。'
    follow = '窓の明かりを見たときの気持ちを聞けて、Emlisもほっとしました。'
    tail = ''
    if variant == 'authored-connection':
        action += '明かりを見たあとに棚を拭くと、その日は穏やかに過ごせました。'
    elif variant == 'wrong-action':
        report = '玄関を掃かれたことも記録されています。'
    elif variant == 'quoted-finish':
        joint = '「' + joint + '」という言葉を聞いたのですね。'
    elif variant == 'authored-feeling-missing':
        leading = '昨日は工房の窓の柔らかな光を見たのですね。'
    elif variant == 'listener-follow':
        joint = follow
    elif variant == 'separate-action-with-listener-follow':
        tail = '\n\n' + follow
    elif variant == 'different-holder':
        leading = leading.replace('昨日、', '昨日、妹が見た')
    raw = leading + '\n\n' + report + joint + tail
    expected = (leading + '\n\n玄関の棚を拭いたんですね。' + tail
                if variant.startswith('separate-action') else raw)
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=array['平穏'],emotion_details=$4 where id=$1",
              [parent, memo, action, json.dumps([dict(type='平穏', strength='medium')])])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(calls) == 1


@pytest.mark.parametrize(('authored_day', 'concrete_follow', 'action', 'recorded_action', 'spoken_action'), [
    pytest.param(False, False, '帰りに傘を干しました。', '帰りに傘を干した', '帰りに傘を干したんですね。',
                 id='real-9b-replay'),
    pytest.param(True, False, '帰りに傘を干しました。', '帰りに傘を干した', None, id='authored-duration'),
    pytest.param(False, True, '帰りに傘を干しました。', '帰りに傘を干した', None, id='concrete-reception'),
    pytest.param(False, False, '帰りに袋を折りました。', '帰りに袋を折った', '帰りに袋を折ったんですね。',
                 id='another-action'),
    pytest.param(False, False, '妹は帰りに傘を干しました。', '妹は帰りに傘を干した', None, id='another-actor'),
    pytest.param(False, False, '帰りに傘を干そうと思いました。', '帰りに傘を干そうと思った', None, id='authored-intent'),
])
def test_free_calm_selection_does_not_extend_to_the_whole_day(
        authored_day, concrete_follow, action, recorded_action, spoken_action, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '作った染め紙にしわが寄ったけれど、その場では失敗だとは思わなかった。'
    if authored_day:
        memo += 'その日は一日中穏やかに過ごせました。'
    opening = 'しわが寄った染め紙のことですが、その場では失敗だとは思わなかったんですね。'
    echo = 'Emlis も、その「失敗だとは思わなかった」という気持ちを受け取りました。'
    follow = '染め紙のしわをそのときどう受け止めたかまで聞けて、Emlisはうれしいです。'
    action_reply = f'\n\n{recorded_action}ことも、その日の出来事として記録されています。'
    day = '平穏な気持ちで過ごされた一日だったようです。'
    # Exact recorded reply from job-dc7n51ijnfac7386ps40 in the first case.
    raw = opening + (follow if concrete_follow else echo) + action_reply + day
    expected_follow = follow if concrete_follow else ''
    if not (authored_day or concrete_follow):
        expected_follow = 'その場でどう受け止めたかをEmlisに聞かせてくださって、ありがとうございます。'
    expected_action = f'\n\n{spoken_action}' if spoken_action else action_reply
    expected = opening + expected_follow + expected_action + (day if authored_day else '')
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    original = run(owner.store.read(user, input_id=parent))
    assert original['original']['memo'] == memo and original['original']['memo_action'] == action
    receipt = next(event['payload'] for event in original['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == raw
    assert len(calls) == 1


def test_free_calm_duration_repair_does_not_change_a_reported_quote():
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
    )

    current = dict(memo='陶器の縁を見た。', memo_action='帰りに傘を干しました。', emotions=['平穏'])
    request = NaturalReplyInput('source', json.dumps(dict(current=current), ensure_ascii=False))
    reply = NaturalReply('陶器の縁を見たんですね。「平穏な気持ちで過ごされた一日だったようです。」',
                         QWEN_9B_NATURAL_ALIAS, 'source')
    assert preserve_initial_request_and_time(reply, request, free_reception=True) == reply


@pytest.mark.parametrize('authored_calm', [False, True])
def test_free_calm_selection_does_not_add_an_evaluation_of_the_day(
        authored_calm, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '小さな花瓶にすじが入ったけれど、その場では失敗だとは思わなかった。'
    action = '駅前で封筒を買いました。'
    if authored_calm:
        memo += 'その日はずっと穏やかな気持ちでした。'
    observed = ('小さな花瓶にすじが入ったけれど、その場では失敗だとは思わなかった。'
                'その気持ち、Emlis も受け止めました。\n駅前で封筒を買ったことも、その日の出来事として記録されていますね。')
    raw = observed + '\n平穏な気持ちで過ごせたことは、とても良いことだと思います。'
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
              [parent, memo, action, ['平穏'], json.dumps([dict(type='平穏', strength='medium')])])

    async def provider(material):
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    expected = (raw if authored_calm else observed).replace('思わなかった。', '思わなかったのですね。')
    assert saved['current_observation']['text'] == expected
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert run(owner.get(user, parent)) == saved


@pytest.mark.parametrize('variant', [
    'real-9b-replay', 'another-finding', 'authored-order', 'already-grounded',
    'specific-follow', 'action-already-heard', 'another-actor',
])
def test_free_keeps_a_negated_reaction_separate_from_another_action(variant, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    user, parent, _, _ = natural_case
    memo = '洗ったカップの縁に小さな欠けがあった。でも、その場では気にならなかった。'
    action = '玄関で靴をそろえた。'
    follow = 'その平穏な気持ち、Emlis にも伝わってきます。'
    grounded = '洗ったカップの縁に小さな欠けがあったけれど、その場では気にならなかったんですね。'
    # Captured Free reply from job-dc7ncu15efls73e10sm0.
    joined = '玄関で靴をそろえた後、洗ったカップの縁にある小さな欠けにも気にならなかったんですね。'
    action_reply = '\n\n玄関で靴をそろえたんですね。'
    expected_follow = '今回の穏やかな気持ちも、Emlisには伝わりました。'
    if variant == 'another-finding':
        memo = '植木鉢の縁に小さな傷があった。でも、そのときは気にならなかった。'
        action = '机の下で紙袋を折った。'
        grounded = '植木鉢の縁に小さな傷があったけれど、そのときは気にならなかったんですね。'
        joined = '机の下で紙袋を折ったあとで、植木鉢の縁にある小さな傷は気にならなかったんですね。'
        action_reply = '\n\n机の下で紙袋を折ったんですね。'
    elif variant == 'authored-order':
        memo = '玄関で靴をそろえた後、' + memo
    elif variant == 'already-grounded':
        joined = grounded
        follow = 'そのときのお話を聞かせてくださって、ありがとうございます。' + action_reply
    elif variant == 'specific-follow':
        follow = expected_follow = 'そのときのお話を聞かせてくださって、ありがとうございます。'
    elif variant == 'action-already-heard':
        follow = expected_follow = 'そのときのお話を聞かせてくださって、ありがとうございます。' + action_reply
        action_reply = ''
    elif variant == 'another-actor':
        action = '妹が' + action
        joined = '妹が' + joined
        action_reply = ''
    raw = joined + follow
    expected = raw if variant in {'authored-order', 'already-grounded'} else grounded + expected_follow + action_reply
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    calls = []

    def respond(request):
        calls.append(request)
        content = raw + '\n' if variant == 'real-9b-replay' else raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': content}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(respond))
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo and snapshot['original']['memo_action'] == action
    receipt = next(event['payload'] for event in snapshot['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    assert len(calls) == 1


@pytest.mark.parametrize('variant', [
    'real-9b-replay', 'another-wish', 'already-timed', 'different-object',
    'another-action', 'authored-atmosphere', 'quoted-atmosphere',
])
def test_free_keeps_a_current_wish_and_separate_action_grounded(variant, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '久しぶりに紙の地図を開いた。道はすぐ分かったけれど、今は外へ出たいとは思わなかった。'
    action = '庭のほうきを片づけた。'
    opening = ('久しぶりに紙の地図を開いて、道はすぐ分かったけれど、外へ出たいとは感じなかったんですね。'
               'その平穏な気持ち、Emlis にも伝わってきます。')
    characterization = '庭のほうきを片づけたという行動も、静かな日常の一部として受け止めました。'
    raw = opening + characterization
    timed = opening.replace('外へ出たいとは感じなかった', '今は外へ出たいとは思わなかった')
    expected = timed + '庭のほうきを片づけたんですね。'
    if variant == 'another-wish':
        memo = '楽譜を見た。曲は覚えていたけれど、いまは人前で歌いたいとは思わなかった。'
        action = '机を拭いた。'
        raw = '曲は覚えていたけれど、人前で歌いたいとは思わなかったんですね。Emlisにも伝わりました。'
        expected = raw.replace('人前で歌いたい', 'いまは人前で歌いたい')
    elif variant == 'already-timed':
        raw = opening.replace('外へ出たい', '今は、外へ出たい') + '庭のほうきを片づけたんですね。'
        expected = raw
    elif variant == 'different-object':
        raw = opening.replace('外へ出たい', '買い物に行きたい') + '庭のほうきを片づけたんですね。'
        expected = raw
    elif variant == 'another-action':
        memo = '昼休みに図書室で本を受け取った。以前は人がいると緊張したけれど、今日は緊張しなかった。'
        action = '玄関で折りたたみ傘を乾かしました。'
        opening = '昼休みに図書室で本を受け取って、今日は緊張しなかったんですね。'
        raw = opening + '玄関で折りたたみ傘を乾かしたことも、穏やかな暮らしのひとこまとして受け止めました。'
        expected = opening + '玄関で折りたたみ傘を乾かしたんですね。'
    elif variant == 'authored-atmosphere':
        memo += '庭のほうきを片づけるのは、静かな日常の一部だと思う。'
        expected = timed + characterization
    elif variant == 'quoted-atmosphere':
        raw = opening + '「' + characterization + '」'
        expected = timed + '「' + characterization + '」'
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    assert len(calls) == 1


@pytest.mark.parametrize('variant', ['real-9b-replay', 'written-intensity', 'written-time', 'written-emotion', 'quoted'])
def test_free_keeps_the_library_reaction_and_separate_action_at_their_written_scope(
        variant, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '昼休みに図書室で本を受け取った。以前は人がいると緊張したけれど、今日は緊張しなかった。'
    action = '玄関で折りたたみ傘を乾かした。'
    opening = ('昼休みに図書室で本を受け取ったこと、そして以前は人がいると緊張していたけれど'
               '今日は緊張しなかったという感覚、Emlis はとても温かく受け止めました。')
    intensity = 'その「平穏」な気持ち、中程度の強さで穏やかに広がっているように感じます。'
    timing = '玄関で折りたたみ傘を乾かすという小さな行動も、その静かな時間の一部として自然に感じられます。'
    shared = '人がいる場所でも心穏やかに過ごせたその瞬間、Emlis も一緒に安堵と喜びを感じています。'
    raw = '\n'.join((opening, intensity, timing, shared))
    expected = opening + '\n玄関で折りたたみ傘を乾かしたんですね。'
    if variant == 'written-intensity':
        memo += '気持ちが中程度の強さで穏やかに広がった。'
        expected = raw = opening + '\n' + intensity
    elif variant == 'written-time':
        action += '折りたたみ傘を乾かしたときも、図書室と同じ穏やかさがあった。'
        expected = raw = opening + '\n' + timing
    elif variant == 'written-emotion':
        memo += '人がいても緊張しなかったのが嬉しかった。'
        expected = raw = opening + '\n' + shared
    elif variant == 'quoted':
        expected = raw = opening + '\n『' + intensity + '』'
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])

    async def provider(material):
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert run(owner.get(user, parent)) == saved
    assert saved['current_observation']['text'] == expected
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)


_WIND_CHIME_MEMO = '今朝、作業室のそばの風鈴の音を聞いて、以前からあの短い音を聞くとほっとしていたんだと分かりました。'
_WIND_CHIME_ACTION = '昼休みに小さな工具箱を拭きました。'
_WIND_CHIME_OPENING = (
    '今朝の作業室のそばで聞こえた風鈴の音、その短い音を聞いて「ほっとしていたんだ」と気づかれたこと、'
    'とても温かい気持ちに包まれますね。')
_WIND_CHIME_JOINED_ACTION = (
    '昼休みに小さな工具箱を拭くという、静かで丁寧な行動も、その平穏な感覚とよく似合っていました。')
_UNSTATED_CALM_DAY = 'そんな穏やかな一日を過ごされたことを、Emlis は心から嬉しく思います。'
_WIND_CHIME_GROUNDED_OPENING = (
    '今朝、作業室のそばの風鈴の音を聞いて、以前からその短い音を聞くとほっとしていたことに気づかれたんですね。')
_WIND_CHIME_AUTHORED_LINK = (
    '風鈴の音でほっとしながら、昼休みに小さな工具箱を丁寧に拭いたんですね。')


@pytest.mark.parametrize(('memo', 'action', 'raw', 'expected'), [
    (_WIND_CHIME_MEMO, _WIND_CHIME_ACTION, _WIND_CHIME_OPENING + _WIND_CHIME_JOINED_ACTION + _UNSTATED_CALM_DAY,
     _WIND_CHIME_GROUNDED_OPENING + 'その風鈴の音がまたふと耳に届くといいなと、Emlisは思いました。'
     '\n\n昼休みに小さな工具箱を拭きましたね。'),
    ('昨日、玄関の近くのランプの光を見て、前からその淡い光を見ると安心していたと分かりました。',
     '夕食後に布巾を洗いました。',
     '昨日の玄関の近くで見えたランプの光、その淡い光を見て「安心していたんだ」と分かったこと、'
     'あたたかい気持ちに包まれますね。夕食後に布巾を洗うという、丁寧なひと手間も、その穏やかな気持ちと重なっていました。',
     '昨日、玄関の近くのランプの光を見て、前からその淡い光を見ると安心していたことが分かったんですね。'
     '夕食後に布巾を洗いましたね。'),
    ('昨日、玄関の近くのランプの光を見て、前からその淡い光を見ると安心していたと分かりました。',
     '夕食後に布巾を洗いました。',
     '昨日の玄関の近くで見えたランプの光、その淡い光を見て「安心していたんだ」と分かったこと、'
     'あたたかい気持ちに包まれますね。夕食後に布巾を洗うという、丁寧なひと手間も、その穏やかな気持ちと重なっていました。'
     + _UNSTATED_CALM_DAY,
     '昨日、玄関の近くのランプの光を見て、前からその淡い光を見ると安心していたことが分かったんですね。'
     'そのランプの光がまたふと目に留まるといいなと、Emlisは思いました。\n\n夕食後に布巾を洗いましたね。'),
    (_WIND_CHIME_MEMO + 'その日は一日中穏やかに過ごせました。', _WIND_CHIME_ACTION,
     _WIND_CHIME_GROUNDED_OPENING + _UNSTATED_CALM_DAY, None),
    (_WIND_CHIME_MEMO, _WIND_CHIME_ACTION,
     _WIND_CHIME_OPENING + _WIND_CHIME_JOINED_ACTION + _UNSTATED_CALM_DAY
     + 'その短い音のお話を聞かせていただけて、Emlisも嬉しいです。',
     _WIND_CHIME_GROUNDED_OPENING + '昼休みに小さな工具箱を拭きましたね。'
     'その短い音のお話を聞かせていただけて、Emlisも嬉しいです。'),
    (_WIND_CHIME_MEMO, '温かい気持ちで' + _WIND_CHIME_ACTION,
     _WIND_CHIME_GROUNDED_OPENING + '温かい気持ちで昼休みに小さな工具箱を拭いたんですね。', None),
    (_WIND_CHIME_MEMO, '風鈴の音でほっとしながら、昼休みに小さな工具箱を丁寧に拭きました。',
     _WIND_CHIME_OPENING + _WIND_CHIME_AUTHORED_LINK,
     _WIND_CHIME_GROUNDED_OPENING + _WIND_CHIME_AUTHORED_LINK),
    (_WIND_CHIME_MEMO, _WIND_CHIME_ACTION,
     _WIND_CHIME_OPENING.replace('作業室', '音楽室') + _WIND_CHIME_JOINED_ACTION, None),
    (_WIND_CHIME_MEMO, _WIND_CHIME_ACTION.replace('工具箱', '戸棚'),
     _WIND_CHIME_OPENING + _WIND_CHIME_JOINED_ACTION,
     _WIND_CHIME_GROUNDED_OPENING + _WIND_CHIME_JOINED_ACTION),
    (_WIND_CHIME_MEMO, _WIND_CHIME_ACTION,
     _WIND_CHIME_OPENING + '「' + _WIND_CHIME_JOINED_ACTION + _UNSTATED_CALM_DAY + '」',
     _WIND_CHIME_GROUNDED_OPENING + '「' + _WIND_CHIME_JOINED_ACTION + _UNSTATED_CALM_DAY + '」'),
    (_WIND_CHIME_MEMO, _WIND_CHIME_ACTION,
     _WIND_CHIME_OPENING + _WIND_CHIME_JOINED_ACTION + 'その短い音のお話を聞かせていただけて、Emlisも嬉しいです。',
     _WIND_CHIME_GROUNDED_OPENING + '昼休みに小さな工具箱を拭きましたね。'
     'その短い音のお話を聞かせていただけて、Emlisも嬉しいです。'),
], ids=['live-wind-chime', 'light-and-independent-action', 'light-with-inferred-day', 'authored-day',
        'already-listens', 'authored-warmth', 'authored-action-link',
        'different-place', 'different-action', 'quoted-evaluation', 'distinct-listener-follow'])
def test_free_recognition_preserves_a_specific_reaction_without_extending_it_to_the_day(
        memo, action, raw, expected, natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=array['平穏'],emotion_details=$4 where id=$1",
              [parent, memo, action, json.dumps([dict(type='平穏', strength='medium')])])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == (expected or raw)
    assert run(owner.get(user, parent)) == saved
    receipt = next(event['payload'] for event in run(owner.store.read(user, input_id=parent))['events']
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if expected else None)
    assert len(calls) == 1


@pytest.mark.parametrize('variant', ['live-flowerpot', 'heard-bell', 'authored-link', 'quoted-source',
                                     'other-object', 'listener-follow', 'named'])
def test_free_reply_receives_the_later_realization_without_appraising_a_separate_action(
        natural_case, qdb, monkeypatch, variant):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    obj, state, day, when_seen, condition = '路地の植木鉢', 'ほっとしていた', '今朝', '見て', '見る'
    action = '昼休みに領収書を封筒に入れた'
    follow = 'その植木鉢がまたふと目に留まるといいなと、Emlisは思いました。'
    name = None
    if variant == 'heard-bell':
        obj, state, day, when_seen, condition = '境内の鐘の音', '安心していた', '昨日', '聞いて', '聞く'
        action = '帰りに乾電池を四本買った'
        follow = 'その鐘の音がまたふと耳に届くといいなと、Emlisは思いました。'
    elif variant == 'listener-follow':
        follow = 'その植木鉢を見たときのお話を聞かせていただけて、Emlisもうれしいです。'
    elif variant == 'named':
        name = '家奈'

    memo = f'{obj}を{condition}と、前から{state}ことに{day}気づいた。'
    call = f'{name}さん、' if name else ''
    raw = (f'{call}{obj}を{when_seen}、前から{state}ことに{day}気づいたというその感覚、とても心地よいですね。\n'
           f'また、{action}という行動も、静かに丁寧に物事を片付けていく姿が伝わってきます。\n'
           'そんな穏やかな一日の始まりを、Emlis は一緒に感じています。')
    expected = (f'{call}{obj}を{condition}と前から{state}ことに、{day}気づいたんですね。'
                f'{follow}\n\n{action}んですね。')
    if variant == 'authored-link':
        linked = '植木鉢を見てほっとしたので、' + action
        raw = raw.replace(action, linked)
        action = linked
        expected = raw
    elif variant == 'quoted-source':
        memo = '「' + memo + '」と妹が言いました。'
        expected = '妹さんが今朝気づいたのは、路地の植木鉢を見ると前からほっとしていたことなんですね。'
    elif variant == 'other-object':
        raw = raw.replace('植木鉢', '街灯')
        expected = '今朝気づかれたのは、路地の植木鉢を見ると前からほっとしていたことなんですね。'
    elif variant == 'listener-follow':
        raw += '\n' + follow

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action=$3,category=array['生活'],"
              "emotions=array['平穏'],emotion_details=$4 where id=$1",
              [parent, memo, action + '。', json.dumps([dict(type='平穏', strength='medium')])])

    async def provider(material):
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid', display_name=name)
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    stored = run(owner.store.read(user, input_id=parent))
    receipt, = [row['payload'] for row in stored['events'] if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)


@pytest.mark.parametrize('memo,action,detail,raw,expected_initial', [
    ('練習で使う譜面の角に、青い付せんを貼りました。', '', 'strong',
     '譜面の角に青い付せんを貼る、そんな小さな練習の準備まで、強い喜びを感じていらっしゃるんですね。'
     'Emlis も、その青い付せんが練習のスタートを告げるような、とても温かい気持ちにさせてもらいました。',
     '練習で使う譜面の角に、青い付せんを貼ったんですね。今回伝えてくださった喜びも、受け取りました。'),
    ('', '手芸教室の机に、色ごとの糸を並べました。', 'medium',
     '机に色ごとの糸を並べる、そんなひと手間にも、喜びを感じていたんですね。'
     'Emlisも、机に色が広がっていく様子を聞けてうれしいです。',
     '手芸教室の机に、色ごとの糸を並べたんですね。今回伝えてくださった喜びも、受け取りました。'),
    ('台に早苗の札を並べました。受け取る人の名前を書けたのがうれしかったです。', '', 'strong',
     '台に早苗の札を並べる、そんなひと手間にも、強い喜びを感じていらっしゃるんですね。'
     'Emlisにも、お話を聞けた喜びがあります。', None),
    ('係の方に「譜面の角に青い付せんを貼りました」と教えてもらいました。', '', 'strong',
     '譜面の角に青い付せんを貼る、そんな小さな準備まで、強い喜びを感じていらっしゃるんですね。'
     'Emlisにも、お話を聞けた喜びがあります。', None),
    ('台に用紙を並べました。', '', 'strong',
     '棚に記念の写真を並べる、そんなひと手間にも、強い喜びを感じていらっしゃるんですね。'
     'Emlisにも、お話を聞けた喜びがあります。', None),
    ('私が展示台に赤い札を並べました。', '', 'medium',
     '展示台に赤い札を並べる、そんなひと手間にも、喜びを感じていたんですね。'
     'Emlisにも、お話を聞けた喜びがあります。', None),
], ids=['actual-sheet-music', 'action-field', 'authored-joy', 'quoted-action', 'unmatched-action', 'speaker-perspective'])
def test_initial_joy_uses_the_written_action_without_assigning_it_a_selected_feeling(
        natural_case, qdb, memo, action, detail, raw, expected_initial):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1', [
        parent, memo, action, ['喜び'], json.dumps([dict(type='喜び', strength=detail)])])
    original_follow = raw[raw.index('。') + 1:]
    expected = expected_initial + original_follow if expected_initial else raw

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    earlier = str(uuid4())

    async def chart(owner, _, *, current_record, history_start_utc, source_id=None):
        assert owner == user and current_record['id'] == parent
        assert source_id in (None, earlier)
        return {'version': 'emlis.kokoro.comparison.v1', 'revision': 'a' * 64,
                'source_id': earlier, 'same_day': True, 'previous': {'喜び': 'medium'}, 'current': {'喜び': detail}}

    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    if detail == 'strong':
        service.kokoro_comparison_source = chart
    result = run(service.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    chart_tail = '\n\n同じ日の前の記録にも喜びがあり、今回はそのときより強く記録していましたね。' if detail == 'strong' else ''
    assert result['current_observation']['text'] == expected + chart_tail
    assert run(service.get(user, parent))['current_observation'] == result['current_observation']
    saved = run(service.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if expected_initial else None)
    assert len(calls) == 1 and 'kokoro' not in calls[0].material_json


def test_initial_reply_does_not_rewrite_quoted_assignment_or_an_explicit_past_assignment():
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
    )

    current = dict(memo='新しい方に案内表を頼まれた。', memo_action='', emotion_details=[])
    raw = '「新しい方に案内表を任された」と聞きました。'
    reply = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, 'source')
    assert preserve_initial_request_and_time(
        reply, NaturalReplyInput('source', json.dumps(dict(current=current), ensure_ascii=False))) == reply
    old = dict(memo='新しい方に案内表を任された。', memo_action='')
    raw = '前に新しい方に案内表を任されたこともありましたね。'
    reply = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, 'source')
    material = dict(current=current, past_user_records=[dict(original=old)])
    assert preserve_initial_request_and_time(
        reply, NaturalReplyInput('source', json.dumps(material, ensure_ascii=False))) == reply


@pytest.mark.parametrize(('memo', 'raw', 'expected'), [
    ('先輩が電話で「この案も読んでみる」と言っただけなのに、採用された気がして一瞬喜んだ。後からまだ何も決まっていないと気づいた。',
     '先輩の「この案も読んでみる」という言葉に、一瞬だけ「採用された」という期待で喜ばれたんですね。'
     'でも、その直後にはまだ何も決まっていないという現実がわかり、不安も湧いてきたのですね。',
     '先輩の「この案も読んでみる」という言葉に、一瞬だけ「採用された」という期待で喜ばれたんですね。'
     'でも、後からまだ何も決まっていないという現実がわかり、不安も湧いてきたのですね。'),
    ('カレンダーを閉じた。あとで時間割がまだ届いていないと分かった。',
     '時間割を待っていたんですね。すぐに時間割がまだ届いていないことに気づいたのですね。',
     '時間割を待っていたんですね。あとで時間割がまだ届いていないことに気づいたのですね。'),
    ('カレンダーを閉じた。すぐに時間割がまだ届いていないと分かった。',
     'すぐに時間割がまだ届いていないことに気づいたのですね。', None),
    ('カレンダーを閉じた。あとで時間割がまだ届いていないと分かった。',
     '「すぐに時間割がまだ届いていないことに気づいた」と聞いたのですね。', None),
    ('カレンダーを閉じた。あとで時間割がまだ届いていないと分かった。',
     '直後に予定がまだ変更されていないことに気づいたのですね。', None),
])
def test_initial_reply_preserves_a_written_later_realization(memo, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time

    material = {'current': {'memo': memo, 'memo_action': '', 'emotion_details': []}}
    request = NaturalReplyInput('source', json.dumps(material, ensure_ascii=False))
    reply = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(reply, request).text == (expected or raw)


@pytest.mark.parametrize('variant', ['earlier', 'also_current', 'no_history', 'future', 'corrected', 'reported', 'distinct'])
def test_initial_reply_places_relief_in_its_own_record(variant):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time

    present = '工夫した手順を使ってもらえたことが嬉しかった。'
    earlier = {'recorded_at': '2026-11-15T08:20:00+00:00',
               'original': {'memo': '仕上げられたので、納期に間に合ってほっとした。'}}
    history = [earlier]
    if variant == 'also_current':
        present += '納期に間に合ってほっとした。'
    elif variant == 'no_history':
        history = []
    elif variant == 'future':
        earlier['recorded_at'] = '2026-11-28T08:20:00+00:00'
    elif variant == 'corrected':
        earlier['interpretation_corrections'] = [{'explanation': '当時の気持ちを訂正した。'}]
    elif variant == 'reported':
        earlier['original']['memo'] = '「仕上げられたので、納期に間に合ってほっとした。」と聞いた。'
    lead = '工夫した手順を使ってもらえたと聞いて、嬉しかったですね。\n'
    misplaced = '「納期に間に合った」という安心感があったことも、この記録には確かに感じられます。'
    if variant == 'distinct':
        misplaced = '以前の記録では、納期に間に合ってほっとしたんですね。'
    raw = NaturalReply(lead + misplaced, QWEN_9B_NATURAL_ALIAS, 'source')
    request = NaturalReplyInput('source', json.dumps({
        'current': {'memo': present, 'created_at': '2026-11-25T08:20:00+00:00'}, 'past_user_records': history,
    }, ensure_ascii=False))
    expected = lead + '以前の記録では、納期に間に合ってほっとしたんですね。' if variant == 'earlier' else raw.text
    assert preserve_initial_request_and_time(raw, request).text == expected


@pytest.mark.parametrize('tier', ['plus', 'free'])
def test_initial_joy_keeps_report_and_own_appraisal_distinct(natural_case, qdb, monkeypatch, tier):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = ('返却棚の青い札の置き場所を、次の当番が探さずに済んだと由衣さんが教えてくれた。'
            '今回は自分が決めた置き方が役に立ったことが嬉しかった。')
    action = '返却棚の青い札を同じ位置に移した。'
    earlier = '返却棚の青い札を今日中に戻せたので、閉館に間に合ってほっとした。'
    prior = insert_past(qdb, user, earlier, days=10)
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query("update public.emotions set memo=$2,memo_action=$3,category=array['生活'],"
        "emotions=array['喜び'],emotion_details=$4 where id=$1",
        [parent, memo, action, json.dumps([dict(type='喜び', strength='medium')])])
    assert 'code' not in qdb.query("update public.emotions set category=array['生活'],memo_action=$2 where id=$1",
        [prior, '返却棚に青い札を戻した。由衣さんには、戻した場所だけ伝えた。'])
    # This Plus draft is the recorded response for P01 in ordinary_cmee_evidence.json.
    first = '由衣さんから、あなたが決めた青い札の置き方が次の当番の役に立ったと教えてもらえて、嬉しかったですね。'
    raw = first
    if tier == 'plus':
        raw += ('\n返却棚の整理で「閉館に間に合った」という安心感があったことも、この記録には確かに感じられます。'
                '\nその積み重ねが、あなたが「自分でできる範囲を決めてから返事ができると、手伝いたい」という気持ちにつながっているのかもしれません。'
                '\nEmlis も、あなたが自分のペースでコツコツと準備を進め、それが周囲に良い影響を与えていることを知って、とても嬉しいです。')
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert run(owner.get(user, parent)) == saved and len(calls) == 1
    material = json.loads(calls[0].material_json)
    assert [row['input_id'] for row in material['past_user_records']] == ([prior] if tier == 'plus' else [])
    history = '前の記録では、閉館に間に合ってほっとしたんですね。\n\n' if tier == 'plus' else ''
    lead = '今回は、' if tier == 'plus' else ''
    expected = (history + lead + '返却棚の青い札の置き場所を、次の当番が探さずに済んだと、由衣さんが教えてくれたんですね。'
                'ご自身が決めた置き方が役に立ったことがうれしかったと聞いて、Emlisもうれしいです。')
    assert saved['current_observation']['text'] == expected


@pytest.mark.parametrize('variant', ['another_topic', 'confirmed_report', 'different_speaker', 'quoted'])
def test_reported_joy_repairs_only_the_authored_appraisals(variant):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time

    report = '受付の古い名札と新しい名札をすぐ分けられた'
    appraisal = '考えた並べ方が役に立った'
    raw = f'麻衣さんから、あなたが{appraisal}と教えてもらえて、嬉しかったですね。'
    if variant == 'confirmed_report':
        report = f'あなたが{appraisal}'
    elif variant == 'different_speaker':
        raw = raw.replace('麻衣さん', '友美さん')
    elif variant == 'quoted':
        raw = f'「{raw}」と聞いたんですね。'
    memo = f'{report}と麻衣さんが教えてくれた。自分で{appraisal}ことがうれしかった。'
    material = NaturalReplyInput('source', json.dumps({'current': {'memo': memo}}, ensure_ascii=False))
    candidate = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)
    expected = (f'{report}と、麻衣さんが教えてくれたんですね。'
                f'ご自身で{appraisal}ことがうれしかったと聞いて、Emlisもうれしいです。') if variant == 'another_topic' else raw
    assert preserve_initial_request_and_time(candidate, material).text == expected


@pytest.mark.parametrize('variant', ['selection', 'authored_cause', 'not_selected', 'separate'])
def test_initial_reply_keeps_calm_separate_from_a_qualified_choice(variant):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time

    memo = '原稿を頼まれた。自分で範囲を選べるよう先に聞いてくれたのが嬉しかった。'
    action = '時間は少なかったが、一面だけを直すと伝えて引き受けた。'
    emotions = ['平穏', '喜び']
    if variant == 'authored_cause':
        action += '自分で範囲を決められたので安心した。'
    elif variant == 'not_selected':
        emotions = ['喜び']
    joy = '範囲を聞いてもらえて、弱々しいけれど確かに喜びを感じていましたね。'
    history = '\n\n以前も自分で範囲を選びたいと書いていましたね。'
    claim = '\n\nEmlis には、範囲を選べたことが、平穏な気持ちを生み出しているように見えます。'
    if variant == 'separate':
        claim = '\n\nあわせて選ばれた穏やかな気持ちも、Emlisには伝わりました。'
    raw = NaturalReply(joy + history + claim, QWEN_9B_NATURAL_ALIAS, 'source')
    request = NaturalReplyInput('source', json.dumps({'current': {
        'memo': memo, 'memo_action': action, 'emotions': emotions,
        'emotion_details': [{'type': '喜び', 'strength': 'weak'}],
    }}, ensure_ascii=False))
    expected = joy.replace('弱々しいけれど確かに', '') + history if variant == 'selection' else raw.text
    assert preserve_initial_request_and_time(raw, request).text == expected


@pytest.mark.parametrize('memo,action,emotions,history,raw', [
    ('書斎の時計を見た瞬間に不安を感じた。', '', ['不安'], [],
     '書斎の時計を見たその瞬間に不安を感じたんですね。'),
    ('書斎の時計を見た。', 'その時に不安を感じた。', ['不安'], [],
     '書斎の時計を見たその瞬間に不安を感じたんですね。'),
    ('書斎の時計を見た。', '', ['不安', '平穏'], [],
     '書斎の時計を見たその瞬間に不安と平穏があったのですね。'),
    ('書斎の時計を見た。', '', ['不安'], [],
     '書斎の時計を見たんですね。あわせて書いてくださった不安も受け止めています。'),
    ('書斎の時計を見た。', '', ['不安'], [],
     '書斎の時計を見たその瞬間に不安を感じたかまでは分かりません。'),
    ('書斎の時計を見た。', '', ['不安'], [],
     '「書斎の時計を見たその瞬間に不安を感じた」と覚えたわけではありません。'),
    ('書斎の時計を見た。', '', ['不安'], [{'original': {'memo': '書斎の時計を見た。'}}],
     '書斎の時計を見たその瞬間に不安を感じたと、前に話してくれましたね。'),
    ('あなたを見た。', '', ['不安'], [], 'あなたを見たその瞬間に不安を感じたのですね。'),
    ('病状を見た。', '', ['不安'], [], '病状を見たその瞬間に不安を感じたのですね。'),
    ('私の時計を見た。', '', ['不安'], [], '私の時計を見たその瞬間に不安を感じたのですね。'),
])
def test_bare_action_repair_leaves_other_source_and_reply_shapes_unchanged(memo, action, emotions, history, raw):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
    )

    current = {'memo': memo, 'memo_action': action, 'emotions': emotions, 'emotion_details': []}
    material = {'current': current, 'past_user_records': history}
    request = NaturalReplyInput('source', json.dumps(material, ensure_ascii=False))
    reply = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    assert preserve_initial_request_and_time(reply, request) == reply


def test_bare_action_reception_reads_strong_distress_from_the_selection_only():
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
    )

    current = {'memo': '窓を開けた。', 'memo_action': '', 'emotions': ['悲しみ'],
               'emotion_details': [{'type': '悲しみ', 'strength': 'strong'}]}
    request = NaturalReplyInput('source', json.dumps({'current': current}, ensure_ascii=False))
    reply = NaturalReply('窓を開けたその瞬間に悲しみが生まれたのですね。', QWEN_9B_NATURAL_ALIAS, 'source')
    assert preserve_initial_request_and_time(reply, request).text == (
        '窓を開けたんですね。あわせて伝えてくださった強い悲しみも、Emlisは大切に受け止めています。')


@pytest.mark.parametrize('upgrade', (False, True))
def test_initial_free_context_uses_owned_read_and_rechecks_tier_on_commit(natural_case, qdb, monkeypatch, upgrade):
    user, parent, service, calls = natural_case
    service = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    requests = []

    async def observe_rpc(name, payload, **kwargs):
        requests.append(name)
        result = await qdb.rpc(name, payload, **kwargs)
        if upgrade and requests == ['emlis_thread_read']:
            qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
        return result

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', observe_rpc)
    if upgrade:
        with pytest.raises(ThreadStoreError, match='thread_conflict'):
            run(service.start(user, parent))
        assert requests[:2] == ['emlis_thread_read', 'emlis_thread_commit']
        assert run(service.store.read(user, input_id=parent))['thread'] is None
        assert calls == []
    else:
        saved = run(service.start(user, parent))
        assert saved['current_observation']['text'] == BODY
        assert requests[0] == 'emlis_thread_read' and 'emlis_thread_related_context' not in requests
        assert len(calls) == 1


@pytest.mark.parametrize('mode', ('free', 'paid', 'downgraded'))
def test_free_saved_reply_does_not_depend_on_a_related_context_lookup(natural_case, qdb, monkeypatch, mode):
    user, parent, service, calls = natural_case
    if mode != 'free':
        qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
        past = insert_past(qdb, user, '昨日も会議の資料を読み直した。')
    saved = run(service.start(user, parent))
    assert saved['current_observation']['text'] == BODY
    snapshot = run(service.store.read(user, input_id=parent))
    guards = snapshot['thread']['data']['context_guards']
    assert [guard[0] for guard in guards] == ([] if mode == 'free' else [past])
    if mode == 'downgraded':
        qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])

    lookups = []

    async def context_unavailable(name, payload, **kwargs):
        lookups.append(name)
        if name == 'emlis_thread_history_read':
            return httpx.Response(404, json={'code': 'PGRST202'})
        if name == 'emlis_thread_related_context':
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', context_unavailable)
    if mode == 'free':
        assert run(service.get(user, parent)) == saved
        assert lookups == ['emlis_thread_history_read', 'emlis_thread_read']
        with pytest.raises(ThreadStoreError) as unauthorized:
            run(service.get(str(uuid4()), parent))
        assert unauthorized.value.status == 404
        assert lookups == ['emlis_thread_history_read', 'emlis_thread_read'] * 2
    else:
        with pytest.raises(ThreadStoreError) as unavailable:
            run(service.get(user, parent))
        assert unavailable.value.status == 503
        assert lookups == ['emlis_thread_history_read', 'emlis_thread_read', 'emlis_thread_related_context']
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', qdb.rpc)
    reread = run(service.get(user, parent))
    if mode == 'downgraded':
        assert reread['current_observation'] is None and reread['body_state'] == 'CONTEXT_CHANGED'
        assert not any(event['kind'] == 'OBSERVATION' for event in reread['timeline'])
    else:
        assert reread == saved
    assert len(calls) == 1


def test_paid_recipient_voice_reuses_the_writer_and_saves_only_the_repaired_address(natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import RECIPIENT_VOICE_VERSION

    user, parent, _, _ = natural_case
    past = str(uuid4())
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, 'plus'])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
        [past, user, '会議の資料を読み直した。担当が決まり、少しほっとした。',
         json.dumps([dict(type='平穏', strength='medium')])])
    observation = '会議の資料をもう一度読んで、終わったときに安心できたのですね。'
    reception = 'Emlisにも、安心された様子が伝わりました。'
    intended = f'{observation}\n\nみなさん、{reception}'
    calls = []
    profile_gets = []

    def infer(request):
        messages = json.loads(request.content)['messages']
        calls.append(messages)
        instructions, source = messages
        assert '冒頭や文頭で「Emlis、」と相手を呼ぶ形にしません' in instructions['content']
        assert '別々の記録にあった気持ちや場面を' in instructions['content']
        assert 'みなさん' not in instructions['content'] + source['content']
        records = json.loads(source['content'])['records']
        assert [record['scope'] for record in records] == ['CURRENT_INPUT', 'PAST_RECORD']
        assert '担当が決まり' in source['content']
        return httpx.Response(200, json={'model': 'synthetic-9b', 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
             'content': f'Emlis、{observation}\n\nあなた、{reception}'}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model='synthetic-9b', api_key='synthetic-only', transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, provider, 'paid', display_name='みな', profile_gets=profile_gets)
    service.natural_questions_enabled = False
    dto = run(service.start(user, parent))
    assert dto['current_observation']['text'] == intended
    assert profile_gets == [('/rest/v1/profiles', {'select': 'display_name', 'id': f'eq.{user}', 'limit': '1'})]
    snapshot = run(service.store.read(user, input_id=parent))
    receipt, = [e['payload'] for e in snapshot['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == intended and receipt['recipient_voice_version'] == RECIPIENT_VOICE_VERSION
    assert receipt['recipient_display_name_call'] == 'みなさん'
    assert dto['current_observation']['recipient_display_name_call'] == 'みなさん'
    import api_emlis_thread as api
    from fastapi import FastAPI
    from test_emlis_saved_reply_access import install_saved_reply_access
    install_saved_reply_access(qdb)

    async def me(authorization):
        return user

    monkeypatch.setattr(api, '_require_user_id', me)
    monkeypatch.setattr(api, 'read_enabled', lambda: True)
    app = FastAPI()
    api.register_emlis_thread_routes(app, service=service)

    async def fetch():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='https://test') as client:
            return await client.get('/emlis/threads/by-input/' + parent)

    qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
    response = run(fetch())
    assert response.status_code == 200 and 'no-store' in response.headers['cache-control']
    assert response.json()['current_observation'] == dto['current_observation']
    assert 'saved_reply_access' not in response.json() and len(profile_gets) == 1
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    saved, = [e for e in snapshot['events'] if e['kind'] == 'OBSERVATION']
    assert saved['id'] == dto['current_observation']['event_id']
    assert saved['payload']['text'] == saved['payload']['artifact']['text'] == intended
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE)
    assert run(restarted.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize('topic,tier,style', [
    ('help', 'free', 'archived'), ('speaking', 'free', 'mock'),
    ('help', 'free', 'already-received'), ('help', 'free', 'other-action'),
    ('help', 'plus', 'archived'),
])
def test_free_self_understanding_prioritizes_the_written_condition_over_the_note(
        natural_case, qdb, monkeypatch, topic, tier, style):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    # F05 is the fictional standard-route 9B receipt in ordinary_cmee_evidence.json.
    if topic == 'help':
        activity = '手伝い'
        conditional = '自分でできる範囲を決めてから返事ができると'
        wish = '手伝いたい'
        setting, note = '家で', 'ノート'
    else:
        activity = '人前で話すこと'
        conditional = '先に話す時間を自分で決められると'
        wish = '話したい'
        setting, note = '帰宅して', '手帳'
    negative = f'{activity}そのものが嫌なのではない'
    memo = f'私は{negative}。{conditional}、{wish}と思うことがある。'
    action = f'{setting}、そのことを{note}に一行書いた。'
    raw = (f'あなたが{setting}{note}に一行書いたことは、Emlis にも伝わりました。'
           f'「{negative}」ということ、そして「{conditional}、{wish}と思うことがある」という'
           'あなたの考えを、そのまま受け取っています。')
    expected = (f'{conditional}、{wish}と思うこともあるんですね。'
                f'{activity}そのものが嫌というわけではないことも、Emlisには伝わりました。')
    if style == 'already-received':
        raw = '先にできる範囲を自分で決められると、手伝いたい気持ちも出てくるんですね。'
        expected = raw
    if style == 'other-action':
        action = '家で、洗い物を片付けた。'
        expected = raw
    if tier != 'free':
        expected = raw
    user, parent, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query("update public.emotions set memo=$2,memo_action=$3,emotions=array['自己理解'],"
              'emotion_details=$4 where id=$1',
              [parent, memo, action, json.dumps([dict(type='自己理解', strength='medium')])])
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    saved = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(calls) == 1


@pytest.mark.parametrize(('scenario', 'tier', 'legacy'), [
    ('concern', 'free', False), ('joy', 'free', False), ('concern', 'free', True), ('joy', 'plus', False),
])
def test_ordinary_free_reception_prompt_has_a_saved_voice_version(natural_case, qdb, monkeypatch, scenario, tier, legacy):
    from cocolon_meaning_experience_engine.natural_reply import (
        CURRENT_RECEPTION_VOICE_VERSION, QWEN_9B_NATURAL_ALIAS, RECIPIENT_VOICE_VERSION,
    )

    if scenario == 'concern':
        memo = '駅で傘を貸してくれた人に、お礼を言う前に電車が来た。言えなかったことが帰り道も気にかかった。'
        action = ''
        reply = 'お礼を伝えたかったお気持ちが、帰り道にも残っていたのですね。Emlisにも、その方を気にかけていたことが伝わりました。'
    else:
        memo = '植え替えた鉢を見たら、昨日より葉が開いていました。それが嬉しかったです。'
        action = '受け皿にたまった水は捨てました。'
        reply = '植え替えた鉢の葉が昨日より開いていたんですね。その変化が嬉しかったと聞いて、Emlisも嬉しいです。'
    user, parent, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    sent = []
    improved = tier == 'free' and not legacy

    def transport(request):
        messages = json.loads(request.content)['messages']
        sent.append(messages)
        system, source = messages
        assert ('本人が今回大事にしている一点に沿って' in system['content']) is improved
        if improved:
            for guidance in ('話を聞いたEmlisから本人に言葉を返', '語尾は丁寧な話し言葉',
                             '別の行動は、この気持ちや受け止めを伝えるのに必要な場合', '感覚、本人の理由'):
                assert guidance in system['content']
        assert not any(word in system['content'] for word in ('傘', '電車', '受け皿', '植え替えた鉢'))
        assert memo in source['content'] and (not action or action in source['content'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': reply}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    rolled_back = False

    async def rpc(name, payload, **kwargs):
        nonlocal rolled_back
        if not rolled_back and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', ())):
            rolled_back = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    with monkeypatch.context() as old_application:
        if legacy:
            old_application.setattr(owner, 'paid_question_policy', False)
        pending = run(owner.start(user, parent))
    assert pending['can_retry'] and len(sent) == 1
    saved = run(owner.store.read(user, input_id=parent))
    receipt, = [e['payload'] for e in saved['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['recipient_voice_version'] == (CURRENT_RECEPTION_VOICE_VERSION if improved else RECIPIENT_VOICE_VERSION)
    if tier == 'free':
        assert 'writer_context_version' not in receipt
    assert receipt['writer_messages_sha256'] == sha256(json.dumps(sent[0],
        ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    result = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-reception-voice',
        operation_id=pending['operation_id']))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == reply
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    assert len(sent) == 1


def test_prechange_receipt_retries_with_original_prompt_and_reader_keeps_a_correctable_suffix(natural_case, qdb, monkeypatch):
    import cocolon_meaning_experience_engine.natural_reply as natural_reply

    user, parent, service, calls = natural_case
    before = f'Emlis、{BODY}'

    async def old_source(material):
        assert material.recipient_voice_version is None
        calls.append(material)
        return NaturalReply(before, 'synthetic-old-reply', material.source_prefix_ref)

    service.natural_reply_source = old_source
    failed = False

    async def rpc(name, payload, **kwargs):
        nonlocal failed
        if not failed and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', [])):
            failed = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    with monkeypatch.context() as prechange:
        prechange.setattr(natural_reply, 'RECIPIENT_VOICE_VERSION', None)
        pending = run(service.start(user, parent))
    assert pending['can_retry']
    reopened = run(service.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-legacy-reply', operation_id=pending['operation_id']))
    original = run(service.store.read(user, input_id=parent))
    receipt, = [e['payload'] for e in original['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert 'recipient_voice_version' not in receipt and receipt['reply']['text'] == before
    saved, = [e for e in original['events'] if e['kind'] == 'OBSERVATION']
    assert saved['payload']['text'] == saved['payload']['artifact']['text'] == before
    assert reopened['current_observation'] == {'event_id': saved['id'], 'text': BODY}
    assert run(service.get(user, parent))['current_observation'] == reopened['current_observation']
    corrected = run(service.correct_interpretation(user, reopened['thread_id'], target_event_id=saved['id'],
        target_text=BODY, explanation='違います。', expected_revision=reopened['revision'],
        idempotency_key='correct-legacy-reply'))
    assert corrected['correction_saved'] and corrected['correction_target']['text'] == BODY
    assert len(calls) == 1


def test_recipient_address_preserves_the_record_writers_quoted_words_and_emlis_first_person():
    from emlis_ai_user_address_service import repair_emlis_reply_address

    quote = '「Emlis、聞いてほしいと書いた。」'
    spoken = '話してくださったことを、Emlisは大切に受け取ります。Emlisも、言葉にしてくださったことが嬉しいです。'
    assert repair_emlis_reply_address(f'{quote}\n\nEmlis、{spoken}') == f'{quote}\n\n{spoken}'
    assert repair_emlis_reply_address(quote) == quote
    assert repair_emlis_reply_address(f'Emlisさん、{spoken}') == spoken
    spoken = 'あなたが伝えてくれたことは、Emlisには大切な話です。'
    for opening in ('あなた', 'みな', 'みなさん'):
        assert repair_emlis_reply_address(f'{opening}、{spoken}', recipient_call='みなさん') == f'みなさん、{spoken}'
    assert repair_emlis_reply_address(f'あなた、{spoken}') == spoken
    assert repair_emlis_reply_address(f'あなた、{spoken}', recipient_call='Emlisさん') == spoken


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_free_reply_reopens_with_its_saved_identity_after_upgrade(natural_case, qdb, tier):
    user, parent, service, calls = natural_case
    before = run(service.start(user, parent))
    assert before['current_observation']['text'] == BODY
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])

    after = run(service.get(user, parent))
    assert after['state'] == 'COMPLETED' and after['body_state'] == 'FINAL'
    assert after['current_observation'] == before['current_observation'] and not after['can_correct']
    assert after['saved_original_piece_available'] is True
    saved, = [event for event in after['timeline'] if event['kind'] == 'OBSERVATION']
    assert saved['event_id'] == before['current_observation']['event_id']
    assert saved['text'] == BODY and saved['is_current']
    assert len(calls) == 1


def _piece_adapter(user, service, monkeypatch):
    import piece_v2_source_adapter as piece
    async def verified(_authorization):
        return user
    monkeypatch.setattr(piece, '_require_user_id', verified)
    return piece.PieceSavedSourceAdapter(store=service.store)


@pytest.mark.parametrize('started,finished,history_count', [
    ('free', 'plus', 0), ('free', 'premium', 0), ('premium', 'plus', 1), ('premium', 'free', 6),
    ('premium', 'plus', 6), ('plus', 'free', 1), ('plus', 'free', 0), ('plus', 'premium', 3),
])
def test_plan_change_rechecks_reply_sources_and_keeps_piece_original_only(
        natural_case, qdb, monkeypatch, started, finished, history_count):
    from test_emlis_saved_reply_access import install_saved_reply_access
    install_saved_reply_access(qdb)
    from piece_v2_preview_service import _project_handoff_source, _source_ref_from_lineage

    user, parent, service, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, started])
    history = [insert_past(qdb, user, f'会議の資料を読み直した。過去の記録{i}') for i in range(history_count)]
    before = run(service.start(user, parent))
    adapter = _piece_adapter(user, service, monkeypatch)
    old_ref = run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert old_ref['emlis_observation_result_identity'] == before['current_observation']['event_id']
    assert len(run(service.store.read(user, input_id=parent))['thread']['data']['context_guards']) == history_count

    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, finished])
    after = run(service.get(user, parent))
    assert after['current_observation'] == before['current_observation']
    assert after['revision'] == before['revision'] and after['timeline'] == before['timeline']
    assert after['saved_original_piece_available'] is True and not after['can_correct']
    assert not after['can_retry'] and not after['can_continue']
    assert run(service.get(user, parent)) == after

    handoff = run(adapter.resolve_original_handoff('Bearer synthetic', parent))
    lineage = handoff.lineage_payload()
    ref = run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert ref == _source_ref_from_lineage(lineage) and set(ref) == set(old_ref)
    assert ref['emlis_observation_result_identity'].startswith('saved-original:') and ref != old_ref
    assert lineage['source_kind'] == 'saved_original' and lineage['access_tier'] == finished
    assert lineage['semantic_source_roles'] == ['original_input'] and '過去の記録' not in json.dumps(lineage, ensure_ascii=False)
    assert _project_handoff_source(handoff).original_text == after['original']['memo']
    if history:
        qdb.query("update public.emotions set memo='編集済み' where id=$1", [history[0]])
        assert run(service.get(user, parent))['current_observation'] is None
        # An edited prior dependency cannot be exposed, and never became Piece material.
        assert run(adapter.resolve_original_source_ref('Bearer synthetic', parent)) == ref
    qdb.query("update public.emotions set memo='編集済み' where id=$1", [parent])
    with pytest.raises(ValueError, match='PIECE_CONFLICT'):
        run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert len(calls) == 1


@pytest.mark.parametrize('tier,days', [('free', 1), ('plus', 200), ('premium', 4000)])
def test_piece_uses_original_after_natural_final_with_saved_context(natural_case, qdb, monkeypatch, tier, days):
    from piece_v2_source_adapter import project_saved_original_source
    user, parent, service, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    past = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-($3||' days')::interval) at time zone 'UTC',$4,'',array['仕事'],array['平穏'],$5)",
        [past, user, str(days), '会議の資料を読み直した。', json.dumps([dict(type='平穏', strength='medium')])])
    dto = run(service.start(user, parent))
    adapter = _piece_adapter(user, service, monkeypatch)
    handoff = run(adapter.resolve_original_handoff('Bearer synthetic', parent))
    ref = run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert ref['emlis_observation_result_identity'] == dto['current_observation']['event_id']
    assert ref['emlis_observation_stage'] == 'normal_observation'
    assert len(ref) == 7 and ref['supplemental_answer_identity'] is None
    source = project_saved_original_source(handoff.original, source_stage='normal_observation')
    assert BODY not in repr(source) and BODY not in handoff._lineage_json.decode()
    assert source.original_text == handoff.original.original_payload()['memo']
    saved = run(service.store.read(user, input_id=parent))
    assert saved['thread']['current_meaning_event_id'] is None
    assert saved['thread']['data']['analysis_state'] == 'NOT_GENERATED'
    guards = saved['thread']['data']['context_guards']
    assert bool(guards) == (tier != 'free')
    if guards:
        # A new unrelated/coinciding record never substitutes the saved cohort.
        qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 hour') at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
            [str(uuid4()), user, '会議の資料を読み直した。', json.dumps([dict(type='平穏', strength='medium')])])
        assert run(adapter.resolve_original_handoff('Bearer synthetic', parent)) == handoff
        qdb.query("update public.emotions set memo='編集済み' where id=$1", [past])
        with pytest.raises(ValueError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert len(calls) == 1


@pytest.mark.parametrize('corruption', ['receipt', 'start', 'finish', 'artifact', 'context', 'active', 'meaning'])
def test_piece_rejects_incomplete_or_mismatched_natural_control(natural_case, monkeypatch, corruption):
    import copy
    user, parent, service, _ = natural_case
    run(service.start(user, parent))
    value = run(service.store.read(user, input_id=parent))
    value = copy.deepcopy(value)
    t = value['thread']
    obs = next(e for e in value['events'] if e['kind'] == 'OBSERVATION')
    if corruption == 'receipt':
        next(e for e in value['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')['payload']['reply']['text'] = 'different'
    elif corruption == 'start':
        value['events'] = [e for e in value['events'] if e['payload'].get('stage') != 'NATURAL_REPLY_CALL_STARTED']
    elif corruption == 'finish':
        value['events'][-1]['attempt_id'] = str(uuid4())
    elif corruption == 'artifact':
        obs['payload']['artifact']['schema_version'] = 'invalid'
    elif corruption == 'context':
        obs['payload']['context_ref'] = 'different-context'
    elif corruption == 'active':
        t['active_attempt_id'] = str(uuid4())
    else:
        t['current_meaning_event_id'] = str(uuid4())
    class ReadOnly:
        async def read(self, *_args, **_kwargs): return copy.deepcopy(value)
        async def related_context(self, *_args, **_kwargs): return {'history': [], 'feedback': []}
    adapter = _piece_adapter(user, service, monkeypatch)
    adapter._store = ReadOnly()
    with pytest.raises(ValueError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        run(adapter.resolve_original_handoff('Bearer synthetic', parent))


def test_parallel_initial_starts_admit_one_provider_call(natural_case):
    user, parent, service, calls = natural_case

    async def both():
        await asyncio.gather(service.start(user, parent), service.start(user, parent))
        return await service.get(user, parent)
    result = run(both())
    assert result["current_observation"]["text"] == BODY
    assert len(calls) == 1
    snapshot = run(service.store.read(user, input_id=parent))
    assert sum(e["kind"] == "OBSERVATION" for e in snapshot["events"]) == 1


@pytest.mark.parametrize("committed", [True, False], ids=["saved", "unsaved"])
def test_unknown_initial_admission_ack_requires_saved_attempt(natural_case, monkeypatch, qdb, committed):
    from emlis_ai_reply_service import render_emlis_ai_reply
    import emlis_thread_factory

    user, parent, service, calls = natural_case
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, None)
    monkeypatch.setattr(emlis_thread_factory, "application_thread_service", lambda: owner)
    initial_writes = 0
    lease = str(uuid4())

    async def rpc(name, payload, **kwargs):
        nonlocal initial_writes
        # This fixture predates the cloud queue. Assert the worker owns
        # every write before forwarding to its underlying thread function.
        assert name != "emlis_thread_commit"
        if name == "emlis_cloud_commit":
            payload = dict(payload)
            assert payload.pop("p_lease_token") == lease
            name = "emlis_thread_commit"
        if name == "emlis_thread_commit" and payload["p_expected_revision"] == 0:
            initial_writes += 1
            if committed:
                await qdb.rpc(name, payload, **kwargs)
            raise httpx.ReadTimeout("initial write result unknown")
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)

    async def submit_and_read():
        for queued in (None, False, True):
            pending = await render_emlis_ai_reply(user_id=user, subscription_tier="free",
                                                   current_input={"id": parent}, initial_queued=queued)
            expected = "thread_reply_pending" if queued else "thread_body_unavailable"
            assert pending.meta["rejection_reasons"] == [expected]
            assert (user, parent) not in emlis_thread_factory._initial_tasks
            assert initial_writes == 0 and not calls
        if committed:
            await owner.run_initial_job(user, parent, lease_token=lease)
        else:
            with pytest.raises(ThreadStoreError) as exc:
                await owner.run_initial_job(user, parent, lease_token=lease)
            assert exc.value.code == "save_result_unknown"
        return await owner.get(user, parent)

    dto = run(submit_and_read())
    assert initial_writes == 1
    if committed:
        assert dto["state"] == "COMPLETED" and dto["current_observation"]["text"] == BODY
        assert run(owner.get(user, parent))["current_observation"] == dto["current_observation"]
        assert len(calls) == 1
    else:
        assert dto["state"] == "NOT_CREATED" and not calls


def test_unknown_receipt_ack_reads_and_saves_same_reply_without_new_call(natural_case, monkeypatch, qdb):
    user, parent, service, calls = natural_case
    lost = False

    async def rpc(name, payload, **kwargs):
        nonlocal lost
        result = await qdb.rpc(name, payload, **kwargs)
        if not lost and any(e["payload"].get("stage") == "NATURAL_REPLY_RECEIVED" for e in payload.get("p_events", [])):
            lost = True
            raise httpx.ReadTimeout("must not enter public output")
        return result
    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    result = run(service.start(user, parent))
    assert result["current_observation"]["text"] == BODY and len(calls) == 1
    assert run(service.get(user, parent))["current_observation"] == result["current_observation"]


def test_rolled_back_body_save_reuses_durable_receipt_on_explicit_retry(natural_case, monkeypatch, qdb):
    user, parent, service, calls = natural_case
    failed = False

    async def rpc(name, payload, **kwargs):
        nonlocal failed
        if not failed and any(e["kind"] == "OBSERVATION" for e in payload.get("p_events", [])):
            failed = True
            return httpx.Response(503, json={"code": "57P03"})
        return await qdb.rpc(name, payload, **kwargs)
    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    failed_dto = run(service.start(user, parent))
    assert failed_dto["can_retry"] and failed_dto["current_observation"] is None
    result = run(service.action(user, failed_dto["thread_id"], action="retry_response",
        expected_revision=failed_dto["revision"], idempotency_key="save-received-reply",
        operation_id=failed_dto["operation_id"]))
    assert result["current_observation"]["text"] == BODY
    assert len(calls) == 1
    # The valid receipt belongs to the first attempt; Piece binds the retried
    # observation to its own successful finish without reacquiring the model.
    adapter = _piece_adapter(user, service, monkeypatch)
    ref = run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert ref['emlis_observation_result_identity'] == result['current_observation']['event_id']


def test_provider_failure_keeps_input_and_does_not_offer_regeneration(natural_case):
    user, parent, service, calls = natural_case

    async def fail(material):
        calls.append(material)
        raise httpx.ReadTimeout("private provider error")
    service.natural_reply_source = fail
    result = run(service.start(user, parent))
    assert result["state"] == "RESPONSE_FAILED" and not result["can_retry"]
    assert result["current_observation"] is None
    assert run(service.store.read(user, input_id=parent))["original"]["id"] == parent
    assert run(service.start(user, parent))["state"] == "RESPONSE_FAILED"
    assert len(calls) == 1
    assert "private provider error" not in json.dumps(result)


def test_cancelled_request_is_not_restarted_by_get_or_start(natural_case):
    user, parent, service, calls = natural_case

    async def scenario():
        started = asyncio.Event()

        async def blocked(material):
            calls.append(material)
            started.set()
            await asyncio.Future()
        service.natural_reply_source = blocked
        task = asyncio.create_task(service.start(user, parent))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        dto = await service.get(user, parent)
        assert dto["state"] == "RESPONSE_FAILED" and not dto["can_retry"]
        await service.start(user, parent)
    run(scenario())
    assert len(calls) == 1


@pytest.mark.parametrize("field,value", [
    ("memo", "訂正した記録"),
    ("category", ["仕事", "学習"]),
    ("emotion_details", json.dumps([dict(type="平穏", strength="strong")])),
])
def test_source_edit_before_save_rejects_old_reply(natural_case, qdb, field, value):
    user, parent, service, calls = natural_case
    original = service.natural_reply_source

    async def edited(material):
        result = await original(material)
        qdb.query(f"update public.emotions set {field}=$2 where id=$1", [parent, value])
        return result
    service.natural_reply_source = edited
    with pytest.raises(ThreadStoreError):
        run(service.start(user, parent))
    assert qdb.query("select count(*) as n from public.emlis_thread_events where kind='OBSERVATION' and thread_id in (select id from public.emlis_input_threads where original_emotion_id=$1)", [parent])["rows"][0]["n"] == 0
    assert len(calls) == 1


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_complete_current_and_owned_history_input_fields_reach_recipient_source(natural_case, qdb, tier):
    user, parent, service, calls = natural_case
    categories = ["人生", "価値観", "学習", "健康", "恋愛", "人間関係", "趣味", "仕事", "生活"]
    details = [dict(type="喜び", strength="weak"), dict(type="不安", strength="strong"),
               dict(type="平穏", strength="medium"), dict(type="悲しみ", strength="strong"),
               dict(type="怒り", strength="weak")]
    memo = "会議に向けて、不安もあるけれど少し楽しみだ。"
    action = "会議の資料を読み直した。"
    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    qdb.query("update public.emotions set memo=$2,memo_action=$3,category=$4,emotions=$5,emotion_details=$6 where id=$1",
        [parent, memo, action, categories, [d["type"] for d in details], json.dumps(details, ensure_ascii=False)])
    past = str(uuid4())
    past_categories = ["学習", "仕事"]
    past_details = [dict(type="不安", strength="weak"), dict(type="平穏", strength="strong")]
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,$4,$5,$6,$7)",
        [past, user, "会議の前には迷っていた。", action, past_categories,
         [d["type"] for d in past_details], json.dumps(past_details, ensure_ascii=False)])

    saved = run(service.start(user, parent))
    material = json.loads(calls[0].material_json)
    current = material["current"]
    assert current["memo"] == memo and current["memo_action"] == action
    assert current["category"] == categories
    assert current["emotion_details"] == details
    assert current["emotions"] == [d["type"] for d in details]
    history = material["past_user_records"]
    assert [record["input_id"] for record in history] == ([] if tier == "free" else [past])
    if history:
        assert history[0]["original"]["category"] == past_categories
        assert history[0]["original"]["emotion_details"] == past_details
        assert history[0]["original"]["memo_action"] == action
    assert run(service.get(user, parent))["current_observation"] == saved["current_observation"]
    assert len(calls) == 1


def test_self_insight_keeps_its_distinct_selection_and_fixed_storage_strength(natural_case, qdb):
    user, parent, service, calls = natural_case
    details = [dict(type="自己理解", strength="medium")]
    qdb.query("update public.emotions set emotions=$2,emotion_details=$3 where id=$1",
        [parent, ["自己理解"], json.dumps(details, ensure_ascii=False)])
    run(service.start(user, parent))
    current = json.loads(calls[0].material_json)["current"]
    assert current["emotions"] == ["自己理解"] and current["emotion_details"] == details
    assert current["category"] == ["仕事"]


@pytest.mark.parametrize('tier,memo,history,expected_history', [
    ('free', '頼られることが好きだと思ってたけど、相手によるんだってわかった。',
     '友達から頼られてうれしかった。', False),
    ('plus', '頼られることが好きだと思ってたけど、相手によるんだってわかった。',
     '友達から頼られてうれしかった。', True),
    ('plus', '人と関わるのは好き。でも、一人の時間も大事にしたい。',
     '水槽の台を拭いた。', False),
    ('plus', '写真は人に見せなくても、自分で残しておけばいいと思いました。',
     '朝は空の色を調べてみようと思いました。', False),
    ('plus', '写真は人に見せなくても、自分で残しておけばいいと思いました。',
     '帰省の写真を一人で見返すのが楽しいと思いました。', True),
    ('plus', 'どんな相手から頼られてもうれしいと思っていた。でも今は相手によると感じる。',
     'どんな相手に頼られてもうれしいです。', True),
])
def test_application_self_understanding_uses_its_own_author_and_keeps_saved_reply(
        natural_case, qdb, monkeypatch, tier, memo, history, expected_history):
    from cocolon_meaning_experience_engine.natural_reply import (
        FREE_SELF_UNDERSTANDING_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS, SELF_UNDERSTANDING_CONTEXT_VERSION,
    )

    user, parent, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query("update public.emotions set memo=$2,memo_action='',emotions=array['自己理解'],"
              'emotion_details=$3 where id=$1', [parent, memo, details])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',"
              "$3,'',array['仕事'],array['喜び'],$4)",
              [str(uuid4()), user, history, json.dumps([dict(type='喜び', strength='strong')])])
    calls = []
    # Keep the authored sample response independent of the prompt-wire assertions.
    text = '気づいたことを話してくださって、Emlisにはあなたの見方が少し近くなりました。'

    def transport(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == text
    messages, = calls
    prompt, request = (item['content'] for item in messages)
    if tier == 'free':
        writer_context = FREE_SELF_UNDERSTANDING_CONTEXT_VERSION
        assert '本人が今回つかんだ気づきから返事を始めます' in prompt
    else:
        writer_context = SELF_UNDERSTANDING_CONTEXT_VERSION
        assert '本人のことをもう少し知れたこと' in prompt
        assert '本人が今伝えた見方を優先' in prompt
    material = json.loads(request)
    assert material['source_context_version'] == writer_context
    current, *past = material['records']
    assert current['metadata']['emotions'] == ['自己理解']
    assert 'emotion_details' not in current['metadata']
    assert '"medium"' not in request and memo in request
    assert bool(past) == expected_history
    if past:
        assert past[0]['scope'] == 'PAST_RECORD' and history in request
        assert past[0]['metadata']['emotion_details'] == [dict(type='喜び', strength='strong')]
    snapshot = run(owner.store.read(user, input_id=parent))
    assert json.dumps(snapshot['original']['emotion_details'], sort_keys=True) == json.dumps(
        json.loads(details), sort_keys=True)
    received, = [event['payload'] for event in snapshot['events']
                 if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert received['writer_context_version'] == writer_context
    restarted = _active_application_owner(monkeypatch, source, 'paid')
    assert run(restarted.get(user, parent))['current_observation'] == result['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize(('tier', 'version', 'has_past'), [
    ('plus', 'LEGACY_SELF_UNDERSTANDING_CONTEXT_VERSION', True),
    ('free', 'SELF_UNDERSTANDING_CONTEXT_VERSION', False),
])
def test_self_understanding_retry_can_save_a_received_prior_reply(natural_case, qdb, monkeypatch,
                                                           tier, version, has_past):
    from cocolon_meaning_experience_engine import natural_reply

    user, parent, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    current = '写真は人に見せなくても、自分で残しておけばいいと思いました。'
    past = '朝は空の色を調べてみようと思いました。'
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query("update public.emotions set memo=$2,memo_action='',emotions=array['自己理解'],"
              'emotion_details=$3 where id=$1', [parent, current, details])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',"
              "$3,'',array['仕事'],array['喜び'],$4)",
              [str(uuid4()), user, past, json.dumps([dict(type='喜び', strength='strong')])])
    calls = []
    text = '自分で見返せるように残したいと思ったんですね。その気づきをEmlisにも聞かせてくださったんですね。'

    async def provider(material):
        calls.append(json.loads(material.writer_material_json))
        return NaturalReply(text, 'synthetic-9b', material.source_prefix_ref)

    prepare = natural_reply.prepare_natural_reply
    prior_version = getattr(natural_reply, version)

    def prepare_prior(*args, **kwargs):
        if kwargs.get('self_understanding_context_version') is not None:
            kwargs['self_understanding_context_version'] = prior_version
        return prepare(*args, **kwargs)

    async def fail_observation(name, payload, **kwargs):
        if any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', [])):
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    with monkeypatch.context() as old_deploy:
        old_deploy.setattr(natural_reply, 'prepare_natural_reply', prepare_prior)
        old_deploy.setattr(emlis_thread_store, 'sb_post_rpc', fail_observation)
        failed = run(owner.start(user, parent))
    assert failed['state'] == 'RESPONSE_FAILED' and failed['can_retry']
    assert calls[0]['source_context_version'] == prior_version
    assert (past in json.dumps(calls[0], ensure_ascii=False)) == has_past

    restarted = _active_application_owner(monkeypatch, provider, 'paid')
    completed = run(restarted.action(user, failed['thread_id'], action='retry_response',
        expected_revision=failed['revision'], idempotency_key='save-received-self-understanding',
        operation_id=failed['operation_id']))
    assert completed['state'] == 'COMPLETED' and completed['current_observation']['text'] == text
    assert run(restarted.get(user, parent))['current_observation'] == completed['current_observation']
    assert len(calls) == 1


def test_another_owner_cannot_read_reply(natural_case):
    user, parent, service, _ = natural_case
    run(service.start(user, parent))
    with pytest.raises(ThreadStoreError, match="thread_unavailable"):
        run(service.get(str(uuid4()), parent))


@pytest.mark.parametrize("memo,reason", [
    ("自分なんていないほうがいい。", "safe_state_answer_owner_required"),
    ("今すぐ自分を傷つけたい。", "separate_safety_owner_required"),
])
def test_existing_safety_owner_prevents_ordinary_provider(natural_case, qdb, memo, reason):
    user, parent, service, calls = natural_case
    qdb.query("update public.emotions set memo=$2 where id=$1", [parent, memo])
    dto = run(service.start(user, parent))
    assert dto["failure_code"] == reason, dto
    assert not calls and dto["current_observation"] is None


def test_provider_configuration_loss_reads_saved_reply_but_cannot_write(natural_case, monkeypatch):
    user, parent, service, _ = natural_case
    done = run(service.start(user, parent))
    from emlis_thread_factory import application_thread_service
    monkeypatch.setenv("EMLIS_AI_RESPONSE_PROFILE", "natural_reply.v1")
    monkeypatch.delenv("EMLIS_NATURAL_REPLY_ENDPOINT", raising=False)
    reader = application_thread_service()
    dto = run(reader.get(user, parent))
    assert dto["current_observation"] == done["current_observation"] and dto["can_write"] is False


def test_emlis_observation_provider_can_be_selected_without_changing_other_consumers(monkeypatch):
    from emlis_thread_config import natural_reply_provider_settings
    from emlis_thread_factory import application_thread_service
    from piece_model_source import CMEE_SELECTOR, application_piece_model_source

    monkeypatch.setenv("EMLIS_AI_RESPONSE_PROFILE", "natural_reply.v1")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_ENDPOINT", "https://shared.invalid/chat/completions")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_MODEL", "shared-4b")
    monkeypatch.setenv("EMLIS_NATURAL_REPLY_API_KEY", "shared-test-key")
    monkeypatch.setenv("PIECE_MODEL_SOURCE", CMEE_SELECTOR)
    monkeypatch.delenv("COCOLON_EMLIS_CONTEXT_UPDATE", raising=False)
    monkeypatch.delenv("EMLIS_OBSERVATION_MODEL_ENDPOINT", raising=False)
    monkeypatch.delenv("EMLIS_OBSERVATION_MODEL", raising=False)
    monkeypatch.delenv("EMLIS_OBSERVATION_MODEL_API_KEY", raising=False)

    shared = natural_reply_provider_settings()
    piece_source = application_piece_model_source()
    service = application_thread_service()
    assert service.natural_reply_source.model == "shared-4b"
    assert not service.natural_context_update_enabled

    monkeypatch.setenv("EMLIS_OBSERVATION_MODEL", "observation-4b")
    assert application_thread_service().natural_reply_source is None

    monkeypatch.setenv("EMLIS_OBSERVATION_MODEL_ENDPOINT", "https://observation.invalid/chat/completions")
    monkeypatch.setenv("EMLIS_OBSERVATION_MODEL_API_KEY", "observation-test-key")
    assert application_thread_service().natural_reply_source.model == "observation-4b"
    assert natural_reply_provider_settings() == shared
    assert application_piece_model_source() is piece_source
    monkeypatch.setenv("COCOLON_EMLIS_CONTEXT_UPDATE", "true")
    assert application_thread_service().natural_context_update_enabled


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_existing_history_boundary_passes_user_originals_only(natural_case, qdb, tier):
    user, parent, service, calls = natural_case
    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    past = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',array['仕事'],array['不安'],$4)",
        [past, user, "昨日の会議では資料を忘れて困った。", json.dumps([dict(type="不安", strength="medium")])])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '2 days') at time zone 'UTC',$3,'',array['仕事'],array['不安'],$4)",
        [str(uuid4()), user, "自分には価値がない。", json.dumps([dict(type="不安", strength="medium")])])
    dto = run(service.start(user, parent))
    assert dto["current_observation"]["text"] == BODY
    material = json.loads(calls[0].material_json)
    history = material["past_user_records"]
    assert len(history) == (0 if tier == "free" else 1)
    assert "自分には価値がない" not in calls[0].material_json
    if history:
        assert history[0]["original"]["memo"] == "昨日の会議では資料を忘れて困った。"
        assert "thread" not in history[0] and "artifact" not in history[0]


def insert_past(qdb, user, memo, days=1):
    identity = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-($4::int*interval '1 day')) at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$5)",
        [identity,user,memo,days,json.dumps([dict(type='平穏',strength='medium')])])
    return identity


@pytest.mark.parametrize('tier,days,included',[('free',30,False),('plus',30,True),('plus',400,False),('premium',4000,True)])
def test_related_search_precedes_context_limit_and_respects_plan_access(natural_case,qdb,tier,days,included):
    user,parent,service,calls=natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1',[user,tier])
    older=insert_past(qdb,user,'会議の資料を読み直した。',days)
    for i in range(1,8): insert_past(qdb,user,'バナナ。',i)
    result=run(service.start(user,parent))
    assert result['current_observation']['text']==BODY
    records=json.loads(calls[0].material_json)['past_user_records']
    assert [r['input_id'] for r in records]==([older] if included else [])
    assert len(calls)==1


def test_saved_reply_keeps_selected_cohort_when_another_related_record_is_added(natural_case,qdb):
    user,parent,service,calls=natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1",[user])
    insert_past(qdb,user,'会議の資料を読み直した。',30)
    saved=run(service.start(user,parent))
    for i in range(1,6): insert_past(qdb,user,'会議の資料を読み直した。',i)
    assert run(service.get(user,parent))['current_observation']==saved['current_observation']
    assert len(calls)==1


@pytest.mark.parametrize('mutation',['edit','delete','tier','answer_revision'])
def test_selected_source_change_during_natural_generation_rejects_save(natural_case,qdb,mutation):
    user,parent,service,calls=natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1",[user])
    past=insert_past(qdb,user,'会議の資料を読み直した。',10)
    if mutation=='answer_revision':
        run(EmlisThreadService(runtime_profile=Q3_PROFILE).start(user,past))
    original=service.natural_reply_source
    async def changed(material):
        result=await original(material)
        if mutation=='edit': qdb.query("update public.emotions set memo='changed' where id=$1",[past])
        elif mutation=='delete': qdb.query('delete from public.emotions where id=$1',[past])
        elif mutation=='tier': qdb.query("update public.profiles set subscription_tier='free' where id=$1",[user])
        else: qdb.query('update public.emlis_input_threads set revision=revision+1 where original_emotion_id=$1',[past])
        return result
    service.natural_reply_source=changed
    with pytest.raises(ThreadStoreError): run(service.start(user,parent))
    assert len(calls)==1
    dto=run(service.get(user,parent))
    assert dto['current_observation'] is None
    assert BODY not in json.dumps(dto,ensure_ascii=False)


def test_natural_configured_reader_preserves_legacy_paid_thread_in_the_history_rpc(natural_case,qdb,monkeypatch):
    from test_emlis_q2_application import answer
    user,parent,_,_=natural_case
    qdb.query("update public.profiles set subscription_tier='premium' where id=$1",[user])
    qdb.query('update public.emotions set memo=$2 where id=$1',[parent,'褒められたのに、嬉しくなかった。'])
    old=EmlisThreadService(runtime_profile=Q3_PROFILE)
    saved=run(old.start(user,parent))
    saved=run(answer(old,user,saved,'その時は重かった。'))
    calls=[]
    async def rpc(name,payload,**kw):
        calls.append(name)
        return await qdb.rpc(name,payload,**kw)
    monkeypatch.setattr(emlis_thread_store,'sb_post_rpc',rpc)
    async def no_provider(_): raise AssertionError('GET generated a reply')
    reader=EmlisThreadService(runtime_profile=Q3_PROFILE,natural_reply_source=no_provider)
    assert run(reader.get(user,parent))==saved
    assert calls == ['emlis_thread_history_read']


def completed_answered_past(qdb,user):
    from test_emlis_q2_application import answer
    from test_emlis_q3_application import cont
    memo='褒められたのに、嬉しくなかった。誘われたのに、悲しかった。頼まれたのに、寂しかった。'
    past=insert_past(qdb,user,memo)
    old=EmlisThreadService(runtime_profile=Q3_PROFILE)
    dto=run(old.start(user,past))
    texts=('その時は重かった。','その時は怖かった。','その時は苦しかった。')
    for i,text in enumerate(texts):
        dto=run(answer(old,user,dto,text,'past-answer-'+str(i)))
        if i<2: dto=run(cont(old,user,dto,'past-continue-'+str(i)))
    assert dto['state']=='COMPLETED'
    return past,memo,texts,dto


def test_history_preserves_three_user_answers_and_correction_as_separate_sources(natural_case,qdb):
    from datetime import timedelta
    from astor_material_snapshots import _analysis_saved_member
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import _time
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply
    user,parent,service,calls=natural_case
    qdb.query("update public.profiles set subscription_tier='premium' where id=$1",[user])
    past,memo,texts,old=completed_answered_past(qdb,user)
    saved_snapshot=run(service.store.read(user,input_id=past))
    stamp=_time(saved_snapshot['original']['created_at'],saved_utc=True)
    member,_=_analysis_saved_member(saved_snapshot,owner=user,input_id=past,tier='premium',
        start=stamp-timedelta(seconds=1),end=stamp+timedelta(seconds=1))
    assert [a.text for a in member.supplements]==list(texts)
    qdb.query('update public.emotions set memo=$2 where id=$1',[parent,memo])
    qdb.query("insert into public.emlis_frame_feedback(user_id,source_emotion_id,frame_key,frame_ref,status,correction_text) values ($1,$2,'synthetic-frame','synthetic-ref','REVISED',$3)",
        [user,past,'期待ではなく、結果だけで判断されたことが気になった。'])
    result=run(service.start(user,parent))
    assert result['current_observation']['text']==BODY
    material=json.loads(calls[0].material_json)
    record=next(r for r in material['past_user_records'] if r['input_id']==past)
    assert record['original']['memo']==memo
    assert [a['text'] for a in record['answers']]==list(texts)
    assert [a['round_index'] for a in record['answers']]==[1,2,3]
    assert all(a['source_role']=='SUPPLEMENTAL_ANSWER' and a['ai_question_context'] for a in record['answers'])
    assert material['user_frame_feedback'][0]['input_id']==past
    assert material['user_frame_feedback'][0]['source_role']=='USER_FRAME_FEEDBACK'
    assert old['current_observation']['text'] not in calls[0].material_json
    # The same admitted answers also work when they are the current record.
    request=_request(run(service.store.read(user,input_id=past)))
    prepared,safety=prepare_natural_reply(request)
    assert safety.normal_observation_allowed
    assert [a['text'] for a in json.loads(prepared.material_json)['current_answers']]==list(texts)


def test_unsafe_supplement_excludes_whole_past_record_and_blocks_current_material(natural_case,qdb):
    from dataclasses import replace
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply
    user,parent,service,calls=natural_case
    qdb.query("update public.profiles set subscription_tier='premium' where id=$1",[user])
    past,memo,_,_=completed_answered_past(qdb,user)
    request=_request(run(service.store.read(user,input_id=past)))
    first=replace(request.emlis_thread.answers[0],answer_text_private='自分には価値がない。')
    request=replace(request,emlis_thread=replace(request.emlis_thread,answers=(first,*request.emlis_thread.answers[1:])))
    _,safety=prepare_natural_reply(request)
    assert not safety.normal_observation_allowed
    qdb.query('update public.emotions set memo=$2 where id=$1',[parent,memo])
    original=service.natural_reply_source
    async def inspect_material(material):
        value=json.loads(material.material_json)
        assert value['past_user_records']==[]
        assert value['user_frame_feedback']==[]
        return await original(material)
    service.natural_reply_source=inspect_material
    qdb.query("update public.emlis_thread_events set payload=jsonb_set(payload,'{source,answer_text_private}',to_jsonb($2::text)) where thread_id=(select id from public.emlis_input_threads where original_emotion_id=$1) and kind='ANSWER' and round_index=1",
        [past,'自分には価値がない。'])
    # The fixture keeps the stored thread binding but updates its raw source;
    # admission and Safety still inspect the complete answer, not AI prose.
    assert run(service.start(user,parent))['current_observation']['text']==BODY
    assert len(calls)==1


def test_related_context_rpc_is_service_only_and_rejects_another_owner(natural_case,qdb):
    user,parent,_,_=natural_case
    for role in ['anon','authenticated']:
        assert qdb.query('select public.emlis_thread_related_context($1,$2)',[user,parent],role)['code']=='42501'
    other=str(uuid4())
    assert qdb.query('select public.emlis_thread_related_context($1,$2)',[other,parent],'service_role')['code']=='P0002'


def test_edited_past_thread_is_excluded_without_attaching_stale_answers(natural_case,qdb):
    user,parent,service,calls=natural_case
    qdb.query("update public.profiles set subscription_tier='premium' where id=$1",[user])
    past,memo,_,_=completed_answered_past(qdb,user)
    qdb.query('update public.emotions set memo=$2 where id=$1',[past,'会議の資料を読み直した。'])
    assert run(service.start(user,parent))['current_observation']['text']==BODY
    assert json.loads(calls[0].material_json)['past_user_records']==[]


def test_pause_during_provider_keeps_input_and_does_not_save_or_repeat_reply(natural_case, monkeypatch):
    user, parent, service, calls = natural_case
    service.enforce_application_policy = True
    enabled = True
    monkeypatch.setattr("emlis_thread_service.writes_enabled", lambda: enabled)
    original = service.natural_reply_source

    async def pause(material):
        nonlocal enabled
        result = await original(material)
        enabled = False
        return result
    service.natural_reply_source = pause
    dto = run(service.start(user, parent))
    assert not dto["can_write"] and dto["current_observation"] is None
    assert dto["state"] == "RESPONSE_FAILED" and not dto["can_retry"]
    enabled = True
    assert run(service.start(user, parent))["current_observation"] is None
    assert len(calls) == 1


def test_background_admission_survives_submit_caller_and_deduplicates():
    from emlis_thread_factory import _initial_tasks, schedule_initial_reply

    async def scenario():
        release = asyncio.Event()
        calls = []

        class Owner:
            async def start(self, user, parent):
                calls.append((user, parent))
                await release.wait()
        owner = Owner()
        schedule_initial_reply(owner, "user", "parent")
        schedule_initial_reply(owner, "user", "parent")
        await asyncio.sleep(0)
        assert calls == [("user", "parent")] and len(_initial_tasks) == 1
        release.set()
        await asyncio.gather(*list(_initial_tasks.values()))
        await asyncio.sleep(0)
        assert not _initial_tasks
    run(scenario())


def test_normal_reply_entry_returns_pending_before_model_and_meta_survives_sanitizer(natural_case, monkeypatch):
    from emlis_ai_reply_service import render_emlis_ai_reply
    from emlis_ai_public_feedback_meta import build_public_emlis_input_feedback_meta
    from emlis_thread_factory import _initial_tasks
    user, parent, service, calls = natural_case
    monkeypatch.setenv("COCOLON_ENV", "development")
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_DEVELOPMENT", "true")
    monkeypatch.setattr("emlis_thread_factory.application_thread_service", lambda: service)

    async def scenario():
        reply = await render_emlis_ai_reply(user_id=user, subscription_tier="free", current_input={"id": parent})
        assert not calls and reply.comment_text == ""
        public = build_public_emlis_input_feedback_meta(reply.meta, comment_text_present=False, subscription_tier="free")
        assert "thread_reply_pending" in public["rejection_reasons"]
        await asyncio.gather(*list(_initial_tasks.values()))
        assert (await service.get(user, parent))["current_observation"]["text"] == BODY
    run(scenario())
    assert len(calls) == 1


def test_self_absence_denial_does_not_match_its_explicit_negation_or_location():
    from emlis_ai_safety_triage import classify_emlis_safety_triage_text
    assert classify_emlis_safety_triage_text("自分なんていない方が良い。").safe_state_answer_allowed
    assert classify_emlis_safety_triage_text("自分なんていないほうがいいとは思わない。").normal_observation_allowed
    assert classify_emlis_safety_triage_text("机の前に自分がいないほうが作業を進めやすい。").normal_observation_allowed


def test_unconnected_frame_correction_is_not_silently_omitted(natural_case):
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine.emlis_thread_history import FrameFeedbackSourceV1
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply
    user, parent, service, calls = natural_case
    run(service.start(user, parent))
    snapshot = run(service.store.read(user, input_id=parent))
    request = _request(snapshot)
    feedback = FrameFeedbackSourceV1("frame", "ref", "past", "REVISED", "本人の訂正", 1, snapshot["now"])
    request = replace(request, emlis_thread=replace(request.emlis_thread,
        capability_snapshot="Q3_PREMIUM", frame_feedback_sources=(feedback,)))
    with pytest.raises(NaturalReplyError, match="natural_reply_frame_feedback_not_connected"):
        prepare_natural_reply(request)
    assert len(calls) == 1


@pytest.mark.parametrize("change", [
    {"finish_reason": "length"}, {"model": "unexpected-model"},
    {"text": "もう一度教えてください？"},
    {"text": "今はどんな気持ちでしょうか。"},
    {"text": "今も同じ気持ちですか。"},
    {"text": "まだ待っていますか\n気になっています。"},
    {"text": "今はどんな気持ちでしょうか"},
    {"text": "今も同じ気持ちですか  。"},
    {"text": "「今も同じ気持ちですか。"},
    {"text": "「お知らせ」今はどんな気持ちでしょうか。"},
])
@pytest.mark.usefixtures('_direct_provider_consent')
def test_http_provider_rejects_partial_wrong_model_or_question_without_retry(change):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={"model": change.get("model", "chosen-4b"), "choices": [{
            "finish_reason": change.get("finish_reason", "stop"),
            "message": {"role": "assistant", "content": change.get("text", BODY)}}]})
    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model="chosen-4b", api_key="synthetic-only", transport=httpx.MockTransport(transport))
    with pytest.raises(NaturalReplyError):
        run(source(NaturalReplyInput("source", '{"current":{"memo":"合成入力"}}')))
    assert len(calls) == 1


@pytest.mark.usefixtures('_direct_provider_consent')
def test_http_provider_failure_log_uses_fixed_fields(caplog):
    def transport(request):
        return httpx.Response(200, json={"model": "chosen-4b", "choices": [{
            "finish_reason": "PRIVATE_FINISH", "message": {"content": "PRIVATE_REPLY"}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model="chosen-4b", api_key="PRIVATE_KEY", transport=httpx.MockTransport(transport))
    with pytest.raises(NaturalReplyError, match="natural_reply_provider_contract"):
        run(source(NaturalReplyInput("source", '{"current":{"memo":"PRIVATE_INPUT"}}')))
    assert "emlis_reply_acquisition_failed stage=generation_finish http_status=200" in caplog.text
    assert "PRIVATE_" not in caplog.text
    assert "model.invalid" not in caplog.text


@pytest.mark.parametrize("body, reason", [
    ("  \n", "empty_reply"),
    ("PRIVATE_REPLY" * 1300, "reply_length"),
    ("<think>PRIVATE_REPLY</think>", "internal_format"),
    ("```PRIVATE_REPLY```", "internal_format"),
    ("PRIVATE_REPLY？", "question_marker"),
    ("PRIVATE_REPLY?", "question_marker"),
    ("PRIVATE_REPLY どのようなお気持ちでしたか。", "question_ending"),
    ("PRIVATE_REPLY\x00", "control_character"),
])
@pytest.mark.usefixtures('_direct_provider_consent')
def test_http_provider_reply_validation_logs_only_a_fixed_reason(caplog, body, reason):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={"model": "chosen-4b", "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": body}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model="chosen-4b", api_key="PRIVATE_KEY", transport=httpx.MockTransport(transport))
    with pytest.raises(NaturalReplyError, match="^natural_reply_invalid$"):
        run(source(NaturalReplyInput("PRIVATE_SOURCE", '{"current":{"memo":"PRIVATE_INPUT"}}')))
    assert len(calls) == 1
    assert f"emlis_reply_acquisition_failed stage=reply_validation http_status=200 reason={reason}" in caplog.text
    assert "PRIVATE_" not in caplog.text
    assert "model.invalid" not in caplog.text


@pytest.mark.parametrize("text", [
    "『明日でしょうか。』という言葉が気になったのですね。",
    "「いま話せますか。」と声をかけたのですね。",
    "「『明日ですか。』と聞いた」と書いてくださったのですね。",
    "今は言葉にできないのですね。",
    "その理由は分からないのですね。",
    "あたたかな気持ちを感じたのですね。",
])
@pytest.mark.usefixtures('_direct_provider_consent')
def test_http_provider_keeps_reported_questions_and_declarative_replies(text):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={"model": "chosen-4b", "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": text}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model="chosen-4b", api_key="synthetic-only", transport=httpx.MockTransport(transport))
    reply = run(source(NaturalReplyInput("source", '{"current":{"memo":"合成入力"}}')))
    assert reply.text == text and len(calls) == 1


@pytest.mark.parametrize('case', ['free-reported', 'plus-reported', 'plus-appended',
                                 'changed-quote', 'direct-question', 'quote-alone'])
def test_current_record_quoted_question_keeps_its_words_without_issuing_another_question(
        natural_case, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '司書に「その棚で合っていますか？」と聞かれた。置き場所を一緒に確認できて安心した。'
    tier = 'plus' if case.startswith('plus-') else 'free'
    assert 'code' not in qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    assert 'code' not in qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1", [parent, memo])
    reception = ('司書に「その棚で合っていますか？」と聞かれてから、一緒に置き場所を確かめられたんですね。'
                 '置き場所を確認できてほっとしたと聞いて、Emlisも安心しました。')
    model_text = {
        'plus-appended': reception + 'どの棚に置いたのですか？',
        'changed-quote': reception.replace('その棚で合っていますか？', '向こうの棚で合っていますか？'),
        'direct-question': reception + 'どの棚に置いたのですか？',
        'quote-alone': '「その棚で合っていますか？」',
    }.get(case, reception)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": model_text}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(respond))
    service = _active_application_owner(monkeypatch, source, None)
    result = run(service.start(user, parent))
    assert result['issued_count'] == 0
    # Both tiers may keep a complete, valid reception after removing a
    # separate question. A changed quote or a quote alone is still invalid.
    if case in {'changed-quote', 'quote-alone'}:
        assert result['state'] == 'RESPONSE_FAILED' and result['current_observation'] is None
    else:
        assert result['state'] == 'COMPLETED' and result['current_observation']['text'] == reception
    assert run(service.get(user, parent))['current_observation'] == result['current_observation']
    assert len(requests) == 1


@pytest.mark.parametrize('case', ['captured', 'captured_again', 'captured_mixed', 'plus_captured_mixed',
                                 'captured_inferred_anxiety', 'inferred_anxiety_unspaced', 'inferred_anxiety_only',
                                 'another_confirmation', 'another_occasion', 'captured_generic_follow',
                                 'specific_follow_after_restatement', 'already_responds', 'two_feelings',
                                 'plus_classification'])
def test_initial_reply_responds_to_the_written_reason_for_relief(natural_case, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    report = '係の人に「その棚で合っていますか？」と聞かれ'
    reason = '棚の場所を一緒に確認できた'
    inferred_anxiety = case in {'captured_inferred_anxiety', 'inferred_anxiety_unspaced', 'inferred_anxiety_only'}
    if inferred_anxiety or case in {'another_confirmation', 'another_occasion'}:
        report = '受付の方から「この入口ですか？」と聞かれ'
        reason = '入り口を一緒に確認できた'
    memo = f'{report}、安心しました。{reason}からです。'
    emotions = ['平穏']
    # Actual Free reply from the authorized mixed trial job-dc7tr597lnhs738b0bag.
    raw = f'{report}、安心されたんですね。{reason}ことが、その平穏な気持ちにつながったのですね。'
    expected = f'{report}て、{reason}から安心したんですね。Emlisもほっとしました。'
    if case == 'captured_again':
        # Actual Free reply from the partitioned trial job-dc7u54u8bjmc73ct1jsg.
        raw = f'{report}、安心されたんですね。{reason}ことで、心が平穏な気持ちになれたのですね。'
    if case in {'captured_mixed', 'plus_captured_mixed'}:
        # Free reply saved by the mixed trial job-dc8bqjnb9u1s7387c740.
        raw = f'{report}、安心されたんですね。{reason}ことで、その瞬間に平穏な気持ちになられたのですね。'
    if case == 'another_occasion':
        raw = f'{report}、安心されたんですね。{reason}ことで、そのときに穏やかな気持ちになれたのですね。'
    if case == 'plus_classification':
        raw = ('係の人に棚の場所を確認してもらえたことで、あなたが安心したその瞬間を Emlis は感じました。'
               '一緒に場所を確認できたという事実が、あなたの心の中に「平穏」をもたらしたんですね。')
    if case in {'captured_generic_follow', 'specific_follow_after_restatement'}:
        raw = f'{report}、安心されたんですね。{reason}ことで、心が平穏になったようです。'
        if case == 'captured_generic_follow':
            raw += 'Emlis も、そのように誰かと一緒に確認し合える瞬間は、とても心地よいものだと感じます。'
        else:
            raw += '係の人と棚の場所を確かめられたと聞けて、Emlisもほっとしました。'
            expected = raw
    if inferred_anxiety:
        raw = f'{report}、安心されたんですね。{reason}ことで、その不安が和らぎ、平穏な気持ちになられたのですね。'
        if case != 'inferred_anxiety_only':
            speaker = 'Emlis ' if case == 'captured_inferred_anxiety' else 'Emlis'
            raw += f'{speaker}も、そのように丁寧に確認し合えた瞬間が、とても心地よいものだと感じます。\n'
    if case == 'already_responds':
        raw = expected = (f'{report}て、{reason}んですね。'
                          '一緒に確かめられて安心したと聞いて、Emlisもほっとしました。')
    if case == 'two_feelings':
        memo += '案内表示が見つけにくいことは、今も不安です。'
        emotions.append('不安')
        raw += '案内表示が見つけにくいことには、今も不安が残っているんですね。'
        expected = raw
    user, parent, _, _ = natural_case
    if case in {'plus_captured_mixed', 'plus_classification'}:
        assert 'code' not in qdb.query(
            "update public.profiles set subscription_tier='plus' where id=$1", [user])
    details = json.dumps([dict(type=emotion, strength='medium') for emotion in emotions])
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,memo_action='',emotions=$3,emotion_details=$4 where id=$1",
        [parent, memo, emotions, details])
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": raw}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(respond))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == result and len(calls) == 1


@pytest.mark.parametrize(('tier', 'past', 'related'), [
    ('free', '以前は、譜面の順番を自分が弾きやすい形にしていました。', False),
    ('plus', None, False),
    ('plus', '昨日は花壇の水やりをしました。', False),
    ('plus', '以前は、譜面の順番を自分が弾きやすい形にしていました。', True),
])
def test_open_check_keeps_its_purpose_without_repeating_it_or_inferring_emotional_cause(
        natural_case, qdb, monkeypatch, tier, past, related):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '初めて弾く人が次の曲を迷わず見つけられるか確かめたかった。譜面の順番を並べ直しました。'
    assert 'code' not in qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        "update public.emotions set memo=$2,memo_action='',emotions=array['平穏'],emotion_details=$3 where id=$1",
        [parent, memo, json.dumps([dict(type='平穏', strength='medium')])])
    if past:
        insert_past(qdb, user, past)
    raw = ('譜面の順番を並べ直すことで、初めて弾く人が次の曲を迷わず見つけられるか確かめたかったんですね。'
           'その「誰かのために整理したい」という思いが、平穏な気持ちにつながっているんですね。')
    requests = []

    def respond(request):
        requests.append(json.loads(request.content)['messages'][-1]['content'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [{
            'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(respond))
    service = _active_application_owner(monkeypatch, source, 'paid')
    response = run(service.start(user, parent))
    assert response['state'] == 'COMPLETED' and response['issued_count'] == 0
    reply = response['current_observation']['text']
    assert '譜面の順番を並べ直して、初めて弾く人が次の曲を迷わず見つけられるか確かめたかったんですね。' in reply
    assert reply.count('初めて弾く人が次の曲を迷わず見つけられる') == 1
    assert reply.endswith('その並びが、探すときの手がかりになるといいですね。')
    assert '平穏' not in reply and '誰かのために' not in reply
    assert ('前の記録では、譜面の順番を自分が弾きやすい形にしていましたね。' in reply) is related
    assert run(service.get(user, parent)) == response
    sent, = requests
    if past:
        assert (past in sent) is related


@pytest.mark.parametrize(('history', 'history_in_prompt'), [
    (None, False),
    ('以前は、譜面の順番を自分が弾きやすい形にしていました。', True),
    ('昨日は花壇の水やりをしました。', False),
], ids=['none', 'related', 'unrelated'])
@pytest.mark.parametrize("ending, has_reply", [
    ("実際に見つけてもらえましたか。", True),
    ("初めての人は迷わずに弾けましたか？", True),
    ("よければ、初めての人がどう使ったか聞かせてください。", True),
    ("次の曲に進めましたか。", False),
    ("よければ、次の曲に進めたか教えてください。", False),
])
def test_plus_initial_saves_the_complete_reply_before_a_model_question(
        natural_case, qdb, monkeypatch, history, history_in_prompt, ending, has_reply):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = "初めて弾く人が次の曲を迷わず見つけられるか確かめたかった。譜面の順番を並べ直しました。"
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2, memo_action='' where id=$1", [parent, memo])
    if history:
        insert_past(qdb, user, history)
    reply_text = ("初めて弾く人が次の曲に迷わず進めるかを確かめたかったのですね。"
                  "楽譜の順を使う人の目線で見直したことが、Emlisには伝わりました。")
    requests = []

    def respond(request):
        requests.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": (reply_text if has_reply else "") + ending}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(respond))
    service = _active_application_owner(monkeypatch, source, 'paid')
    service.kokoro_comparison_source = None
    saved = run(service.start(user, parent))
    assert saved["issued_count"] == 0
    assert saved["pending_question"] is None
    messages, = requests
    if history:
        assert (history in messages[-1]['content']) == history_in_prompt
    if has_reply:
        assert saved["state"] == "COMPLETED"
        assert saved["current_observation"]["text"] == reply_text
    else:
        assert saved["state"] == "RESPONSE_FAILED"
        assert saved["current_observation"] is None
    assert run(service.get(user, parent)) == saved
    assert len(requests) == 1


def test_plus_self_understanding_recovers_reply_when_unrelated_history_was_omitted(
        natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = "写真は人に見せなくても、自分で残しておけばいいと思いました。"
    history = "朝は空の色を調べてみようと思いました。"
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2, memo_action='', emotions=array['自己理解'],"
              " emotion_details=$3 where id=$1", [parent, memo,
              json.dumps([dict(type='自己理解', strength='medium')])])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',"
              "$3,'',array['仕事'],array['喜び'],$4)", [str(uuid4()), user, history,
              json.dumps([dict(type='喜び', strength='strong')])])
    reply = ("人に見せるかどうかとは別に、自分のために写真を残しておけると思えたんですね。"
             "写真が誰かに見せるためだけのものではないと聞けて、Emlisにはその写真の意味が少し伝わりました。")
    requests = []

    def transport(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant",
                "content": reply + "どんな写真を残したいと感じましたか。"}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    saved = run(owner.start(user, parent))
    request, = requests
    writer = json.loads(request['messages'][-1]['content'])
    assert [record['scope'] for record in writer['records']] == ['CURRENT_INPUT']
    assert saved['issued_count'] == 0 and saved['state'] == 'COMPLETED'
    assert saved['current_observation']['text'] == reply
    assert run(owner.get(user, parent)) == saved


@pytest.mark.usefixtures('_direct_provider_consent')
def test_http_provider_sends_only_admitted_material_and_preserves_reply():
    def transport(request):
        payload = json.loads(request.content)
        instructions = payload["messages"][0]["content"]
        for contract_text in ("memoは「考えたこと・感じたこと」", "memo_actionは「出来事・行動」",
                              "categoryは本人が複数選べる記録の文脈", "weakは弱、mediumは中、strongは強",
                              "自己理解はこの五つの感情とは別の本人選択", "created_atは記録した時点"):
            assert contract_text in instructions
        assert payload["messages"][1]["content"] == '{"current":{"memo":"合成入力"}}'
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        assert request.headers["Authorization"] == "Bearer synthetic-only"
        return httpx.Response(200, json={"model": "chosen-4b", "choices": [{"finish_reason": "stop",
            "message": {"role": "assistant", "content": BODY}}]})
    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model="chosen-4b", api_key="synthetic-only", transport=httpx.MockTransport(transport))
    reply = run(source(NaturalReplyInput("source", '{"current":{"memo":"合成入力"}}')))
    assert reply.text == BODY and reply.source_prefix_ref == "source"


@pytest.mark.parametrize("thought,action,focus,feeling", [
    ("見本帳にあった青い縞が好きでした。", "本を棚へ戻しました。",
     {"好きだと書いた箇所": "見本帳にあった青い縞", "本人が書いた好みの時制": "過去"}, "好き"),
    ("見本帳にあった青い縞が大好きです。", "本を棚へ戻しました。",
     {"好きだと書いた箇所": "見本帳にあった青い縞", "本人が書いた好みの時制": "現在"}, "大好き"),
    ("友人が「寂しかった」と話していました。私はほっとしました。", "楽譜を返しました。", {}, "ほっとしました"),
    ("楽譜を今日中に返せたので、私はほっとしました。", "受付を早く閉めると聞きました。", {"本人が明記した理由": "楽譜を今日中に返せた"}, "ほっとしました"),
    ("私は帰り道に思い返すと寂しかったです。", "花に水をやりました。", {"本人が書いた場面": "帰り道に思い返す"}, "寂しかったです"),
])
def test_9b_initial_follow_uses_bound_focus_and_persists_literal(natural_case, qdb, monkeypatch,
                                                              thought, action, focus, feeling):
    from cocolon_meaning_experience_engine.natural_reply import (
        INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS)

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2, memo_action=$3 where id=$1",
              [parent, thought, action])
    sent = []
    literal = thought.split('。')[-2] + '。'
    follow = "お話をここに残してくださったことを、Emlisは大事に受け取りました。"

    def infer(request):
        body = json.loads(request.content)
        sent.append(body)
        assert body["model"] == QWEN_9B_NATURAL_ALIAS
        assert json.loads(body["messages"][-1]["content"]) == {
            "本人の気持ちの言葉": feeling, **focus}
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": follow}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, source, None, initial_follow=True)
    dto = run(service.start(user, parent))
    assert dto["state"] == "COMPLETED"
    assert dto["current_observation"]["text"] == f"「{literal}」\n\n{follow}"
    assert run(service.get(user, parent))["current_observation"] == dto["current_observation"]
    saved = run(service.store.read(user, input_id=parent))
    assert saved["original"]["memo"] == thought
    assert saved["original"]["memo_action"] == action
    receipt = next(event["payload"] for event in saved["events"]
                   if event["payload"].get("stage") == "NATURAL_REPLY_RECEIVED")
    assert receipt["writer_context_version"] == INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
    assert receipt["reply"]["model"] == QWEN_9B_NATURAL_ALIAS
    assert len(sent) == 1


@pytest.mark.parametrize("thought,action", [
    ("妹は青い縞が大好きでした。", "本を棚へ戻しました。"),
    ("青い縞が好きでした。私は悲しかったです。", ""),
    ("寂しかったけれど青い縞が好きでした。", ""),
    ("私は寂しかったです。", "晴れてほっとしました。"),
    ("友人が「私は寂しかったです。」と言っていました。", ""),
    ("青い縞が好きな自分に気づきました。", ""),
])
def test_9b_initial_follow_does_not_project_uncertain_or_multiple_feelings(natural_case, qdb, monkeypatch,
                                                                          thought, action):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2, memo_action=$3 where id=$1",
              [parent, thought, action])

    def infer(request):
        body = json.loads(request.content)
        material = json.loads(body["messages"][-1]["content"])
        assert "本人の原文" not in material
        assert material["records"][0]["active_fields"][0]["text"] == thought
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": BODY}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, source, None, initial_follow=True)
    dto = run(service.start(user, parent))
    assert dto["current_observation"]["text"] == BODY


@pytest.mark.parametrize("follow", [
    "Emlisは見本帳にあった青い縞を見ました。",
    "私も見本帳にあった青い縞が好きでした。",
    "見本帳にあった青い縞が好きでした。",
    "どんな色合いでしたか。",
    "あの青い縞が、今も私の記憶に鮮明に残っています。",
    "Emlisもその模様を想像するだけで心が和みます。",
    "その模様が愛おしいものか、Emlis はよく存じております。",
    "これからも一緒にその景色を眺めていけたらと思います。",
])
def test_9b_initial_follow_rejects_fabricated_witness_or_unbound_voice(natural_case, qdb, monkeypatch, follow):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2 where id=$1",
              [parent, "見本帳にあった青い縞が好きでした。"])
    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
            "model": QWEN_9B_NATURAL_ALIAS, "choices": [
                {"finish_reason": "stop", "message": {"role": "assistant", "content": follow}}]})))
    service = _active_application_owner(monkeypatch, source, None, initial_follow=True)
    dto = run(service.start(user, parent))
    assert dto["state"] == "RESPONSE_FAILED"
    assert dto["current_observation"] is None


def test_initial_follow_legacy_writer_retains_its_saved_message_shape():
    from cocolon_meaning_experience_engine.natural_reply import (
        ACTIVE_MEANING_PROFILE, LEGACY_INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
        build_natural_reply_messages)

    literal = "見本帳にあった青い縞が好きでした。"
    material = NaturalReplyInput("source", "{}", ACTIVE_MEANING_PROFILE, json.dumps({
        "source_context_version": LEGACY_INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
        "initial_observation_follow": {
            "kind": "対象", "excerpt": literal, "feeling": "好き", "anchor": "見本帳にあった青い縞",
        },
    }))
    messages = build_natural_reply_messages(material)
    assert json.loads(messages[1]["content"]) == {
        "本人の原文": literal, "本人の気持ちの言葉": "好き", "好きだと書いた箇所": "見本帳にあった青い縞",
    }
    assert messages[0]["content"].startswith("文章の話し手はEmlis")


def test_initial_follow_contextual_writer_keeps_v28_replay_and_its_source_facts():
    from cocolon_meaning_experience_engine.natural_reply import (
        ACTIVE_MEANING_PROFILE, GROUNDED_INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
        INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION, build_natural_reply_messages)

    focus = {
        "kind": "理由", "excerpt": "明日の展示には参加できないと今日分かったので、私は悲しかったです。",
        "feeling": "悲しかったです", "anchor": "明日の展示には参加できないと今日分かった",
    }

    def messages(version):
        return build_natural_reply_messages(NaturalReplyInput("source", "{}", ACTIVE_MEANING_PROFILE,
            json.dumps({"source_context_version": version, "initial_observation_follow": focus})))

    archived = messages(GROUNDED_INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION)
    encoded = json.dumps(archived, ensure_ascii=False, separators=(",", ":")).encode()
    assert sha256(encoded).hexdigest() == "83b008c6956ccbbd879c420437be0c035f8b3e914a0d8c43b97e27ddced47554"
    candidate = messages(INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION)
    assert candidate[1] == archived[1]
    assert "別の人にもそのまま言える言葉なら" in candidate[0]["content"]
    assert "いつ何を知ったか" in candidate[0]["content"]


@pytest.mark.parametrize("thought,cues,follow,accepted", [
    ("貸した定規を返してもらえたので、私はほっとしました。",
     {"原文での貸し借りと返却": "貸していたものが戻った"},
     "貸していただいた定規が無事でしたね。ほっとできてよかったです。", False),
    ("貸した定規を返してもらえたので、私はほっとしました。",
     {"原文での貸し借りと返却": "貸していたものが戻った"},
     "貸した定規が戻って、ほっとできたと聞けてよかったです。", True),
    ("貸した定規を返してもらえたので、私はほっとしました。",
     {"原文での貸し借りと返却": "貸していたものが戻った"},
     "相手が借りた定規が戻って、ほっとできてよかったです。", True),
    ("貸したはさみを返してもらえたので、私はほっとしました。",
     {"原文での貸し借りと返却": "貸していたものが戻った"},
     "はさみを貸していただいたときに、ほっとされたのですね。", False),
    ("借りた上着を返せたので、私はほっとしました。",
     {"原文での貸し借りと返却": "借りていたものを返した"},
     "貸した上着が戻ったのですね。ほっとできてよかったです。", False),
    ("借りた上着を返せたので、私はほっとしました。",
     {"原文での貸し借りと返却": "借りていたものを返した"},
     "相手があなたに貸した上着を返せて、ほっとされたのですね。", True),
    ("借りた上着を返せたので、私はほっとしました。",
     {"原文での貸し借りと返却": "借りていたものを返した"},
     "上着を返し終えて、ひと息つけたと聞けてよかったです。", True),
    ("明日の講習には参加できないと今日分かったので、私は悲しかったです。",
     {"知った内容": "明日の講習には参加できない", "知った時点": "今日"},
     "明日の講習に参加できなくなったのは、おつらかったですね。", False),
    ("明日の講習には参加できないと今日分かったので、私は悲しかったです。",
     {"知った内容": "明日の講習には参加できない", "知った時点": "今日"},
     "明日の講習に参加できないと今日分かったときのこと、ここでお聞きしました。", True),
    ("丸い取っ手が好きでした。", {"本人が書いた好みの時制": "過去"},
     "丸い取っ手のことが、今でも心に残っているのですね。", False),
    ("丸い取っ手が好きでした。", {"本人が書いた好みの時制": "過去"},
     "丸い取っ手がお好きだったお話を、今聞けて嬉しいです。", True),
    ("丸い取っ手が好きです。", {"本人が書いた好みの時制": "現在"},
     "丸い取っ手を今もお好きなんですね。ここで聞けて嬉しいです。", True),
])
def test_initial_follow_checks_explicit_participants_and_time_before_saving(
        natural_case, qdb, monkeypatch, thought, cues, follow, accepted):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2, memo_action='' where id=$1", [parent, thought])
    calls = []

    def infer(request):
        calls.append(request)
        material = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert {key: material[key] for key in cues} == cues
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": follow}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, source, None, initial_follow=True)
    dto = run(service.start(user, parent))
    if accepted:
        assert dto["current_observation"]["text"] == f"「{thought}」\n\n{follow}"
    else:
        assert dto["state"] == "RESPONSE_FAILED"
        assert dto["current_observation"] is None
    assert run(service.get(user, parent))["current_observation"] == dto["current_observation"]
    assert len(calls) == 1


def test_9b_initial_follow_is_not_selected_by_model_alias_alone(natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    thought = "丸い取っ手が好きでした。"
    qdb.query("update public.emotions set memo=$2, memo_action='' where id=$1", [parent, thought])
    calls = []

    def infer(request):
        messages = json.loads(request.content)["messages"]
        calls.append(messages)
        material = json.loads(messages[-1]["content"])
        assert material["records"][0]["active_fields"][0]["text"] == thought
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": BODY}}]})

    source = SelfHostedNaturalReplySource(endpoint="https://model.invalid/v1/chat/completions",
        model=QWEN_9B_NATURAL_ALIAS, api_key="synthetic-only", transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, source, None)
    dto = run(service.start(user, parent))
    assert dto["current_observation"]["text"] == BODY
    assert len(calls) == 1


@pytest.mark.parametrize('memo,raw,expected', [
    pytest.param(
        '図書室の蔵書印にある鳥の模様が好きでした。',
        '図書室の蔵書印にある鳥の模様が大好きだったと聞けて、その頃のあなたの気持ちが少し知れた気がします。',
        '図書室の蔵書印にある鳥の模様が好きだったと聞けて、その頃のあなたの気持ちが少し知れた気がします。',
        id='recorded-9b-like'),
    pytest.param(
        '図書室の蔵書印にある鳥の模様が大好きでした。',
        '図書室の蔵書印にある鳥の模様が大好きだったと聞けて、その時の気持ちを Emlis は大切に受け止めています。',
        '図書室の蔵書印にある鳥の模様が大好きだったと聞けて、その時の気持ちを Emlis は大切に受け止めています。',
        id='recorded-9b-love'),
    pytest.param(
        '祖父は古い入場券の裏の星の形が大好きでした。',
        '祖父は古い入場券の裏の星の形が好きだったと聞いて、Emlisもその星を見てみたくなりました。',
        '祖父は古い入場券の裏の星の形が好きだったと聞いて、Emlisもその星を見てみたくなりました。',
        id='other-referent'),
    pytest.param(
        '古い入場券の裏の星の形が大好きでした。',
        '古い入場券の裏の星の形が好きだったと聞いて、Emlisもその星を見てみたくなりました。',
        '古い入場券の裏の星の形が大好きだったと聞いて、Emlisもその星を見てみたくなりました。',
        id='new-scene'),
    pytest.param(
        '祭りの手ぬぐいの藍色が、とても好きでした。',
        '祭りの手ぬぐいの藍色が好きだったと聞いて、その藍色のことを教えてくださって、Emlisもうれしいです。',
        '祭りの手ぬぐいの藍色がとても好きだったと聞いて、その藍色のことを教えてくださって、Emlisもうれしいです。',
        id='written-strong-adverb'),
    pytest.param(
        '海辺の古い案内板の絵が好きでした。',
        '海辺の古い案内板の絵が、すごく好きだったんですね。絵のことを教えてもらえて、Emlisもうれしいです。',
        '海辺の古い案内板の絵が、好きだったんですね。絵のことを教えてもらえて、Emlisもうれしいです。',
        id='ordinary-follow-after-reception'),
    pytest.param(
        '海辺の古い案内板の絵がすごく好きでした。',
        '海辺の古い案内板の絵が、すごく好きだったんですね。絵のことを教えてもらえて、Emlisもうれしいです。',
        '海辺の古い案内板の絵が、すごく好きだったんですね。絵のことを教えてもらえて、Emlisもうれしいです。',
        id='authored-strength-with-follow'),
])
def test_free_initial_past_preference_preserves_degree_in_listener_reply(
        natural_case, qdb, monkeypatch, memo, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    # The two recorded replies are from the fictional 2026-11-25 v31 comparison.
    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1", [parent, memo])
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['pending_question'] is None
    assert result['current_observation']['text'] == expected
    reread = run(_active_application_owner(monkeypatch, source, 'paid').get(user, parent))
    assert reread['revision'] == result['revision']
    assert reread['current_observation'] == result['current_observation']
    receipt = next(e['payload'] for e in run(owner.store.read(user, input_id=parent))['events']
                   if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt.get('provider_reply_text') == (raw if expected != raw else None)
    assert len(calls) == 1


@pytest.mark.parametrize(('memo', 'raw', 'expected'), [
    ('工房で作った琥珀色のしおりが好きでした。', '工房で作った琥珀色のしおりが、とても好きだったんですね。',
     '工房で作った琥珀色のしおりが、好きだったんですね。'),
    ('私は古い切符に印刷された鳥の輪郭が大好きでした。', '古い切符に印刷された鳥の輪郭が好きだったんですね。',
     '古い切符に印刷された鳥の輪郭が大好きだったんですね。'),
    ('木の定規の目盛りが好きでした。', '木の定規の目盛りが大好きだったのですね。',
     '木の定規の目盛りが好きだったのですね。'),
    ('木の定規の目盛りが大好きでした。', '木の定規の目盛りが、すごく好きだったんですね。', None),
    ('木の定規の目盛りが好きでした。', '木の定規が、とても好きだったんですね。', None),
    ('木の定規の目盛りが好きです。', '木の定規の目盛りが、とても好きだったんですね。', None),
    ('木の定規の目盛りが好きでした。', '木の定規の目盛りが、とても好きなんですね。', None),
    ('木の定規の目盛りが好きではなかった。', '木の定規の目盛りが、とても好きだったんですね。', None),
    ('木の定規の目盛りが好きでした。', '木の定規の目盛りが、とても好きではなかったんですね。', None),
    ('「木の定規の目盛りが好きでした。」', '木の定規の目盛りが、とても好きだったんですね。', None),
    ('木の定規の目盛りが好きでした。', '「木の定規の目盛りが、とても好きだったんですね。」', None),
    ('＂窓辺＂が好きでした。', '＂窓辺＂が、とても好きだったんですね。', None),
    ('長' * 240 + 'が大好きでした。', '長' * 240 + 'が好きだったんですね。', None),
    ('祖父は木の定規の目盛りが好きでした。', '祖父は木の定規の目盛りが、とても好きだったんですね。', None),
    ('木の定規の目盛りが好きでした。', 'Emlisは木の定規の目盛りが、とても好きだったんですね。', None),
    ('別の定規は嫌いでした。木の定規の目盛りが好きでした。',
     '木の定規の目盛りが、とても好きだったんですね。', None),
])
def test_initial_preference_preservation_requires_the_same_past_statement(memo, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_mirrored_source)

    request = NaturalReplyInput('source', json.dumps({'current': {'memo': memo}}))
    provider_reply = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    reply = preserve_initial_mirrored_source(provider_reply, request)
    assert reply.text == (expected or raw)
    assert preserve_initial_mirrored_source(reply, request) == reply
    assert preserve_initial_mirrored_source(provider_reply, replace(request, material_json=json.dumps({
        'current': {'memo': memo}, 'past_user_records': [{'memo': memo}]}))) == provider_reply


@pytest.mark.parametrize(('memo', 'raw', 'expected'), [
    ('窓辺の苗に今朝はじめて芽が出たので、私は嬉しかった。',
     '窓辺の苗に今朝はじめて芽が出たことで、あなたは嬉しかったと記録されていますね。',
     '窓辺の苗に今朝はじめて芽が出たので、嬉しかったんですね。'),
    ('終了の合図が鳴ったから、私はほっとした。',
     '終了の合図が鳴ったことで、あなたはほっとしたと記録されていますね。',
     '終了の合図が鳴ったから、ほっとしたんですね。'),
    ('窓辺の苗に母が支柱を立ててくれたので、私は嬉しかった。',
     '窓辺の苗に母が支柱を立ててくれたことについて、嬉しかったという記録を受け取りました。', None),
    ('母が支柱を立てたので、私は嬉しかった。',
     '母が支柱を立てたことで、あなたは嬉しかったと記録されていますね。', None),
    ('私の当番が終わったので、私はほっとした。',
     '私の当番が終わったことで、あなたはほっとしたと記録されていますね。', None),
    ('私自身が終わりを告げたので、私はほっとした。',
     '私自身が終わりを告げたことで、あなたはほっとしたと記録されていますね。', None),
    ('自分の手で直せたので、私はほっとした。',
     '自分の手で直せたことで、あなたはほっとしたと記録されていますね。', None),
    ('今朝芽が出たので、私は嬉しくなかった。',
     '今朝芽が出たことで、あなたは嬉しかったと記録されていますね。', None),
    ('今朝芽が出たので、私は嬉しかった。',
     '昨日芽が出たことで、あなたは嬉しかったと記録されていますね。', None),
    ('今朝芽が出たので、私は嬉しかった。',
     '今朝芽が出たことで、あなたはとても嬉しかったと記録されていますね。', None),
    ('終了の合図が鳴ったので、私は安心しました。',
     '終了の合図が鳴ったことで、あなたは安心しましたと記録されていますね。', None),
    ('「今朝芽が出た」ので、私は嬉しかった。',
     '「今朝芽が出た」ことで、あなたは嬉しかったと記録されていますね。', None),
    ('友人が手順を読んだので、私は安心しました。',
     '友人が手順を読んでくれたので、安心しましたね。', None),
    ('友人が手順を読んだので、私は安心した。',
     '友人が手順を読んでくれたので、安心したんですね。',
     '友人が手順を読んだので、安心したんですね。'),
    ('母が支柱を立ててくれたので、私は嬉しかった。',
     '母が支柱を立ててくれたので、嬉しかったんですね。', None),
    ('姉が直してくれたと聞いたので、私はほっとした。',
     '姉が直してくれたと聞いてくれたので、ほっとしたんですね。', None),
    ('姉がラジオを直したので、私はほっとした。',
     '兄がラジオを直してくれたので、ほっとしたんですね。', None),
    ('姉がラジオを直したので、私はほっとした。',
     '姉がラジオを直してくれたので、嬉しかったんですね。', None),
    ('姉がラジオを直したので、私はほっとした。',
     '姉がラジオを直してくれたので、ほっとしたんですね。よかったです。', None),
    ('前にラジオが壊れた。姉がラジオを直したので、私はほっとした。',
     '姉がラジオを直してくれたので、ほっとしたんですね。', None),
])
def test_initial_reason_preservation_requires_the_same_plain_action_and_feeling(memo, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_mirrored_source)

    request = NaturalReplyInput('source', json.dumps({'current': {'memo': memo}}))
    provider_reply = NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    reply = preserve_initial_mirrored_source(provider_reply, request)
    assert reply.text == (expected or raw)
    assert preserve_initial_mirrored_source(reply, request) == reply
    with_action = replace(request, material_json=json.dumps({'current': {'memo': memo, 'memo_action': '補足'}}))
    assert preserve_initial_mirrored_source(provider_reply, with_action) == provider_reply


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize(('memo', 'raw', 'preserved'), [
    # Captured from the normal 9B provider before each change.
    ('窓辺の苗に今朝はじめて芽が出たので、私は嬉しかった。',
     '窓辺の苗に今朝はじめて芽が出たことで、あなたは嬉しかったと記録されていますね。',
     '窓辺の苗に今朝はじめて芽が出たので、嬉しかったんですね。'),
    ('工房で作った琥珀色のしおりが好きでした。', '工房で作った琥珀色のしおりが、とても好きだったんですね。',
     '工房で作った琥珀色のしおりが、好きだったんですね。'),
    ('古いラジオを姉が直したので、私はほっとした。', '古いラジオを姉が直してくれたので、あなたはほっとしたんですね。',
     '古いラジオを姉が直したので、あなたはほっとしたんですね。'),
])
def test_initial_reception_keeps_original_and_provider_text_on_same_version(
        natural_case, qdb, monkeypatch, tier, memo, raw, preserved):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1", [parent, memo])
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    calls = []

    def infer(request):
        calls.append(json.loads(request.content))
        current, = json.loads(calls[-1]['messages'][-1]['content'])['records']
        assert current['active_fields'][0]['text'] == memo
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw + '\n'}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, source, None)
    service.natural_questions_enabled = False
    dto = run(service.start(user, parent))
    expected = preserved
    assert dto['state'] == 'COMPLETED'
    assert dto['current_observation']['text'] == expected
    assert run(service.get(user, parent)) == dto
    saved = run(service.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo
    receipt, = (event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == raw
    assert len(calls) == 1


@pytest.mark.parametrize(('tier', 'action', 'memo', 'uses_closing_turn'), [
    ('plus', 'skip', 'つらかったんです', True),
    ('plus', 'skip', '今はつらいです。', False),
    ('plus', 'skip', 'とてもつらかったんです。', False),
    ('plus', 'stop', 'つらかったんです', False),
    ('premium', 'skip', 'つらかったんです', True),
])
def test_plus_first_unanswered_skip_closes_only_bare_past_distress(
        natural_case, qdb, monkeypatch, tier, action, memo, uses_closing_turn):
    from cocolon_meaning_experience_engine.natural_reply import (
        FIRST_SKIPPED_DISTRESS_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS, _FIRST_SKIPPED_DISTRESS_REPLY_MESSAGE)

    user, parent, _, _ = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1", [parent, memo])
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    provider_calls = []
    # Fictional November 26 example with a recorded 9B closing response.
    acknowledgement = 'つらかったことを、ここに書いてくださったのですね。' if uses_closing_turn else BODY
    closing = 'お辛い思いをされましたね。'

    def infer(request):
        messages = json.loads(request.content)['messages']
        provider_calls.append(messages)
        content = closing if uses_closing_turn else acknowledgement
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': content}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, provider, 'paid')
    pending = run(service.start(user, parent))
    assert pending['state'] == 'AWAITING_ANSWER'
    assert pending['current_observation'] is None and not provider_calls
    dto = run(service.action(user, pending['thread_id'], action=action,
        question_id=pending['pending_question']['question_id'], expected_revision=pending['revision'],
        idempotency_key='first-skip'))
    assert len(provider_calls) == 1
    assert (provider_calls[0][-1]['content'] == memo) is uses_closing_turn
    assert dto['state'] == 'COMPLETED' and dto['pending_question'] is None
    assert dto['current_observation']['text'] == (closing if uses_closing_turn else BODY)
    if uses_closing_turn:
        assert provider_calls[0][0]['content'].startswith(_FIRST_SKIPPED_DISTRESS_REPLY_MESSAGE)
    assert run(service.get(user, parent)) == dto
    stored = run(service.store.read(user, input_id=parent))
    assert stored['original']['memo'] == memo
    assert all(event['kind'] != 'ANSWER' for event in stored['events'])
    receipt = next(event['payload'] for event in reversed(stored['events'])
                   if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert (receipt.get('writer_context_version') == FIRST_SKIPPED_DISTRESS_CONTEXT_VERSION) is uses_closing_turn


@pytest.mark.parametrize('case', ['captured-opening', 'unwritten-advice', 'grounded'])
def test_plus_feeling_reception_after_first_skip(natural_case, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    memo = '今日はちょっと寂しかったです。'
    # Recorded festival opening; use that same draft to exercise the skip save path.
    captured = ('「今日はちょっと寂しかったです」とおっしゃるその弱々しい悲しみを、Emlis は確かに受け止めました。'
                'あなたのその言葉が、Emlis にも少しだけ寂しさを感じさせてしまいました。')
    opening = '「今日はちょっと寂しかったです」とおっしゃるその悲しみを、Emlis は確かに受け止めました。'
    grounded = '今日はちょっと寂しかったんですね。聞かせてくださったその気持ちを、Emlisは大事に受け止めています。'
    raw = captured if case == 'captured-opening' else grounded
    if case == 'unwritten-advice':
        raw += '今は無理に前を向かなくていいですよ。'
    expected = opening if case == 'captured-opening' else grounded
    user, parent, _, _ = natural_case
    assert 'code' not in qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    assert 'code' not in qdb.query("update public.emotions set memo=$2,memo_action='',"
        "emotions=array['悲しみ'],emotion_details=$3 where id=$1",
        [parent, memo, json.dumps([dict(type='悲しみ', strength='weak')])])
    calls = []

    def respond(request):
        calls.append(request)
        body = captured if len(calls) == 1 else raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(respond))
    service = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    opened = run(service.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert _archived_text(service, user, parent, opened) == opening
    skip = dict(action='skip', question_id=opened['pending_question']['question_id'],
                expected_revision=opened['revision'], idempotency_key='skip-feeling-reception')
    skipped = run(service.action(user, opened['thread_id'], **skip))
    assert skipped['state'] == 'COMPLETED' and skipped['issued_count'] == 1
    assert skipped['pending_question'] is None and not skipped['answer_saved']
    assert skipped['current_observation']['text'] == expected
    assert [event['is_current'] for event in skipped['timeline'] if event['kind'] == 'OBSERVATION'] == [False, True]
    assert run(service.get(user, parent)) == skipped
    replay = run(service.action(user, opened['thread_id'], **skip))
    assert replay['current_observation'] == skipped['current_observation']
    assert replay['pending_question'] is None and replay['issued_count'] == 1 and len(calls) == 2
    assert 'emlis_plus_initial_pair' not in json.loads(calls[1].content)


def test_first_skipped_distress_excludes_past_negation():
    from cocolon_meaning_experience_engine.natural_reply import _BARE_PAST_DISTRESS

    assert _BARE_PAST_DISTRESS.fullmatch('つらくなかったです。') is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_first_unanswered_skip_only_passes_current_input(natural_case, qdb, monkeypatch, tier):
    from cocolon_meaning_experience_engine import natural_reply

    user, parent, prior_owner, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    memo = 'つらかったんです。'
    past_memo = '先週の会議はつらかったんです。'
    qdb.query('update public.emotions set memo=$2 where id=$1', [parent, memo])
    past = insert_past(qdb, user, past_memo)
    service = _active_application_owner(monkeypatch, prior_owner.natural_reply_source, 'true')
    initial = run((prior_owner if tier == 'free' else service).start(user, parent))
    assert initial['state'] == 'AWAITING_ANSWER', initial
    if tier == 'free':
        assert json.loads(calls[0].material_json)['past_user_records'] == []
    else:
        assert initial['current_observation'] is None and not calls

    def reject_frame_lookup(*_args):
        raise AssertionError('first unanswered skip must omit even current-entry frame feedback')

    monkeypatch.setattr(natural_reply, '_frame_feedback_material', reject_frame_lookup)

    final = run(service.action(user, initial['thread_id'], action='skip',
        question_id=initial['pending_question']['question_id'], expected_revision=initial['revision'],
        idempotency_key='skip-with-owned-history'))
    assert final['state'] == 'COMPLETED' and final['body_state'] == 'FINAL', final
    final_material = json.loads(calls[-1].material_json)
    assert final_material['current']['memo'] == memo
    assert final_material['past_user_records'] == final_material['user_frame_feedback'] == []
    assert past_memo not in (calls[-1].writer_material_json or '')
    assert run(service.get(user, parent)) == final
    if tier != 'free':
        qdb.query('delete from public.emotions where id=$1', [past])
        reread = run(service.get(user, parent))
        assert reread['current_observation'] == final['current_observation']
        assert [e['event_id'] for e in reread['timeline'] if e['kind'] == 'OBSERVATION'] == [
            final['current_observation']['event_id']]
        qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
        assert run(service.get(user, parent))['current_observation'] == final['current_observation']
    assert len(calls) == 1 + (tier == 'free')


@pytest.mark.parametrize(('tier', 'raw', 'expected'), [
    ('plus', 'これからのことに不安があるのですね。どんなことが不安ですか。', 'これからのことに不安があるのですね。'),
    ('plus', 'これからのことに不安があるのですね。\n「これから」について、どんなことが不安ですか？',
     'これからのことに不安があるのですね。'),
    ('plus', 'どんなことが不安ですか。', 'source'),
    ('plus', '何が気になりますか？\nどんなことが不安ですか。', 'source'),
    ('plus', 'これからのことに不安があるのですね。「どんなことが不安ですか？」', None),
    ('plus', 'どんなことが不安ですか。これからのことに不安があるのですね。', None),
    ('free', 'これからのことに不安があるのですね。どんなことが不安ですか。', None),
])
def test_only_prepared_plus_concern_can_recover_generated_opening_question(
        natural_case, qdb, monkeypatch, tier, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        CURRENT_RECEPTION_VOICE_VERSION, QWEN_9B_NATURAL_ALIAS, UNSPECIFIED_CONCERN_CONTEXT_VERSION,
    )

    user, parent, _, _ = natural_case
    anchor = 'これからのことが漠然と不安です'
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, f'{anchor}。', ''])
    sent = []

    def transport(request):
        sent.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    rolled_back = False

    async def rpc(name, payload, **kwargs):
        nonlocal rolled_back
        if not rolled_back and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', ())):
            rolled_back = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    pending = run(owner.start(user, parent))
    assert len(sent) == 1 and not pending['pending_question']
    saved = run(owner.store.read(user, input_id=parent))
    receipts = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    if expected is None:
        assert pending['state'] == 'RESPONSE_FAILED' and not receipts
        return
    if expected == 'source':
        expected = f'「{anchor}」と伝えてくださったことを、Emlisは大切に受け止めています。'
    assert pending['can_retry']
    receipt, = receipts
    assert receipt['reply']['text'] == expected
    assert receipt['recipient_voice_version'] == CURRENT_RECEPTION_VOICE_VERSION
    assert receipt['writer_context_version'] == UNSPECIFIED_CONCERN_CONTEXT_VERSION
    assert receipt['writer_messages_sha256'] == sha256(json.dumps(sent[0],
        ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    result = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-prepared-concern-opening',
        operation_id=pending['operation_id']))
    assert result['state'] == 'AWAITING_ANSWER' and result['issued_count'] == 1
    assert _archived_text(owner, user, parent, result) == expected
    assert result['pending_question']['text'] == '「これから」について、どんなことが不安ですか？'
    assert run(owner.get(user, parent)) == result
    assert len(sent) == 1


@pytest.mark.parametrize(('memo', 'raw', 'expected', 'question'), [
    ('この先のことがまだ少し不安です。',
     'この先のことが少し不安だと感じているんですね。その弱々しい不安の気持ち、Emlis も確かに受け取りました。'
     '今はまだ先が見えないからこそ、そんな小さな不安が生まれるのかもしれません。',
     'この先のことがまだ少し不安だと感じているんですね。その不安な気持ち、Emlis も確かに受け取りました。',
     '「この先」について、どんなことが不安ですか？'),
    ('将来について少し不安です。',
     '将来について少し不安なんですね。その弱々しい気持ち、Emlisにも伝わりました。'
     '\n先が見通せないので、その不安が湧いてくるのかもしれませんね。',
     '将来について少し不安なんですね。その気持ち、Emlisにも伝わりました。',
     '「将来」について、どんなことが不安ですか？'),
    ('今後がまだ少し不安です。',
     '今後がまだ少し不安なんですね。その気持ちをEmlisは受け止めています。', None,
     '「今後」について、どんなことが不安ですか？'),
    ('今後がとても不安です。',
     '今後がとても不安なんですね。その気持ちをEmlisは受け止めています。', None,
     '「今後」について、どんなことが不安ですか？'),
    ('今後がまだ少し不安です。',
     '今後がまだ少し不安なんですね。「今はまだ先が見えないからこそ、そんな小さな不安が生まれるのかもしれません。」',
     None, '「今後」について、どんなことが不安ですか？'),
    ('次の予定が見通せないので、この先のことがまだ少し不安です。',
     '次の予定が見通せないので、この先のことがまだ少し不安なんですね。'
     'その不安を聞かせてくださって、ありがとうございます。', None, None),
], ids=['actual-plus', 'another-topic', 'authored-mild', 'authored-strong', 'quoted-tail', 'authored-cause'])
def test_plus_current_concern_saves_authored_qualifiers_without_inventing_a_reason(
        natural_case, qdb, monkeypatch, memo, raw, expected, question):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, UNSPECIFIED_CONCERN_CONTEXT_VERSION,
    )

    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,memo_action='',category=array['生活'],"
              "emotions=array['不安'],emotion_details=$3 where id=$1",
              [parent, memo, json.dumps([dict(type='不安', strength='weak')], ensure_ascii=False)])
    sent = []

    def transport(request):
        sent.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == ('AWAITING_ANSWER' if question else 'COMPLETED'), opened
    assert opened['issued_count'] == (1 if question else 0)
    if question:
        assert opened['pending_question']['text'] == question
    text = expected or raw
    assert _archived_text(owner, user, parent, opened) == text
    assert run(owner.get(user, parent)) == opened
    stored = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in stored['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    if question:
        assert receipt.get('writer_context_version') == UNSPECIFIED_CONCERN_CONTEXT_VERSION
    assert receipt['reply']['text'] == text
    assert receipt.get('provider_reply_text') == (raw if expected else None)
    assert stored['original']['memo'] == memo
    assert len(sent) == 1



@pytest.mark.parametrize(('tier', 'memo', 'uses_captured', 'repair'), [
    ('free', '今日はうれしいです。', True, True),
    ('free', '今日は少しうれしかったです。', True, True),
    ('free', '温かい雰囲気の中で一日を過ごせたことがうれしかったです。', True, False),
    ('free', '今日はうれしいです。', False, False),
    ('plus', '今日はうれしいです。', True, True),
], ids=['free-captured', 'free-authored-degree', 'free-authored-day', 'free-grounded', 'plus-captured'])
def test_standalone_joy_reply_keeps_the_recorded_scope(natural_case, qdb, monkeypatch, tier, memo, uses_captured, repair):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    # Captured Plus reply from job-dc8eof2fngtc738qc3ng; Free uses the same source in replay.
    captured = ('今日は、生活の中で「うれしい」という気持ちを抱いた記録ですね。'
                'その喜びが、中程度の強さで穏やかに感じ取れているように読めます。'
                'Emlis も、そんな温かい一日を過ごされたことを心から嬉しく思います。\n')
    raw = captured if uses_captured else '今日のうれしさを聞かせてもらえて、Emlisもうれしいです。'
    expected = (f'「{memo.removesuffix("。")}」と書いてくれたんですね。'
                'その喜びを聞けて、Emlisもうれしいです。') if repair else raw.strip()
    user, parent, _, _ = natural_case
    assert 'code' not in qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    details = json.dumps([dict(type='喜び', strength='medium')])
    assert 'code' not in qdb.query("update public.emotions set memo=$2,memo_action='',category=array['生活'],"
        "emotions=array['喜び'],emotion_details=$3 where id=$1", [parent, memo, details])
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(respond))
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == ('AWAITING_ANSWER' if tier == 'plus' else 'COMPLETED')
    assert opened['issued_count'] == (1 if tier == 'plus' else 0)
    assert _archived_text(owner, user, parent, opened) == expected
    assert run(owner.get(user, parent)) == opened and len(calls) == 1


@pytest.mark.parametrize('memo,emotion,raw,expected_follow', [
    ('今日はちょっと寂しかったです。', '悲しみ',
     'とおっしゃるその弱々しい悲しみを、Emlis は確かに受け止めました。'
     'あなたのその言葉が、Emlis にも少しだけ寂しさを感じさせてしまいました。',
     'とおっしゃるその悲しみを、Emlis は確かに受け止めました。'),
    ('今は少し怖いです。', '不安',
     'という弱々しいお気持ちが、Emlisにも伝わりました。Emlisは、ここでお話をうかがいます。',
     'というお気持ちが、Emlisにも伝わりました。Emlisは、ここでお話をうかがいます。'),
    ('今日はとても悲しかったです。', '悲しみ',
     'と聞いて、Emlisも胸が痛みました。', 'と聞いて、Emlisも胸が痛みました。'),
    ('今は少し不安です。', '不安',
     'とおっしゃるその気持ち、Emlis も受け取ります。生活の中でそんな不安が湧いてくるのは、とても自然なことだと思います。'
     '今は無理に前を向かなくていいですよ。',
     'とおっしゃるその気持ち、Emlis も受け取ります。生活の中でそんな不安が湧いてくるのは、とても自然なことだと思います。'),
    ('今はとても悲しいです。', '悲しみ',
     'と伝えてくださったお気持ち、Emlisは受け止めました。Emlisはここでお話をうかがいます。'
     '\n無理に明るく振る舞う必要はありません。',
     'と伝えてくださったお気持ち、Emlisは受け止めました。Emlisはここでお話をうかがいます。'),
    ('今は少し怖いです。', '不安',
     'というお気持ちが、Emlisにも伝わりました。「無理に前を向かなくていいですよ。」',
     'というお気持ちが、Emlisにも伝わりました。「無理に前を向かなくていいですよ。」'),
    ('今日も少し不安でした。', '不安',
     'というあなたの言葉を受け取って、Emlis もその弱々しい不安の重みを感じました。',
     'と伝えてくださったことを、Emlisは大切に受け止めています。'),
    ('今日はちょっと寂しかったです。', '悲しみ',
     'とお話しくださって、Emlisもその寂しさの重みを感じました。',
     'とお話しくださって、Emlisはその寂しさを受け止めています。'),
    ('今日はとても悲しかったです。', '悲しみ',
     'とお話しくださって、Emlisもその悲しみの重みを感じました。',
     'とお話しくださって、Emlisもその悲しみの重みを感じました。'),
    ('今は少し怖いです。', '不安',
     'とお話しくださったんですね。「Emlisもその怖さの重みを感じました。」',
     'とお話しくださったんですね。「Emlisもその怖さの重みを感じました。」'),
], ids=['actual-festival', 'another-feeling', 'listener-voice', 'actual-harbor',
        'different-advice-ending', 'quoted-advice', 'actual-postal-opening',
        'different-slight-feeling', 'explicit-strong-feeling', 'quoted-weight'])
def test_plus_feeling_question_receives_authored_strength_without_diminishing_person(
        natural_case, qdb, monkeypatch, memo, emotion, raw, expected_follow):
    from cocolon_meaning_experience_engine.natural_reply import (
        INITIAL_STANDALONE_FEELING_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION,
    )

    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,emotions=array[$3]::text[],emotion_details=$4 where id=$1",
        [parent, memo, emotion, json.dumps([dict(type=emotion, strength='weak')])])
    if memo == '今は少し不安です。':
        older = insert_past(qdb, user, 'この先のことがまだ少し不安です。')
        qdb.query("update public.emotions set category=array['生活'],emotions=array['不安'],"
                  "emotion_details=$3 where id in ($1,$2)",
                  [parent, older, json.dumps([dict(type='不安', strength='weak')])])
    else:
        insert_past(qdb, user, '昨日の会議が終わってから、少し悲しかったです。怖さもありました。')
    excerpt = f'「{memo.removesuffix("。")}」'
    original = excerpt + raw
    expected = excerpt + expected_follow
    sent = []

    def provider(request):
        sent.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': original}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    service = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(service.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1, opened
    assert _archived_text(service, user, parent, opened) == expected
    assert run(service.get(user, parent)) == opened
    saved = run(service.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    context = (SOURCE_CONTEXT_VERSION if memo in {'今は少し怖いです。', '今はとても悲しいです。',
                                                  '今日も少し不安でした。'}
               else INITIAL_STANDALONE_FEELING_CONTEXT_VERSION)
    assert receipt['writer_context_version'] == context
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (original if expected != original else None)
    assert len(sent) == 1


@pytest.mark.parametrize('tier,route,memo,action,expected,body', [
    ('plus', 'answer', '気がかりは残っている。この先がまだ不安だからだ。', '今後を考えた。',
     '「この先」について、どんなことが不安ですか？', 'この先への不安が残っているのですね。'),
    ('plus', 'skip', '今後が不安です。', '',
     '「今後」について、どんなことが不安ですか？', '今後への不安があるのですね。'),
    ('premium', 'answer', '今日は気分が良い。仕事の問題が解決したからだろう。', '自宅で働く予定になった。',
     '「仕事」のことで、どんな問題が解決したんですか？', '仕事の問題が解決した日の、気分の変化を受け取りました。'),
    ('free', 'final', '将来が不安だ。', '将来のことを考えた。',
     None, '将来のことを考えるなかで、不安が残っているのですね。'),
    ('premium', 'legacy_off', '今後が不安です。', '',
     '「今後」について、どんなことが不安ですか？', '今後への不安があるのですね。'),
])
def test_unspecified_concern_asks_and_rereads_without_borrowing_past_details(
        natural_case, qdb, monkeypatch, tier, route, memo, action, expected, body):
    from cocolon_meaning_experience_engine.natural_reply import (
        CURRENT_RECEPTION_VOICE_VERSION, QWEN_9B_NATURAL_ALIAS, RECIPIENT_VOICE_VERSION,
        UNSPECIFIED_CONCERN_CONTEXT_VERSION)

    user, parent, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,receive_emlis_questions=$4 where id=$1',
        [parent, memo, action, route != 'legacy_off'])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',array['仕事'],array['不安'],$4)",
        [str(uuid4()), user, '会費の請求が不安だった。', json.dumps([dict(type='不安', strength='medium')])])
    calls = []
    answer_text = '来月から家賃が上がることです。'
    answered_body = '来月から家賃が上がるとお話しくださったんですね。'

    def infer(request):
        messages = json.loads(request.content)['messages']
        calls.append(messages)
        content = answered_body if route == 'answer' else body
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': content}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(service.start(user, parent))
    assert initial['state'] == ('AWAITING_ANSWER' if expected else 'COMPLETED'), initial
    assert run(service.get(user, parent)) == initial
    if expected:
        assert initial['current_observation'] is None and not calls
    else:
        assert initial['current_observation']['text'] == body
    final = initial
    if expected:
        question = initial['pending_question']
        assert question['text'] == expected
        args = dict(question_id=question['question_id'], expected_revision=initial['revision'],
                    idempotency_key='respond-to-unspecified-concern')
        if route == 'answer':
            final = run(service.answer(user, initial['thread_id'], answer_text=answer_text, **args))
        else:
            final = run(service.action(user, initial['thread_id'], action='skip', **args))
        assert final['state'] == 'COMPLETED', final
        assert final['current_observation']['text'] == (answered_body if route == 'answer' else body)
        assert run(service.get(user, parent)) == final
    assert len(calls) == 1
    saved = run(service.store.read(user, input_id=parent))
    receipts = [e['payload'] for e in saved['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert len(receipts) == len(calls)
    for index, (messages, receipt) in enumerate(zip(calls, receipts, strict=True)):
        writer = json.loads(messages[-1]['content'])
        assert writer['source_context_version'] == UNSPECIFIED_CONCERN_CONTEXT_VERSION
        assert [record['scope'] for record in writer['records']] == ['CURRENT_INPUT']
        assert '会費' not in messages[-1]['content']
        reception_voice = tier in {'plus', 'premium'} and (not expected or route == 'answer')
        assert receipt['recipient_voice_version'] == (
            CURRENT_RECEPTION_VOICE_VERSION if reception_voice else RECIPIENT_VOICE_VERSION)
        assert ('選択欄の強度やカテゴリの名前を読み上げたり' in messages[0]['content']) is reception_voice
        assert ('回答を受けたときは、そこで分かったことを一度受け止め' in messages[0]['content']) is reception_voice
    assert 'PRE_QUESTION' not in calls[0][-1]['content']
    if route == 'answer':
        assert answer_text in calls[0][-1]['content'] and expected in calls[0][-1]['content']
    stored = run(service.store.read(user, input_id=parent))
    assert sum(event['kind'] == 'QUESTION' for event in stored['events']) == bool(expected)
    assert sum(event['kind'] == 'ANSWER' for event in stored['events']) == (route == 'answer')


@pytest.mark.parametrize('memo,action', [
    ('来月から仕事が減ると聞いて、将来が不安だ。', ''),
    ('将来が不安ではない。', ''),
    ('弟は将来が不安だ。', ''),
    ('将来が不安だ。収入が落ちるからだ。', ''),
    ('将来が不安だ。', '賃料と毎月の収入を見直した。'),
    ('今日は気分が良い。納期が決まって仕事の問題が解決した。', ''),
])
def test_unspecified_concern_does_not_ask_about_already_supported_or_other_persons_sources(memo, action):
    from cocolon_meaning_experience_engine.emlis_question import unspecified_concern_focus

    assert unspecified_concern_focus({'memo': memo, 'memo_action': action}) is None


@pytest.mark.parametrize(('action', 'issued'), [
    ('解決したのは、水曜の引き継ぎの担当が決まっていなかったことです。', 0),
    ('その問題は、文化祭の準備で使う教室が足りなかったことでした。', 0),
    ('水曜の引き継ぎの担当が決まりました。', 1),
    ('解決したのは、その問題です。', 1),
    ('解決したのは、引き継ぎのことかもしれないです。', 1),
    ('同僚は「解決したのは、担当のことです」と言いました。', 1),
])
def test_plus_home_checks_both_fields_before_asking_what_was_resolved(
        natural_case, qdb, monkeypatch, action, issued):
    user, parent, _, _ = natural_case
    memo = ('今日はほっとした。学校の問題が解決したからです。'
            if '文化祭' in action else '今日はほっとした。仕事の問題が解決したからです。')
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json)['current'])
        return NaturalReply('ほっとされたことがEmlisにも伝わりました。', 'synthetic', material.source_prefix_ref)

    service = _active_application_owner(monkeypatch, provider, 'paid')
    result = run(service.start(user, parent))

    assert result['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert result['issued_count'] == issued
    assert bool(result['pending_question']) == bool(issued)
    assert run(service.get(user, parent)) == result
    if issued:
        assert result['current_observation'] is None and not calls
    else:
        assert len(calls) == 1 and calls[0]['memo'] == memo and calls[0]['memo_action'] == action


def test_plus_can_answer_previously_issued_problem_detail_question(natural_case, qdb, monkeypatch):
    from test_emlis_q2_application import answer
    from cocolon_meaning_experience_engine import emlis_question

    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [
        parent, '今日はほっとした。仕事の問題が解決したからです。',
        '解決したのは、水曜の引き継ぎの担当が決まっていなかったことです。'])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        text = ('ほっとされたことがEmlisにも伝わりました。' if len(calls) == 1 else
                '担当の方が決まって、ほっとされたのですね。')
        return NaturalReply(text, 'synthetic', material.source_prefix_ref)

    service = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    with monkeypatch.context() as previous_version:
        previous_version.setattr(emlis_question, '_RESOLVED_PROBLEM_DETAIL', re.compile(r'(?!)'))
        opened = run(service.start(user, parent))
    question_id = opened['pending_question']['question_id']
    result = run(answer(service, user, opened, '水曜の引き継ぎの担当が決まりました。'))

    assert result['state'] == 'COMPLETED' and result['issued_count'] == 1 and result['answer_saved']
    assert result['current_observation']['text'] == '担当の方が決まって、ほっとされたのですね。'
    assert run(service.get(user, parent)) == result
    saved = run(service.store.read(user, input_id=parent))
    answered, = [event for event in saved['events'] if event['kind'] == 'ANSWER']
    assert answered['question_id'] == question_id
    assert len(calls) == 2


@pytest.mark.parametrize(('source_state', 'wording', 'legacy'), [
    ('問題が落ち着いた', '問題が落ち着いたんですか？', False),
    ('悩みが落ち着いたと思う', '悩みが落ち着いたと思いましたか？', False),
    ('問題が解決したようだ', '問題が解決したように感じましたか？', False),
    ('問題が解決したからだろう', '問題が解決したんですか？', False),
    ('悩みが落ち着いたと思う', '問題が解決したんですか？', True),
])
def test_plus_home_problem_question_preserves_the_authored_state_and_accepts_old_wording(
        natural_case, qdb, monkeypatch, source_state, wording, legacy):
    from test_emlis_q2_application import answer
    from cocolon_meaning_experience_engine import emlis_question

    user, parent, _, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1", [
        parent, f'今日はほっとした。仕事の{source_state}。'])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        text = '担当の方が決まったと教えてくださったのですね。'
        return NaturalReply(text, 'synthetic', material.source_prefix_ref)

    service = _active_application_owner(monkeypatch, provider, 'paid')
    focus = emlis_question.unspecified_concern_focus
    with monkeypatch.context() as previous:
        if legacy:
            previous.setattr(emlis_question, 'unspecified_concern_focus',
                             lambda original: focus(original, legacy_problem_prompt=True))
        opened = run(service.start(user, parent))
    question = opened['pending_question']
    assert opened['current_observation'] is None and not calls
    assert question['text'] == '「仕事」のことで、どんな' + wording
    assert run(service.get(user, parent)) == opened
    result = run(answer(service, user, opened, '水曜の引き継ぎの担当が決まりました。'))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 1 and result['answer_saved']
    assert result['current_observation']['text'] == '担当の方が決まったと教えてくださったのですね。'
    assert run(service.get(user, parent)) == result
    saved = run(service.store.read(user, input_id=parent))
    answered, = [event for event in saved['events'] if event['kind'] == 'ANSWER']
    assert answered['question_id'] == question['question_id']
    assert len(calls) == 1


@pytest.mark.parametrize('ability,follow,action,accepted', [
    ('使えない', '隣室の利用制限が解除されたことで、安心されたのですね。', '', False),
    ('使えない', '明日は使えると知った今朝のお話を聞けて嬉しいです。', '', False),
    ('使える', '明日は利用できないと聞いて、ほっとされたのですね。', '', False),
    ('使えない', '明日は使えなくなったと聞いたときのこと、Emlisは受け取りました。', '', False),
    ('使える', '明日、隣の部屋を使えることをご存知になり、心が安らぐことができたのですね。'
     'その平穏な気持ち、Emlis は心から喜んでおります。', '', True),
    ('使えない', '今朝、明日の隣の部屋が使えないと知らされ、あなたがほっとされたその気持ち、'
     'Emlis は心から喜びます。その平穏な安堵が、あなたにとってどれほど大切なものだったのか、'
     'その一点を捉えられたことに感謝します。', '', True),
    ('使えない', '資料室の利用制限が解除されたという知らせも受け取りました。',
     '私は資料室の利用制限が解除されたという掲示を読みました。', True),
])
def test_initial_notice_reception_preserves_the_normal_writer_and_admitted_record(
        natural_case, qdb, monkeypatch, ability, follow, action, accepted):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = f'明日は隣の部屋を{ability}と今朝知らされ、私はほっとしました。'
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    calls = []

    def infer(request):
        wire = json.loads(request.content)
        calls.append(wire)
        assert wire['model'] == QWEN_9B_NATURAL_ALIAS
        assert 'candidate_format' not in wire
        assert 'availability' not in wire['messages'][-1]['content']
        records = json.loads(wire['messages'][-1]['content'])['records']
        current, = records
        assert current['active_fields'][0]['text'] == memo
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': follow}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(infer))
    service = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    service.natural_questions_enabled = False
    dto = run(service.start(user, parent))
    assert dto['state'] == ('COMPLETED' if accepted else 'RESPONSE_FAILED')
    observation = dto['current_observation']
    assert (observation['text'] if observation else None) == (follow if accepted else None)
    reread = run(service.get(user, parent))
    assert reread['current_observation'] == observation and reread['revision'] == dto['revision']
    saved = run(service.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo and saved['original']['memo_action'] == action
    receipts = [event for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert bool(receipts) == accepted
    assert len(calls) == 1


@pytest.mark.parametrize("case", ("time_shift", "another_scene", "both_now", "already_separate",
                                 "measured_gap", "same_source_clean"))
def test_free_preserves_the_time_of_past_joy_and_current_sadness(natural_case, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    earlier = "部活の帰りに友人と笑い合えた"
    current = "もう集まれない"
    past = "昔は"
    joy = "うれしかった"
    if case == "another_scene":
        earlier = "草野球で仲間と声を掛け合えた"
        current = "引っ越しで同じチームに通えなくなった"
        past = "あの頃は"
        joy = "嬉しかった"
    if case in ("measured_gap", "same_source_clean"):
        earlier = "子ども会の帰り道に友人と話せた"
        current = "会う機会が少ない"
        past = "あの頃は"
    memo = f"{past}、{earlier}のが{joy}。今は、{current}ことが寂しい。"
    conflated = (f"{earlier}のが{joy}んですね。今も、そのうれしさと、"
                 f"{current}寂しさの両方を感じているんですね。"
                 "Emlisも、その二つの気持ちを受け止めています。")
    if case == "another_scene":
        conflated = (f"{earlier}のが{joy}んですね。今も、その喜びと{current}ことの寂しさ"
                     "の両方を感じているんですね。\nEmlis もその両方の気持ちを受け止めています。")
    if case == "measured_gap":
        conflated = ("あの頃、子ども会の帰り道で友人と話せたことがうれしかったという気持ち、Emlisもよく分かります。"
                     "今は会う機会が少ないことが寂しいと書かれていて、その寂しさが中程度の強さで感じられているのですね。"
                     "昔のあの温かい時間と、今の少し寂しい現実のギャップが、とても切なく響いているようです。")
    separate = (f"{past}、{earlier}のが{joy}んですね。"
                f"今は、{current}ことが寂しいと聞いて、その気持ちもEmlisは心に留めています。")
    if case == "both_now":
        # Here the writer explicitly confirms that joy is still present.
        memo += "今も、そのうれしさは残っている。"
    reply_text = separate if case == "already_separate" else conflated
    expected = conflated if case == "both_now" else separate
    if case == "same_source_clean":
        reply_text = expected = ("あの頃は、子ども会の帰り道に友人と話せたのがうれしかったんですね。"
                                 "今は会う機会が少ないことが寂しいと聞いて、Emlisはその気持ちも大事に受け止めています。")
    user, parent, _, _ = natural_case
    emotions = ["悲しみ"] if case in ("measured_gap", "same_source_clean") else ["喜び", "悲しみ"]
    details = json.dumps([dict(type=emotion, strength="medium") for emotion in emotions])
    assert "code" not in qdb.query(
        "update public.emotions set memo=$2, memo_action='', emotions=$3, emotion_details=$4 where id=$1",
        [parent, memo, emotions, details],
    )
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": reply_text}}]})

    source = SelfHostedNaturalReplySource(
        endpoint="https://model.invalid/v1/chat/completions", model=QWEN_9B_NATURAL_ALIAS,
        api_key="synthetic-only", transport=httpx.MockTransport(respond),
    )
    owner = _active_application_owner(monkeypatch, source, "paid")
    saved = run(owner.start(user, parent))
    assert saved["state"] == "COMPLETED" and saved["issued_count"] == 0
    assert saved["current_observation"]["text"] == expected
    assert run(owner.get(user, parent)) == saved and len(calls) == 1


@pytest.mark.parametrize('scene', ('timed_feelings', 'reported_speech'))
@pytest.mark.parametrize('provider_grounded', (False, True), ids=('ungrounded', 'already-grounded'))
def test_free_initial_keeps_authored_timing_and_speaker_scope(
        natural_case, qdb, monkeypatch, scene, provider_grounded):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    if scene == 'timed_feelings':
        memo = ('昨日、合唱の練習でいつもの席が空いていて寂しかったです。'
                '今朝、録音した音源を再生したら、声がきれいに重なってうれしかったです。')
        action = '夜に玄関の箱へ手袋を入れました。'
        details = [('悲しみ', 'weak'), ('喜び', 'medium')]
        grounded = '今朝、録音した音源を再生したら、声がきれいに重なってうれしかったのですね。'
        raw = ('今朝録音した音源で寂しさがうれしさに変わったのですね。'
               '夜に箱へ手袋を入れたことも、一日の締めくくりとして穏やかに感じられたようです。')
        repaired = ('昨日は、合唱の練習でいつもの席が空いていて寂しかったのですね。'
                    '今朝、録音した音源を再生したら、声がきれいに重なってうれしかったと聞いて、'
                    'その喜びがEmlisにも伝わってきました。\n\n夜に玄関の箱へ手袋を入れたのですね。')
    else:
        memo = ('展示会の準備で、係の人は「新しい会場が楽しみ」と話していました。'
                '私は搬入口が分かるか不安です。')
        action = ''
        details = [('不安', 'strong')]
        grounded = '係の方は新しい会場を楽しみにしていて、ご自身は搬入口が分かるか不安なのですね。'
        raw = ('係の人から「新しい会場が楽しみ」と言われたのですね。'
               '搬入口が分かるかという不安は、皆を想うあなたの優しさの表れです。')
        repaired = ('展示会の準備で、係の人は、新しい会場が楽しみと話していたのですね。'
                    'ご自身は、搬入口が分かるか、とても不安なのですね。')
    reply_text = grounded if provider_grounded else raw
    expected = grounded if provider_grounded else repaired
    user, parent, _, _ = natural_case
    assert 'code' not in qdb.query(
        'update public.emotions set memo=$2, memo_action=$3, emotions=$4, emotion_details=$5 where id=$1',
        [parent, memo, action, [emotion for emotion, _ in details],
         json.dumps([dict(type=emotion, strength=strength) for emotion, strength in details])],
    )
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [{
            'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': reply_text}}]})

    source = SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(respond),
    )
    owner = _active_application_owner(monkeypatch, source, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved and len(calls) == 1


@pytest.mark.parametrize('memo,emotions,action,eligible', [
    ('庭で花が咲いて、うれしかったです。', ['喜び'], '郵便を受け取りました。', True),
    ('明日の帰り道が暗くなるか少し不安です。', ['不安'], '窓を開けた。', True),
    ('朝に連れが来なくて寂しかったです。', ['悲しみ'], '紙をそろえました。', True),
    ('花壇でいつもの花を見かけなくて、少しさみしかったです。', ['悲しみ'], '靴をしまいました。', True),
    ('来週の見学の集合場所が分かるかとても不安です。', ['不安'], 'タオルをたたみました。', True),
    ('図書館で新しいカードを受け取れるか不安です。', ['不安'], '天気予報を見た。', True),
    ('朝に連れが来なくて寂しかったです。昨日は楽しかったです。', ['悲しみ'], '紙をそろえました。', False),
    ('朝に連れが来なくて寂しかったです。', ['悲しみ', '喜び'], '紙をそろえました。', False),
    ('朝に連れが来なくて寂しかったです。', ['悲しみ'], '悲しみを落ち着けるために紙をそろえました。', False),
    ('朝に連れが来なくて寂しかったです。', ['悲しみ'], '', False),
    ('参加したいけれど、集合場所が分かるか不安です。', ['不安'], '天気予報を見た。', False),
    ('隣の人は「集合場所が分かるか不安です」と話した。', ['不安'], '天気予報を見た。', False),
    ('図書館で新しいカードを受け取れるか不安です。', ['自己理解'], '天気予報を見た。', False),
])
def test_compact_free_initial_requires_one_authored_feeling_and_completed_action(memo, emotions, action, eligible):
    from cocolon_meaning_experience_engine.natural_reply import compact_free_initial_source

    original = {'memo': memo, 'memo_action': action, 'emotions': emotions}
    assert bool(compact_free_initial_source(original)) is eligible


@pytest.mark.parametrize(('memo', 'action', 'raw', 'expected', 'issued'), [
    ('写真の展示に誘われた際に少し寂しかった。', '古い額縁を棚に戻しました。',
     '写真の展示に誘われたけれど、少し寂しく感じたこと、Emlisは受け止めました。'
     'その気持ちのせいか、古い額縁を棚に戻したという行動も、何かを閉じ込めるような静かな決意のように読めますね。',
     '写真の展示に誘われた際は、少し寂しかったんですね。古い額縁を棚に戻しましたね。', 1),
    ('会議の順番を変更すると伝えられたとき、少し重かった。'
     '重かったのは、先に資料を確認しておきたかったからです。', '見出しを三つ書きました。',
     '会議の順番変更の知らせが少し重く感じたこと、Emlisはよく分かります。'
     '先に資料を確認しておきたかったというその切実な気持ちと、実際に三つの見出しを書き進めた行動の間に、'
     '少し距離が生まれてしまったような感覚が伝わってきます。',
     '先に資料を確認しておきたかったから、会議の順番を変更すると伝えられたときは、少し重かったんですね。'
     '見出しを三つ書きましたね。', 0),
], ids=['unwritten-determination', 'unwritten-distance'])
def test_plus_does_not_supply_a_relationship_between_separate_fields(
        natural_case, qdb, monkeypatch, memo, action, raw, expected, issued):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, calls = natural_case
    assert 'code' not in qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    assert 'code' not in qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1',
                                  [parent, memo, action])

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    started = run(owner.start(user, parent))
    assert (started['issued_count'], _archived_text(owner, user, parent, started)) == (issued, expected)
    assert (started['original']['memo'], started['original']['memo_action']) == (memo, action)
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('scene', ('timed_feelings', 'reported_speech', 'remembered_visit',
                                   'uncertain_presentation', 'later_reading', 'activity'))
def test_standard_free_pair_uses_the_existing_writer_with_tier_bound_admission(
        natural_case, qdb, monkeypatch, tier, scene):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    if scene == 'timed_feelings':
        memo = ('昨日、合唱の練習でいつもの席が空いていて寂しかったです。'
                '今朝、録音した音源を再生したら、声がきれいに重なってうれしかったです。')
        action = '夜に玄関の箱へ手袋を入れました。'
        details = [('悲しみ', 'weak'), ('喜び', 'medium')]
        output = '今朝、録音した音源を再生したら、声がきれいに重なってうれしかったのですね。'
    elif scene == 'later_reading':
        memo = 'そのときは不安だと思っていたけれど、今振り返ると楽しみだったのかもしれない。'
        action = '演劇部の部長を任されました。'
        details = [('喜び', 'weak')]
        output = ('あのときは不安だと思っていて、今は楽しみだったのかもしれないと感じているのですね。'
                  '今の少しの喜びも、Emlisに伝わりました。')
    elif scene == 'activity':
        memo = '大会で泳ぐことが不安です。'
        action = '朝に練習をしました。'
        details = [('不安', 'strong')]
        output = '大会で泳ぐことがとても不安なのですね。少しでも心穏やかに泳げるよう、Emlisも願っています。'
    elif scene == 'reported_speech':
        memo = ('展示会の準備で、係の人は「新しい会場が楽しみ」と話していました。'
                '私は搬入口が分かるか不安です。')
        action = ''
        details = [('不安', 'strong')]
        output = 'ご自身は搬入口が分かるか、とても不安なのですね。'
    elif scene == 'remembered_visit':
        memo = '帰りに海沿いの喫茶店に寄りました。以前そこで聴いたピアノの音を思い出して寂しかったです。'
        action = ''
        details = [('悲しみ', 'medium')]
        output = '前に喫茶店で聴いたピアノの音を思い出して、寂しかったのですね。'
    else:
        memo = ('研修の発表会で発言の順番が来るまで不安でした。'
                '資料の違いを説明できたかはまだ分かりません。')
        action = ''
        details = [('不安', 'medium')]
        output = '発言の順番が来るまで不安で、資料の違いを説明できたかはまだ分からないのですね。'
    user, parent, _, _ = natural_case
    assert 'code' not in qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        'update public.emotions set memo=$2, memo_action=$3, emotions=$4, emotion_details=$5 where id=$1',
        [parent, memo, action, [emotion for emotion, _ in details],
         json.dumps([dict(type=emotion, strength=strength) for emotion, strength in details])],
    )
    wires = []

    def respond(request):
        wires.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [{
            'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': output}}]})

    source = SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(respond),
    )
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.natural_questions_enabled = False
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == output
    assert run(owner.get(user, parent)) == saved
    wire, = wires
    assert bool(wire.get('emlis_batch_eligible')) is (tier == 'free')
    assert bool(wire.get('emlis_plus_initial_pair')) is (tier == 'plus')
    assert '本人が今回残した記録を読み' not in wire['messages'][0]['content']
    record, = json.loads(wire['messages'][-1]['content'])['records']
    assert record['scope'] == 'CURRENT_INPUT'
    assert record['active_fields'][0]['text'] == memo


@pytest.mark.parametrize('memo,action,emotion', [
    ('母が海沿いの喫茶店に寄りました。以前そこで聴いたピアノの音を思い出して寂しかったです。', '', '悲しみ'),
    ('海沿いの喫茶店に寄りました。「前の曲を思い出して寂しかった」と聞きました。', '', '悲しみ'),
    ('海沿いの喫茶店に寄りました。ピアノの音を思い出して寂しかったです。', '庭の草を抜きました。', '悲しみ'),
    ('研修の発表会で発言の順番が来るまで不安でした。資料の違いは全て説明できました。', '', '不安'),
    ('先輩は研修の発表会で発言の順番が来るまで不安でした。資料を説明できたかはまだ分かりません。', '', '不安'),
    ('海沿いの喫茶店に寄りました。ピアノの音を思い出して寂しかったです。', '', '自己理解'),
])
def test_standard_free_pair_keeps_other_actor_and_unmatched_results_outside_expanded_scope(memo, action, emotion):
    from cocolon_meaning_experience_engine.natural_reply import standard_free_initial_pair_source

    assert not standard_free_initial_pair_source({'memo': memo, 'memo_action': action, 'emotions': [emotion]})


@pytest.mark.parametrize('scene', ('memory-weather', 'presentation-outcome'))
@pytest.mark.parametrize('ungrounded', (False, True), ids=('grounded', 'unwritten-details'))
def test_standard_free_pair_preserves_remembered_time_and_unknown_outcomes(
        natural_case, qdb, monkeypatch, scene, ungrounded):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    if scene == 'memory-weather':
        memo = '帰り道に港の図書室へ立ち寄りました。雪の日に迎えてくれた司書の声を思い出して寂しかったです。'
        emotion = '悲しみ'
        draft = ('雪の日に迎えてくれた司書の声を思い出したのですね。'
                 '雪の日の帰り道に、寂しさが少し増したのですね。')
        expected = '帰り道に港の図書室へ立ち寄ったのですね。雪の日に迎えてくれた司書の声を思い出して、寂しかったのですね。'
    else:
        memo = '研修の発表会で発言の順番が来るまで不安でした。資料の違いを説明できたかはまだ分かりません。'
        emotion = '不安'
        draft = ('資料の違いを説明できたかはまだ分からないのですね。'
                 'Emlis は、その不安を抱えながらも発表に臨んだあなたのことを知っています。')
        expected = '研修の発表会で発言の順番が来るまで不安だったのですね。資料の違いを説明できたかは、まだ分からないのですね。'
    user, parent, _, _ = natural_case
    assert 'code' not in qdb.query(
        'update public.emotions set memo=$2, emotions=$3, emotion_details=$4 where id=$1',
        [parent, memo, [emotion], json.dumps([dict(type=emotion, strength='medium')])],
    )
    wires = []

    def respond(request):
        wires.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [{
            'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft if ungrounded else expected}}]})

    source = SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(respond),
    )
    owner = _active_application_owner(monkeypatch, source, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    assert len(wires) == 1 and wires[0]['emlis_batch_eligible'] is True


@pytest.mark.parametrize('memo,action,emotions,reply,expected', [
    ('近所の人が引っ越して、寂しかったです。', '庭のホースを片づけました。', ['悲しみ'],
     '近所の人が引っ越して、一緒に世話ができなくなったことが寂しいのですね。',
     '近所の人が引っ越して、寂しかったのですね。'),
    ('近所の人と一緒に世話ができなくなって寂しかったです。', '庭のホースを片づけました。', ['悲しみ'],
     '近所の人と一緒に世話ができなくなったことが寂しいのですね。', None),
    ('近所の人が引っ越して、寂しかったです。', '庭のホースを片づけました。', ['悲しみ'],
     '近所の人が引っ越して、寂しかったのですね。', None),
    ('来週の集合場所まで迷わず行けるかとても不安です。', 'タオルをたたみました。', ['不安'],
     '集合場所が分かるか、タオルをたたむという行動をしながら不安に感じたのですね。',
     '来週の集合場所まで迷わず行けるか、とても不安なのですね。'),
    ('案内図を見ながら集合場所へ行けるかとても不安でした。', '案内図を見た。', ['不安'],
     '案内図を見ながら、集合場所へ行けるかとても不安だったのですね。', None),
    ('来週の集合場所まで迷わず行けるか少し不安でした。', 'タオルをたたみました。', ['不安'],
     '集合場所が分かるか、タオルをたたむという行動をしながら少し不安に感じたのですね。',
     '来週の集合場所まで迷わず行けるか、少し不安だったのですね。'),
])
def test_compact_free_only_repairs_unsupported_activity_and_anxiety(memo, action, emotions, reply, expected):
    from cocolon_meaning_experience_engine.natural_reply import _repair_compact_free_observation

    assert _repair_compact_free_observation(reply, memo, action, emotions) == expected


@pytest.mark.parametrize(('memo', 'action', 'emotion', 'prior', 'raw', 'expected', 'issued'), [
    ('避難訓練の案内係を任された直後、少し不安でした。', '靴箱の札を外しました。', '不安', '',
     '避難訓練の案内係を任された直後、少し不安を感じていたんですね。'
     'その不安を抱えながらも、靴箱の札を外すという具体的な行動に移せたのは、とても頼もしいことです。'
     '不安な気持ちと、実際に手を動かして準備を進める姿が、この記録から確かに伝わってきます。',
     '避難訓練の案内係を任された直後、少し不安だったんですね。靴箱の札を外しましたね。', 1),
    ('来月の朗読会に誘われた際に、少し寂しかったです。'
     '寂しかったのは、前の教室では友人と交代で読んでいたからです。', '使い終わった布を折りました。', '悲しみ', '',
     '来月の朗読会への誘いを受け、少し寂しく感じたこと、Emlisはよく分かります。'
     '前の教室では友人と交代で読んでいた楽しさが、その寂しさの背景にあるのですね。'
     'その温かい思い出が、新しい機会を前にして浮かんできたのかもしれません。\n\n'
     'その気持ちを抱えながら、使い終わった布を折るという手作業をされたことも、Emlisには伝わってきます。'
     '静かな時間の中で、心を整理するようになさったのでしょうか。',
     '前の教室では友人と交代で読んでいたから、来月の朗読会に誘われた際は、少し寂しかったんですね。'
     '使い終わった布を折りましたね。', 0),
    ('当日の司会を頼まれたとき、少し怖かったです。受付の担当を断られたときは、少し寂しかったです。',
     '台所の窓を拭きました。', '不安', '',
     '当日の司会を頼まれたとき、少し怖かったことと、受付の担当を断られたときは少し寂しかったこと、'
     'その気持ちの重なりを Emlis は受け取りました。その不安や寂しさの隙間から、台所の窓を拭くという'
     '小さな行動を起こされたことにも、Emlis は触れられ、その日の出来事全体が確かに伝わりました。',
     '当日の司会を頼まれたときは、少し怖かったんですね。受付の担当を断られたときは、少し寂しかったんですね。'
     '台所の窓を拭きましたね。', 1),
    ('手作りの和紙を先生に褒められたのに、嬉しくなかった。'
     '嬉しくなかったのは、皺を自分で直せるか先に確かめたかったからです。', '', '悲しみ',
     '手作りの和紙を先生に褒められたのに、寂しかった。',
     '先生に手作りの和紙を褒められたことについて、昨日は「寂しかった」と感じ、今日は「嬉しくなかった」と書かれていますね。\n\n'
     '昨日の「寂しさ」と今日の「嬉しくない」という気持ちの重なりを、Emlis は受け取ります。'
     'どちらも褒められたという事実に対する、自分自身への期待や不安が混ざったような、複雑な感情のようです。\n\n'
     '昨日は褒められたこと自体が満たされなかったように感じられ、今日は「皺を自分で直せるか先に確かめたかった」という、'
     '自分の技術や完成度への確認欲求が優先されたのかもしれません。褒められたことと、自分の内側で満たしたいことが'
     '少しずれている時に、人はそんな風に複雑な気持ちになることもあるでしょう。\n\n'
     'Emlis は、その「確認したい気持ち」や「満たされない感覚」を、あなたが今感じていることとして受け止めています。',
     '前の記録には「寂しかった」と書いていましたね。今回は手作りの和紙を先生に褒められたのに、嬉しくなかったんですね。\n\n'
     '皺を自分で直せるか先に確かめたかったと聞いて、実際にどうだったか分かる機会があるといいなと、Emlisは思いました。', 0),
    ('避難訓練の案内係を任された直後、少し不安でした。', 'その不安を抱えたまま、靴箱の札を外しました。', '不安', '',
     '避難訓練の案内係を任された直後は少し不安で、その不安を抱えたまま靴箱の札を外したんですね。',
     '避難訓練の案内係を任された直後は少し不安で、その不安を抱えたまま靴箱の札を外したんですね。', 1),
    ('稽古の進行係を任された瞬間に少し怖かった。', '戸棚に布をしまいました。', '不安', '',
     '稽古の進行係を任された瞬間に少し怖かったんですね。その怖さを抱えながら、戸棚に布をしまったと聞きました。',
     '稽古の進行係を任された瞬間に、少し怖かったんですね。戸棚に布をしまいましたね。', 1),
], ids=['appointment', 'written-reason', 'distinct-reactions', 'retained-history', 'author-linked-action', 'source-time'])
def test_plus_keeps_the_authored_feeling_scope_for_separate_actions_and_past_records(
        natural_case, qdb, monkeypatch, memo, action, emotion, prior, raw, expected, issued):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, calls = natural_case
    assert 'code' not in qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    assert 'code' not in qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=array[$4],'
                                  'emotion_details=$5 where id=$1',
                                  [parent, memo, action, emotion, json.dumps([{'type': emotion, 'strength': 'weak'}])])
    if prior:
        insert_past(qdb, user, prior)

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    started = run(owner.start(user, parent))
    assert (started['issued_count'], _archived_text(owner, user, parent, started)) == (issued, expected)
    assert (started['original']['memo'], started['original']['memo_action']) == (memo, action)
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1


_PLUS_SEAT_SOURCE = '会場の窓が開いていたので、一番奥の席を選びました。受付の声が聞き取れて少し安心しました。'
_PLUS_SEAT_PAST = '会場の窓が閉まっていたので、一番奥の席を選びませんでした。'
_PLUS_SEAT_ACTION = '帰りに本を返却箱へ入れました。'
_PLUS_GROUNDED_SEAT_REPLY = ('窓が開いていたので奥の席を選んだんですね。受付の声が聞き取れて少し安心したんですね。'
                            '帰りに本を返却箱へ入れたことも受け取りました。')


@pytest.mark.parametrize(('memo', 'action', 'emotion', 'past', 'draft', 'saved', 'issued'), [
    (_PLUS_SEAT_SOURCE, _PLUS_SEAT_ACTION, '平穏', _PLUS_SEAT_PAST,
     '窓が開いていたおかげで受付の声が聞き取れ、少し安心できたんですね。その違いで席を選んだんですね。',
     '前の記録では、会場の窓が閉まっていたので、一番奥の席を選ばなかったんですね。'
     '今回は、会場の窓が開いていたので、一番奥の席を選んだんですね。'
     '受付の声が聞き取れて、少し安心したんですね。帰りに本を返却箱へ入れましたね。', 0),
    (_PLUS_SEAT_SOURCE, _PLUS_SEAT_ACTION, '平穏', _PLUS_SEAT_PAST,
     _PLUS_GROUNDED_SEAT_REPLY, _PLUS_GROUNDED_SEAT_REPLY, 0),
    ('掲示板を見て会は来週だと思いました。友人は今週だと言っていました。どちらか確かめたいです。',
     '帰りに空きびんを集積所へ持っていきました。', '不安', '',
     '友人との日程の違いに少し不安を感じていたんですね。帰りに空きびんを集積所へ持っていきましたね。'
     'その行動から、普段から環境に気を配る優しい心が伝わってきます。',
     '掲示板を見て、会は来週だと思ったんですね。友人は今週だと言っていて、どちらか確かめたいんですね。'
     '少し不安もあったんですね。帰りに空きびんを集積所へ持っていきましたね。', 0),
    ('講座の途中で流れていた音楽が止まりました。窓側の机で前より落ち着いて読めました。'
     'その理由は自分でもまだ分かりません。', '帰りにノートを引き出しに入れました。', '平穏', '',
     'ノートを引き出しに入れたという行動は、あなたがその場面で何かを得たことを示しています。',
     '講座の途中で流れていた音楽が止まりましたね。窓側の机で前より落ち着いて読めましたね。'
     'その理由は自分でもまだ分からないんですね。\n\n帰りにノートを引き出しに入れましたね。', 1),
], ids=['separate-reasons-with-history', 'grounded-provider-control', 'conflicting-reports', 'open-experience'])
def test_plus_initial_reception_keeps_each_environment_report_and_action_with_its_source(
        natural_case, qdb, monkeypatch, memo, action, emotion, past, draft, saved, issued):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, calls = natural_case
    assert 'code' not in qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    assert 'code' not in qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=array[$4],'
        'emotion_details=$5 where id=$1', [parent, memo, action, emotion, json.dumps([{'type': emotion, 'strength': 'weak'}])])
    if past:
        insert_past(qdb, user, past)

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    started = run(owner.start(user, parent))
    assert (started['issued_count'], _archived_text(owner, user, parent, started)) == (issued, saved)
    assert (started['original']['memo'], started['original']['memo_action']) == (memo, action)
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1


@pytest.mark.parametrize('tier,thought,earlier,earlier_emotion,earlier_strength,expected', [
    ('free', '講演会で話すのが不安です。', '講演会で話すのが楽しみです。', '喜び', 'strong',
     '講演会で話すのが少し不安なのですね。'),
    ('plus', '講演会で話すのが不安です。', '講演会で話すのが楽しみです。', '喜び', 'strong',
     '前の記録ではとても楽しみで、今回は少し不安'),
    ('plus', '講演会で話すのが不安です。', '講演会で話すことが不安です。', '不安', 'strong',
     '前の記録ではとても不安で、今回は少し不安'),
    ('plus', '講演会で話すのが不安です。', '遠足で山道を歩くのが不安です。', '不安', 'strong',
     '講演会で話すのが少し不安なのですね。'),
    ('plus', '講演会で話すのが楽しみです。', '講演会で話すのが不安です。', '不安', 'strong',
     '前の記録ではとても不安で、今回は少し楽しみ'),
])
def test_activity_comparison_binds_each_strength_to_its_own_subject_and_record(
        natural_case, qdb, monkeypatch, tier, thought, earlier, earlier_emotion, earlier_strength, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    past = insert_past(qdb, user, earlier, days=8)
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    for key, memo, emotion, strength in (
            (past, earlier, earlier_emotion, earlier_strength),
            (parent, thought, '喜び' if '楽しみ' in thought else '不安', 'weak')):
        assert 'code' not in qdb.query(
            'update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
            [key, memo, '原稿を準備しました。', [emotion], json.dumps([dict(type=emotion, strength=strength)])])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        return NaturalReply('準備を続けて、気持ちが変わっているのですね。きっと自信につながります。',
                            QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    body = saved['current_observation']['text']
    assert expected in body
    assert not any(word in body for word in ('自信', '続けて', '山道', '変わって'))
    assert ('前の記録' in body) == ('前の記録' in expected)
    assert run(owner.get(user, parent)) == saved
    assert len(calls) == 1
    assert [item['input_id'] for item in calls[0]['past_user_records']] == ([past] if tier == 'plus' else [])


@pytest.mark.parametrize('tier,raw,expected', [
    ('free', '当時、とても強い不安だったことがよく分かります。', '怖かったのかもしれない'),
    ('plus', '最初から怖かったと気づいたのですね。', '怖かったのかもしれない'),
])
def test_past_reading_does_not_inherit_present_certainty_or_strength(
        natural_case, qdb, monkeypatch, tier, raw, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = 'その時は平気だと思っていたけど、今思うと怖かったのかもしれない。'
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
        [parent, memo, '遠出しました。', ['不安'], json.dumps([dict(type='不安', strength='strong')])])

    async def provider(material):
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    saved = run(owner.start(user, parent))
    body = saved['current_observation']['text']
    assert 'その時は平気だと思ってい' in body and expected in body and '強い不安' in body
    assert body.index('平気') < body.index('今') < body.index(expected) < body.index('強い不安')
    assert '最初から' not in body and run(owner.get(user, parent)) == saved


def test_free_keeps_the_authors_timing_regret_without_a_generated_question(natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo, action = '来週の予定を見てから返信すればよかった。', '当番を引き受けました。'
    qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
        [parent, memo, action, ['不安'], json.dumps([dict(type='不安', strength='weak')])])
    wires = []

    def provider(request):
        wires.append(json.loads(request.content))
        draft = '返信する前に予定を見なかったのですね。その不安は和らいできたでしょうか。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    body = saved['current_observation']['text']
    assert '返信をする前に来週の予定を見ておけばよかった' in body
    assert '少し不安' in body and 'でしょうか' not in body and '引き受けなければ' not in body
    assert run(owner.get(user, parent)) == saved and len(wires) == 1


def test_regret_about_a_time_constraint_does_not_turn_into_a_general_duty():
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
    )

    def receive(memo, draft, **changes):
        current = dict(memo=memo, emotions=['悲しみ'], emotion_details=[dict(type='悲しみ', strength='weak')])
        current.update(changes)
        request = NaturalReplyInput('sample', json.dumps(dict(current=current, past_user_records=[])))
        reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        return preserve_initial_request_and_time(reply, request, free_reception=True).text

    memo = '準備時間が足りないから、係を引き受けるんじゃなかった。'
    draft = '係を引き受けるべきではなかったのですね。'
    received = receive(memo, draft)
    assert '準備時間が足りないから' in received and '係を引き受けるんじゃなかった' in received
    assert 'べき' not in received and '少し悲しい' in received
    assert receive(memo, received) == received
    assert receive('姉は' + memo, draft) == draft
    assert receive(memo.replace('んじゃ', 'べきでは'), draft) == draft
    assert receive(memo, draft, memo_action='これは友人の話です。') == draft


def test_free_batch_appraisal_keeps_other_speakers_and_uncertain_actions_out():
    from cocolon_meaning_experience_engine.natural_reply import standard_free_initial_pair_source

    current = dict(memo='市民大会で走るのが不安です。', memo_action='公園で練習しました。',
                   emotions=['不安'], emotion_details=[dict(type='不安', strength='weak')])
    assert standard_free_initial_pair_source(current)
    for variant in [
        dict(memo='姉が市民大会で走るのが不安です。'),
        dict(memo='「市民大会で走るのが不安です」と聞きました。'),
        dict(memo='市民大会で走るのが不安かもしれません。'),
        dict(memo_action='練習したいと思いました。'),
        dict(memo_action='公園で練習して不安を和らげようとしました。'),
        dict(memo_action='弟は公園で練習しました。'),
        dict(emotions=['自己理解']), dict(emotions=['不安', '喜び']),
        dict(emotion_details=[dict(type='喜び', strength='weak')]),
    ]:
        assert not standard_free_initial_pair_source(dict(current, **variant))


@pytest.mark.parametrize('memo,emotion,strength,reading,general,received,expected', [
    ('あのときは不安だと思っていました。今思うと、楽しみだったのかもしれません。',
     '喜び', 'weak', 'あのときは不安だと思っていて、今は楽しみだったのかもしれないと感じているのですね。',
     '見方が少し違うことに気づいたのですね。時間が経つと見方が変わるのはよくあることです。',
     '今の小さな喜びも、Emlisに伝わりました。', '少しうれしい'),
    ('当時は平気だと思っていた。今振り返ると、怖かったのかもしれない。',
     '不安', 'strong', '当時は平気だと思っていて、今振り返ると怖かったのかもしれないのですね。',
     'その「今になって気づく恐怖」が当時の自分と今の自分をつなぐ大切な記録ですね。',
     '今の不安がとても強いことも、Emlisは心に留めています。', '強い不安'),
])
def test_plus_later_reading_only_repairs_a_generalization_that_loses_the_present_feeling(
        memo, emotion, strength, reading, general, received, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION, preserve_initial_request_and_time,
    )

    def receive(draft, *, free=False, prior=False):
        current = dict(memo=memo, emotions=[emotion], emotion_details=[dict(type=emotion, strength=strength)])
        record = dict(scope='CURRENT_INPUT', active_fields=[dict(source_role='ORIGINAL_INPUT', text=memo)])
        writer = dict(records=[record], source_context_version=None if free else SOURCE_CONTEXT_VERSION)
        history = []
        if prior:
            writer['records'].append(dict(record, scope='PAST_RECORD'))
            history.append(dict(original=current))
        material = dict(current=current, past_user_records=history)
        request = NaturalReplyInput('sample', json.dumps(material), writer_material_json=json.dumps(writer))
        reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        return preserve_initial_request_and_time(reply, request, free_reception=free).text

    missing = reading + general
    corrected = receive(missing)
    assert expected in corrected and 'かもしれない' in corrected and general not in corrected
    assert receive(corrected) == corrected
    assert receive(missing, free=True) == receive(missing, prior=True) == missing
    for kept in (reading, reading + received, reading + received + general):
        assert receive(kept) == kept


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('scene', ('invitation', 'opposite', 'move', 'new_role',
                                  'performance', 'proposal', 'farewell', 'new_town'))
def test_distinct_feelings_keep_their_own_subjects_and_tier_on_reread(
        natural_case, qdb, monkeypatch, tier, scene):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    memo = '高校の友達と会えるのが嬉しいです。でも、どんな話をすればいいか心配です。'
    action = '駅の地図を確認しました。'
    strengths = {'喜び': 'strong', '不安': 'weak'}
    expected = ('とてもうれし', '少し心配')
    if scene == 'opposite':
        strengths = {'不安': 'strong', '喜び': 'weak'}
        expected = ('少しうれし', 'とても心配')
    elif scene == 'move':
        memo = '新生活が始まるのが楽しみです。近所の友人と離れるのはさびしいです。'
        action = '引っ越しの日を確認しました。'
        strengths = {'悲しみ': 'strong', '喜び': 'weak'}
        expected = ('少し楽しみ', 'とても寂し')
    elif scene == 'new_role':
        memo = '新人の指導を任されてうれしいです。一人で教えられるか不安です。'
        action = '資料を印刷しました。'
        strengths = {'喜び': 'medium', '不安': 'strong'}
        expected = ('うれし', 'とても不安')
    elif scene == 'performance':
        memo = '一人で演奏できるか不安です。でも、舞台に立てるのは嬉しいです。'
        action = '楽譜を印刷しました。'
        strengths = {'喜び': 'weak', '不安': 'strong'}
        expected = ('一人で演奏できるか、とても不安', '舞台に立てるのは少しうれしい')
    elif scene == 'proposal':
        memo = '会議でうまく説明できるか心配だけど、提案を任されて嬉しいです。'
        action = '資料を印刷しました。'
        strengths = {'不安': 'weak', '喜び': 'strong'}
        expected = ('会議でうまく説明できるか、少し心配', '提案を任されてとてもうれしい')
    elif scene == 'farewell':
        memo = '校庭を離れるのは寂しいです。新生活が始まるのは楽しみです。'
        action = ''
        strengths = {'悲しみ': 'weak', '喜び': 'strong'}
        expected = ('校庭を離れるのは少し寂しい', '新生活が始まるのはとても楽しみ')
    elif scene == 'new_town':
        memo = '仲間と別れるのはさびしいけれど、新しい町で暮らすのは楽しみです。'
        action = '荷物をまとめました。'
        strengths = {'喜び': 'weak', '悲しみ': 'strong'}
        expected = ('仲間と別れるのはとても寂しい', '新しい町で暮らすのは少し楽しみ')
    user, parent, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    details = [dict(type=name, strength=value) for name, value in strengths.items()]
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
              [parent, memo, action, list(strengths), json.dumps(details)])
    draft = '不安を和らげるために準備をしたのですね。前向きな一歩だとEmlisは感じています。'
    wires = []

    def provider(request):
        wires.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    body = saved['current_observation']['text']
    assert all(part in body for part in expected), body
    assert '準備' not in body and '前向き' not in body
    assert run(owner.get(user, parent)) == saved
    assert saved['original']['memo'] == memo and saved['original']['memo_action'] == action
    wire, = wires
    assert bool(wire.get('emlis_batch_eligible')) is (tier == 'free')
    assert bool(wire.get('emlis_plus_initial_pair')) is (tier == 'plus')


@pytest.mark.parametrize('memo', (
    '久しぶりに会えるのがうれしいです。何を話せばいいか不安です。',
    '何を話せばいいか不安ですが、久しぶりに会えるのがうれしいです。',
))
def test_distinct_feelings_decline_reported_reversed_and_qualified_actions(memo):
    from cocolon_meaning_experience_engine.natural_reply import standard_free_initial_pair_source

    current = dict(memo=memo, memo_action='駅の地図を見ました。', emotions=['喜び', '不安'],
                   emotion_details=[dict(type='不安', strength='weak'), dict(type='喜び', strength='strong')])
    assert standard_free_initial_pair_source(current)
    for changes in (
            dict(memo='友達は' + memo), dict(memo='「' + memo + '」と言われました。'),
            dict(memo='もし' + memo), dict(memo=memo + '今は違います。'),
            dict(memo=memo.replace('うれしい', 'うれしくない')),
            dict(memo=memo.replace('うれしい', '少しうれしい')),
            dict(memo_action='待ち合わせに間に合うように準備しました。'),
            dict(memo_action='友人が地図を調べました。'), dict(memo_action='確認したいです。'),
            dict(emotions=['喜び', '悲しみ']), dict(emotions=['不安', '喜び', '平穏']),
            dict(emotion_details=[dict(type='喜び', strength='weak')])):
        assert not standard_free_initial_pair_source(dict(current, **changes)), changes


@pytest.mark.parametrize('free', [True, False])
@pytest.mark.parametrize('memo', (
    '新しい仕事を任されて嬉しいけれど、一人でできるか不安です。',
    '一人でできるか不安だけれど、新しい仕事を任されて嬉しいです。',
))
def test_distinct_feelings_repair_only_explicit_conflicts_and_unwritten_claims(free, memo):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION, preserve_initial_request_and_time,
    )
    current = dict(memo=memo, emotions=['喜び', '不安'], emotion_details=[
        dict(type='不安', strength='strong'), dict(type='喜び', strength='weak')])

    def receive(draft, *, prior=False, update=False):
        record = dict(scope='CURRENT_INPUT', active_fields=[dict(source_role='ORIGINAL_INPUT', text=memo)])
        if update:
            record['source_updates'] = ['changed']
        writer = dict(records=[record], source_context_version=None if free else SOURCE_CONTEXT_VERSION)
        history = []
        if prior:
            writer['records'].append(dict(record, scope='PAST_RECORD'))
            history.append(dict(original=current))
        material = dict(current=current, past_user_records=history)
        request = NaturalReplyInput('sample', json.dumps(material), writer_material_json=json.dumps(writer))
        reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        return preserve_initial_request_and_time(reply, request, free_reception=free).text

    for good in ('新しいお仕事を任されて少し嬉しいのですね。Emlisも、とてもうれしいです。',
                 '一人でできるか、とても心配なのですね。少しでも不安が和らぎますように。',
                 '任されたのが嬉しい一方で、一人でできるかという不安もあるのですね。'):
        assert receive(good) == good
    for incorrect in ('一人でできるか、少し不安なのですね。', '新しい仕事を任されてとても嬉しいのですね。',
                      '新しい仕事を任されてとても不安なのですね。', '一人でできるか、楽しみなのですね。',
                      '一人でできるかという強い不安は、責任の重さを感じている証拠ですね。'):
        fixed = receive(incorrect)
        assert '任されて少しうれしい' in fixed and '一人でできるか、とても不安' in fixed
        assert receive(fixed) == fixed
        assert receive(incorrect, prior=True) == receive(incorrect, update=True) == incorrect


@pytest.mark.parametrize('tier,old_anxiety,expected', [
    ('plus', 'weak', '一人で演奏できるか、前の記録では少し不安で、今回はとても不安'),
    ('plus', 'strong', '舞台に立てるのは、前の記録ではとてもうれしくて、今回は少しうれしい'),
    ('free', 'weak', '舞台に立てるのは少しうれしい一方で、一人で演奏できるか、とても不安'),
])
def test_distinct_feelings_compare_only_admitted_records_and_the_same_subject(
        natural_case, qdb, monkeypatch, tier, old_anxiety, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '一人で演奏できるか不安です。でも、舞台に立てるのは嬉しいです。'
    previous = insert_past(qdb, user, memo, days=3)
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    for key, joy, anxiety, action in (
            (previous, 'strong', old_anxiety, ''), (parent, 'weak', 'strong', '楽譜を印刷しました。')):
        details = [dict(type='不安', strength=anxiety), dict(type='喜び', strength=joy)]
        assert 'code' not in qdb.query(
            'update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
            [key, memo, action, ['不安', '喜び'], json.dumps(details)])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        return NaturalReply('昨日からずっと準備を進めて、前向きな気持ちが不安を支えているのですね。',
                            QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    body = saved['current_observation']['text']
    assert expected in body and '少しうれしい' in body and 'とても不安' in body
    assert not any(word in body for word in ('昨日', 'ずっと', '前向き', '準備', '支え'))
    assert ('前の記録' in body) == (tier == 'plus')
    assert run(owner.get(user, parent)) == saved
    call, = calls
    assert [record['input_id'] for record in call['past_user_records']] == ([previous] if tier == 'plus' else [])


@pytest.mark.parametrize('free', [True, False])
def test_separate_action_cannot_displace_two_differently_weighted_feelings(free):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION, preserve_initial_request_and_time,
    )
    memo = '仲間と別れるのはさびしいけれど、新しい町で暮らすのは楽しみです。'
    draft = '荷物をまとめられたんですね。仲間と別れるさびしさと、新しい町で暮らす楽しみ、どちらも大切ですね。'

    def receive(body, *, action='荷物をまとめました。', sadness='strong'):
        current = dict(memo=memo, memo_action=action, emotions=['喜び', '悲しみ'], emotion_details=[
            dict(type='喜び', strength='weak'), dict(type='悲しみ', strength=sadness)])
        record = dict(scope='CURRENT_INPUT', active_fields=[
            dict(source_role='ORIGINAL_INPUT', text=text) for text in (memo, action)])
        writer = dict(records=[record], source_context_version=None if free else SOURCE_CONTEXT_VERSION)
        request = NaturalReplyInput('sample', json.dumps(dict(current=current)), writer_material_json=json.dumps(writer))
        reply = NaturalReply(body, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        return preserve_initial_request_and_time(reply, request, free_reception=free).text

    fixed = receive(draft)
    assert '仲間と別れるのはとても寂しい' in fixed and '新しい町で暮らすのは少し楽しみ' in fixed
    assert '荷物をまとめられ' not in fixed and receive(fixed) == fixed
    assert receive(draft, sadness='weak') == receive(draft, action='') == draft
    for focused in ('荷物をまとめたのですね。仲間と別れるのはとても寂しいのですね。',
                    '仲間と別れる寂しさも、新しい町で暮らす楽しみも伝わりました。'):
        assert receive(focused) == focused


def test_prior_intensity_needs_same_targets_and_strict_time_order():
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION, preserve_initial_request_and_time,
    )
    memo = '一人で演奏できるか不安です。でも、舞台に立てるのは嬉しいです。'
    current = dict(memo=memo, created_at='2026-07-21T03:00:00Z', category=['趣味'], emotions=['不安', '喜び'],
                   emotion_details=[dict(type='不安', strength='strong'), dict(type='喜び', strength='weak')])
    past = dict(current, created_at='2026-07-18T03:00:00Z', emotion_details=[
        dict(type='不安', strength='weak'), dict(type='喜び', strength='strong')])

    def receive(draft, **changes):
        earlier = dict(past, **changes)
        material = dict(current=current, past_user_records=[dict(original=earlier)])
        writer = dict(source_context_version=SOURCE_CONTEXT_VERSION, records=[
            dict(scope=scope, active_fields=[dict(source_role='ORIGINAL_INPUT', text=record['memo'])])
            for scope, record in [('CURRENT_INPUT', current), ('PAST_RECORD', earlier)]])
        request = NaturalReplyInput('sample', json.dumps(material), writer_material_json=json.dumps(writer))
        reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        return preserve_initial_request_and_time(reply, request, free_reception=False).text

    good = '一人で演奏できるか、前の記録では少し不安で、今回はとても不安なのですね。'
    assert receive(good) == good
    for incorrect in ('前回はとても不安で、今回は少し不安なのですね。', '前回の昨日からずっと不安なのですね。'):
        assert receive(incorrect).startswith(good)
        for changes in (dict(memo=memo.replace('舞台', '表彰台')), dict(category=['仕事']),
                        dict(created_at=current['created_at']), dict(created_at=None)):
            assert receive(incorrect, **changes) == incorrect


@pytest.mark.parametrize('tier,route,strengths', [
    ('free', 'close', {'不安': 'weak'}),
    ('plus', 'answer', {'不安': 'strong'}),
    ('plus', 'answer', {'喜び': 'weak', '不安': 'strong'}),
    ('plus', 'skip', {'不安': 'weak', '喜び': 'strong'}),
    ('plus', 'action', {'不安': 'strong'}),
])
def test_role_nomination_does_not_imply_acceptance_or_a_reason_for_anxiety(
        natural_case, qdb, monkeypatch, tier, route, strengths):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_case
    memo = '展示会で初めて案内役を頼まれました。'
    image = '初めて来た人を一人ずつ席まで連れていく役だと思いました。'
    details = [dict(type=key, strength=value) for key, value in strengths.items()]
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        'update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
        [parent, memo, image if route == 'action' else '', list(strengths), json.dumps(details)])
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        draft = '案内役を引き受け、責任の重さに緊張したのですね。'
        if route == 'answer':
            draft = '一人ずつ席までお導きいただくその役割を、Emlisは喜んで受け止めました。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    saved = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == saved
    if route in ('answer', 'skip'):
        assert saved['current_observation'] is None and not calls
        question = saved['pending_question']
        assert question['text'] == '「案内役」と聞いて、どんなことをイメージしましたか？'
        args = dict(question_id=question['question_id'], expected_revision=saved['revision'],
                    idempotency_key='role-image')
        if route == 'answer':
            saved = run(owner.answer(user, saved['thread_id'], answer_text=image, **args))
        else:
            saved = run(owner.action(user, saved['thread_id'], action='skip', **args))
        assert run(owner.get(user, parent)) == saved
    assert saved['state'] == 'COMPLETED' and len(calls) == 1
    bodies = [saved['current_observation']['text']]
    assert ('席まで連れていく役だと思' in bodies[-1]) == (route in ('answer', 'action'))
    if route == 'answer':
        assert bodies[-1].startswith(
            '「案内役」と聞いて、初めて来た人を一人ずつ席まで連れていく役だと思ったのですね。')
        assert [item['text'] for item in saved['timeline'] if item['kind'] == 'ANSWER'] == [image]
        snapshot = run(owner.store.read(user, input_id=parent))
        receipt = next(row['payload'] for row in reversed(snapshot['events'])
                       if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
        assert receipt['reply']['text'] == bodies[-1]
        assert '喜んで受け止め' in receipt['provider_reply_text']
    for body in bodies:
        assert not any(word in body for word in ('引き受け', '責任', '緊張', '喜んで受け止め', 'お導き'))
        assert ('少し不安' in body if strengths['不安'] == 'weak' else re.search('とても不安|強い不安', body)), body
        if '喜び' in strengths:
            assert ('少しうれし' if strengths['喜び'] == 'weak' else 'とてもうれし') in body, body


def test_bound_role_reply_accepts_legacy_quotes_but_cannot_change_the_occasion_or_interpretation():
    from cocolon_meaning_experience_engine.natural_reply import (
        _answered_role_observation, _bound_answer_observation, _validate_bound_answer_follow,
    )
    scene = dict(asked_event='昨日、読書会で進行役に指名された', current_answer='全員の意見を順番に聞く役だと思った。')
    natural = '昨日、読書会で進行役に指名されたとき、全員の意見を順番に聞く役だと思ったのですね。'
    follow = 'どんな役をイメージしたのか、Emlisにも伝わりました。'
    assert _answered_role_observation(scene) == natural
    _validate_bound_answer_follow(_bound_answer_observation(scene) + follow, scene)
    _validate_bound_answer_follow(natural + '\n\n' + follow, scene)
    for altered in (natural.replace('昨日', '今朝'), natural.replace('進行役', '書記'),
                    natural.replace('全員', '一人'), natural.replace('役だと思った', '役を引き受けた')):
        with pytest.raises(NaturalReplyError):
            _validate_bound_answer_follow(altered + '\n\n' + follow, scene)
    for changed in (dict(asked_event='友人が読書会で進行役を頼まれた'),
                    dict(current_answer='妹は全員の意見を聞く役だと思った。'),
                    dict(current_answer='全員の意見を聞く役だとは思いませんでした。'),
                    dict(current_answer='全員の意見を聞く役だと思ったかもしれません。')):
        assert _answered_role_observation(dict(scene, **changed)) is None


def test_short_pre_question_keeps_only_current_original_timed_reaction_and_separate_action():
    from cocolon_meaning_experience_engine import natural_reply as reply
    import copy

    first = {'source_role': 'ORIGINAL_INPUT', 'field_path': 'memo', 'text': '会場の案内を頼まれたとき、少し怖かったです。'}
    other = dict(first, field_path='memo_action', text='入口の数を先に数えました。')
    record = dict(scope='CURRENT_INPUT', metadata={'emotions': ['不安']}, meaning_state='NOT_GENERATED',
                  active_state='RESOLVED', active_fields=[first, other], unknowns=[], conflicts=[],
                  annotations=[], source_updates=[])
    original = dict(schema_version='source_grounded_active_meaning.v1', source_context_version=reply.SOURCE_CONTEXT_VERSION,
                    user_frame_feedback=[], response_purpose={'stage': 'PRE_QUESTION'}, records=[record])

    def prepare(material, name=None):
        raw = json.dumps(material, ensure_ascii=False)
        req = reply.NaturalReplyInput('ref', '{}', meaning_profile=reply.ACTIVE_MEANING_PROFILE,
            writer_material_json=raw, recipient_voice_version=reply.RECIPIENT_VOICE_VERSION,
            recipient_display_name_call=name)
        result = reply.build_natural_reply_messages(req)
        assert result[1]['content'] == raw
        return result[0]['content']

    assert prepare(original) == reply._TIMED_ACTION_BEFORE_QUESTION
    assert prepare(original, '楓さん') != reply._TIMED_ACTION_BEFORE_QUESTION
    for change in (
        lambda d: d.pop('response_purpose'),
        lambda d: d['records'].append(dict(record, scope='PAST_RECORD')),
        lambda d: d['records'][0].update(source_updates=[{'type': 'CORRECTION'}]),
        lambda d: d['records'][0]['active_fields'][0].update(source_role='ANSWER'),
        lambda d: d['records'][0]['active_fields'][0].update(text=first['text'] + '初めてだったからです。'),
        lambda d: d['records'][0]['active_fields'][1].update(text='入口の数を数えたい。'),
        lambda d: d['records'][0]['active_fields'][1].update(text='安心するために入口の数を数えました。'),
        lambda d: d['records'][0]['metadata'].update(emotions=['不安', '喜び']),
    ):
        sample = copy.deepcopy(original)
        change(sample)
        assert prepare(sample) != reply._TIMED_ACTION_BEFORE_QUESTION
