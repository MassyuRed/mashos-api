"""Same-owner, as-of contextual sources for the normal Emlis reply writer."""

import json
from uuid import uuid4

import httpx
import pytest

import kokoro_weather_service as weather
from cocolon_meaning_experience_engine.natural_reply import (
    BOUND_ANSWER_FOLLOW_CONTEXT_VERSION,
    CONTEXTUAL_BOUND_ANSWER_VERSION, LISTENER_INTENT_BOUND_ANSWER_VERSION,
    CONTEXT_INFORMED_BOUND_ANSWER_VERSION, CONTEXT_INFORMED_BOUND_INITIAL_VERSION,
    CURRENT_ANSWER_CONTINUATION_VERSION,
    FOCUSED_RECIPIENT_VOICE_VERSION, INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
    NaturalReply, QWEN_9B_NATURAL_ALIAS,
    build_natural_reply_messages,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_premium_structure_relations import COEXISTENCE, _artifact, saved_map_source
from test_emlis_natural_question_application import THREE, natural_questions
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case
from test_emlis_q2_application import answer, run
from test_emlis_q3_application import qdb


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('initial_follow', [False, True])
def test_prior_map_and_chart_reach_only_premium_writer_and_invalidate_saved_reply(
        natural_case, qdb, monkeypatch, tier, initial_follow):
    user, parent, service, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    service.premium_context_enabled = True
    service.natural_questions_enabled = False
    if initial_follow:
        memo = '見本帳にあった青い縞が大好きでした。'
        qdb.query('update public.emotions set memo=$2 where id=$1', [parent, memo])
        service.initial_observation_follow_enabled = True

        async def follow_source(material):
            calls.append(material)
            return NaturalReply(f'「{memo}」\n\nどの模様に惹かれていたのか、Emlisも聞けてうれしいです。',
                                QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

        follow_source.model = QWEN_9B_NATURAL_ALIAS
        service.natural_reply_source = follow_source
    map_ref = {'id': str(uuid4()), 'version': 1, 'guard': 'bound-map-sources', 'visibility': 'same',
               'period_end': '2026-01-01T00:00:00Z'}
    structures = [{'title': '期限を守る余地', 'description': '提出と助け合いを両立できる時間を見ています。'}]
    exact_map = {'ref': map_ref, 'generated_at': '2026-01-01T00:00:00Z', 'structures': structures}
    exact_graph = {'as_of_jst': '2026-11-28T14:00:00+09:00', 'recorded_days': [
        {'jst_date': '2026-11-27', 'record_count': 1, 'recorded_emotion_weights': {'不安': 2}}]}
    source_calls = []
    map_cached = True

    async def prior_map(owner, entry):
        assert owner == user and entry == parent
        source_calls.append('map')
        return exact_map if map_cached else None

    async def current_prior_map(owner, entry, binding):
        assert owner == user and entry == parent
        return binding == map_ref

    async def prior_graph(owner, before):
        assert owner == user and before.tzinfo is not None
        source_calls.append('chart')
        return exact_graph, 'source-version'

    monkeypatch.setattr(service.store, 'prior_map_context', prior_map)
    monkeypatch.setattr(service.store, 'prior_map_is_current', current_prior_map)
    monkeypatch.setattr(weather, 'build_prior_kokoro_observation', prior_graph)
    result = run(service.start(user, parent))
    assert result['current_observation'] and len(calls) == 1
    messages = build_natural_reply_messages(calls[0])
    material = json.loads(messages[-1]['content'])
    if initial_follow:
        writer = json.loads(calls[0].writer_material_json)
        assert writer['source_context_version'] == INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
        assert material['本人の気持ちの言葉'] == '大好き'
        assert material['本人が書いた好みの時制'] == '過去'
        assert '今聞いたEmlis' in messages[0]['content']
    assert 'prior_premium_context' not in json.loads(calls[0].material_json)
    assert run(service.get(user, parent))['current_observation'] == result['current_observation']
    if tier != 'premium':
        assert not source_calls and 'prior_premium_context' not in material
        return

    assert material['prior_premium_context']['kokoro_graph'] == exact_graph
    assert material['prior_premium_context']['watashi_map']['structures'] == structures
    snapshot = run(service.store.read(user, input_id=parent))
    stored = next(e['payload'] for e in snapshot['events'] if e['kind'] == 'OBSERVATION')
    assert stored['premium_context_guard'] == {'watashi_map': map_ref, 'kokoro_graph': 'source-version'}
    assert 'premium_context_guard' not in json.dumps(result)
    assert '今の理由、改善や悪化を示しません' in messages[0]['content']

    map_cached = False
    assert run(service.get(user, parent)) == result
    map_ref['visibility'] = 'record-made-secret'
    changed = run(service.get(user, parent))
    assert changed['current_observation'] is None and changed['body_state'] == 'CONTEXT_CHANGED'
    assert all(e['kind'] != 'OBSERVATION' for e in changed['timeline'])
    map_ref['visibility'] = 'same'
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    assert run(service.get(user, parent))['current_observation'] is None
    assert len(calls) == 1


def test_graph_uses_only_prior_dated_non_secret_emotion_records(monkeypatch):
    from datetime import datetime, timezone

    cutoff = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)

    def row(offset, date, emotion, *, secret=False, strength='medium'):
        return dict(id=str(offset), user_id=OWNER, created_at=date,
            emotion_details=[{'type': emotion, 'strength': strength}], is_secret=secret)

    rows = [
        row(1, '2026-11-27T14:59:56Z', '自己理解'),
        row(2, '2026-11-27T14:59:57Z', '不安'),
        row(3, '2026-11-27T15:00:00Z', '平穏', strength='weak'),
        row(4, '2026-11-28T14:30:00Z', '怒り', secret=True),
        row(5, '2026-11-28T15:00:00Z', '喜び'),
        row(6, '2026-11-28T15:30:00Z', '喜び'),
    ]

    async def get(path, *, params, **_kwargs):
        assert path == '/rest/v1/emotions'
        assert params['user_id'] == 'eq.' + OWNER
        assert 'is_secret.eq.false' in params['and']
        assert 'created_at.lt.2026-11-28T15:00:00Z' in params['and']
        return httpx.Response(200, json=[] if 'or(created_at' in params['and'] else rows)

    monkeypatch.setattr(weather, 'sb_get', get)
    first, guard = run(weather.build_prior_kokoro_observation(OWNER, cutoff))
    assert first['recorded_days'] == [
        dict(jst_date='2026-11-27', record_count=1, recorded_emotion_weights={'不安': 2}),
        dict(jst_date='2026-11-28', record_count=1, recorded_emotion_weights={'平穏': 1}),
    ]
    rows[3]['emotion_details'][0]['strength'] = 'weak'
    assert run(weather.build_prior_kokoro_observation(OWNER, cutoff)) == (first, guard)
    rows[2]['emotion_details'][0]['strength'] = 'strong'
    assert run(weather.build_prior_kokoro_observation(OWNER, cutoff))[1] != guard
    rows[2]['is_secret'] = True
    assert len(run(weather.build_prior_kokoro_observation(OWNER, cutoff))[0]['recorded_days']) == 1


@pytest.mark.parametrize('focused_reply', [False, True])
@pytest.mark.parametrize('tier,related_history', [
    ('free', True), ('plus', True), ('premium', True), ('premium', False),
])
def test_entitled_context_in_active_thread_phases(
        natural_questions, qdb, monkeypatch, tier, related_history, focused_reply):
    from cocolon_meaning_experience_engine.natural_reply import (
        ISSUED_ANSWER_RECEPTION_VERSION, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource)

    user, parent, _, _ = natural_questions(tier=tier, memo=THREE)
    past_memo = '友人に褒められたのに、あの時は嬉しくなかった。'
    insert_past(qdb, user, '昨日は白い鳥を見に行った。')
    past = insert_past(qdb, user, past_memo) if related_history else None
    map_facts = {'ref': {'id': str(uuid4())}, 'generated_at': '2026-01-01T00:00:00Z',
        'structures': [{'title': '自分で選ぶ', 'description': '選べるときの方が安心して任せられます。'}]}
    chart = {'as_of_jst': '2026-11-28T14:00:00+09:00', 'recorded_days': [
        {'jst_date': '2026-11-27', 'record_count': 1, 'recorded_emotion_weights': {'不安': 2}}]}
    messages, read_attempts = [], []

    async def prior_map(owner, input_id):
        assert owner == user and input_id == parent
        read_attempts.append('map')
        return map_facts

    async def prior_chart(owner, cutoff):
        assert owner == user and cutoff.tzinfo is not None
        read_attempts.append('chart')
        return chart, 'chart-sources'

    async def no_deep_insight(owner, input_id, guarded_history):
        assert owner == user and input_id == parent
        assert all(row[0] == past for row in guarded_history)

    def transport(request):
        messages.append(json.loads(request.content)['messages'])
        reply = ('言葉を受け取ったときの気持ちは、単純ではなかったのですね。' if len(messages) == 1 else
                 '褒められた言葉の重さも、ここで聞かせてくださったのですね。')
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': reply}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    monkeypatch.setenv('COCOLON_EMLIS_PREMIUM_CONTEXT', 'true')
    if focused_reply:
        monkeypatch.setenv('COCOLON_EMLIS_FOCUSED_REPLY', 'true')
    service = _active_application_owner(monkeypatch, provider, 'paid')
    monkeypatch.setattr(service.store, 'prior_map_context', prior_map)
    monkeypatch.setattr(service.store, 'related_deep_insight_answer', no_deep_insight)
    monkeypatch.setattr(weather, 'build_prior_kokoro_observation', prior_chart)
    initial = run(service.start(user, parent))
    refined = run(answer(service, user, initial, 'その時は重かった。'))
    continued = run(service.action(user, initial['thread_id'], action='continue',
        expected_revision=refined['revision'], idempotency_key='advance-one'))
    skipped = run(service.action(user, initial['thread_id'], action='skip',
        question_id=continued['pending_question']['question_id'], expected_revision=continued['revision'],
        idempotency_key='skip-after-answer'))
    assert skipped['state'] == 'COMPLETED' and skipped['answer_saved']
    assert run(service.get(user, parent)) == skipped
    assert len(messages) == 3
    materials = [json.loads(row[-1]['content']) for row in messages]
    assert (past_memo in messages[0][-1]['content']) is (tier != 'free' and related_history and not focused_reply)
    receipts = None
    if focused_reply or not related_history:
        saved = run(service.store.read(user, input_id=parent))
        receipts = [e['payload'] for e in saved['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    if focused_reply:
        assert [receipt['recipient_voice_version'] for receipt in receipts] == [FOCUSED_RECIPIENT_VOICE_VERSION] * 3
        assert receipts[0]['writer_context_version'] == CONTEXT_INFORMED_BOUND_INITIAL_VERSION
        first_sentence = '褒められたのに、嬉しくなかったんですね。'
        assert materials[0] == {'本人が書いた一場面': '褒められたのに、嬉しくなかった。'}
        assert initial['current_observation']['text'].startswith(first_sentence + '\n\n')
        shown = '「褒められた」場面のことを、「その時は重かった。」と教えてくださったんですね。'
        assert materials[1:] == [{'過去に問われた場面': '褒められた', '今この会話で答えた言葉': 'その時は重かった。',
                                 '先に表示する受け止め': shown}] * 2
        assert [e['writer_context_version'] for e in receipts[1:]] == [CURRENT_ANSWER_CONTINUATION_VERSION] * 2
        for message in messages[1:]:
            instructions = message[0]['content']
            assert 'その直後に置く言葉だけ' in instructions
            assert '今その答えを聞いたのはEmlis' in instructions
            assert '喜び、いたわり、願い' not in instructions
        assert all('premium_context_guard' not in e and 'writer_history_sha256' not in e for e in receipts)
        for result in (refined, skipped):
            assert result['current_observation']['text'] == (shown +
                '\n\n褒められた言葉の重さも、ここで聞かせてくださったのですね。')
    if tier != 'premium' or focused_reply:
        assert bool(read_attempts) is (tier == 'premium' and focused_reply)
        assert all('prior_premium_context' not in row for row in materials)
        return
    assert read_attempts
    assert all(row['prior_premium_context']['kokoro_graph'] == chart and
               row['prior_premium_context']['watashi_map']['structures'] == map_facts['structures']
               for row in materials)
    assert all('その時は重かった。' in row[-1]['content'] for row in messages[1:])
    assert all('昨日は白い鳥を見に行った。' not in row[-1]['content'] for row in messages)
    if not related_history and not focused_reply:
        assert [e['writer_context_version'] for e in receipts[1:]] == [ISSUED_ANSWER_RECEPTION_VERSION] * 2
        assert all(material['本人の補足'] == 'その時は重かった。' for material in materials[1:])


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_first_unanswered_skip_keeps_the_same_grounded_observation(natural_questions, qdb, monkeypatch, tier):
    import emlis_thread_store
    from cocolon_meaning_experience_engine.natural_reply import SelfHostedNaturalReplySource

    user, parent, _, _ = natural_questions(tier=tier, memo=THREE)
    insert_past(qdb, user, '以前は友人に褒められたが、気持ちが重かった。')
    messages = []
    follows = [
        'どんな気持ちだったかをご自身の言葉で聞けたことを、Emlisは大切にしたいです。',
        '褒め言葉があったと聞いた今も、そこに嬉しさを足さずに受け止めたいです。',
    ]

    def transport(request):
        messages.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': follows[len(messages)-1]}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    monkeypatch.setenv('COCOLON_EMLIS_FOCUSED_REPLY', 'true')
    service = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(service.start(user, parent))
    failed = False

    async def rpc(name, payload, **kwargs):
        nonlocal failed
        if not failed and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', [])):
            failed = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    pending = run(service.action(user, initial['thread_id'], action='skip',
        question_id=initial['pending_question']['question_id'], expected_revision=initial['revision'],
        idempotency_key='skip-bound-scene'))
    assert failed and pending['can_retry'] and len(messages) == 2
    final = run(service.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-skip-bound-scene',
        operation_id=pending['operation_id']))
    assert final['state'] == 'COMPLETED' and final['pending_question'] is None
    assert run(service.get(user, parent)) == final
    assert [json.loads(message[-1]['content']) for message in messages] == [
        {'本人が書いた一場面': '褒められたのに、嬉しくなかった。'}] * 2
    assert all('あなた、' not in message[0]['content'] and '名前で呼ぶ' not in message[0]['content']
               and '重さ' not in message[0]['content'] for message in messages)
    assert '回答を見送りました' not in messages[0][0]['content']
    assert '話せたところまでを尊重する' in messages[1][0]['content']
    assert all('以前の原文から' not in message[0]['content'] for message in messages)
    for result, follow in zip((initial, final), follows, strict=True):
        assert result['current_observation']['text'] == '褒められたのに、嬉しくなかったんですね。\n\n' + follow


@pytest.mark.parametrize('voice', ['v4', 'v5', 'bound-v1', 'bound-v2', 'bound-v3', 'bound-v4', 'bound-v5'])
def test_answer_reply_retry_keeps_its_original_writer_and_history_once(
        natural_questions, qdb, monkeypatch, voice):
    import emlis_thread_store
    from cocolon_meaning_experience_engine import natural_reply as reply

    user, parent, _, _ = natural_questions(tier='plus', memo=THREE)
    past = insert_past(qdb, user, '褒められたのに、あの時は嬉しくなかった。')
    messages = []
    follow = 'Emlisも、今この話を聞いて胸が詰まりました。'
    verified_history = '前の記録にも「重かった」という言葉がありました。'

    def transport(request):
        messages.append(json.loads(request.content)['messages'])
        text = '言葉を受け取ったときの気持ちは、単純ではなかったのですね。' if len(messages) == 1 else follow
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    provider = reply.SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    monkeypatch.setenv('COCOLON_EMLIS_FOCUSED_REPLY', 'true')
    service = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(service.start(user, parent))
    failed = False

    async def rpc(name, payload, **kwargs):
        nonlocal failed
        if not failed and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', [])):
            failed = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    if voice.startswith('bound-'):
        # The history reader has its own inverse checks. Stub its verified
        # result here to exercise composition and durable receipt recovery.
        def bound_history(prepared, safe_input_ids, *, current_nucleus_ids):
            assert safe_input_ids == {past} and current_nucleus_ids
            assert tuple(n.nucleus_id for n in prepared.accepted_nuclei
                         if n.source_fields == ('answer_text_private',)) == current_nucleus_ids
            return verified_history

        monkeypatch.setattr(reply, '_paid_received_answer_history_line', bound_history)
        with monkeypatch.context() as earlier:
            prior_version = {'bound-v1': BOUND_ANSWER_FOLLOW_CONTEXT_VERSION,
                             'bound-v2': CONTEXTUAL_BOUND_ANSWER_VERSION,
                             'bound-v3': LISTENER_INTENT_BOUND_ANSWER_VERSION,
                             'bound-v4': CONTEXT_INFORMED_BOUND_ANSWER_VERSION}.get(voice)
            if prior_version is not None:
                prepare = reply.prepare_natural_reply

                def legacy_bound(*args, **options):
                    return prepare(*args, **{**options, 'bound_answer_version': prior_version})

                earlier.setattr(reply, 'prepare_natural_reply', legacy_bound)
            pending = run(answer(service, user, initial, 'その時は重かった。'))
    else:
        prepare = reply.prepare_natural_reply

        def legacy_prepare(*args, **options):
            return prepare(*args, **{**options, 'bind_answer_follow': False})

        with monkeypatch.context() as older:
            older.setattr(reply, 'prepare_natural_reply', legacy_prepare)
            if voice == 'v4':
                older.setattr(reply, 'FOCUSED_RECIPIENT_VOICE_VERSION', reply.PREVIOUS_FOCUSED_RECIPIENT_VOICE_VERSION)
            pending = run(answer(service, user, initial, 'その時は重かった。'))
    assert pending['can_retry'] and len(messages) == 2
    saved = run(service.store.read(user, input_id=parent))
    receipt = [e['payload'] for e in saved['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    recovered = run(service.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-bound-answer', operation_id=pending['operation_id']))
    rendered = recovered['current_observation']['text']
    assert len(messages) == 2 and rendered == receipt['reply']['text']
    assert run(service.get(user, parent))['current_observation'] == recovered['current_observation']
    if voice.startswith('bound-'):
        assert rendered.endswith(f'{follow}\n\n{verified_history}') and rendered.count(verified_history) == 1
        assert receipt['writer_context_version'] == {'bound-v1': BOUND_ANSWER_FOLLOW_CONTEXT_VERSION,
            'bound-v2': CONTEXTUAL_BOUND_ANSWER_VERSION, 'bound-v3': LISTENER_INTENT_BOUND_ANSWER_VERSION,
            'bound-v4': CONTEXT_INFORMED_BOUND_ANSWER_VERSION,
            'bound-v5': CURRENT_ANSWER_CONTINUATION_VERSION}[voice]
        assert receipt['provider_reply_text'].endswith(follow) and verified_history not in receipt['provider_reply_text']
        assert verified_history not in messages[-1][-1]['content']
        assert ('以前と今回の比較は別の文として表示されます' in messages[-1][0]['content']) is (
            voice in {'bound-v4', 'bound-v5'})
    else:
        assert rendered == follow and receipt['recipient_voice_version'] == f'emlis_recipient_voice.{voice}'


def test_paid_narrowed_answer_uses_premium_context_without_reintroducing_independent_action(
        natural_case, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import PAID_RECEIVED_ANSWER_CONTEXT_VERSION, NaturalReply

    user, parent, service, _ = natural_case
    qdb.query("update public.profiles set subscription_tier='premium' where id=$1", [user])
    memo, action = '褒められたのに、嬉しくなかった。', '会議で発表した。'
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [parent, memo, action])
    insert_past(qdb, user, memo)
    reply = '褒められた時に嬉しくなかったんですね。その時は怖さを感じていたことも伝わってきました。'
    prompt_materials = []

    async def provider(material):
        prompt_materials.append(material)
        return NaturalReply(reply, 'synthetic-provider', material.source_prefix_ref)

    async def unavailable(*_args):
        return None

    async def graph(*_args):
        return {'recorded_days': [{'jst_date': '2026-11-27', 'record_count': 1}]}, 'graph-ref'

    service = _active_application_owner(monkeypatch, provider, 'paid')
    service.premium_context_enabled = True
    monkeypatch.setattr(service.store, 'prior_map_context', unavailable)
    monkeypatch.setattr(service.store, 'related_deep_insight_answer', unavailable)
    monkeypatch.setattr(weather, 'build_prior_kokoro_observation', graph)
    initial = run(service.start(user, parent))
    refined = run(answer(service, user, initial, 'その時は怖かった。'))
    assert refined['body_state'] == 'REFINED' and run(service.get(user, parent)) == refined
    writer = json.loads(prompt_materials[1].writer_material_json)
    assert writer['source_context_version'] == PAID_RECEIVED_ANSWER_CONTEXT_VERSION
    system, wire = build_natural_reply_messages(prompt_materials[1])
    supplied = json.loads(wire['content'])
    assert supplied['今回の場面']['補足'] == 'その時は怖かった。'
    assert supplied['prior_premium_context'] == writer['prior_premium_context']
    assert len(supplied['past_user_records']) == 1 and supplied['past_user_records'][0]['scope'] == 'PAST_RECORD'
    assert action not in wire['content'] and initial['pending_question']['text'] not in wire['content']
    assert '今回の返事は本人が答えた場面に沿います' in system['content']


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('related', (False, True))
def test_focused_reply_uses_only_related_same_owner_as_of_sources(
        natural_questions, qdb, monkeypatch, tier, related):
    from publish_governance import parse_iso_utc
    from cocolon_meaning_experience_engine.natural_reply import SelfHostedNaturalReplySource

    memo = '先生に誘われたけど、少し怖かった。友人に頼まれたのに、寂しかった。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    other, _, _, _ = natural_questions(tier=tier, memo=memo)
    relevant_memo = '先生に誘われたけど、前は嬉しかった。'
    prior = insert_past(qdb, user, relevant_memo if related else '先輩に誘われたけど、嬉しかった。')
    insert_past(qdb, other, '先生に誘われたけど、別の本人は良かった。')
    insert_past(qdb, user, '昨日は白い鳥を見に行った。')
    past_day = parse_iso_utc(qdb.query('select created_at::text as created_at from public.emotions where id=$1',
        [prior])['rows'][0]['created_at']).astimezone(weather.JST).date().isoformat()
    matching_map = dict(title='先生に誘われた', description='誘いを受けるかを自分の余裕と照らしていました。')
    map_ref = {'id': str(uuid4())}
    graph_version = 'same-owner-graph'
    store_calls, captures = [], []

    async def prior_map(owner, input_id):
        assert (owner, input_id) == (user, parent)
        store_calls.append('map')
        return {'ref': map_ref, 'generated_at': f'{past_day}T00:00:00Z',
                'structures': [dict(title='会議の書類', description='別の話題です。'),
                               matching_map] if related else [
                                   dict(title='会議の書類', description='別の話題です。')]}

    async def prior_chart(owner, cutoff):
        assert owner == user
        store_calls.append('graph')
        return {'as_of_jst': cutoff.astimezone(weather.JST).isoformat(),
                'recorded_days': [
                    {'jst_date': past_day, 'record_count': 2, 'recorded_emotion_weights': {'平穏': 2, '怒り': 3}},
                    {'jst_date': cutoff.astimezone(weather.JST).date().isoformat(),
                     'record_count': 1, 'recorded_emotion_weights': {'平穏': 1}},
                ]}, graph_version

    async def related_answer(owner, input_id, guards):
        assert (owner, input_id) == (user, parent)
        assert all(row[0] == prior for row in guards)
        return None

    def transport(request):
        captures.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
                'content': 'ここで聞かせてくださったことを、Emlisは大切にしたいです。'}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    monkeypatch.setenv('COCOLON_EMLIS_PREMIUM_CONTEXT', 'true')
    monkeypatch.setenv('COCOLON_EMLIS_FOCUSED_REPLY', 'true')
    service = _active_application_owner(monkeypatch, provider, 'paid')
    monkeypatch.setattr(service.store, 'prior_map_context', prior_map)
    monkeypatch.setattr(service.store, 'related_deep_insight_answer', related_answer)
    monkeypatch.setattr(weather, 'build_prior_kokoro_observation', prior_chart)
    initial = run(service.start(user, parent))
    assert run(service.get(user, parent)) == initial and initial['state'] == 'AWAITING_ANSWER'
    refined = run(answer(service, user, initial, 'その時は不安だった。'))
    assert run(service.get(user, parent)) == refined and refined['body_state'] == 'REFINED'
    assert len(captures) == 2
    for index, cap in enumerate(captures):
        instruction = cap[0]['content']
        body = json.loads(cap[-1]['content'])
        assert ('同じ本人が前に書いた原文' in body) is (related and tier != 'free')
        assert ('prior_premium_context' in body) is (related and tier == 'premium')
        assert ('以前の原文から' in instruction) is (related and tier != 'free')
        assert ('声のかけ方を変え' in instruction) is (related and tier != 'free')
        comparison_instruction = ('同じ条件や大事にした点' if index == 0
                                  else '今回の答えが同じ条件や選び方に触れている場合')
        assert (comparison_instruction in instruction) is (related and tier == 'premium')
        assert ('気持ちが以前の記録だとわかる' in instruction) is (related and tier == 'premium')
        assert all(s not in cap[-1]['content'] for s in ('寂しかった', '白い鳥', '別の本人', '会議の書類'))
        if index == 1:
            current = body.get('今回の本人の言葉', body)
            assert current['先に表示する受け止め'] == refined['current_observation']['text'].split('\n\n', 1)[0]
            assert '喜び、いたわり、願い' not in instruction
        if related and tier != 'free':
            assert body['同じ本人が前に書いた原文']['原文'] == relevant_memo.rstrip('。')
            assert '今回の本人の言葉' in body
            assert '以前のことだと短く示します' in instruction
            assert '今回の原因になった、とは推測しません' in instruction
        if related and tier == 'premium':
            assert body['prior_premium_context']['watashi_map']['structures'] == [matching_map]
            assert body['prior_premium_context']['kokoro_graph']['recorded_days'] == [
                {'jst_date': past_day, 'recorded_emotions': ['平穏']}]
    assert bool(store_calls) is (tier == 'premium')
    snapshot = run(service.store.read(user, input_id=parent))
    observations = [e['payload'] for e in snapshot['events'] if e['kind'] == 'OBSERVATION']
    assert len(observations) == 2
    for observed in observations:
        assert observed.get('premium_context_guard') == (
            {'watashi_map': map_ref, 'kokoro_graph': graph_version} if related and tier == 'premium' else None)
    if related and tier == 'premium':
        graph_version = 'after-source-change'
        changed = run(service.get(user, parent))
        assert changed['body_state'] == 'CONTEXT_CHANGED' and changed['current_observation'] is None


def test_prior_map_read_revalidates_its_saved_cohort_with_existing_sql(saved_map_source):
    db, rpc, other, originals, snapshot = saved_map_source
    assert 'code' not in db.query('alter table public.emotions add column is_secret boolean not null default false')
    for migration in ('20261125205000_analysis_premium_structure_relations.sql',
                      '20261127080000_analysis_withhold_unaccepted_map.sql',
                      '20261128053622_emlis_prior_map_context.sql'):
        sql_script(db, migration)
    assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id in ($1,$2)", [OWNER, other])
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot)
    evidence = dict(artifact.private_evidence(), coverage=coverage, source_record_refs=[row['id'] for row in originals])
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    report_id = run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
        p_artifact_id=artifact.artifact_id, p_private_evidence=evidence, p_projection=graph,
        p_text='比較した条件', p_start=snapshot['period_start'], p_end=snapshot['period_end'])))
    entry = str(uuid4())
    assert 'code' not in db.query("insert into public.emotions values "
        "($1,$2,clock_timestamp() at time zone 'UTC','今日は提出した。','',array['仕事'],array['平穏'],'[]'::jsonb,true)",
        [entry, OWNER])

    def read(owner, input_id):
        args = [owner, input_id]
        return db.query('select public.emlis_thread_prior_map_context($1,$2) as result', args,
                        'service_role')['rows'][0]['result']

    previous = read(OWNER, entry)
    assert previous['ref']['id'] == report_id
    assert previous['structures'] and read(other, entry) is None
    assert read(OWNER, originals[0]['id']) is None
    acl = db.query("select has_function_privilege('anon','public.emlis_thread_prior_map_context(uuid,uuid)','execute') a, "
                   "has_function_privilege('authenticated','public.emlis_thread_prior_map_context(uuid,uuid)','execute') b")
    assert acl['rows'] == [{'a': False, 'b': False}]

    def reauthorize(owner=OWNER):
        ref = previous['ref']
        return db.query('select public.emlis_thread_prior_map_is_current($1,$2,$3,$4,$5,$6) as result',
            [owner, entry, report_id, ref['period_end'], ref['guard'], ref['visibility']],
            'service_role')['rows'][0]['result']

    assert reauthorize() is True and reauthorize(other) is False
    assert 'code' not in db.query('delete from public.analysis_observed_artifacts where id=$1', [report_id])
    assert read(OWNER, entry) is None and reauthorize() is True
    assert 'code' not in db.query('update public.emotions set is_secret=true where id=$1', [originals[0]['id']])
    assert reauthorize() is False
    assert 'code' not in db.query('update public.emotions set is_secret=false where id=$1', [originals[0]['id']])
    assert 'code' not in db.query('update public.emotions set memo=$2 where id=$1', [originals[0]['id'], '判断を見直した。'])
    assert reauthorize() is False
