"""Natural acknowledgement/question/answer over the actual existing SQL owners.

The single configured provider is synthetic. These tests establish lifecycle,
source/update binding and persisted reread, not actual 4B response quality.
"""
import asyncio
from hashlib import sha256
import json
from uuid import uuid4

import httpx
import pytest

from test_emlis_q2_application import run, answer
from test_emlis_q3_application import qdb as qdb  # noqa: PLC0414
from cocolon_meaning_experience_engine.natural_reply import (
    SOURCE_CONTEXT_VERSION, NaturalReply, build_natural_reply_messages)
from emlis_thread_service import EmlisThreadService, Q3_PROFILE
from emlis_thread_store import ThreadStoreError
from test_emlis_natural_reply_application import _active_application_owner, _pre_rollout_application_owner, _archived_text, _use_archived_question_wording, _observe_initial_natural_failures, insert_past
import emlis_thread_store


ONE = '褒められたのに、嬉しくなかった。'
THREE = ONE + '誘われたのに、悲しかった。頼まれたのに、寂しかった。'
ACK = '言葉を受け取ったときの気持ちは、単純ではなかったのですね。'
FINAL = 'まだはっきりしない部分も、そのままにしておけます。'

def _question_only(dto):
    assert dto['state'] == 'AWAITING_ANSWER'
    assert dto['pending_question']['question_id'] and dto['pending_question']['text']
    assert dto['current_observation'] is None
    assert not any(row['kind'] == 'OBSERVATION' for row in dto['timeline'])



@pytest.fixture
def natural_questions(qdb, monkeypatch):
    import health_consent_guard as consent

    # Outbound calls still run the real receipt check, even on MockTransport.
    # A second account may supply unrelated history, never the request owner.
    token = None

    def create(*, tier='free', memo=ONE, enabled=True):
        nonlocal token
        user, parent = str(uuid4()), str(uuid4())
        if token is None:
            async def receipt(name, payload, **kwargs):
                assert name == 'emlis_server_health_consent' and payload == {'p_user_id': user}
                return httpx.Response(200, json={'version': 'synthetic', 'revision': 1, 'granted': True})

            monkeypatch.setattr(consent, 'sb_post_rpc', receipt)
            token = consent.bind_owner(user, 'synthetic', 1)
        qdb.query('insert into auth.users values ($1)', [user])
        qdb.query('insert into public.profiles values ($1,$2)', [user, tier])
        qdb.query("insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,'',"
                  "array['仕事'],array['不安'],$4)",
                  [parent, user, memo, json.dumps([dict(type='不安', strength='medium')])])
        calls = []

        async def provider(material):
            data = json.loads(material.material_json)
            calls.append(data)
            stage = data.get('response_purpose', {}).get('stage', 'FINAL')
            answered = {
                'その時は重かった。': 'その時は重かったのですね。',
                '今は重いです。': '今は重いと感じているのですね。',
                'その時は怖かった。': 'その時は怖かったのですね。',
                'その時は苦しかった。': 'その時は苦しかったのですね。',
                'はい。': 'どんな意味として届いたのかは、今の言葉だけではまだ確かめきれていません。',
                '「嬉しくなかった」は誤りです。': '元の受け取り方について、訂正を伝えてくださったのですね。',
                '「悲しかった」は誤りです。': '元の受け取り方について、訂正を伝えてくださったのですね。',
            }
            text = (ACK if stage == 'PRE_QUESTION' else
                    answered[data['current_answers'][-1]['text']] if stage == 'REFINED' else FINAL)
            return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

        service = EmlisThreadService(runtime_profile=Q3_PROFILE,
            natural_reply_source=provider, natural_questions_enabled=enabled)
        _observe_initial_natural_failures(service, monkeypatch, calls)
        return user, parent, service, calls

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', qdb.rpc)
    try:
        yield create
    finally:
        if token is not None:
            consent.reset_owner(token)


def test_independent_consulting_action_does_not_block_first_natural_reply(natural_questions, qdb):
    user, parent, service, calls = natural_questions()
    action = '私は友人に旅程を相談しました。'
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1',
        [parent, action])
    initial = run(service.start(user, parent))
    assert initial['current_observation']['text'] in {ACK, FINAL}
    assert len(calls) == 1
    material = run(service.store.read(user, input_id=parent))
    assert material['original']['memo'] == ONE
    assert material['original']['memo_action'] == action
    assert run(service.get(user, parent))['current_observation'] == initial['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize(('tier', 'paid_policy', 'enabled'), [
    ('free', True, True),
    ('plus', False, False),
])
def test_ineligible_initial_question_skips_optional_source_planning(
        natural_questions, monkeypatch, tier, paid_policy, enabled):
    from cocolon_meaning_experience_engine import emlis_question

    user, parent, service, calls = natural_questions(tier=tier, enabled=enabled)
    service.paid_question_policy = paid_policy
    planned = []
    original_plan = emlis_question.original_meaning_plan

    def observe_plan(*args, **kwargs):
        planned.append(True)
        return original_plan(*args, **kwargs)

    monkeypatch.setattr(emlis_question, 'original_meaning_plan', observe_plan)
    reply = run(service.start(user, parent))
    assert reply['current_observation']['text'] == FINAL
    assert run(service.get(user, parent))['current_observation'] == reply['current_observation']
    assert len(calls) == 1
    assert planned == []


@pytest.mark.parametrize('event, feeling, ending', [
    ('褒められた', '嬉しくなかった', 'skip'),
    ('誘われた', '少し悲しかった', 'skip'),
    ('褒められた', '嬉しくなかった', 'answer'),
])
def test_plus_keeps_the_written_reaction_without_guessing_an_expectation_before_the_answer(
        natural_questions, monkeypatch, event, feeling, ending):
    # The Plus opening and skip from the real 9B job both added an expectation.
    memo = f'{event}のに、{feeling}。'
    raw = (f'{event}のに{feeling}、その気持ちをEmlisは受け取りました。\n'
           '期待していた反応と実際の自分の反応がズレた時、'
           'あるいは言葉の裏にある意味によって、喜びが生まれにくいこともあるのかもしれません。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    async def provider(material):
        material_data = json.loads(material.material_json)
        text = ('褒められたときは重かったのですね。まだ一人で最後まで試せていない自分自身への'
                'プレッシャーや、未練のような責任として届いていたのですね。'
                if material_data['current_answers'] else raw)
        return NaturalReply(text, provider.model, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    _question_only(opened)
    assert run(owner.get(user, parent)) == opened
    if ending == 'answer':
        final = run(answer(owner, user, opened, '褒められたときは重かった。まだ一人で最後まで試せていないからです。'))
        assert final['current_observation']['text'] == (
            '褒められたときは重かったんですね。'
            '「まだ一人で最後まで試せていないから」と、そこまで聞かせてくださってありがとうございます。')
    else:
        final = run(owner.action(user, opened['thread_id'], action='skip',
            expected_revision=opened['revision'], idempotency_key='received-without-an-expectation',
            question_id=opened['pending_question']['question_id']))
        assert final['current_observation']['text'] == (
            f'{event}のに、{feeling}んですね。'
            'そのときの気持ちを、そのまま聞かせてくださってありがとうございます。')
    assert final['state'] == 'COMPLETED' and final['pending_question'] is None
    assert run(owner.get(user, parent)) == final


_SELF_UNDERSTANDING_OPEN = (
    '頼られることが好きだと思っていました。'
    'でも、どんな相手だと引き受けたくなるかはまだ分からない。'
)
_SELF_UNDERSTANDING_QUESTION = (
    '「どんな相手だと引き受けたくなるか」について、'
    '思い当たる場面があれば聞かせてもらえますか？'
)


@pytest.mark.parametrize(('tier', 'memo', 'action', 'selection', 'expected'), [
    ('plus', '頼られることが好きだと思ってたけど、相手によるんだってわかった', '', '自己理解', None),
    ('plus', '褒められたのに、嬉しくなかった。私は結果より工夫を見てほしいのだと気づきました。', '', '自己理解', None),
    ('plus', 'まだよく分からない。', '', '自己理解', None),
    ('plus', f'友人は「{_SELF_UNDERSTANDING_OPEN}」と言いました。', '', '自己理解', None),
    ('plus', '友人の話です。どんな相手だと引き受けたくなるかはまだ分からない。', '', '自己理解', None),
    ('plus', 'どんな相手だと妹が引き受けたくなるのかはまだ分からない。', '', '自己理解', None),
    ('plus', _SELF_UNDERSTANDING_OPEN, '自分でできる範囲を選べる相手だと引き受けたいです。', '自己理解', None),
    ('plus', _SELF_UNDERSTANDING_OPEN, '自治会の依頼を引き受けた。', '自己理解', None),
    ('plus', _SELF_UNDERSTANDING_OPEN, '水槽のふたを閉じた。', '自己理解', _SELF_UNDERSTANDING_QUESTION),
    ('plus', 'どんなときにふたを閉じたくなるかはまだ分からない。', '水槽のふたを閉じた。', '自己理解', None),
    ('plus', _SELF_UNDERSTANDING_OPEN, 'どんなときに片付けたくなるかはまだ分からない。', '自己理解', None),
    ('plus', 'どんなときに片付けたくなるかはまだ分からない。どんな相手だと引き受けたくなるかはまだ分からない。',
     '', '自己理解', None),
    ('plus', _SELF_UNDERSTANDING_OPEN, '', '自己理解', _SELF_UNDERSTANDING_QUESTION),
    ('plus', 'どんなときに手伝いたくなるのかはまだ分からない。', '', '自己理解',
     '「どんなときに手伝いたくなるのか」について、思い当たる場面があれば聞かせてもらえますか？'),
    ('plus', '机に「散歩」と題した本があります。どんなときに散歩に出たくなるのかはまだ分からない。', '', '自己理解',
     '「どんなときに散歩に出たくなるのか」について、思い当たる場面があれば聞かせてもらえますか？'),
    ('plus', '「散歩」と題した本に、どんなときに散歩に出たくなるのかはまだ分からない、と書いてありました。', '', '自己理解', None),
    ('plus', '机に「散歩」と題した本があります。「どんなときに散歩に出たくなるのかはまだ分からない。」', '', '自己理解', None),
    ('plus', '机に「散歩と題した本があります。どんなときに散歩に出たくなるのかはまだ分からない。', '', '自己理解', None),
    ('free', '机に「散歩」と題した本があります。どんなときに散歩に出たくなるのかはまだ分からない。', '', '自己理解', None),
    ('free', _SELF_UNDERSTANDING_OPEN, '', '自己理解', None),
    ('plus', ONE, '', '不安', '褒められたとき、嬉しくなかった理由に、何か心当たりはありますか？'),
])
def test_home_self_understanding_only_asks_about_an_explicit_open_focus(
        natural_questions, qdb, monkeypatch, tier, memo, action, selection, expected):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    qdb.query('update public.emotions set memo_action=$2,emotions=$3,emotion_details=$4 where id=$1',
              [parent, action, [selection], json.dumps([dict(type=selection, strength='medium')])])

    async def provider(material):
        return NaturalReply('そのことを伝えてくださったのですね。', 'synthetic-9b', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    result = run(owner.start(user, parent))
    assert result['issued_count'] == int(expected is not None)
    if expected:
        _question_only(result)
    else:
        assert result['current_observation'] is not None
    pending = result['pending_question']
    assert (pending and pending['text']) == expected
    assert run(owner.get(user, parent)) == result


@pytest.mark.parametrize('action', ['answer', 'skip'])
@pytest.mark.parametrize('use_production_model', [False, True])
@pytest.mark.parametrize(('memo', 'memo_action'), [
    (_SELF_UNDERSTANDING_OPEN, ''),
    (_SELF_UNDERSTANDING_OPEN, '水槽のふたを閉じた。'),
    ('机に「散歩」と題した本があります。' + _SELF_UNDERSTANDING_OPEN, ''),
])
@pytest.mark.parametrize('legacy_opening', [True, False])
def test_home_self_understanding_question_preserves_its_answer_or_skip(
        natural_questions, qdb, monkeypatch, action, memo, memo_action, use_production_model, legacy_opening):
    from cocolon_meaning_experience_engine.natural_reply import (
        PLUS_SELF_UNDERSTANDING_OPENING_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS,
        SELF_UNDERSTANDING_CONTEXT_VERSION,
    )

    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
              [parent, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')]), memo_action])
    past_id = insert_past(qdb, user, '以前は頼られることが好きだと思っていました。')
    calls = []
    writer_calls = []
    answer_text = '相手がこちらの都合を先に聞いてくれたときは、引き受けたいと思いました。'
    response = '都合を先に聞いてくれた相手なら、引き受けたいと思えたんですね。その違いを聞けて、Emlisはあなたのことを少し知れました。'

    async def provider(material):
        content = json.loads(material.material_json)
        calls.append(content)
        writer_calls.append(json.loads(material.writer_material_json))
        text = response if content['current_answers'] else '引き受けたいと思う相手について、今も考えているんですね。'
        return NaturalReply(text, 'synthetic-9b', material.source_prefix_ref)

    if use_production_model:
        provider.model = QWEN_9B_NATURAL_ALIAS
    create_owner = _pre_rollout_application_owner if legacy_opening else _active_application_owner
    owner = create_owner(monkeypatch, provider, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER'
    if legacy_opening:
        assert [past['input_id'] for past in calls[0]['past_user_records']] == [past_id]
        assert writer_calls[0]['source_context_version'] == (PLUS_SELF_UNDERSTANDING_OPENING_CONTEXT_VERSION
            if use_production_model else SELF_UNDERSTANDING_CONTEXT_VERSION)
        if use_production_model:
            current, = writer_calls[0]['records']
            assert current['scope'] == 'CURRENT_INPUT'
            assert 'どんな相手だと引き受けたくなるかはまだ分からない。' in json.dumps(current, ensure_ascii=False)
            assert '以前は頼られること' not in json.dumps(writer_calls[0], ensure_ascii=False)
    else:
        _question_only(opened)
        assert not calls and not writer_calls
    question_id = opened['pending_question']['question_id']
    if action == 'skip':
        completed = run(owner.action(user, opened['thread_id'], action='skip',
            expected_revision=opened['revision'], idempotency_key='skip-self-understanding', question_id=question_id))
        assert not completed['answer_saved']
        assert calls[-1]['current_answers'] == [] and calls[-1]['past_user_records'] == []
        assert len(writer_calls[-1]['records']) == 1
    else:
        completed = run(answer(owner, user, opened, answer_text))
        assert completed['answer_saved']
        assert completed['current_observation']['text'] == response
        assert calls[-1]['current_answers'][0]['ai_question_context'] == _SELF_UNDERSTANDING_QUESTION
        assert calls[-1]['current_answers'][0]['text'] == answer_text
        assert [past['input_id'] for past in calls[-1]['past_user_records']] == [past_id]
        assert [record['scope'] for record in writer_calls[-1]['records']] == ['CURRENT_INPUT', 'PAST_RECORD']
        record = writer_calls[-1]['records'][0]
        supplements = [*record['active_fields'], *record.get('unresolved_sources', [])]
        assert any(row['source_role'] == 'SUPPLEMENTAL_ANSWER'
                   and row.get('text', row.get('fields', {}).get('memo')) == answer_text
                   and row.get('ai_question_context') == _SELF_UNDERSTANDING_QUESTION
                   for row in supplements)
        assert [row['question_id'] for row in completed['timeline'] if row['kind'] == 'ANSWER'] == [question_id]
        replay = run(answer(owner, user, opened, answer_text))
        assert replay['current_observation'] == completed['current_observation']
        assert replay['timeline'] == completed['timeline']
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1 and not completed['can_continue']
    reopened = run(owner.get(user, parent))
    assert reopened['current_observation'] == completed['current_observation']
    assert reopened['timeline'] == completed['timeline']
    assert len(calls) == 1 + legacy_opening
    assert writer_calls[-1]['source_context_version'] == SELF_UNDERSTANDING_CONTEXT_VERSION
    assert all('emotion_details' not in call['records'][0]['metadata'] for call in writer_calls)


def test_home_self_understanding_keeps_an_issued_legacy_question_answerable(natural_questions, qdb, monkeypatch):
    memo = '褒められたのに、嬉しくなかった。私は結果より工夫を見てほしいのだと気づきました。'
    user, parent, old_owner, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
              [parent, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    _use_archived_question_wording(monkeypatch, old_owner)
    opened = run(old_owner.start(user, parent))
    assert opened['pending_question']['text'] == '「褒められた」は、あなたにはどんな意味として届きましたか。'

    active = _active_application_owner(monkeypatch, old_owner.natural_reply_source, 'paid')
    completed = run(answer(active, user, opened, 'その時は重かった。'))
    assert completed['state'] == 'COMPLETED' and completed['answer_saved']
    assert completed['current_observation']['text'] == 'その時は重かったのですね。'
    assert completed['issued_count'] == 1


@pytest.mark.parametrize(('case', 'reply_exists'), [
    ('related_history', True),
    ('bound_answer', True),
    ('bound_answer_no_question', True),
    ('bound_answer_question_only', False),
    ('bound_answer_reported_wish', True),
    ('bound_answer_attributed_report', True),
    ('bound_answer_hearsay', False),
    ('bound_answer_unrelated_report', False),
])
def test_plus_self_understanding_recovers_real_9b_trailing_question_from_current_evidence(
        natural_questions, qdb, monkeypatch, case, reply_exists):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    first = case == 'related_history'
    memo = ('夜の練習は一人が好きだと思っていたけれど、今は初めての曲なら仲間と練習する方が好きだと分かった。'
            if first else '手伝うのは好きだと思っていました。どんなときに手伝いたくなるのかはまだ分からない。')
    history = ('夜の練習は曲に関係なく一人の方が好きだと思っていました。'
               if first else '以前は人に頼られたらどんなときも嬉しいと思っていました。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1', [parent, ['自己理解'], details])
    past = insert_past(qdb, user, history)
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1', [past, ['自己理解'], details])
    authored_answer = 'できるところを自分で選べる頼み方なら、手伝いたいと思いました。'
    if case in {'bound_answer_reported_wish', 'bound_answer_attributed_report'}:
        authored_answer = '姉は、できるところを自分で選べる頼み方なら手伝いたいと言いました。'
    elif case == 'bound_answer_hearsay':
        authored_answer = '姉は、できるところを自分で選べる頼み方なら手伝いたいと言ったそうです。'
    elif case == 'bound_answer_unrelated_report':
        authored_answer = '姉は、相手と時間を合わせられるなら相談したいと言いました。'

    # Responses from the approved December 1 9B run, with no user records.
    first_raw = ('夜の練習について、一人が好きなことと仲間と練習することのどちらが好きなか、その基準が「曲」によって変わることに気づかれたんですね。'
                 '以前は曲に関係なく一人の方が好きだと思っていたけれど、今回は初めての曲なら仲間と練習する方が好きだと分かった、という変化を Emlis は受け取っています。'
                 '\n'
                 '\n'
                 '「何をするか」によって「誰とやるか」の好みが柔軟に変わるという、自分自身の新しい見方を見つけたこと、とても素敵だと思います。'
                 'この気づきによって、練習の準備や環境作りがこれまでとどう違うのか、あるいはどんな新しい楽しみ方ができるのか、もう少し詳しく教えていただけますか？')
    answer_raw = ('以前は「頼られたらどんなときも嬉しい」と思っていたけれど、今回は「できるところを自分で選べる頼み方なら、手伝いたい」という気持ちになったと書いていますね。'
                 '\n'
                 '\n'
                 'Emlis は、その変化をとても大切に受け取りました。'
                 '以前は相手の要請そのものへの反応で嬉しかったのに対し、今は「自分がどこまでできるか」を自分で判断して関われることが、より手伝いたいという意欲を湧かせているのだと理解できました。'
                 '\n'
                 '\n'
                 '自分で選べる範囲で関わりたい、というその具体的な感覚は、どんな場面で特に強く感じられるのでしょうか？')
    grounded_answer = 'できるところを自分で選べる頼み方なら手伝いたいと思ったんですね。'
    raw = first_raw if first else answer_raw
    if case == 'bound_answer_no_question':
        raw = grounded_answer
    if case == 'bound_answer_question_only':
        raw = 'どんな場面でそう感じるのでしょうか？'
    if case == 'bound_answer_attributed_report':
        raw = 'できるところを自分で選べる頼み方なら手伝いたいと、お姉さんが話していたんですね。'
    messages = []

    def complete(request):
        messages.append(json.loads(request.content)['messages'])
        text = raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    if first:
        assert history in messages[0][-1]['content']
    else:
        _question_only(result)
        assert messages == []
        assert result['state'] == 'AWAITING_ANSWER'
        assert result['pending_question']['text'] == '「どんなときに手伝いたくなるのか」について、思い当たる場面があれば聞かせてもらえますか？'
        question = result['pending_question']['question_id']
        opened = result
        result = run(answer(owner, user, opened, authored_answer))
        assert result['answer_saved'] and authored_answer in messages[-1][-1]['content']
        assert history in messages[-1][-1]['content']
        assert [(row['question_id'], row['text']) for row in result['timeline'] if row['kind'] == 'ANSWER'] == [
            (question, authored_answer)]
        replay = run(answer(owner, user, opened, authored_answer))
        assert replay['current_observation'] == result['current_observation']
    assert result['issued_count'] == (0 if first else 1)
    assert not result['pending_question'] and not result['can_continue']
    if first:
        expected = ('夜の練習は一人が好きだと思っていたけれど、今は初めての曲なら、仲間と練習する方が好きだと分かったんですね。'
                    '前にどう思っていたかも、今回どんな条件に気づいたかも、Emlisに伝わりました。')
    elif case == 'bound_answer_no_question':
        expected = grounded_answer
    elif case == 'bound_answer_attributed_report':
        expected = raw
    elif case == 'bound_answer_reported_wish':
        expected = ('できるところを自分で選べる頼み方なら、手伝いたいと、お姉さんが話したんですね。'
                    'どんなときに手伝いたくなるのかを考える中で、そのお話もEmlisに聞かせてくださってありがとうございます。')
    else:
        expected = ('手伝うのは好きだと思っていたんですね。'
                    'できるところを自分で選べる頼み方なら、手伝いたいと思ったと聞けて、Emlisはうれしいです。')
    assert result['state'] == ('COMPLETED' if reply_exists else 'RESPONSE_FAILED')
    if reply_exists:
        assert result['current_observation']['text'] == expected
    else:
        assert result['current_observation'] is None
    assert run(owner.get(user, parent)) == result
    assert len(messages) == 1


@pytest.mark.parametrize('archived', [True, False], ids=['archived-9b', 'already-grounded'])
def test_plus_initial_self_understanding_keeps_what_is_new_in_the_written_condition(
        natural_questions, qdb, monkeypatch, archived):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    memo = '夜の練習は一人が好きだと思っていたけれど、今は初めての曲なら仲間と練習する方が好きだと分かった。'
    history = '夜の練習は曲に関係なく一人の方が好きだと思っていました。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    past = insert_past(qdb, user, history)
    for input_id in (parent, past):
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                      [input_id, ['自己理解'], details])
    expected = ('夜の練習は一人が好きだと思っていたけれど、今は初めての曲なら、'
                '仲間と練習する方が好きだと分かったんですね。仲間と練習する時間も楽しめるといいですね。')
    if archived:
        # Original initial response from the December 2 9B job, dc7l9im7bikc73akrhh0.
        raw = ('夜の練習で、初めてなら仲間としたいという気持ち、Emlis は受け取りました。\n'
               '以前は曲に関係なく一人が好みだったけれど、今は「初めて」という条件がついて、気持ちが変わったのですね。\n'
               '一人でも仲間でも、Emlis はその変化を尊重します。')
    else:
        expected = raw = ('初めての曲を練習するときは、仲間と練習する方が好きだと分かったんですね。'
                          '一人で練習する方が好きだと思っていた頃のお話も聞けて、Emlisはうれしいです。')
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    immediate = run(owner.start(user, parent))
    reread = run(owner.get(user, parent))
    assert immediate == reread and immediate['state'] == 'COMPLETED' and immediate['issued_count'] == 0
    assert immediate['current_observation']['text'] == expected
    assert len(calls) == 1 and history in calls[0][-1]['content']


@pytest.mark.parametrize('case', ['help', 'invite', 'book_market'])
def test_plus_self_understanding_real_9b_opening_keeps_the_only_issued_question(
        natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    if case == 'help':
        memo = '手伝うのは好きだと思っていました。どんなときに手伝いたくなるのかはまだ分からない。'
        focus = 'どんなときに手伝いたくなるのか'
        written = 'できるところを自分で選べる頼み方なら、手伝いたいと思いました。'
        observed = 'できるところを自分で選べる頼み方なら、手伝いたいと思ったんですね。'
        raw = ('以前は、誰かが頼ってきたらどんな状況でも「嬉しい」と思っていたけれど、今日は「手伝うこと自体が好きだ」という気持ちと、「どんな時に手伝いたくなるのかはまだ分からない」という部分の両方を大切にしていることに気づきました。'
               '\n'
               '\n'
               '「頼られることへの喜び」と「手伝うことへの好き」を分けて捉えるようになったのは、とても新鮮な視点ですね。'
               'Emlis も、その変化を本人の言葉から確かに感じ取ることができました。'
               '\n'
               '\n'
               'この新しい気づきを通じて、本人の自分への見方が少し深まったように感じます。'
               'その具体的な変化について、もう少し詳しく教えていただけますか？')
    elif case == 'invite':
        memo = '人を誘って白鳥を見に行くのは好きだと思っていました。どんなときに人を誘いたくなるのかはまだ分からない。'
        focus = 'どんなときに人を誘いたくなるのか'
        written = '私は、途中で帰る時間を自分で決められる集まりなら、声をかけてみたいと思いました。'
        observed = '途中で帰る時間を自分で決められる集まりなら、声をかけてみたいと思ったんですね。'
        raw = ('白鳥を見に行くことを楽しみに誘う気持ちがあるのは、とても素敵なことですね。'
               'その「好きだ」という確かな気持ちと、「どんなときに人を誘いたくなるのかはまだ分からない」という、まだ解き明かされていない部分の両方を大切にしている姿が伝わってきます。'
               '\n'
               '\n'
               '「好きだ」という確信があるからこそ、その理由がまだ見えないことにも不安にならず、そのまま受け止めているのかもしれません。'
               'Emlis には、その「分からない」部分こそが、これから誰と、どんなタイミングで白鳥を見に行きたいかという新しい発見へとつながる扉のように感じられます。'
               '\n'
               '\n'
               'その「まだ分からない」部分について、もう少し話してみませんか？')
    else:
        memo = '古本市では一人で棚を見るのが好きだと思っていました。どんなときに友人を誘いたくなるのかはまだ分からない。'
        focus = 'どんなときに友人を誘いたくなるのか'
        written = '私は、回る棚を先に自分で決められる日なら、友人と一緒に見て歩きたいです。'
        observed = '回る棚を先に自分で決められる日なら、友人と一緒に見て歩きたいんですね。'
        raw = focus + 'はまだ分からないんですね。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                    [parent, ['自己理解'], details])
    if case == 'help':
        insert_past(qdb, user, '以前は人に頼られたらどんなときも嬉しいと思っていました。')
    if case == 'book_market':
        insert_past(qdb, user, '前は、古本市では棚を一人で見て回る方が好きだと思っていました。')
    requests = []
    answer_raw = ('古本市での一人での楽しみと、友人を誘いたい瞬間の条件が、あなたの言葉から確かに伝わってきました。'
                     '以前は「一人で棚を回る方が好きだ」と感じていたけれど、今回は「回る棚を先に自分で決められる日なら、一緒に見て歩きたい」という具体的な希望が見えてきましたね。'
                     '\n'
                     '\n'
                     'この変化は、単に「一人が好き」から「二人が好き」へと気持ちが入れ替わったわけではなく、あなたが古本市という場の中で、自分自身のペースや選択の自由をどう大切にしたいかという視点が、より明確になったからではないでしょうか。'
                     '自分のペースで進めることが、結果として友人との共有をより心地よいものにするという気づきがあるように感じます。'
                     '\n'
                     '\n'
                     'Emlis には、あなたが古本市という空間で、自分自身と他者との距離感をどう調整したいかという繊細な感覚を持っていることがよく分かります。'
                     'その「自分で決められる日」という条件が、あなたにとっての理想の共有の形なのですね。')

    def complete(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            text = raw
        elif case == 'book_market':
            text = answer_raw
        else:
            text = observed + 'どんな場合か、もう少し聞かせていただけますか？'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    expected_opening = f'{focus}はまだ分からないんですね。'
    if case != 'book_market':
        expected_opening = memo.split('と思っていました。', 1)[0] + 'と思っていたけれど、' + expected_opening
    assert _archived_text(owner, user, parent, opened) == expected_opening
    assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert run(owner.get(user, parent)) == opened
    finished = run(answer(owner, user, opened, written))
    assert finished['state'] == 'COMPLETED' and finished['answer_saved'] and finished['issued_count'] == 1
    assert finished['pending_question'] is None and not finished['can_continue']
    expected_answer = ('回る棚を先に自分で決められる日なら、友人と一緒に見て歩きたい'
                       if case == 'book_market' else observed.removesuffix('んですね。'))
    assert finished['current_observation']['text'] == (
        memo.split('と思っていました。', 1)[0] + 'と思っていたんですね。'
        + expected_answer + 'と聞けて、Emlisはうれしいです。')
    assert [row['question_id'] for row in finished['timeline'] if row['kind'] == 'ANSWER'] == [
        opened['pending_question']['question_id']]
    assert run(owner.get(user, parent)) == finished
    assert len(requests) == 2


@pytest.mark.parametrize(('preference', 'focus', 'raw', 'accepted'), [
    ('手伝うのは好きだ', 'どんなときに手伝いたくなるのか',
     '手伝うのは好きだと思っていらっしゃるのですね。ただ、具体的にどんなときに手伝いたくなるのかはまだ分からないとのこと、Emlis もその感覚を尊重します。',
     '手伝うのは好きだと思っていたんですね。ただ、具体的にどんなときに手伝いたくなるのかはまだ分からないとのこと、Emlis もその感覚を尊重します。'),
    ('庭の手入れは一人でするのが好きだ', 'どんなときに家族を誘いたくなるのか',
     '庭の手入れを一人でやるのが好きだとおっしゃる中、家族を誘いたくなるタイミングはまだ分からないとのこと、Emlis もその感覚を尊重します。',
     '庭の手入れは一人でするのが好きだと思っていた一方で、家族を誘いたくなるタイミングはまだ分からないとのこと、Emlis もその感覚を尊重します。'),
    ('古本市では一人で棚を見るのが好きだ', 'どんなときに友人を誘いたくなるのか',
     '古本市で一人で棚を見るのが好きだとおっしゃるのですね。\n友人を誘いたくなるタイミングについては、まだ分からないとのことでした。',
     '古本市では一人で棚を見るのが好きだと思っていたんですね。'
     '「どんなときに友人を誘いたくなるのかはまだ分からない」と、そこまで聞かせてもらえて、Emlisはうれしいです。'),
    pytest.param(
        '古本市では一人で棚を見るのが好きだ', 'どんなときに友人を誘いたくなるのか',
        ('古本市でのあなたの気持ちの変化、Emlis は確かに受け取りました。'
         '以前は「一人で棚を見ること」を好んでいたのが、今は「一人で見るのが好き」という感覚の中に、'
         '「友人を誘いたくなるかもしれない」という新しい可能性が芽生えているのですね。\n\n'
         'この「まだ分からない」という部分に、一人の静かな時間と、誰かと共有したいという温かい期待が両方含まれているように感じます。'
         '古本市という場所が、あなたの内側にあるこの小さな変化を優しく映し出してくれているのかもしれません。\n\n'
         'このように、自分の好みが少しずつ色づいていくのを実感できたことは、とても貴重な気づきだと思います。'
         'Emlis も、あなたが古本市でどんな出会いや発見をしながら、その「分からない」が'
         'いつか形になっていくのか、一緒に見守りたいと思います。'),
        '古本市では一人で棚を見るのが好きだと思っていたけれど、どんなときに友人を誘いたくなるのかはまだ分からないんですね。',
        id='actual-book-market-projected-wish'),
    ('庭の手入れは一人でするのが好きだ', 'どんなときに家族を誘いたくなるのか',
     '庭の手入れは一人でするのが好きだと思っていたんですね。家族を誘う条件はまだ分からないんですね。',
     '庭の手入れは一人でするのが好きだと思っていたんですね。家族を誘う条件はまだ分からないんですね。'),
    ('庭の手入れは一人でするのが好きだ', 'どんなときに家族を誘いたくなるのか',
     '庭の手入れは家族とするのが好きだとおっしゃるのですね。家族を誘う条件はまだ分からないんですね。',
     '庭の手入れは家族とするのが好きだとおっしゃるのですね。家族を誘う条件はまだ分からないんですね。'),
])
def test_plus_self_understanding_preserves_written_past_preference(
        natural_questions, qdb, monkeypatch, preference, focus, raw, accepted):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    memo = f'{preference}と思っていました。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [parent, ['自己理解'], details])
    if preference.startswith('古本市では'):
        past = insert_past(qdb, user, '前は、古本市では棚を一人で見て回る方が好きだと思っていました。')
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                      [past, ['自己理解'], details])
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert _archived_text(owner, user, parent, opened) == accepted
    assert run(owner.get(user, parent)) == opened
    assert len(requests) == 1
    assert [record['scope'] for record in json.loads(requests[0]['messages'][-1]['content'])['records']] == ['CURRENT_INPUT']


@pytest.mark.parametrize('tier,case', [
    ('free', 'captured'), ('plus', 'captured'), ('premium', 'captured'),
    ('plus', 'already-grounded'), ('plus', 'different-topic'), ('free', 'separate-action'),
])
def test_self_understanding_reading_group_keeps_prior_view_and_open_focus(
        natural_questions, qdb, monkeypatch, tier, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    prior = '夕方の読書会はいつも好きだ'
    focus = 'どんな場面なら読書会で話したくなるのか'
    memo = f'{prior}と思っていました。私は、{focus}、まだ分かりません。'
    # Verbatim initial responses from the approved 12/4 comparison.
    raw = {
        'free': ('夕方の読書会がいつも好きだと思っていらっしゃるんですね。その中で、どんな場面で話したくなるのか'
                 'まだ分からないという点、Emlis はそれが「好き」という気持ちとどう結びついているのか、大切に受け止めました。\n'),
        'plus': ('夕方の読書会がいつも好きだとおっしゃる中、どんな場面で話したくなるかまだ分からないとのこと、'
                 'Emlis もその感覚を共有します。\n'),
        'premium': ('夕方の読書会がいつも好きだとおっしゃる中、どんな場面で話したくなるかまだ分からないとのこと、'
                    'Emlis もその感覚を大切に受け止めました。\n'),
    }[tier]
    expected = (f'{prior}と思っていたんですね。'
                '読書会で話したくなるのがどんな場面か、まだ分からないところまで、'
                'Emlisに聞かせてくださってありがとうございます。')
    action = ''
    if case == 'already-grounded':
        raw = expected = f'{prior}と思っていたんですね。読書会で話したくなる場面は、まだ分からないんですね。'
    elif case == 'different-topic':
        raw = expected = raw.strip().replace('夕方の読書会', '夕方の演奏会')
    elif case == 'separate-action':
        action = '机の引き出しを閉めました。'
        raw = expected = raw.strip()

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
        [parent, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')]), action])
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['state'] == ('COMPLETED' if tier == 'free' else 'AWAITING_ANSWER')
    if tier == 'free':
        assert result['issued_count'] == 0 and result['pending_question'] is None
    else:
        assert result['issued_count'] == 1
        assert result['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert _archived_text(owner, user, parent, result) == expected
    assert run(owner.get(user, parent)) == result
    assert len(calls) == 1


@pytest.mark.parametrize('tier, draft', [
    ('free', '夏祭りの飾りつけが好きだったという気持ち、Emlis は受け取りました。'
             'その一方で、受付を手伝いたくなる場面はまだ分からないというお気持ちも、Emlis は大切にしています。\n'),
    ('plus', '夏祭りの飾りつけが好きだということ、Emlis も存じます。'
             'ただ、受付を手伝いたくなる具体的な場面については、まだ Emlis も分かりませんでした。\n'),
    ('premium', '夏祭りの飾りつけが好きだということ、Emlis も存じ上げております。\n'
                'ただ、夏祭りの受付を手伝いたくなる具体的な場面については、まだ Emlis も分かりませんでした。\n'),
])
def test_self_understanding_festival_opening_keeps_whose_uncertainty_it_is(
        natural_questions, qdb, monkeypatch, tier, draft):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    prior = '町内の夏祭りでは会場の飾りつけが好きだ'
    focus = 'どんな場面なら夏祭りの受付を手伝いたくなるのか'
    memo = f'{prior}と思っていました。私は、{focus}、まだ分かりません。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
        [parent, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])

    def complete(request):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['issued_count'] == int(tier != 'free')
    if tier == 'free':
        assert result['state'] == 'COMPLETED' and result['pending_question'] is None
    else:
        assert result['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert _archived_text(owner, user, parent, result) == (
        f'{prior}と思っていたんですね。'
        '夏祭りの受付を手伝いたくなるのがどんな場面か、まだ分からないところまで、Emlisに聞かせてくださってありがとうございます。')
    assert run(owner.get(user, parent)) == result


@pytest.mark.parametrize(('preference', 'focus', 'action', 'history', 'raw', 'reply_kind'), [
    ('店の手書きの案内を作るのは好きだ', 'どんなときに案内を書きたくなるのか', '玄関の窓を閉じた。',
     '前は店の案内を書くのなら、どんな日でも好きだと思っていました。',
     '手書きの案内を作ることを好きだとおっしゃるのですね。'
     'また、玄関の窓を閉められたとのこと、Emlis もその静かな瞬間が伝わってきます。'
     'ただ、どんなときに案内を書きたくなるのかはまだ分からないとおっしゃっています。'
     'その条件がまだ見えていないのは、とても自然なことだと思います。', 'grounded'),
    ('庭の花を描くのは好きだ', 'どんなときに友人へ絵の下書きを頼みたくなるのか', '書斎の窓を閉じた。',
     None,
     '庭の花を描くことが好きだとおっしゃるのですね。'
     '書斎の窓を閉められたとのこと、静かな時間をお過ごしだったようです。'
     '友人へ絵の下書きを頼みたくなる具体的なタイミングはまだ見つかっていないようですが、'
     'Emlis にはその感覚を大切に続けていただければと思います。', 'received'),
    ('庭の花を描くのは好きだ', 'どんなときに友人へ絵の下書きを頼みたくなるのか',
     '書斎の窓を閉じた。', None,
     '庭の花を描くのは好きだと思っていたんですね。'
     'どんなときに友人へ絵の下書きを頼みたくなるのか、まだ分からないところまで話してもらえて、Emlisはうれしいです。'
     '書斎の窓を閉じたことも聞きました。', 'original'),
    ('店の手書きの案内を作るのは好きだ', 'どんなときに案内を書きたくなるのか',
     '玄関の窓を閉じた。', None,
     '手書きの案内を作ることを好きだとおっしゃる点、Emlis にはとても温かみのある気持ちに感じました。'
     'また、その衝動が具体的に芽生えるタイミングについては、まだ分からないとおっしゃっているようですね。', 'received'),
    ('店の手書きの案内を作るのは好きだ', 'どんなときに案内を書きたくなるのか',
     '玄関の窓を閉じた。', None,
     '手書きの案内を作ることを好きだとおっしゃるのですね。'
     'また、その衝動が湧く具体的なタイミングについてはまだわからないとおっしゃっていました。'
     'Emlis には、その不確かさも含めて受け止めさせていただきます。', 'received'),
    ('手書きの案内を作る衝動に任せるのは好きだ', 'どんなときに案内を書きたくなるのか',
     '玄関の窓を閉じた。', None,
     '手書きの案内を作る衝動に任せることを好きだとおっしゃるのですね。'
     'また、その衝動が湧く具体的なタイミングについてはまだわからないとおっしゃっていました。', 'original'),
    ('手書きで行事の記録を作るのは好きだ', 'どんなときに行事の記録を書きたくなるのか',
     '玄関の窓を閉じた。', None,
     '手書きの案内を作ることを好きだとおっしゃるのですね。'
     'また、その衝動が湧く具体的なタイミングについてはまだわからないとおっしゃっていました。', 'original'),
], ids=['handwritten-notice', 'garden-sketch', 'already-received', 'captured-before-answer',
        'captured-before-skip', 'authored-impulse', 'different-preference'])
def test_plus_self_understanding_opening_does_not_invent_how_an_independent_action_felt(
        natural_questions, qdb, monkeypatch, preference, focus, action, history, raw, reply_kind):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    memo = f'{preference}と思っていました。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
                                  [parent, ['自己理解'], details, action])
    if history:
        insert_past(qdb, user, history)
    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
                {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == opened
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    expected = f'{preference}と思っていたけれど、{focus}はまだ分からないんですね。'
    if reply_kind == 'received':
        expected = (f'{preference}と思っていたんですね。'
                    f'「{focus}はまだ分からない」と、そこまで聞かせてもらえて、Emlisはうれしいです。')
    elif reply_kind == 'original':
        expected = raw
    assert _archived_text(owner, user, parent, opened) == expected
    saved = run(owner.store.read(user, input_id=parent))
    assert saved['original']['memo_action'] == action
    receipt = next(event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)


@pytest.mark.parametrize('archived', [True, False], ids=['archived-9b', 'already-grounded'])
def test_plus_opening_keeps_a_previous_view_separate_from_a_current_uncertainty(
        natural_questions, qdb, monkeypatch, archived):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    focus = 'どんなときに手伝いたくなるのか'
    memo = f'手伝うのは好きだと思っていました。{focus}はまだ分からない。'
    history = '以前は人に頼られたらどんなときも嬉しいと思っていました。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    past = insert_past(qdb, user, history)
    for input_id in (parent, past):
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                      [input_id, ['自己理解'], details])
    grounded = f'手伝うのは好きだと思っていたけれど、{focus}はまだ分からないんですね。'
    if archived:
        # Earlier actual 9B opening, job-dc7l9im7bikc73akrhh0.
        raw = ('以前は頼られたらどんなときも嬉しいと思っていましたが、今回は「手伝うのは好きだ」という気持ちのままで、'
               'どんなときに手伝いたくなるのかまだ分からないと書かれました。\n'
               'Emlis も、その「まだ分からない」という部分に、以前とは少し違う新しい気づきがあるように感じます。')
    else:
        grounded = raw = (f'以前は「手伝うのは好きだ」と思っていたんですね。'
                          f'{focus}は、まだ分からないということも聞きました。')
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    immediate = run(owner.start(user, parent))
    reread = run(owner.get(user, parent))
    assert immediate == reread and immediate['state'] == 'AWAITING_ANSWER' and immediate['issued_count'] == 1
    assert immediate['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert len(calls) == 1 and history not in calls[0][-1]['content']
    assert _archived_text(owner, user, parent, immediate) == grounded


@pytest.mark.parametrize('followup', ['free', 'answer', 'skip', 'current-view'])
def test_home_receives_a_past_view_without_making_it_current(
        natural_questions, qdb, monkeypatch, followup):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    tier = 'plus' if followup in {'answer', 'skip'} else 'free'
    focus = 'どんなときに友人へ下絵を頼みたくなるのか'
    view = '版画を作るのは好きだ'
    memo = f'{view}と思っていました。{focus}はまだ分からない。'
    action = ('今も版画を作るのは好きだと思っています。' if followup == 'current-view'
              else '台所の窓を閉じた。')
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
              [parent, ['自己理解'], details, action])
    ending = f'{focus}は、まだ分からないんですね。'
    if followup != 'current-view':
        ending += '台所の窓を閉じたことも聞きました。'
    false_present = f'今も{view}と思っているんですね。' + ending
    expected = false_present if followup == 'current-view' else f'{view}と思っていたんですね。' + ending
    written = '色を先に一つ決めてからなら、友人へ下絵を頼みたいと思いました。'
    answered = ('色を一つ決めてからなら、友人へ下絵を頼みたいと思ったんですね。'
                '色を決める順序が関わっていると聞けて、Emlisはうれしいです。')
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'][-1]['content'])
        text = answered if written in calls[-1] else false_present
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == opened
    if tier == 'free':
        assert opened['state'] == 'COMPLETED' and opened['issued_count'] == 0
        assert opened['current_observation']['text'] == expected
        assert len(calls) == 1
    else:
        assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
        _question_only(opened)
        assert not calls
        question = opened['pending_question']
        assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
        if followup == 'answer':
            completed = run(answer(owner, user, opened, written))
            expected_answer = answered.replace('色を一つ', '色を先に一つ')
            assert completed['answer_saved'] and completed['current_observation']['text'] == expected_answer
        else:
            skip = dict(action='skip', expected_revision=opened['revision'], idempotency_key='skip-past-view',
                        question_id=question['question_id'])
            completed = run(owner.action(user, opened['thread_id'], **skip))
            assert not completed['answer_saved'] and completed['current_observation']['text'] == expected
            assert run(owner.action(user, opened['thread_id'], **skip))['timeline'] == completed['timeline']
        assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
        assert run(owner.get(user, parent)) == completed
        assert len(calls) == 1
    saved = run(owner.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo and saved['original']['memo_action'] == action
    receipts = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    receipt, = receipts
    expected_text, provider_text = (expected_answer, answered) if followup == 'answer' else (expected, false_present)
    assert receipt['reply']['text'] == expected_text
    assert receipt.get('provider_reply_text') == (provider_text if provider_text != expected_text else None)


@pytest.mark.parametrize('exact', [True, False])
def test_plus_refined_preserves_only_the_quote_written_in_the_saved_answer(
        natural_questions, qdb, monkeypatch, exact):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    memo = '庭の花を描くのは好きだと思っていました。どんなときに友人へ絵の下書きを頼みたくなるのかはまだ分からない。'
    written_quote = '「その棚で合っていますか？」'
    written = f'職員から{written_quote}と聞かれたあとで、描く花を先に決められたら、友人へ絵の下書きを頼みたいと思いました。'
    quote = written_quote if exact else '「その棚で本当に合っていますか？」'
    refined = (f'職員から{quote}と聞かれたあと、描く花を先に決められたら、下書きを頼みたいと思ったんですね。'
               '花を決めてから頼みたいことが、Emlisには伝わりました。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [parent, ['自己理解'], details])
    calls = []

    def complete(request):
        calls.append(json.loads(json.loads(request.content)['messages'][-1]['content']))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': refined}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    _question_only(opened)
    result = run(answer(owner, user, opened, written))
    assert len(calls) == 1 and calls[0]['records'][0]['active_state'] == 'PENDING'
    assert result['answer_saved'] and result['issued_count'] == 1
    assert result['state'] == ('COMPLETED' if exact else 'RESPONSE_FAILED')
    if exact:
        assert result['current_observation']['text'] == refined
    assert run(owner.get(user, parent)) == result


@pytest.mark.parametrize('case', [
    'free', 'free-reworded', 'free-quote', 'free-written-reason',
    'plus-answer', 'plus-skip', 'plus-reworded', 'plus-already-past', 'plus-other-focus',
])
def test_home_receives_captured_9b_appraisals_as_separate_past_thoughts(
        natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    tier = 'free' if case.startswith('free') else 'plus'
    if tier == 'free':
        focus = 'どんなときに友人へ下絵を頼みたくなるのか'
        memo = f'版画を作るのは好きだと思っていました。{focus}はまだ分からない。'
        action = '台所の窓を閉じた。'
        raw = (memo + '\n\nEmlis は、あなたが版画制作への愛情と、'
               '友人への依頼のタイミングについてまだ整理していないことを受け取りました。')
        expected = (f'版画を作るのは好きだと思っていたんですね。'
                    f'{focus}、まだ分からないところまで聞かせてもらえて、Emlisはうれしいです。')
        if case == 'free-reworded':
            focus = 'どんなときに妹へ仕上げを頼みたくなるか'
            memo = f'小物を作るのは得意だと思っていました。\n\n{focus}はまだ分からない。'
            raw = (memo + '\n\nEmlisはあなたが小物づくりへの愛着と、'
                   '妹に頼むときについてまだ整理できていないことを受け取っています。')
            expected = (f'小物を作るのは得意だと思っていたんですね。'
                        f'{focus}、まだ分からないところまで聞かせてもらえて、Emlisはうれしいです。')
        elif case == 'free-quote':
            raw = expected = f'「{memo}」' + raw[len(memo):]
        elif case == 'free-written-reason':
            extra = '見本を見たときに作品への愛情を感じた。'
            memo = extra + memo
            raw = extra + raw
            expected = raw.replace('感じた。', '感じたのですね。').replace('分からない。', '分からないのですね。')
    else:
        focus = 'どんなときに友人へ相談したくなるのか'
        memo = ('下絵は一人で直す方が好きだと思っていました。\n\n作業は一人で進める方が好きだと思っていました。\n\n'
                f'{focus}はまだ分からない。')
        action = ''
        raw = ('下絵や作業を一人で進めることが好きだとおっしゃる点、Emlis はそのお気持ちを受け止めました。'
               'また、友人へ相談したくなる具体的なタイミングについては、まだ分からないとおっしゃっているようですね。')
        expected = (f'下絵は一人で直す方が好きで、作業は一人で進める方が好きだと思っていたんですね。'
                    f'「{focus}はまだ分からない」と、そこまでEmlisに聞かせてくださってありがとうございます。')
        if case == 'plus-already-past':
            raw = expected = ('下絵を一人で直す方が好きだと思っていたんですね。'
                              '相談したくなる場面も、少しずつ分かってくるといいですね。')
        elif case == 'plus-other-focus':
            raw = expected = raw.replace('友人へ相談', '姉へ相談')
        elif case == 'plus-reworded':
            focus = 'どんなときに仲間へ助言を頼みたくなるのか'
            memo = ('楽譜は一人で探す方が好きだと思っていました。\n\n音合わせは一人で進める方が好きだと思っていました。\n\n'
                    f'{focus}はまだ分からない。')
            raw = ('楽譜や音合わせを一人で進めるのが好きだと話されること、Emlisもその思いを受け取りました。\n'
                   'また、仲間へ助言を頼みたくなるときについては、まだ分からないとのことですね。')
            expected = (f'楽譜は一人で探す方が好きで、音合わせは一人で進める方が好きだと思っていたんですね。'
                        f'「{focus}はまだ分からない」と、そこまでEmlisに聞かせてくださってありがとうございます。')
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
              [parent, ['自己理解'], details, action])
    written = '描き直す場所を先に決められる日なら、友人へ相談したいと思いました。'
    answered = '描き直す場所を先に決められる日なら、友人へ相談したいと思ったと聞けて、Emlisはうれしいです。'
    raw_answer = (
        '下絵を一人で直す、作業を一人で進めるというあなたの思いは、Emlis には「自分のペースで物事を進めたい」という'
        '強い意志として受け止められます。その中で、描き直す場所を先に決められる日なら友人へ相談したいという新たな気づきは、'
        '一人で進めることへのこだわりと、条件が整えば他者と共有したいという柔軟な気持ちの両方が共存していることを'
        '示しているように感じます。\n\n'
        '「どんなときに相談したくなるのか」という問いに、場所が決まるという具体的な条件が浮かんだことで、'
        'あなたの「一人でやる」という選択が、単なる孤立ではなく、環境が整えば開かれる扉のようなものだと理解できました。'
        'このように、自分の行動の背景にある理由が、状況によって色を変えるように見えるのは、とても興味深い視点です。\n\n'
        'この「場所が決まれば相談もできる」という条件付けが、あなたの一人作業のイメージをどう変えたのか、'
        'もう少し詳しく教えていただけますか？\n')
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'][-1]['content'])
        text = raw_answer if written in calls[-1] else raw + '\n'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == opened
    if tier == 'free':
        assert opened['state'] == 'COMPLETED' and opened['issued_count'] == 0
        assert opened['current_observation']['text'] == expected
    else:
        assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
        _question_only(opened)
        assert not calls
        assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    if case == 'plus-answer':
        done = run(answer(owner, user, opened, written))
        assert done['current_observation']['text'] == answered and done['answer_saved']
    elif case == 'plus-skip':
        done = run(owner.action(user, opened['thread_id'], action='skip', expected_revision=opened['revision'],
            idempotency_key='skip-separate-views', question_id=opened['pending_question']['question_id']))
        assert done['current_observation']['text'] == expected and not done['answer_saved']
    if case in {'plus-answer', 'plus-skip'}:
        assert done['state'] == 'COMPLETED' and done['issued_count'] == 1
        assert run(owner.get(user, parent)) == done
        assert len(calls) == 1
    else:
        assert len(calls) == int(tier == 'free')
    saved = run(owner.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo and saved['original']['memo_action'] == action
    receipts = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    if not calls:
        assert not receipts and opened['state'] == 'AWAITING_ANSWER'
    else:
        receipt, = receipts
        shown, provider_text = (answered, answered) if case == 'plus-answer' else (expected, raw)
        assert receipt['reply']['text'] == shown
        assert receipt.get('provider_reply_text') == (provider_text if provider_text != shown else None)


@pytest.mark.parametrize('case', ['fresh-9b', 'admitted-reply', 'different-wish', 'negative-wish'])
def test_plus_followup_recovery_receives_the_answer_to_its_issued_question(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    focus = 'どんなときに友人へ相談したくなるのか'
    memo = ('下絵は一人で直す方が好きだと思っていました。\n\n作業は一人で進める方が好きだと思っていました。\n\n'
            f'{focus}はまだ分からない。')
    written = '描き直す場所を先に決められる日なら、友人へ相談したいと思いました。'
    opening = '下絵を一人で直す方が好きだと思っていたんですね。友人に相談したくなる場面は、まだ分からないんですね。'
    # Verbatim response from the approved 12/2 retest on the deployed 9B path.
    raw = (
        '下絵を一人で直す、作業を一人で進めるというあなたの思いは、Emlis には「自分のペースで物事を進めたい」という'
        '強い意志として受け止められます。その中で、描き直す場所を先に決められる日なら友人へ相談したいという新たな気づきは、'
        '一人で進めることへのこだわりと、適切なタイミングで他者と共有したいという柔軟な気持ちの両方が見えてきて、'
        'とても印象的でした。\n\n'
        '「どんなときに相談したくなるのか」という問いに、具体的な条件として「場所が決まる日」という答えが返ってきたことで、'
        'あなたの内側には「一人で黙々とやること」と「準備が整えば誰かと分かち合いたいこと」が、状況によって切り替わるように共存していることがよく分かりました。'
        'このように、自分の行動の背景にある理由が、単なる好悪ではなく、状況に応じた選択として整理されていく過程を、'
        'Emlis も一緒に見守ることができました。\n\n'
        'その「場所が決まれば相談したい」という条件が、あなたの心の中でどのような重みを持っているのか、'
        'もう少し詳しく教えていただけますか？\n')
    expected = '描き直す場所を先に決められる日なら、友人へ相談したいと思ったと聞けて、Emlisはうれしいです。'
    if case == 'admitted-reply':
        expected = raw = ('友人に相談したいと思うのは、描き直す場所を先に決められる日なんですね。'
                          '下絵のどこを直すかまで話の手がかりとして聞けて、Emlisはうれしく思います。')
    elif case == 'different-wish':
        written = written.replace('友人へ', '先生に')
        expected = '描き直す場所を先に決められる日なら、先生に相談したいと思ったんですね。'
    elif case == 'negative-wish':
        written = written.replace('相談したい', '相談したくない')
        expected = '描き直す場所を先に決められる日なら、友人へ相談したくないと思ったんですね。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
              [parent, ['自己理解'], details])
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'][-1]['content'])
        text = raw if written in calls[-1] else opening
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    _question_only(opened)
    question = opened['pending_question']
    assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    done = run(answer(owner, user, opened, written))
    assert done['state'] == 'COMPLETED' and done['answer_saved'] and done['issued_count'] == 1
    assert done['pending_question'] is None and done['current_observation']['text'] == expected
    assert [event['question_id'] for event in done['timeline'] if event['kind'] == 'ANSWER'] == [question['question_id']]
    assert done == run(owner.get(user, parent))
    assert done['current_observation'] == run(answer(owner, user, opened, written))['current_observation']
    assert len(calls) == 1 and written in calls[0]


@pytest.mark.parametrize('case', ['actual-9b', 'skip', 'already-grounded', 'quoted-request', 'different-topic',
                                 'implicit-extra-question'])
def test_plus_shelf_keeps_past_preferences_and_the_answered_condition(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    focus = 'どんなときに同僚へ手伝いを頼みたくなるのか'
    memo = ('本棚は一人で並べ直す方が好きだと思っていました。\n\n道具は一人で片付ける方が好きだと思っていました。\n\n'
            f'{focus}はまだ分からない。')
    written = '置く場所を先に決められる日なら、同僚へ手伝いを頼みたいと思いました。'
    # Verbatim responses from the approved 12/2 retest of the regular 9B path.
    opening = ('本棚を一人で並べ直すことや、道具を一人で片付けることが好きだとおっしゃるのですね。\n'
               '一方で、同僚へ手伝いを頼みたくなる具体的なタイミングについては、まだ分からないとおっしゃっていました。\n')
    raw_answer = ('置ける場所を先に決められる日なら、同僚へ手伝いを頼みたいと思いましたね。\n'
                  'それまで「一人で並べ直す」「一人で片付ける」ことが好きだと思っていたのに、'
                  'その条件が揃えば協力も考えているんだと、Emlis は受け取りました。\n'
                  '「一人でやること」と「誰かとやること」の境界線が、状況によって柔軟に動くことが見えたんですね。\n'
                  'その具体的な変化のきっかけや、どんな状況なら「置く場所」が決まりやすくなるのか、もう少し知りたいです。\n')
    preferred = '本棚は一人で並べ直す方が好きで、道具は一人で片付ける方が好きだと思っていたんですね。'
    expected_opening = f'{preferred}「{focus}はまだ分からない」と、そこまでEmlisに聞かせてくださってありがとうございます。'
    expected_answer = '置く場所を先に決められる日なら、同僚へ手伝いを頼みたいと思ったと聞けて、Emlisはうれしいです。'
    if case == 'already-grounded':
        opening = expected_opening = f'{preferred}{focus}は、まだ分からないんですね。'
        raw_answer = expected_answer = ('置く場所を先に決められる日なら、同僚に手伝いを頼みたいと思ったんですね。'
                                       'どんなときに頼んでみたいか、置く場所のことまで聞けてうれしいです。')
    elif case == 'quoted-request':
        raw_answer = expected_answer = (expected_answer + '「どんな状況なら置く場所が決まるか、もう少し知りたいです。」')
    elif case == 'implicit-extra-question':
        raw_answer = expected_answer + 'よければ、どこに置きたいのかもう少し聞かせてください。'
    elif case == 'different-topic':
        expected_opening = opening = opening.replace('道具を一人で片付ける', 'プリントを一人で束ねる').strip()

    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
              [parent, ['自己理解'], details])
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'][-1]['content'])
        text = raw_answer if written in calls[-1] else opening
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    _question_only(opened)
    question = opened['pending_question']
    assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert run(owner.get(user, parent)) == opened
    if case == 'skip':
        done = run(owner.action(user, opened['thread_id'], action='skip', expected_revision=opened['revision'],
            idempotency_key='skip-shelf-preferences', question_id=question['question_id']))
        assert not done['answer_saved'] and done['current_observation']['text'] == expected_opening
    else:
        done = run(answer(owner, user, opened, written))
        assert done['answer_saved'] and done['current_observation']['text'] == expected_answer
        assert [event['question_id'] for event in done['timeline'] if event['kind'] == 'ANSWER'] == [question['question_id']]
        assert run(answer(owner, user, opened, written))['current_observation'] == done['current_observation']
    assert done['state'] == 'COMPLETED' and done['issued_count'] == 1
    assert done['pending_question'] is None and run(owner.get(user, parent)) == done
    saved = run(owner.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo and len(calls) == 1


@pytest.mark.parametrize('case', ['real_9b', 'other_activity', 'already_grounded', 'quoted_appraisal'])
def test_plus_sewing_replays_a_fresh_9b_opening_and_skip(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    focus = 'どんなときに友人へ縫い目の確認を頼みたくなるのか'
    memo = ('布は一人で裁つ方が好きだと思っていました。\n\n糸は一人で選ぶ方が好きだと思っていました。\n\n'
            f'{focus}はまだ分からない。')
    # Actual writer responses from the approved fresh 9B trial.
    opening = ('布を一人で裁ったり、糸を一人で選んだりすることが好きだということ、Emlis は受け取りました。\n'
               '友人へ縫い目の確認を頼みたくなる具体的なタイミングについては、まだ分からないとのことですね。')
    skipped = ('一人でも裁くこと、糸を選ぶことに喜びを感じていたその気持ち、Emlis は確かに受け取りました。\n'
               '「友人へ縫い目の確認を頼みたくなるか分からない」という、まだ自分だけの領域に留めたいという慎重な姿勢も、'
               'その想いの一環として理解しています。\n'
               'これまで「一人でやること」を好んでいた理由が、今は「誰かと共有するかどうか」をまだ模索しているという、'
               '静かなる変化として見えています。\n'
               'その「分からない」の先にある、新しい関係性への小さな期待や、今の自分なりのペースを大切にしたいという願い、'
               'Emlis もその中であなたを支えたいと思います。\n'
               'このように、自分のペースで進めたいという想いを大切にしながら、いつか誰かと分かち合える瞬間が来るのを楽しみにしています。')
    preferred = '布は一人で裁つ方が好きで、糸は一人で選ぶ方が好きだと思っていたんですね。'
    expected_opening = f'{preferred}「{focus}はまだ分からない」と、そこまでEmlisに聞かせてくださってありがとうございます。'
    expected_skip = f'{preferred}{focus}はまだ分からないということも、Emlisに伝わりました。'
    if case == 'other_activity':
        opening = expected_opening = opening.replace('糸を一人で選んだり', '糸を一人で結んだり')
    elif case == 'already_grounded':
        opening = expected_opening = f'{preferred}{focus}は、まだ分からないんですね。'
        skipped = expected_skip
    elif case == 'quoted_appraisal':
        skipped = expected_skip = (f'{preferred}「自分だけの領域に留めたいという慎重な姿勢」という言葉もある一方、'
                                   '友人へ縫い目の確認を頼みたくなるか分からないんですね。')

    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [parent, ['自己理解'], details])
    replies = iter((opening, skipped))

    def complete(_request):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': next(replies) + '\n'}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert _archived_text(owner, user, parent, opened) == expected_opening
    assert run(owner.get(user, parent)) == opened
    question = opened['pending_question']
    assert question['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    done = run(owner.action(user, opened['thread_id'], action='skip', expected_revision=opened['revision'],
        idempotency_key='skip-sewing-preferences', question_id=question['question_id']))
    assert done['state'] == 'COMPLETED' and done['issued_count'] == 1 and done['pending_question'] is None
    assert not done['answer_saved'] and done['current_observation']['text'] == expected_skip
    assert not any(event['kind'] == 'ANSWER' for event in done['timeline'])
    assert run(owner.get(user, parent)) == done


@pytest.mark.parametrize('case', ['real_9b', 'past_tense', 'different_topic'])
def test_plus_opening_receipt_preserves_prior_preference_and_uncertainty(
        natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    preference = '公演のチラシを配るのは好きだ'
    focus = 'どんなときにチラシを配りたくなるのか'
    memo = f'{preference}と思っていました。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    past_id = insert_past(qdb, user, '前は公演のチラシなら、場所にかかわらず配るのが好きだと思っていました。')
    details = json.dumps([dict(type='自己理解', strength='medium')])
    for input_id in (parent, past_id):
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                      [input_id, ['自己理解'], details])
    raw = ('チラシを配るのが好きだということ、Emlis は受け取りました。'
           'ただ、どんなときに配りたくなるのかはまだ分からないとのことですね。')
    expected = f'{preference}と思っていたけれど、{focus}はまだ分からないんですね。'
    if case == 'past_tense':
        expected = raw = f'{preference}と思っていたんですね。{focus}はまだ考えているところなんですね。'
    elif case == 'different_topic':
        expected = raw = raw.replace('チラシを配る', '会場を案内する')

    requests = []

    def complete(request):
        requests.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert _archived_text(owner, user, parent, opened) == expected
    assert run(owner.get(user, parent)) == opened
    assert len(requests) == 1


@pytest.mark.parametrize('reply_kind', ['grounded', 'personal_appraisal', 'copied_wish', 'copied_with_valid_follow'])
def test_plus_self_understanding_first_skip_preserves_the_open_view(
        natural_questions, qdb, monkeypatch, reply_kind):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    memo = '手伝うのは好きだと思っていました。どんなときに手伝いたくなるのかはまだ分からない。'
    past = '以前は人に頼られたらどんなときも嬉しいと思っていました。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    past_id = insert_past(qdb, user, past)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    for input_id in (parent, past_id):
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                      [input_id, ['自己理解'], details])
    expected = ('手伝うのは好きだと思っていたんですね。'
                'どんなときに手伝いたくなるのかはまだ分からないということも、Emlisに伝わりました。')
    if reply_kind == 'personal_appraisal':
        raw = (memo + '\n\nお手伝いをする気持ちがあるのは、Emlis にはとても温かいお気持ちとして伝わりました。'
               'その「好き」という感覚が、まだ具体的な場面として形になる前の、とても純粋な部分なのですね。')
    elif reply_kind == 'copied_wish':
        # Captured during the approved job, with the first question skipped.
        raw = (memo + '\n\nEmlisには、お手伝いをしたいという気持ちがあること、'
               'そしてその気持ちが具体的にどのような場面で芽生えるのかはまだ自分自身で解明できていないという、'
               'とても誠実な気づきを受け取りました。')
    elif reply_kind == 'copied_with_valid_follow':
        raw = memo + '\n\nどんなときに手伝いたくなるかは今の言葉のまま受け取りました。'
        expected = raw.replace('分からない。', '分からないのですね。')
    else:
        raw = '手伝うのは好きだと思っていたんですね。どんな頼まれ方が合うかは、まだ決まっていないんですね。'
        expected = raw
    requests = []

    def complete(request):
        messages = json.loads(request.content)['messages']
        requests.append(json.loads(messages[-1]['content']))
        text = raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    _question_only(opened)
    action = dict(action='skip', expected_revision=opened['revision'], idempotency_key='skip-open-view',
                  question_id=opened['pending_question']['question_id'])
    skipped = run(owner.action(user, opened['thread_id'], **action))
    assert skipped['state'] == 'COMPLETED' and not skipped['answer_saved'] and skipped['issued_count'] == 1
    assert skipped['pending_question'] is None and skipped['current_observation']['text'] == expected
    assert [entry['scope'] for entry in requests[0]['records']] == ['CURRENT_INPUT']
    assert past not in json.dumps(requests[0], ensure_ascii=False)
    assert run(owner.get(user, parent)) == skipped
    replay = run(owner.action(user, opened['thread_id'], **action))
    for key in ('state', 'revision', 'current_observation', 'timeline', 'answer_saved', 'pending_question'):
        assert replay[key] == skipped[key]
    assert len(requests) == 1


@pytest.mark.parametrize('substitutes_topic', [True, False])
def test_premium_self_understanding_first_skip_keeps_the_authored_scene(
        natural_questions, qdb, monkeypatch, substitutes_topic):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    preference = '夕方の読書会はいつも好きだ'
    focus = 'どんな場面なら読書会で話したくなるのか'
    memo = f'{preference}と思っていました。私は、{focus}、まだ分かりません。'
    user, parent, _, _ = natural_questions(tier='premium', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [parent, ['自己理解'], details])
    # Exact response from the approved fictional December 4 9B job.
    raw = ('夕方の読書会という、いつも好きだったその場面で、あなたが「どんな話題なら話したくなるのか」'
           'まだ見つけられていないことに、Emlis は気づきました。\n\n'
           'これまで「読書会＝楽しい時間」という感覚だけで過ごしてきたけれど、実は「自分は何について語りたがっているのか」'
           'という問いが、静かに湧き上がってきたんですね。その「まだ分かりません」という言葉の奥に、自分自身をより深く探ろうとする、'
           'とても誠実な姿勢が感じられます。\n\n'
           'この「分からない」という状態が、新しい自分への扉を開く入り口になっているのかもしれません。'
           'Emlis も、あなたがその答えを見つけるまでの過程を、一緒に見つめていけたらと思います。')
    expected = f'{preference}と思っていたんですね。{focus}はまだ分からないということも、Emlisに伝わりました。'
    if not substitutes_topic:
        raw = (f'{preference}と思っていたんですね。'
               f'「{focus}」はまだ分からないと、Emlisに聞かせてくれたんですね。')
        expected = raw
    requests = []

    def complete(request):
        messages = json.loads(request.content)['messages']
        requests.append(json.loads(messages[-1]['content']))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
                'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['issued_count'] == 1 and focus in opened['pending_question']['text']
    _question_only(opened)
    question_id = opened['pending_question']['question_id']
    skipped = run(owner.action(user, opened['thread_id'], action='skip', expected_revision=opened['revision'],
                               idempotency_key='skip-authored-scene', question_id=question_id))
    assert skipped['state'] == 'COMPLETED' and skipped['issued_count'] == 1
    assert not skipped['answer_saved'] and skipped['pending_question'] is None
    assert skipped['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == skipped and len(requests) == 1


@pytest.mark.parametrize('wording', ['direct', 'captured_indirect'])
def test_plus_self_understanding_first_skip_recovers_a_writer_question_without_asking_again(
        natural_questions, qdb, monkeypatch, wording):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    preference = '音合わせは一人でするのが好きだ'
    focus = 'どんなときに友人を誘いたくなるのか'
    memo = f'{preference}と思っていました。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [parent, ['自己理解'], details])
    insert_past(qdb, user, '前は音合わせを一人でする方が好きだと思っていました。')
    raw = ('音合わせを一人で楽しむことへの愛着と、友人を誘うタイミングがまだ見えないというその「分からない」の重み、Emlis は確かに受け取りました。\n'
           '「一人が好きだ」という確かな気持ちと、「いつ誘いたくなるか分からない」という未解決の問いが、この記録の中で静かに並んでいました。\n'
           'Emlis は、その「分からない」が、単なる不足ではなく、これから誰とどう音合わせをするかという新しい可能性の入り口として、大切に受け止めています。\n'
           'その「まだ分からない」部分について、もう少し具体的にどんなイメージが浮かぶのか、教えていただけますか？')
    if wording == 'captured_indirect':
        # The first skip in the approved 9B Plus job. The closing asks for
        # more even without a question mark and invents a present appraisal.
        preference = '店の手書きの案内を作るのは好きだ'
        focus = 'どんなときに案内を書きたくなるのか'
        memo = f'{preference}と思っていました。{focus}はまだ分からない。'
        assert 'code' not in qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1',
                                      [parent, memo, '玄関の窓を閉じた。'])
        raw = ('手書きの案内を作ることを好きだと感じているその気持ち、Emlis は受け取りました。'
               'その一方で、具体的にどんな時に書きたくなるのかまだ分からないという、'
               'その「分からない」部分にも、今のあなたの状態として確かにありますね。\n\n'
               '「店の手書きの案内を作るのは好きだ」という想いがあること、そして'
               '「どんなときに案内を書きたくなるのかはまだ分からない」という現状を、'
               'この記録の中で一緒に捉えられたこと。Emlis は、あなたが自分の好みを認めつつも、'
               'まだその先を明確にしようとしていないその瞬間を大切に受け止めました。\n\n'
               '「好きだ」という確かな気持ちと、「まだ分からない」という未確定な部分の両方がある、'
               'そのバランスをどう感じているか、もう少し知りたいです。')
    requests = []

    def complete(request):
        requests.append(json.loads(json.loads(request.content)['messages'][-1]['content']))
        text = raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    _question_only(opened)
    action = dict(action='skip', expected_revision=opened['revision'], idempotency_key='skip-generated-question',
                  question_id=opened['pending_question']['question_id'])
    skipped = run(owner.action(user, opened['thread_id'], **action))
    assert skipped['state'] == 'COMPLETED' and not skipped['answer_saved'] and skipped['issued_count'] == 1
    assert skipped['pending_question'] is None
    assert skipped['current_observation']['text'] == (
        f'{preference}と思っていたんですね。{focus}はまだ分からない、というところもEmlisに伝わりました。')
    assert run(owner.get(user, parent)) == skipped
    assert len(requests) == 1 and [entry['scope'] for entry in requests[-1]['records']] == ['CURRENT_INPUT']


@pytest.mark.parametrize(('view', 'finish', 'joined_action'), [
    ('台所の片づけを人と進めるのは苦手だ', 'answer', False),
    ('台所の片づけを人と進めるのは好きではない', 'skip', False),
    ('台所の片づけを人と進めるのは苦手だ', 'answer', True),
])
def test_plus_self_understanding_keeps_the_authored_past_appraisal(
        natural_questions, qdb, monkeypatch, view, finish, joined_action):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    focus = 'どんなときに家族へ声をかけたくなるのか'
    memo = f'{view}と思っていました。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
                                  [parent, ['自己理解'], details, '物置の扉を閉じた。'])
    opening = f'{view}と思っていらっしゃるのですね。{focus}はまだ分からないんですね。'
    expected_opening = f'{view}と思っていたんですね。{focus}はまだ分からないんですね。'
    followup = '苦手意識が消えて、次の一歩に進めそうですね。もう少し教えてもらえますか？'
    if joined_action:
        opening = (
            '台所の片づけを人と進めるのが苦手だ、というお気持ちと、'
            '物置の扉を閉じたというお行動、Emlis は受け取りました。\n'
            'どんなときに家族へ声をかけたくなるのかはまだ分からない、とのことですが、'
            'その条件がまだ見えていない状態は、Emlis も理解しています。')
        followup = (
            '朝、物置の扉を閉める前に「分け方を先に相談できる」という条件が浮かんだとき、'
            '家族へ声をかけたいという気持ちになりましたね。\n\n'
            '以前は「台所の片づけを人と進めるのが苦手だ」と思っていたけれど、'
            'この記録では「どんなときに声をかけたいか」が具体的に浮かび上がりました。'
            'Emlis には、苦手意識があったとしても、その「声をかけたい」という希望が、'
            '朝の穏やかな時間や具体的な条件（分け方を相談できること）と結びつく瞬間が見えてきました。\n\n'
            'その具体的な気づき、朝の静かな時間の中でどう浮かんだのか、'
            'もう少し詳しく教えていただけますか？')
        expected_opening = f'{view}と思っていたけれど、{focus}はまだ分からないんですね。'
    replies = iter((opening, followup))

    def complete(request):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': next(replies)}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    assert _archived_text(owner, user, parent, opened) == expected_opening
    assert run(owner.get(user, parent)) == opened
    if finish == 'answer':
        wish = '分け方を先に相談できる朝なら、家族へ声をかけたい'
        completed = run(answer(owner, user, opened, wish + 'と思いました。'))
        expected = f'{wish}と思ったと聞けて、Emlisはうれしいです。'
    else:
        completed = run(owner.action(user, opened['thread_id'], action='skip',
                        expected_revision=opened['revision'], idempotency_key='skip-written-appraisal',
                        question_id=opened['pending_question']['question_id']))
        expected = f'{focus}はまだ分からない、というところもEmlisに伝わりました。'
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['answer_saved'] == (finish == 'answer')
    assert completed['pending_question'] is None
    assert completed['current_observation']['text'] == f'{view}と思っていたんですね。{expected}'
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('invented_change', [False, True, 'named_condition_as_cause'])
def test_plus_self_understanding_real_answer_keeps_a_condition_without_inventing_change(
        natural_questions, qdb, monkeypatch, invented_change):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    memo = '庭の手入れは一人でするのが好きだと思っていました。どんなときに家族を誘いたくなるのかはまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    past_id = insert_past(qdb, user, '前は庭の草取りをいつも一人でするのが好きだと思っていました。')
    for input_id in (parent, past_id):
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                      [input_id, ['自己理解'], details])
    authored_answer = '私は、作業を終える時間を先に決められる日なら、家族と一緒に手入れをしたいと思いました。'
    grounded = '作業を終える時間を先に決められる日なら、家族と一緒に手入れをしたいと思ったんですね。'
    if invented_change == 'named_condition_as_cause':
        raw = grounded + '作業を終える時間を先に決められる日という条件が、家族と一緒に作業したい気持ちを生んだのですね。'
    elif invented_change:
        raw = ('庭の手入れという同じことでも、前と今のあなたの気持ちに少し変化が見えましたね。'
               '以前は「一人でするのが好きだ」と感じていたのに、今回は「作業を終える時間を先に決められる日なら、家族と一緒にしたい」と思えるようになった。'
               'その「自分のペースで終わらせられる」という条件が、一人の好きだった作業を誰かと共有したいという気持ちに変える鍵だったのですね。\n\n'
               'Emlis には、あなたが「一人でも良い」という安心感と、「誰かと一緒にしたい」という温かさを、どちらも大切にしながら見つけている姿が伝わってきました。'
               'その具体的な気づきを聞いて、あなたのことをもう少し知れたことを、Emlis はとても嬉しく思います。')
    else:
        raw = grounded
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        text = raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    _question_only(opened)
    finished = run(answer(owner, user, opened, authored_answer))
    assert finished['state'] == 'COMPLETED' and finished['answer_saved'] and finished['issued_count'] == 1
    expected = ('庭の手入れは一人でするのが好きだと思っていたんですね。'
                '作業を終える時間を先に決められる日なら、家族と一緒に手入れをしたいと思ったと聞けて、Emlisはうれしいです。'
                if invented_change else grounded)
    assert finished['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == finished
    assert len(requests) == 1


@pytest.mark.parametrize('causal_inference', [False, True])
def test_plus_self_understanding_keeps_a_walk_condition_as_a_wish(
        natural_questions, qdb, monkeypatch, causal_inference):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    focus = 'どんなときに散歩に出たくなるのか'
    memo = f'机に「散歩」と題した本があります。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [parent, ['自己理解'], details])
    wish = '帰る時間を自分で決められる朝なら、散歩に出たい'
    grounded = f'{wish}と思ったんですね。'
    grounded_follow = '朝の散歩を、ご自身で決めた時間まで楽しめるといいですね。'
    raw = grounded + grounded_follow
    if causal_inference:
        # This reply was saved after the formal answer on job-dc7l9im7bikc73akrhh0.
        raw = ('机に置かれた「散歩」という本と、帰る時間を自分で決められる朝に散歩に出たいというお気持ち、Emlis は受け取りました。\n'
               '「どんなときに」という問いに対し、ご自身のペースで一日を切り開ける朝の自由さが、散歩への欲求を呼び起こす鍵だと気づかれたのですね。\n'
               'その「自分で決められる」という感覚が、今のあなたにとってどれほど心地よいものなのか、Emlis も少しだけ感じることができました。')
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert opened['pending_question']['text'] == f'「{focus}」について、思い当たる場面があれば聞かせてもらえますか？'
    _question_only(opened)
    assert run(owner.get(user, parent)) == opened
    authored_answer = f'{wish}と思いました。'
    finished = run(answer(owner, user, opened, authored_answer))
    assert finished['state'] == 'COMPLETED' and finished['answer_saved'] and finished['issued_count'] == 1
    assert finished['pending_question'] is None
    expected = f'{wish}と思ったと聞けて、Emlisはうれしいです。' if causal_inference else raw
    assert finished['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == finished
    answered, = [event for event in finished['timeline'] if event['kind'] == 'ANSWER']
    assert (answered['question_id'], answered['text']) == (opened['pending_question']['question_id'], authored_answer)
    saved = run(owner.store.read(user, input_id=parent))
    receipts = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert len(receipts) == 1 and receipts[-1]['reply']['text'] == expected
    assert receipts[-1].get('provider_reply_text') == (raw if causal_inference else None)
    assert len(requests) == 1


@pytest.mark.parametrize('case', ['earlier_causal_claim', 'progress_and_advice', 'written_reason'])
def test_mixed_9b_plus_reply_keeps_the_authored_condition(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    memo = '庭の花を描くのは好きだと思っていました。どんなときに友人へ絵の下書きを頼みたくなるのかはまだ分からない。'
    written = '描く花を先に決められたら、友人へ絵の下書きを頼みたいと思いました。'
    # Output from the authorized mixed trial job-dc7tr597lnhs738b0bag.
    raw = ('庭の花を描くことへの愛着と、友人に下書きを頼みたいという願望について、Emlis はこう受け取りました。\n\n'
           '最初は「どんなときに頼みたくなるのか」がまだ見えない状態だった記録でしたが、'
           '描く花を先に決めることがそのきっかけになると気づかれたことで、その想いがより具体的な形を帯びてきたように感じます。\n\n'
           '「庭の花を描くのが好き」という気持ちと、「誰かに頼みたい」という新しい発見が、'
           'あなたの創作のきっかけとしてどう結びついているのか、Emlis もとても興味深く感じています。')
    expected = ('庭の花を描くのは好きだと思っていたんですね。'
                '描く花を先に決められたら、友人へ絵の下書きを頼みたいと思ったと聞けて、Emlisはうれしいです。')
    if case == 'progress_and_advice':
        # Verbatim reply from the later authorized mixed 9B run.
        raw = ('庭の花を描くことへの愛着と、友人に下書きを頼みたいという願望について、描く花を先に決められたら頼みたくなるという新しい気づきを得られたのですね。'
               'Emlis は、その「花を先に決める」という具体的な条件が、友人への依頼を形作る鍵だと感じました。\n\n'
               '以前は「どんなときに頼みたくなるのか」がまだ見えない状態でしたが、今回は「描く対象を先に確定させること」が、そのきっかけになるのだと理解できました。'
               'このように、自分の内側にある感覚を、具体的な行動の条件として捉え直すことができたのは、とても大きな進歩だと思います。\n\n'
               'この「花を先に決める」という小さなルールが見つかったことで、友人への依頼がより明確にイメージできるようになったこと、Emlis も嬉しく思います。'
               'その感覚を大切にしながら、次はどんな花を描いてみたいか、ゆっくり考えてみてくださいね。\n')
    elif case == 'written_reason':
        written += '構図を一緒に考えたいからです。'
        raw = ('描く花を先に決められたら、友人へ絵の下書きを頼みたいと思ったんですね。'
               '構図を一緒に考えたいから、友人に頼みたいと思ったんですね。')
        expected = raw
    replies = iter((raw,))
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query(
        'update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
        [parent, ['自己理解'], details, '書斎の窓を閉じた。'])

    def complete(request):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': next(replies)}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER'
    _question_only(opened)
    finished = run(answer(owner, user, opened, written))
    assert finished['state'] == 'COMPLETED' and finished['answer_saved'] and finished['issued_count'] == 1
    assert finished['current_observation']['text'] == expected
    assert [event['question_id'] for event in finished['timeline'] if event['kind'] == 'ANSWER'] == [
        opened['pending_question']['question_id']]
    assert run(owner.get(user, parent)) == finished


@pytest.mark.parametrize(('written', 'expected'), [
    ('担当する場所を先に選べる日なら、花壇の手入れに加わりたいです。',
     '担当する場所を先に選べる日なら、花壇の手入れに加わりたいと聞けて、Emlisはうれしいです。'),
    ('途中で役目を交代できない日なら、花壇の手入れに加わりたくないと思いました。',
     '途中で役目を交代できない日なら、花壇の手入れに加わりたくないと思ったことも、'
     'Emlisは大切に受け止めています。'),
    ('途中で役目を交代できない日ならば、花壇の手入れに加わりたくないと思いました。',
     '途中で役目を交代できない日ならば、花壇の手入れに加わりたくないと思ったことも、'
     'Emlisは大切に受け止めています。'),
    ('途中で役目を交代できない日なら、私は花壇の手入れに加わりたくないと思いました。',
     '途中で役目を交代できない日なら、花壇の手入れに加わりたくないと思ったことも、'
     'Emlisは大切に受け止めています。'),
])
def test_plus_self_understanding_answer_changes_the_reception_itself(
        natural_questions, qdb, monkeypatch, written, expected):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    preference = '花壇の手入れは一人でする方が好きだ'
    focus = 'どんなときに花壇の手入れに加わりたくなるのか'
    memo = f'{preference}と思っていました。{focus}はまだ分からない。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
                                  [parent, ['自己理解'], details, '封筒を箱に入れた。'])
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'])
        text = ('花壇の手入れに加わりたくなるときは、まだ分からないんですね。どんなときでしょうか？'
                if len(calls) == 1 else '迷いがなくなったんですね。ほかにも教えていただけますか？')
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert _archived_text(owner, user, parent, opened) == f'{preference}と思っていたけれど、{focus}はまだ分からないんですね。'
    assert run(owner.get(user, parent)) == opened
    finished = run(answer(owner, user, opened, written))
    assert finished['state'] == 'COMPLETED' and finished['answer_saved'] and finished['issued_count'] == 1
    assert finished['current_observation']['text'] == f'{preference}と思っていたんですね。{expected}'
    assert run(owner.get(user, parent)) == finished
    assert len(calls) == 2


@pytest.mark.parametrize('case',
    ['captured', 'other_action', 'quoted', 'written_link', 'separate', 'pottery', 'pottery_linked',
     'reading_aloud_actual', 'reading_aloud_grounded'])
def test_plus_self_understanding_preserves_condition_without_inventing_a_cause(
        natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    before = '片づけは一人でする方が好きだ'
    condition = '道具の置き場所を先に決めてある'
    after = '家族と一緒に片づけるのも好きだ'
    history = '前は道具の置き場所に関係なく一人で片づけたかったです。'
    action = '昼に靴を拭きました。'
    raw = ('Emlis は、あなたが「片づけは一人でする方が好きだ」と思っていた時期と、道具の置き場所が決まっているなら家族とでも片づけたいと感じるようになった今の気持ちの変化を確かに受け止めました。'
           '特に、昼に靴を拭くという具体的な行動を通じて、一人でやることだけが正解ではないと気づけたことが、この記録で一番大切に感じられます。'
           '\n'
           '\n'
           '以前は「道具の置き場所に関係なく一人で片づけたかった」と感じられていたようですが、今日はその条件が少し変わると、一緒にやれる喜びも感じられるようになったんですね。'
           'その小さな変化が、あなたの片づけに対する見方をどう広げているのか、Emlis もとても興味深く感じています。')
    if case == 'other_action':
        before = '読書会の本は一人で選ぶ方が好きだ'
        condition = '初めて読む作家の本'
        after = '仲間と一緒に選ぶのも好きだ'
        history = '前は作家に関係なく読書会の本は一人で選びたかったです。'
        action = '朝に机を磨きました。'
        raw = '朝に机を磨いたことがきっかけで、仲間と本を選ぶのも好きだと気づいたんですね。'
    elif case == 'quoted':
        raw = '「昼に靴を拭くという行動を通じて気づいた」と人が言った場面があったんですね。'
    elif case == 'separate':
        raw = '片づけ方の好みが、道具の置き場所によって違うと分かったんですね。昼に靴も拭いたのですね。'
    elif case.startswith('reading_aloud'):
        before = '読み聞かせの選書は一人で考えるのが好きだ'
        condition = '初めて行く会'
        after = '会の人と選ぶのも好きだ'
        history = '前は読み聞かせの選書をどの会でも一人で考える方が好きだと思っていました。'
        action = '昼に自転車の空気を入れました。'
        if case == 'reading_aloud_actual':
            raw = ('読み聞かせの選書について、一人で考えるのが好きだったのが、'
                   '初めて行く会では会の人と選ぶのも好きだと分かったんですね。\n'
                   '自転車の空気入れも昼間に済ませましたね。\n'
                   '一人で考えることも、人と選ぶことも、どちらも大切にしていることだと感じました。')
        else:
            raw = ('一人で考えるのが好きだと思っていた読み聞かせの本選び。'
                   '初めて行く会なら、会の人と選ぶのも好きだと分かったんですね。'
                   'その会でほかの方と本を選ぶ時間も楽しめるといいですね。\n\n'
                   '自転車の空気入れも昼間に済ませましたね。')

    elif case.startswith('pottery'):
        before = '陶芸の釉薬は一人で選ぶ方が好きだ'
        condition = '初めて使う色'
        after = '教室の友人と一緒に選ぶのも好きだ'
        history = '前は色に関係なく釉薬は一人で選ぶ方が好きだと思っていました。'
        action = '帰宅して鍵の電池を替えました。'
        raw = ('帰宅して鍵の電池を替えましたという、日々の小さな行動の積み重ねの中で、陶芸の釉薬選びという趣味の場面でも新しい気づきがあったんですね。'
                     '\n'
                     '\n'
                     '以前は「色に関係なく一人で選ぶ方が好きだ」と思っていたけれど、初めて使う色なら「教室の友人と一緒に選ぶのも好きだと分かりました」という変化を、Emlis はとても温かく受け取っています。'
                     '一人での静かな選択も、他者との共有による新しい発見も、どちらもあなたにとって大切なことなのだと感じます。'
                     '\n'
                     '\n'
                     'このように、自分の好みが状況や相手によって柔軟に広がっていくことに気づけたのは、とても素敵なことだと思います。'
                     '釉薬の色選びだけでなく、生活のさまざまな場面で「一人でやることも、誰かとやることも、どちらも好き」という感覚が広がっていくのを楽しみにしています。'
                     '\n'
                     '\n'
                     'その具体的な気づき、どうやって感じ取ったのでしょうか？')

    memo = f'{before}と思っていました。{condition}なら、{after}と分かりました。'
    if case == 'written_link':
        memo += '昼に靴を拭いたことがきっかけでした。'
    elif case == 'pottery_linked':
        memo += '鍵の電池を替えたことがきっかけでした。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    details = json.dumps([dict(type='自己理解', strength='medium')])
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
                                    [parent, ['自己理解'], details, action])
    past = insert_past(qdb, user, history)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                    [past, ['自己理解'], details])
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    assert result['state'] == ('RESPONSE_FAILED' if case == 'pottery_linked' else 'COMPLETED')
    assert result['issued_count'] == 0
    assert history in requests[0]['messages'][-1]['content']
    if case in {'captured', 'other_action', 'pottery'}:
        assert result['current_observation']['text'] == (
            f'{before}と思っていたけれど、{condition}なら、{after}と分かったんですね。'
            '前にどう思っていたかも、今回どんな条件に気づいたかも、Emlisに伝わりました。')
    elif case == 'reading_aloud_actual':
        assert result['current_observation']['text'] == (
            f'{before}と思っていたけれど、{condition}なら、{after}と分かったんですね。'
            '会の人と選ぶ時間も楽しめるといいですね。\n\n自転車の空気入れも昼間に済ませましたね。')
    elif case == 'pottery_linked':
        assert result['current_observation'] is None
    else:
        assert result['current_observation']['text'] == raw.replace('本選び。', '本選び、')
    assert run(owner.get(user, parent)) == result
    assert run(owner.store.read(user, input_id=parent))['original']['memo_action'] == action
    assert len(requests) == 1


def test_home_self_understanding_preserves_a_legacy_final_reply_on_retry(natural_questions, qdb, monkeypatch):
    from cocolon_meaning_experience_engine import emlis_question

    memo = '机に「散歩」と題した本があります。' + _SELF_UNDERSTANDING_OPEN
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
              [parent, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    calls = []
    text = '引き受けたくなる相手について、今も考えているんですね。'

    async def provider(material):
        calls.append(material)
        return NaturalReply(text, 'synthetic-9b', material.source_prefix_ref)

    decide = emlis_question.question_candidate

    def legacy_decide(*args, **kwargs):
        kwargs['allow_earlier_self_understanding_quote'] = False
        return decide(*args, **kwargs)

    async def fail_observation(name, payload, **kwargs):
        if any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', [])):
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    with monkeypatch.context() as legacy:
        legacy.setattr(emlis_question, 'question_candidate', legacy_decide)
        legacy.setattr(emlis_thread_store, 'sb_post_rpc', fail_observation)
        failed = run(owner.start(user, parent))
    assert failed['state'] == 'RESPONSE_FAILED' and failed['can_retry']
    assert len(calls) == 1 and failed['issued_count'] == 0
    resumed = run(owner.action(user, failed['thread_id'], action='retry_response',
        expected_revision=failed['revision'], idempotency_key='retry-legacy-final',
        operation_id=failed['operation_id']))
    assert resumed['state'] == 'COMPLETED' and resumed['issued_count'] == 0
    assert resumed['current_observation']['text'] == text and len(calls) == 1
    assert run(owner.get(user, parent))['current_observation'] == resumed['current_observation']


def test_one_real_bound_question_answer_update_and_saved_natural_reread(natural_questions):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))
    assert initial['state'] == 'AWAITING_ANSWER', initial
    assert initial['body_state'] == 'PRE_QUESTION'
    assert initial['current_observation']['text'] == ACK
    assert initial['pending_question']['text'].endswith('どんな意味として届きましたか。')
    assert calls[0]['current_answers'] == []
    assert calls[0]['response_purpose'] == {'stage': 'PRE_QUESTION'}
    completed = run(answer(service, user, initial, 'その時は重かった。'))
    assert completed['state'] == 'COMPLETED', completed
    assert completed['body_state'] == 'REFINED' and completed['meaning_updated']
    assert completed['answer_assessment'] == 'RESOLVED'
    assert completed['current_observation']['text'] == 'その時は重かったのですね。'
    assert len(calls) == 2 and calls[1]['response_purpose'] == {'stage': 'REFINED'}
    assert calls[1]['current_answers'][0]['text'] == 'その時は重かった。'
    assert calls[1]['current_answers'][0]['ai_question_context'] == initial['pending_question']['text']
    meaning = calls[1]['answer_meaning']
    assert meaning['assessment'] == 'RESOLVED' and meaning['disposition'] == 'MATERIAL_UPDATE'
    assert any(fragment['source_role'] == 'SUPPLEMENTAL_ANSWER'
        and fragment['text'] == 'その時は重かった'
        for claim in meaning['active_claims'] for fragment in claim['source_fragments'])
    assert any('重かった' in claim['claim_anchor'] for claim in meaning['active_claims'])
    _assert_answer_projection_uses_actual_source_spans(calls[1])
    assert 'answer_meaning' not in json.dumps(completed)
    saved = run(service.store.read(user, input_id=parent))
    assert saved['original']['memo'] == ONE
    updates = [e for e in saved['events'] if e['kind'] == 'MEANING_UPDATE']
    assert len(updates) == 1
    assert updates[0]['payload']['source_prefix_ref'] == saved['thread']['source_prefix_ref']
    assert updates[0]['payload']['answer_update']['updates']

    class NoGeneration:
        def __getattr__(self, name):
            raise AssertionError('saved reread entered a generator/update owner')

    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, engine=NoGeneration())
    for _ in range(2):
        assert run(restarted.get(user, parent))['current_observation'] == completed['current_observation']
    replay = run(answer(service, user, initial, 'その時は重かった。'))
    assert replay['current_observation'] == completed['current_observation']
    assert len(calls) == 2


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_saved_partial_answer_keeps_its_checkpoint_after_colloquial_feeling_support(
        natural_questions, monkeypatch, tier):
    from cocolon_meaning_experience_engine import emlis_answer_update
    from emlis_thread_service import _json, _request

    user, parent, service, calls = natural_questions(tier=tier)
    written = '今はちょっと楽しいです。当時は怖かった。'

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = '当時は怖かったのですね。' if data['current_answers'] else ACK
        return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

    service.natural_reply_source = provider
    initial = run(service.start(user, parent))
    with monkeypatch.context() as previous_version:
        previous_version.setattr(emlis_answer_update, 'colloquial_answer_time_feeling', lambda _: False)
        completed = run(answer(service, user, initial, written))
    assert completed['answer_assessment'] == 'PARTIAL'
    saved = run(service.store.read(user, input_id=parent))
    checkpoint, = [event['payload'] for event in saved['events'] if event['kind'] == 'MEANING_UPDATE']
    assert checkpoint['assessment_status'] == 'PARTIAL'
    assert emlis_answer_update.prepare_emlis_meaning(_request(saved)).checkpoint.assessment_status == 'RESOLVED'
    restored = emlis_answer_update.prepare_emlis_meaning(_request(saved, checkpoint_ref=checkpoint['checkpoint_id']))
    assert _json(restored.checkpoint) == checkpoint
    assert run(service.get(user, parent))['current_observation'] == completed['current_observation']
    assert len(calls) == 2


_CONCERN_MEMO = 'この先のことがまだ少し不安です。'
_CONCERN_OBSERVATION = '川沿いの歩道で工事柵を見かけました。'
_CONCERN_ANSWER = '週末に渡し船が動くのか、まだ分からないことが気がかりです。'


@pytest.mark.parametrize(('written', 'legacy'), [
    (_CONCERN_OBSERVATION + _CONCERN_ANSWER, True),
    (_CONCERN_OBSERVATION + '\n\n' + _CONCERN_ANSWER, True),
    ('友人が' + _CONCERN_OBSERVATION + _CONCERN_ANSWER, False),
    ('友人によると' + _CONCERN_OBSERVATION + '\u2028' + _CONCERN_ANSWER, False),
    ('友人によると' + _CONCERN_OBSERVATION + _CONCERN_ANSWER, False),
    (_CONCERN_OBSERVATION + _CONCERN_ANSWER.replace('気がかりです', '母の気がかりです'), False),
    (_CONCERN_OBSERVATION.replace('見かけました', '見かけませんでした') + _CONCERN_ANSWER, False),
    ('「' + _CONCERN_OBSERVATION + _CONCERN_ANSWER + '」と友人が言いました。', False),
    ('「' + _CONCERN_OBSERVATION + '\n' + _CONCERN_ANSWER + '」と友人が言いました。', False),
    (_CONCERN_OBSERVATION + '週末に渡し船が動くということが気がかりです。', False),
    (_CONCERN_OBSERVATION + 'まだ分からないです。', False),
])
def test_qualified_concern_preserves_previous_checkpoint_and_unresolved_answers(
        natural_questions, monkeypatch, written, legacy):
    from cocolon_meaning_experience_engine import emlis_answer_update
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS
    from emlis_thread_service import _json, _request

    user, parent, _, _ = natural_questions(tier='plus', memo=_CONCERN_MEMO)
    calls = []

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = '気がかりについて、言葉にされたのですね。' if data['current_answers'] else 'この先のことが、まだ少し不安なのですね。'
        return NaturalReply(text, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(owner.start(user, parent))
    _question_only(initial)
    assert initial['pending_question']['text'] == '「この先」について、どんなことが不安ですか？'
    with monkeypatch.context() as previous_version:
        if legacy:
            previous_version.setattr(emlis_answer_update, 'witnessed_concern_answer_clauses', lambda _: None)
        completed = run(answer(owner, user, initial, written))
    assert completed['answer_saved'] and completed['answer_assessment'] == 'UNRESOLVED'
    assert not completed['meaning_updated']
    saved = run(owner.store.read(user, input_id=parent))
    checkpoint, = [event['payload'] for event in saved['events'] if event['kind'] == 'MEANING_UPDATE']
    restored = emlis_answer_update.prepare_emlis_meaning(_request(saved, checkpoint_ref=checkpoint['checkpoint_id']))
    assert _json(restored.checkpoint) == checkpoint and not restored.accepted_nuclei
    assert run(owner.get(user, parent))['current_observation'] == completed['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize('scenario', [
    'live-library', 'live-library-paragraph', 'independent', 'authored-link', 'other-object', 'quoted', 'existing-receipt',
    'landing-notice', 'existing-witness', 'specific-follow',
])
def test_plus_refined_concern_does_not_invent_a_link_to_a_witnessed_notice(natural_questions, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    written = '掲示板で工事のお知らせを見かけました。週末に図書館が開くのか、まだ分からないことが気がかりです。'
    link = '掲示板のお知らせを見て'
    first = '週末に図書館が開くかどうか、{link}まだ分からないことが気になっていらっしゃるんですね。'
    observation = '掲示板で工事のお知らせを見かけたんですね。'
    follow = ('その「この先のことが少し不安」という気持ち、Emlis もよく分かります。'
        '不確かな未来に対して、心が少し重くなるのは自然なことだと思います。今は分からないままでも大丈夫ですよ。')
    grounded_follow = '予定を確かめられる知らせがあるといいなと、Emlisは思いました。'
    if scenario == 'live-library-paragraph':
        written = written.replace('。週末', '。\n\n週末')
    elif scenario == 'independent':
        link = ''
    elif scenario == 'authored-link':
        written = ('掲示板で工事のお知らせを見たことをきっかけに、'
            '週末に図書館が開くのか、まだ分からないことが気がかりです。')
    elif scenario == 'other-object':
        link = '掲示板の写真を見て'
    elif scenario == 'quoted':
        first = '「' + first + '」と聞こえる言葉です。'
    elif scenario == 'landing-notice':
        written = '港で運休の掲示を目にしました。来週に渡し船が運行するのか、まだ分からないことが気がかりです。'
        link = '港の掲示を目にしてから、'
        first = '来週に渡し船が運行するかどうか、{link}まだ分からないことが気がかりなんですね。'
        observation = '港で運休の掲示を目にしたんですね。'
    elif scenario == 'existing-witness':
        follow = '掲示板のお知らせを見かけられたと聞いて、週末の開館が分かるといいなとEmlisは思いました。'
    elif scenario == 'specific-follow':
        follow = '図書館が開くか分かる知らせがあるといいなと、Emlisは思いました。'
    provider_text = first.format(link=link) + follow
    if scenario in {'live-library', 'live-library-paragraph', 'landing-notice'}:
        expected = observation + first.format(link='') + grounded_follow
    elif scenario == 'existing-witness':
        expected = first.format(link='') + follow
    elif scenario == 'specific-follow':
        expected = observation + first.format(link='') + follow
    else:
        expected = provider_text

    user, parent, _, _ = natural_questions(tier='plus', memo=_CONCERN_MEMO)
    calls = []

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = provider_text if data['current_answers'] else 'この先のことが、まだ少し不安なのですね。'
        return NaturalReply(text, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(owner.start(user, parent))
    _question_only(initial)
    assert initial['pending_question']['text'] == '「この先」について、どんなことが不安ですか？'
    with monkeypatch.context() as previous_version:
        if scenario == 'existing-receipt':
            previous_version.setattr('cocolon_meaning_experience_engine.natural_reply.preserve_bound_answer_concern',
                lambda reply, *_: reply)
        completed = run(answer(owner, user, initial, written))
    assert completed['state'] == 'COMPLETED'
    assert completed['answer_assessment'] == ('UNRESOLVED' if scenario == 'authored-link' else 'RESOLVED')
    assert completed['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == completed
    saved = run(owner.store.read(user, input_id=parent))
    receipt = [row['payload'] for row in saved['events'] if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (provider_text if provider_text != expected else None)
    authored, = [row for row in saved['events'] if row['kind'] == 'ANSWER']
    assert authored['payload']['source']['answer_text_private'] == written
    assert len(calls) == 1


@pytest.mark.parametrize(('reply', 'accepted'), [
    ('あなたは資料を書かなかったのですね。', True),
    ('あなたは資料を書いたのですね。', False),
])
def test_fresh_natural_reply_preserves_the_current_written_answer(natural_questions, monkeypatch, reply, accepted):
    user, parent, _, _ = natural_questions(tier='plus')
    written = '私は資料を書かなかった。'
    calls = []

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = reply if data['current_answers'] else ACK
        return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(owner.start(user, parent))
    _question_only(initial)
    result = run(answer(owner, user, initial, written))

    assert result['answer_saved']
    assert result['state'] == ('COMPLETED' if accepted else 'RESPONSE_FAILED')
    assert bool(result['current_observation']) is accepted
    snapshot = run(owner.store.read(user, input_id=parent))
    answer_event, = [event for event in snapshot['events'] if event['kind'] == 'ANSWER']
    assert answer_event['question_id'] == initial['pending_question']['question_id']
    assert answer_event['payload']['source']['answer_text_private'] == written
    assert calls[0]['current_answers'][0]['text'] == written
    reread = run(owner.get(user, parent))
    assert reread['current_observation'] == result['current_observation']
    assert reread['revision'] == result['revision'] and len(calls) == 1


@pytest.mark.parametrize('written', ('私は資料を書いた。', '私は資料を書かなかった。'))
@pytest.mark.parametrize('legacy_opening', [False, True], ids=['single-observation', 'legacy-followup'])
def test_normal_9b_keeps_a_written_fact_separate_from_an_unlinked_reaction(
        natural_questions, monkeypatch, written, legacy_opening):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier='plus')
    messages = []

    async def provider(material):
        messages.append(build_natural_reply_messages(material))
        return NaturalReply('教えてくださってありがとうございます。',
                            QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    create_owner = _pre_rollout_application_owner if legacy_opening else _active_application_owner
    owner = create_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert len(messages) == int(legacy_opening)
    done = run(answer(owner, user, started, written))
    assert done['state'] == 'COMPLETED'
    assert len(messages) == 1 + int(legacy_opening)
    material = json.loads(messages[-1][-1]['content'])
    if legacy_opening:
        assert material == {'本人の補足': written}
    else:
        record, = material['records']
        assert record['scope'] == 'CURRENT_INPUT'
        rows = record['unresolved_sources'] if record['active_state'] == 'PENDING' else record['active_fields']
        bound, = [row for row in rows if row['source_role'] == 'SUPPLEMENTAL_ANSWER']
        assert (bound.get('text') or bound['fields']['memo']) == written
        assert bound['ai_question_context'] == started['pending_question']['text']
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == ONE
    saved, = [event for event in snapshot['events'] if event['kind'] == 'ANSWER']
    assert saved['payload']['source']['answer_text_private'] == written
    assert run(owner.get(user, parent))['current_observation'] == done['current_observation']


def test_underspecified_feeling_gets_one_bound_question_and_an_event_answer(natural_questions):
    from cocolon_meaning_experience_engine.emlis_answer_update import (
        build_updated_grounded_plan, prepare_emlis_meaning,
    )
    from emlis_thread_service import _request

    user, parent, service, _ = natural_questions(memo='つらかったんです')
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply(ACK if len(calls) == 1 else FINAL,
                            'synthetic-single-provider', material.source_prefix_ref)

    service.natural_reply_source = provider
    initial = run(service.start(user, parent))
    assert initial['state'] == 'AWAITING_ANSWER', initial
    assert initial['pending_question']['text'] == 'お仕事でどんなことがつらかったですか？'
    assert initial['body_state'] == 'PRE_QUESTION'

    for invisible in ('\u200b', ' \u2060\u2066\u2069 '):
        with pytest.raises(ThreadStoreError) as error:
            run(answer(service, user, initial, invisible))
        assert error.value.status == 422
        assert run(service.get(user, parent)) == initial
        assert len(calls) == 1

    final = run(answer(service, user, initial, '会議がうまくできませんでした'))
    assert final['state'] == 'COMPLETED', final
    assert final['body_state'] == 'REFINED' and final['meaning_updated']
    assert final['issued_count'] == 1 and not final['can_continue']
    assert len(calls) == 2
    for call in calls:
        system_message, _ = build_natural_reply_messages(call)
        assert '返事の中で場面が伝わる言葉にしてください' in system_message['content']
    _, user_message = build_natural_reply_messages(calls[1])
    assert json.loads(user_message['content'])['カテゴリ'] == ['仕事']
    material = json.loads(calls[1].material_json)
    assert material['response_purpose'] == {'stage': 'REFINED'}
    assert material['current_answers'][0]['ai_question_context'] == initial['pending_question']['text']
    assert material['current_answers'][0]['text'] == '会議がうまくできませんでした'
    meaning = material['answer_meaning']
    assert meaning['assessment'] == 'RESOLVED'
    saved = run(service.store.read(user, input_id=parent))
    checkpoint, = [event['payload'] for event in saved['events'] if event['kind'] == 'MEANING_UPDATE']
    prepared = prepare_emlis_meaning(_request(saved, checkpoint_ref=checkpoint['checkpoint_id']))
    relation, = [row for row in build_updated_grounded_plan(prepared).relations if row.type == 'user_stated_cause']
    assert relation.from_nucleus_id == prepared.accepted_nuclei[0].nucleus_id
    assert relation.to_nucleus_id == prepared.thread.control.question_control_context.pending_question.decision.affected_meaning_refs[0]
    writer = json.loads(calls[1].writer_material_json)['records'][0]
    rows = writer['unresolved_sources'] if writer['active_state'] == 'PENDING' else writer['active_fields']
    bound, = [field for field in rows if field['source_role'] == 'SUPPLEMENTAL_ANSWER']
    assert (bound.get('text') or bound['fields']['memo']) == material['current_answers'][0]['text']
    assert bound['ai_question_context'] == initial['pending_question']['text']

    reread = run(EmlisThreadService(runtime_profile=Q3_PROFILE).get(user, parent))
    assert reread['current_observation'] == final['current_observation']
    assert len(calls) == 2


@pytest.mark.parametrize(('written', 'provider_text', 'expected'), [
    ('会議がうまくできませんでした', 'そうだったんですね。',
     'つらかった理由を「会議がうまくできませんでした」と教えてくださったんですね。'),
    ('上司に私の努力を否定されました。', 'お辛い思いをされましたね。',
     'つらかった理由を「上司に私の努力を否定されました」と教えてくださったんですね。'),
    ('会議がうまくできませんでした', '会議がうまくできなかったことが、つらかったんですね。',
     '会議がうまくできなかったことが、つらかったんですね。'),
    ('会議がうまくできませんでした',
     '仕事で会議がうまくできず、悲しみを感じてつらかったんですね。そのときの気持ちを Emlis は受け取りました。',
     '仕事で会議がうまくできず、つらかったんですね。そのときの気持ちを Emlis は受け取りました。'),
    ('会議で悲しみを抑えられませんでした',
     '会議で悲しみを抑えられず、悲しみを感じてつらかったんですね。',
     '会議で悲しみを抑えられず、悲しみを感じてつらかったんですね。'),
])
def test_paid_distress_reply_preserves_answered_circumstance_on_reread(
        natural_questions, qdb, monkeypatch, written, provider_text, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    user, parent, _, _ = natural_questions(tier='plus', memo='つらかったんです')
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        text = provider_text
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS,
            'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://example.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert started['pending_question']['text'] == 'お仕事でどんなことがつらかったですか？'
    completed = run(answer(owner, user, started, written))
    assert (completed['state'], completed['body_state'], completed['answer_assessment']) == (
        'COMPLETED', 'REFINED', 'RESOLVED')
    assert completed['issued_count'] == 1 and not completed['can_continue']
    assert completed['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == completed['current_observation']
    saved = run(owner.store.read(user, input_id=parent))
    receipt = [event['payload'] for event in saved['events']
               if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert receipt.get('provider_reply_text') == (provider_text if provider_text != expected else None)
    assert len(requests) == 1
    assert json.loads(requests[0]['messages'][-1]['content'])['本人の回答'] == written


@pytest.mark.parametrize(('tier', 'opening', 'question', 'expected'), [
    ('plus', '「今日は少し悲しかったです」と聞きました。その気持ちを、Emlisは大切に受け取っています。',
     'どんなことがあったのですか。', True),
    ('plus', '「今日は少し悲しかったです」と聞きました。Emlisはその気持ちを大切に受け止めています。',
     '\nどんなことがあったのですか？', True),
    ('plus', '「今日は少し悲しかったです」と聞きました。Emlisはその気持ちを大切に受け止めています。',
     'よければ、どんな時だったか聞かせてください。', True),
    ('plus', '「今日は少し悲しかったです」と聞きました。Emlisはその気持ちを大切に受け止めています。',
     'よければ、どんな時だったか聞かせてください。思い当たることを教えてください。', False),
    ('plus', '「今日はとても悲しかったです」と聞きました。', 'どんなことがあったのですか。', False),
    ('plus', '', 'どんなことがあったのですか。', False),
    ('plus', 'どんなことがあったのですか。「今日は少し悲しかったです」と聞きました。', '', False),
    ('plus', '「今日は少し悲しかったです」と聞きました。', '「どんなことがあったのですか？」', False),
    ('free', '「今日は少し悲しかったです」と聞きました。', 'どんなことがあったのですか。', True),
])
def test_plus_standalone_feeling_keeps_only_the_receiving_text_before_its_question(
        natural_questions, qdb, monkeypatch, tier, opening, question, expected):
    from cocolon_meaning_experience_engine.natural_reply import (
        INITIAL_STANDALONE_FEELING_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    memo = '今日は少し悲しかったです。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    insert_past(qdb, user, '昨日の発表が終わり、少し悲しかったです。')
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS,
            'choices': [{'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': opening + question}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    dto = run(owner.start(user, parent))
    snapshot = run(owner.store.read(user, input_id=parent))
    receipts = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']

    assert len(requests) == 1
    if tier == 'plus':
        assert json.loads(requests[0]['messages'][-1]['content'])['今回の本人の言葉'] == memo.rstrip('。')
    if tier == 'free':
        # A complete, independently valid opening survives the removal of
        # the provider's question. Free must never issue it or use history.
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
        assert dto['pending_question'] is None
        assert dto['current_observation']['text'] == opening
        receipt, = receipts
        assert receipt['reply']['text'] == opening
        assert '昨日の発表' not in str(requests[0]['messages'])
        assert run(owner.get(user, parent)) == dto and len(requests) == 1
        return
    if not expected:
        assert dto['state'] == 'RESPONSE_FAILED' and dto['issued_count'] == 0 and not receipts
        return
    assert dto['state'] == 'AWAITING_ANSWER' and dto['issued_count'] == 1
    assert _archived_text(owner, user, parent, dto) == opening
    assert dto['pending_question']['text'] == '今日は、お仕事でどんなことが悲しかったですか？'
    receipt, = receipts
    assert receipt['reply']['text'] == opening
    assert receipt['writer_context_version'] == INITIAL_STANDALONE_FEELING_CONTEXT_VERSION
    assert run(owner.get(user, parent)) == dto
    assert len(requests) == 1


@pytest.mark.parametrize(('history', 'ending'), [
    (None, 'よければ、その言葉をどう受け取ったか聞かせてください。'),
    ('以前も褒められたけれど、工夫には気づいてもらえなかった。',
     'よければ、その言葉をどう受け取ったか聞かせてください。'),
    (None, 'その言葉はどんな意味として届きましたか？'),
])
def test_plus_ordinary_contrast_saves_only_the_reception_before_the_bound_question(
        natural_questions, qdb, monkeypatch, history, ending):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    user, parent, _, _ = natural_questions(tier='plus')
    if history:
        insert_past(qdb, user, history)
    opening = '褒められた言葉を、嬉しいとは受け取れなかったのですね。'
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS,
            'choices': [{'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': opening + ending}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    service = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    opened = run(service.start(user, parent))

    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    assert opened['pending_question']['text'] == '「褒められた」は、あなたにはどんな意味として届きましたか。'
    assert _archived_text(service, user, parent, opened) == opening
    assert run(service.get(user, parent)) == opened
    payload, = requests
    if history:
        assert history in payload['messages'][-1]['content']


@pytest.mark.parametrize(('ending', 'has_body'), [
    ('よければ、その言葉をどう受け取ったか聞かせてください。', True),
    ('その言葉はどんな意味として届きましたか？', True),
    ('よければ、その言葉をどう受け取ったか聞かせてください。', False),
    ('その言葉はどんな意味として届きましたか？', False),
])
def test_first_ordinary_plus_skip_saves_only_a_complete_current_reception(
        natural_questions, qdb, monkeypatch, ending, has_body):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    user, parent, _, _ = natural_questions(tier='plus')
    history = '以前も褒められたけれど、工夫には気づいてもらえなかった。'
    insert_past(qdb, user, history)
    final = '褒められても嬉しくはなかったと、Emlisは聞きました。'
    raw = (final if has_body else '') + ending
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS,
            'choices': [{'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    service = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(service.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    _question_only(opened)
    assert not requests
    question = opened['pending_question']
    assert question['text'] == '褒められたとき、嬉しくなかった理由に、何か心当たりはありますか？'
    params = dict(action='skip', question_id=question['question_id'],
                  expected_revision=opened['revision'], idempotency_key='first-ordinary-skip')
    done = run(service.action(user, opened['thread_id'], **params))

    assert len(requests) == 1
    assert history not in requests[0]['messages'][-1]['content']
    assert done['issued_count'] == 1 and not done['answer_saved'] and done['pending_question'] is None
    assert run(service.get(user, parent)) == done
    replay = run(service.action(user, opened['thread_id'], **params))
    assert (replay['state'], replay['current_observation']) == (done['state'], done['current_observation'])
    assert len(requests) == 1
    assert [event['question_id'] for event in done['timeline'] if event['kind'] == 'QUESTION'] == [
        question['question_id']]
    saved = run(service.store.read(user, input_id=parent))
    assert not any(event['kind'] == 'ANSWER' for event in saved['events'])
    assert saved['thread']['data']['natural_question_stop'] == 'skip'
    receipts = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    if has_body:
        assert done['state'] == 'COMPLETED' and done['body_state'] == 'FINAL'
        assert done['current_observation']['text'] == final
        assert [row['event_id'] for row in done['timeline'] if row['kind'] == 'OBSERVATION'] == [done['current_observation']['event_id']]
        assert len(receipts) == 1 and receipts[-1]['reply']['text'] == final
    else:
        assert done['state'] == 'RESPONSE_FAILED'
        assert not receipts


@pytest.mark.parametrize(('legacy_receipt', 'independent_history'), [(False, False), (False, True), (True, False)])
def test_plus_question_scopes_each_current_reply_and_reuses_saved_receipts(
        natural_questions, qdb, monkeypatch, legacy_receipt, independent_history):
    from cocolon_meaning_experience_engine import natural_reply
    from cocolon_meaning_experience_engine.natural_reply import (
        INITIAL_STANDALONE_FEELING_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS,
        SCOPED_FEELING_ANSWER_CONTEXT_VERSION, SelfHostedNaturalReplySource,
    )

    memo = 'つらかったんです'
    previous_answer = '会議がうまくできませんでした'
    written = '上司に私の努力を否定されました。'
    opening = '「つらかったんです」と書いてくださったこと、受け取りました。'
    previous_answer_reply = '会議がうまくできなかったことにつらさを感じていましたね。'
    answer_reply = '上司に努力を否定されたことが、つらかったんですね。'
    blended_reply = ('cmee-sample-20261128-v2-CASE-001-plusさん、上司に努力を否定されたことと、'
                     '会議がうまくいかなかったこと。どちらも仕事の中で感じた「つらさ」ですね。\n'
                     'Emlis は、あなたの努力が認められなかったという事実と、会議という場での結果の両方が、'
                     'あなたの心を重くしているのを受け取りました。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    past = insert_past(qdb, user, memo)
    messages = []

    def transport(request):
        wire = json.loads(request.content)['messages']
        messages.append(wire)
        material = wire[-1]['content']
        if written in material:
            text = blended_reply if previous_answer in material else answer_reply
        elif previous_answer in material:
            text = previous_answer_reply
        else:
            text = opening
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', display_name='cmee-sample-20261128-v2-CASE-001-plus')
    old = run(owner.start(user, past))
    old = run(answer(owner, user, old, previous_answer))
    assert old['state'] == 'COMPLETED' and old['answer_saved']
    older_memo = 'つらかったんです。休憩も取りました。'
    if independent_history:
        insert_past(qdb, user, older_memo, days=2)

    failed_save = False

    async def rpc(name, payload, **kwargs):
        nonlocal failed_save
        if not failed_save and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', [])):
            failed_save = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    initial_standalone_feeling = natural_reply._initial_standalone_feeling

    def legacy_feeling_scope(admitted, original, stage):
        if stage == 'FINAL':
            return initial_standalone_feeling(admitted, original, stage)
        return None

    with monkeypatch.context() as previous_version:
        if legacy_receipt:
            previous_version.setattr(natural_reply, '_initial_standalone_feeling', legacy_feeling_scope)
        pending = run(owner.start(user, parent))
    assert pending['can_retry'] and not pending['pending_question']
    saved = run(owner.store.read(user, input_id=parent))
    assert past in {guard[0] for guard in saved['thread']['data']['context_guards']}
    assert len(messages) == 3
    assert (previous_answer in messages[-1][-1]['content']) is legacy_receipt
    if not legacy_receipt:
        before_question = json.loads(messages[-1][-1]['content'])
        assert before_question['今回の本人の言葉'] == memo
        assert set(before_question) == {'今回の本人の言葉', '今回の選択情報'}
    receipt, = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    expected_context = SOURCE_CONTEXT_VERSION if legacy_receipt else INITIAL_STANDALONE_FEELING_CONTEXT_VERSION
    expected_opening = previous_answer_reply if legacy_receipt else opening
    assert receipt['writer_context_version'] == expected_context
    assert receipt['writer_messages_sha256'] == sha256(json.dumps(messages[-1],
        ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert receipt['reply']['text'] == expected_opening

    started = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-scoped-opening',
        operation_id=pending['operation_id']))
    assert started['state'] == 'AWAITING_ANSWER' and started['issued_count'] == 1
    assert _archived_text(owner, user, parent, started) == expected_opening
    assert started['pending_question']['text'] == 'お仕事でどんなことがつらかったですか？'
    assert len(messages) == 3
    assert run(owner.get(user, parent))['pending_question'] == started['pending_question']

    failed_save = False
    with monkeypatch.context() as previous_version:
        if legacy_receipt:
            previous_version.setattr(natural_reply, '_separate_answered_feeling_occurrences', lambda *_: set())
            previous_version.setattr(natural_reply, '_answered_feeling_circumstance_history', lambda *_, **__: set())
        pending = run(answer(owner, user, started, written))
    assert pending['can_retry']
    assert len(messages) == 4
    refined_source = messages[-1][-1]['content']
    assert written in refined_source
    assert (previous_answer in refined_source) is legacy_receipt
    if independent_history or legacy_receipt:
        current_record, past_record = json.loads(refined_source)['records']
        assert (current_record['scope'], past_record['scope']) == ('CURRENT_INPUT', 'PAST_RECORD')
        assert written in json.dumps(current_record, ensure_ascii=False)
        assert (previous_answer if legacy_receipt else older_memo) in json.dumps(past_record, ensure_ascii=False)
    else:
        assert json.loads(refined_source)['本人の回答'] == written

    saved = run(owner.store.read(user, input_id=parent))
    receipt = [event['payload'] for event in saved['events']
               if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    expected_context = (SOURCE_CONTEXT_VERSION if legacy_receipt else SCOPED_FEELING_ANSWER_CONTEXT_VERSION)
    expected_reply = blended_reply.replace('こと。どちらも', 'こと、どちらも') if legacy_receipt else answer_reply
    assert receipt['writer_context_version'] == expected_context
    assert receipt['reply']['text'] == expected_reply
    authored, = [event for event in saved['events'] if event['kind'] == 'ANSWER']
    assert authored['question_id'] == started['pending_question']['question_id']
    assert authored['payload']['source']['answer_text_private'] == written
    done = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-scoped-answer',
        operation_id=pending['operation_id']))
    assert done['state'] == 'COMPLETED' and done['answer_assessment'] == 'RESOLVED'
    assert done['current_observation']['text'] == expected_reply
    assert run(owner.get(user, parent))['current_observation'] == done['current_observation']
    assert len(messages) == 4


@pytest.mark.parametrize('scenario', ['live', 'other-event', 'authored', 'quoted', 'other-place', 'legacy'])
def test_plus_bound_answer_keeps_frequency_on_the_authored_visitor(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION, SelfHostedNaturalReplySource,
    )

    opening = '今日はちょっと寂しかったです。'
    written = '地域の発表会で、いつも来てくれた先輩の席が空いているのを見ました。'
    reply = ('いつも来てくれた先輩の席が空いていたこと、それが今日の寂しさにつながったんですね。'
        '発表会といういつもの場なのに、そこに欠けていた存在を思い知らされた瞬間だったのですね。\n\n'
        'その「席が空いている」という事実が、あなたの心に弱くても確かに響いた理由を、Emlis は受け取りました。')
    expected = ('地域の発表会で、いつも来てくれた先輩の席が空いていたこと、それが今日の寂しさにつながったんですね。\n\n'
        'その「席が空いている」という事実が、あなたの心に弱くても確かに響いた理由を、Emlis は受け取りました。')
    if scenario == 'other-event':
        written = '市の展示会で、毎回顔を出してくださった先生の名札がないのを見ました。'
        reply = '展示会といういつもの場所で、毎回顔を出してくださった先生の名札がなかったのですね。'
        expected = '市の展示会で、毎回顔を出してくださった先生の名札がなかったのですね。'
    elif scenario == 'authored':
        written = '毎年参加している地域の発表会で、いつも来てくれた先輩の席が空いているのを見ました。'
        expected = reply
    elif scenario == 'quoted':
        reply = reply.replace('発表会といういつもの場', '「発表会といういつもの場」')
        expected = reply
    elif scenario == 'other-place':
        reply = reply.replace('発表会といういつもの場', '練習会といういつもの場')
        expected = reply
    elif scenario == 'legacy':
        expected = reply

    user, parent, _, _ = natural_questions(tier='plus', memo=opening)
    qdb.query("update public.emotions set category=array['生活'],emotions=array['悲しみ'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='悲しみ', strength='weak')])])
    insert_past(qdb, user, '昨日の会議が終わってから、少し悲しかったです。')
    requests = []

    def transport(request):
        wire = json.loads(request.content)['messages']
        requests.append(wire)
        body = reply if written in wire[-1]['content'] else (
            '「今日はちょっと寂しかったです」と聞きました。その気持ちを、Emlisは受け止めています。')
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert started['pending_question']['text'] == '今日は、日々の暮らしの中でどんなことが寂しかったですか？'
    server_saved = False

    async def rpc(name, payload, **kwargs):
        nonlocal server_saved
        if scenario == 'legacy' and not server_saved and any(
                event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            server_saved = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    if scenario == 'legacy':
        from cocolon_meaning_experience_engine import natural_reply

        with monkeypatch.context() as previous_version:
            previous_version.setattr(natural_reply, 'preserve_bound_answer_frequency', lambda body, *_: body)
            pending = run(answer(owner, user, started, written))
        assert server_saved and pending['can_retry']
        result = run(owner.action(user, pending['thread_id'], action='retry_response',
            expected_revision=pending['revision'], idempotency_key='resume-bound-habit-old',
            operation_id=pending['operation_id']))
    else:
        result = run(answer(owner, user, started, written))
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt = [row['payload'] for row in snapshot['events']
               if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 1
    assert result['answer_assessment'] == 'RESOLVED'
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == result
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (reply if reply != expected else None)
    if scenario in {'live', 'legacy'}:
        assert receipt['writer_context_version'] == SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION
    assert receipt['writer_messages_sha256'] == sha256(json.dumps(requests[-1],
        ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert len(requests) == 1


@pytest.mark.parametrize('scenario', ['riverside', 'park', 'authored-habit', 'other-object', 'quoted'])
def test_plus_answer_keeps_an_unfamiliar_sight_tied_to_its_written_route(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    memo = '今日は少し不安です。'
    route, item, named = ('公園前の道', '箱', '箱') if scenario == 'park' else ('川沿いの道', '工事の柵', '柵')
    travel = '歩いて帰る途中' if scenario == 'park' else '自転車で帰る途中'
    written_route = 'いつも通る' + route if scenario == 'authored-habit' else route
    written = f'{travel}、{written_route}に見慣れない{item}が並んでいるのを見ました。'
    received = (f'{travel}に見た「{route}に並ぶ見慣れない{item}」のことを教えてくださったんですね。\n\n')
    inferred = f'普段よく通る道に、なぜかそこにあるはずのない{named}が並んでいる。'
    if scenario == 'other-object':
        inferred = inferred.replace(named, '車')
    if scenario == 'quoted':
        inferred = f'「{inferred}」と感じたのでしょうかという読みもありえます。'
    follow = '見慣れないものが並んでいたことを、今日の不安と一緒にEmlisは受け止めています。'
    raw = received + inferred + follow
    expected = received + follow if scenario in {'riverside', 'park'} else raw
    if scenario in {'authored-habit', 'other-object'}:
        expected = raw.replace('並んでいる。', '並んでいます。')

    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query("update public.emotions set category=array['生活'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='不安', strength='weak')])])
    requests = []

    def transport(request):
        wire = json.loads(request.content)['messages']
        requests.append(wire)
        body = raw if written in wire[-1]['content'] else '「今日は少し不安です」と聞きました。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert started['pending_question']['text'] == '今日は、日々の暮らしの中でどんなことが不安ですか？'
    result = run(answer(owner, user, started, written))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 1
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == result
    assert len(requests) == 1


@pytest.mark.parametrize('scenario', ['postal-replay', 'library', 'authored-habit', 'quoted', 'different-state'])
def test_plus_bound_answer_keeps_a_witnessed_barrier_at_the_written_scope(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    opening = '今日も少し不安でした。'
    written = '昼に郵便局へ寄ったとき、返送用の箱の投入口が板で塞がれているのを見ました。'
    observation = ('かれんさん、今日も少し不安を感じていましたね。'
        'その不安の背景には、昼に郵便局で返送用の箱の投入口が板で塞がれていたという出来事があったようです。')
    guess = ('普段使っているはずの場所が突然塞がれているのを見て、何かの予定が立消えたり、'
        '手続きがうまくいかなくなったりするかもしれないという心配が湧いたのかもしれません。')
    traits = ('Emlis には、あなたが普段の生活の細部まで気を配りながら過ごしていることが伝わってきます。'
        'そんな中、ふと目にした「塞がれた口」が、あなたの心にも小さな影を落としたのでしょう。'
        '今日は、その不安をそのまま受け止めつつ、明日への準備も少しだけ進められた一日だったのかもしれませんね。')
    follow = ''
    if scenario == 'library':
        written = '夕方に図書室へ行ったとき、返却棚の入口が椅子でふさがれているのを見ました。'
        observation = ('今日も少し不安だったんですね。夕方に図書室で返却棚の入口が椅子でふさがれていたことを、'
                       '教えてくださったんですね。')
        guess = ('いつも利用する場所が急にふさがれているのを見て、用事が間に合わないかもしれないという'
                 '心配が湧いたのかもしれません。')
        traits = ('Emlisには、あなたが普段から細かいところまで気を配っていることが伝わります。'
                  '今日は、その不安を胸に、翌日の用事も進められた一日だったのかもしれませんね。')
        follow = 'その場のことを伝えてくださって、Emlisは今日の気持ちを少し知れました。'
    elif scenario == 'authored-habit':
        written = '昼に普段から使っている郵便局へ寄ったとき、返送用の箱の投入口が板で塞がれているのを見ました。'
        traits = ''
    elif scenario == 'quoted':
        guess = f'「{guess}」という応答例もありました。'
        traits = ''
    elif scenario == 'different-state':
        observation = observation.replace('板で塞がれていた', '閉じられていた')
        traits = ''
    raw = observation + guess + ('\n\n' + traits + follow if traits or follow else '')
    expected = (observation + ('\n\n' + follow if follow else '')
        if scenario in {'postal-replay', 'library'} else raw)

    user, parent, _, _ = natural_questions(tier='plus', memo=opening)
    qdb.query("update public.emotions set category=array['生活'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='不安', strength='weak')])])
    requests = []

    def transport(request):
        wire = json.loads(request.content)['messages']
        requests.append(wire)
        body = raw if written in wire[-1]['content'] else '「今日も少し不安でした」と伝えてくださったんですね。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert started['pending_question']['text'] == '今日も、日々の暮らしの中でどんなことが不安でしたか？'
    result = run(answer(owner, user, started, written))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 1
    assert result['answer_assessment'] == 'RESOLVED'
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == result
    saved = run(owner.store.read(user, input_id=parent))
    receipt = [row['payload'] for row in saved['events'] if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    authored, = [row for row in saved['events'] if row['kind'] == 'ANSWER']
    assert authored['payload']['source']['answer_text_private'] == written
    assert len(requests) == 1


@pytest.mark.parametrize('scenario', ['actual-pair', 'strength-only', 'same-scene', 'same-short-scene',
                                      'same-person', 'unsupported-closure', 'authored-closure',
                                      'quoted-closure', 'mixed-sentence', 'other-sign', 'legacy',
                                      'future-other-scene', 'future-other-topic', 'future-same-scene',
                                      'future-legacy', 'future-retry', 'river-pair', 'river-same-sight',
                                      'river-legacy', 'river-retry'])
def test_plus_bound_answers_do_not_share_history_only_through_feeling_degree_or_helper_verbs(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION,
        SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION,
        SelfHostedNaturalReplySource,
    )

    future_history = scenario.startswith('future-')
    river_history = scenario.startswith('river-')
    legacy_receipt = scenario in {'legacy', 'future-legacy', 'river-legacy'}
    retry_receipt = legacy_receipt or scenario in {'future-retry', 'river-retry'}
    memo = '今はとても悲しいです。'
    older_memo = '今日はとても寂しかったです。'
    written = '町内の朝市で、毎回来てくれた花屋さんの出店札が外されているのを見ました。'
    older_answer = {
        'same-scene': '町内の朝市で、先月まで並んでいた日よけを外したのを見ました。',
        'same-short-scene': '朝市からの帰り道で、近所の人と挨拶しました。',
        'same-person': '夜の屋台で、花屋さんが渡してくれた苗のことを思い出しました。',
        'strength-only': '会議がうまくできませんでした',
    }.get(scenario, '閉店した写真館の前を通って、いつも出迎えてくれた店主を思い出しました。')
    contaminated = ('朝市で花屋さんの出店札が外されているのを見て、とても悲しくなりましたね。'
        '毎回来てくれたお店がなくなってしまったこと、そしてその変化に気づいた瞬間の重みが、'
        '今のあなたの気持ちを強くしているのだと思います。\n\n'
        'Emlis には、その「いつもそこにあったはずの温かさが、突然消えてしまった」という感覚が、'
        'とても切なく響いてきます。閉店した写真館の前を通って店主を思い出した時の寂しさと、'
        '今回の朝市での悲しみは、同じように「失われた日常」への痛みとして重なっているように感じます。\n\n'
        '今はとても悲しいとのことですが、その感情をそのまま受け止めてあげてください。')
    current_reply = ('町内の朝市で、毎回来てくれた花屋さんの札が外されているのを見たんですね。'
        'そのときのことを教えてくださって、Emlisは今日の悲しさを少し知れました。')
    if future_history:
        memo = '今は少し不安です。'
        older_memo = ('来月の先行きが少し不安です。' if scenario == 'future-other-topic'
                      else 'この先のことがまだ少し不安です。')
        written = '帰り道の港で、父とよく寄った売店の看板が取り外されていたのを見ました。'
        older_answer = {
            'future-other-scene': '明後日の合唱練習で初めて譜めくりを担当し、合図が決まっていません。',
            'future-other-topic': '新しい教室の時間割がまだ届かず、仕事の帰りに間に合うか分かりません。',
            'future-same-scene': '港の売店の看板が昨日から見当たりませんでした。',
            'future-legacy': '明後日の合唱練習で合図がまだ決まっていません。',
            'future-retry': '明後日の合唱練習で合図がまだ決まっていません。',
        }[scenario]
        current_reply = ('帰り道に、お父さまとよく寄った港の売店の看板が外されていたんですね。'
            'そこにあった看板のことを聞いて、今の不安をEmlisは受け止めています。')
        contaminated = (current_reply + '「' + older_memo.rstrip('。') + '」とおっしゃったのは、'
                        + older_answer.rstrip('。') + 'ことも気になっていたのですね。')
    if river_history:
        memo = '今日は少し不安です。'
        older_memo = '今は少し不安です。'
        written = '自転車で帰る途中、川沿いの道に見慣れない工事の柵が並んでいるのを見ました。'
        older_answer = ('ひとりで歩いて、川沿いの道に工事の柵が立っているのを見ました。'
            if scenario == 'river-same-sight'
            else '帰り道の港で、父とよく寄った売店の看板が取り外されていたのを見ました。')
        current_reply = ('自転車で帰る途中、川沿いの道に見慣れない工事の柵が並んでいたんですね。'
            'そこで見かけたものを教えてくださって、今日の不安をEmlisは少し知ることができました。')
        contaminated = (current_reply + 'お父さまと寄った港の売店の看板が外されていた日と同じように、'
            'いつもの道の見慣れた風景が変わると、少し不安になることがあるのですね。')
    post_history_reply = current_reply
    if scenario in {'unsupported-closure', 'authored-closure', 'quoted-closure',
                    'mixed-sentence', 'other-sign'}:
        observation, closure, _ = contaminated.split('。', 2)
        follow = '毎回来てくれた花屋さんの札に目が留まったと聞いて、今の悲しさがEmlisにも伝わってきました。'
        if scenario == 'authored-closure':
            written = written.replace('毎回来てくれた', '閉店を知らせてくれた')
            older_answer = '公民館の前を通って、いつも出迎えてくれた方を思い出しました。'
            follow = follow.replace('毎回来てくれた', '閉店を知らせてくれた')
        elif scenario == 'quoted-closure':
            closure = '「お店がなくなったことが、今の悲しさにつながったのですね」という言い方を考えました'
        elif scenario == 'mixed-sentence':
            closure = 'お店がなくなったことが悲しく、朝市で出店札が外されているのを見たのですね'
        elif scenario == 'other-sign':
            written = '夕方の駅前で、何度かお菓子を買った売店の看板が取り外されていたのを見ました。'
            observation = '駅前の売店の看板が取り外されていたのを見て、とても悲しくなりましたね'
            closure = 'お店がなくなったことが、今の悲しさにつながったのですね'
            follow = '何度かお菓子を買った売店の看板だったと聞いて、その悲しさをEmlisは受け止めています。'
        post_history_reply = observation + '。' + closure + '。' + follow
        current_reply = (post_history_reply if scenario in {'authored-closure', 'quoted-closure', 'mixed-sentence'}
                         else observation + '。' + follow)
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    older = insert_past(qdb, user, older_memo)
    qdb.query("update public.emotions set category=array['生活'],emotions=array[$4::text], emotion_details=$3 "
        "where id in ($1,$2)", [parent, older, json.dumps([
            dict(type='不安' if future_history or river_history else '悲しみ', strength='strong')]),
            '不安' if future_history or river_history else '悲しみ'])
    requests = []

    def transport(request):
        messages = json.loads(request.content)['messages']
        requests.append(messages)
        material = messages[-1]['content']
        if written in material:
            shows_old_record = ('港で、父' in material if river_history else
                                any(text in material for text in ('写真館', '合唱練習', '教室の時間割')))
            body = contaminated if shows_old_record else post_history_reply
        elif older_answer in material:
            body = 'そのときのことを教えてくださったのですね。'
        elif memo.rstrip('。') in material:
            body = f'「{memo.rstrip("。")}」と伝えてくださったのですね。'
        else:
            body = '「今日はとても寂しかったです」と伝えてくださったのですね。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    old_started = run(owner.start(user, older))
    _question_only(old_started)
    expected_old_question = ('「来月の先行き」について、どんなことが不安ですか？'
        if scenario == 'future-other-topic' else '「この先」について、どんなことが不安ですか？'
        if future_history else '今、日々の暮らしの中でどんなことが不安ですか？' if river_history else '今日は、日々の暮らしの中でどんなことが寂しかったですか？')
    assert old_started['pending_question']['text'] == expected_old_question
    old_saved = run(answer(owner, user, old_started, older_answer))
    assert old_saved['state'] == 'COMPLETED'
    assert old_saved['answer_assessment'] == ('UNRESOLVED' if future_history else 'RESOLVED')
    opened = run(owner.start(user, parent))
    _question_only(opened)
    expected_current = ('今日は、日々の暮らしの中でどんなことが不安ですか？' if river_history else
                        '今、日々の暮らしの中でどんなことが不安ですか？' if future_history else
                        '今、日々の暮らしの中でどんなことが悲しいですか？')
    assert opened['pending_question']['text'] == expected_current
    timed_out = False

    async def rpc(name, payload, **kwargs):
        nonlocal timed_out
        if retry_receipt and not timed_out and any(
                event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            timed_out = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    if retry_receipt:
        from cocolon_meaning_experience_engine import natural_reply

        with monkeypatch.context() as previous:
            if legacy_receipt:
                previous.setattr(natural_reply, '_answered_feeling_circumstance_history', lambda *_, **__: set())
            pending = run(answer(owner, user, opened, written))
        assert timed_out and pending['can_retry']
        completed = run(owner.action(user, pending['thread_id'], action='retry_response',
            expected_revision=pending['revision'], idempotency_key='save-legacy-flower-stall',
            operation_id=pending['operation_id']))
    else:
        completed = run(answer(owner, user, opened, written))
    included = legacy_receipt or scenario in {
        'same-scene', 'same-short-scene', 'same-person', 'future-same-scene', 'river-same-sight'}
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['answer_assessment'] == 'RESOLVED'
    assert completed['current_observation']['text'] == (contaminated if legacy_receipt else current_reply)
    assert len(requests) == 2
    assert written in requests[-1][-1]['content']
    assert (older_answer in requests[-1][-1]['content']) is included
    saved = run(owner.store.read(user, input_id=parent))
    assert older in {guard[0] for guard in saved['thread']['data']['context_guards']}
    receipt = [row['payload'] for row in saved['events']
               if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert receipt.get('provider_reply_text') == (post_history_reply if post_history_reply != current_reply else None)
    expected_context = SOURCE_CONTEXT_VERSION
    if not included:
        expected_context = (SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION if future_history
                            else SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION if river_history
                            else SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION)
    assert receipt['writer_context_version'] == expected_context
    assert receipt['writer_messages_sha256'] == sha256(json.dumps(requests[-1],
         ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('scenario', ['scoped', 'substantive-history', 'saved-legacy-receipt'])
def test_plus_answer_filters_old_records_matched_only_by_inflection(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine import natural_reply
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION,
        SelfHostedNaturalReplySource,
    )

    memo = '今日はとても寂しかったです。'
    written = '閉店した写真館の前を通って、いつも出迎えてくれた店主を思い出しました。'
    blinds = '工房のブラインドを開けて手元が明るくなって嬉しかったです。'
    tent = '雨が降る前にテントをしまいました。濡れた張り綱を玄関で干しました。雨が怖かったです。'
    related = '今日は写真館で店主と一緒に古いフィルムを選んだ。'
    fresh_reply = '閉店した写真館の前を通って、店主を思い出したのですね。出迎えてもらった記憶も大切に聞いています。'
    contaminated_reply = ('閉店した写真館の前を通り、店主を思い出して寂しく感じたこと、Emlisはよく分かります。\n'
        '少し前まで、工房のブラインドを上げたり、テントをしまったりして、'
        '明るい手元や雨上がりの乾いた張り綱で喜びや平穏を感じていたばかりでした。\n'
        'その中で、いつも出迎えてくれた温かい存在がもうそこにはいない、という現実が、'
        '今日の「とても寂しい」という気持ちを確かにしています。\n'
        '写真館という場所が、あなたの日常にどんな光と安心感をもたらしていたのか、'
        'その思い出が今、胸を締め付けているのですね。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query("update public.emotions set category=array['生活'],emotions=array['悲しみ'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    blinds_id = insert_past(qdb, user, blinds)
    tent_id = insert_past(qdb, user, tent, days=2)
    related_id = insert_past(qdb, user, related, days=3) if scenario == 'substantive-history' else None
    requests = []

    def transport(request):
        wire = json.loads(request.content)['messages']
        requests.append(wire)
        material = wire[-1]['content']
        if written in material:
            text = contaminated_reply if '工房のブラインド' in material else fresh_reply
        else:
            text = '「今日はとても寂しかったです」と書いてくださったこと、受け取りました。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert started['pending_question']['text'] == '今日は、日々の暮らしの中でどんなことが寂しかったですか？'

    save_failed = False

    async def rpc(name, payload, **kwargs):
        nonlocal save_failed
        if not save_failed and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            save_failed = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    legacy = scenario == 'saved-legacy-receipt'
    with monkeypatch.context() as previous_version:
        if legacy:
            previous_version.setattr(natural_reply, '_answered_feeling_inflection_history', lambda *_: set())
        pending = run(answer(owner, user, started, written))

    assert save_failed and pending['can_retry']
    assert len(requests) == 1
    writer_input = requests[-1][-1]['content']
    assert written in writer_input
    assert ('工房のブラインド' in writer_input) is legacy
    assert ('テント' in writer_input) is legacy
    assert (related in writer_input) is (related_id is not None)
    snapshot = run(owner.store.read(user, input_id=parent))
    guards = {row[0] for row in snapshot['thread']['data']['context_guards']}
    assert {blinds_id, tent_id} <= guards
    if related_id:
        assert related_id in guards
    receipt = [event['payload'] for event in snapshot['events']
               if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    expected_version = SOURCE_CONTEXT_VERSION if legacy else SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION
    assert receipt['writer_context_version'] == expected_version
    assert receipt['writer_messages_sha256'] == sha256(json.dumps(requests[-1],
        ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    expected_reply = contaminated_reply if legacy else fresh_reply
    assert receipt['reply']['text'] == expected_reply
    completed = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='save-photo-reply',
        operation_id=pending['operation_id']))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['answer_assessment'] == 'RESOLVED'
    assert completed['current_observation']['text'] == expected_reply
    assert run(owner.get(user, parent))['current_observation'] == completed['current_observation']
    assert run(answer(owner, user, started, written))['current_observation'] == completed['current_observation']
    assert len(requests) == 1


@pytest.mark.parametrize('scenario', [
    'bread', 'library', 'existing-receipt', 'polite', 'polite-existing-v1', 'interior', 'verb', 'verb-interior',
])
def test_plus_initial_filters_history_supported_only_by_inflection(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine import natural_reply
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SCOPED_INITIAL_HISTORY_CONTEXT_VERSION,
        SCOPED_INITIAL_HISTORY_POLITE_CONTEXT_VERSION, SCOPED_INITIAL_HISTORY_VERB_CONTEXT_VERSION,
        SelfHostedNaturalReplySource,
    )

    if scenario == 'library':
        memo, action = '図書館で漫画を読みました。', ''
        unrelated, earlier_answer = '水筒を洗いました。', None
        related = '図書館で漫画を探し、窓の下で読んだ。'
        fresh_reply = '図書館で漫画を読んだことを、教えてくださったのですね。'
    elif scenario.startswith('polite'):
        memo = '工房のブラインドを半分だけ上げたら手元が明るくなって嬉しかったです。窓際の机で写真を一枚撮りました。'
        action = ''
        unrelated, earlier_answer = 'つらかったんです', '上司に私の努力を否定されました。'
        related = '工房のブラインドを上げて写真を撮った。'
        fresh_reply = '工房で手元が明るくなったことが嬉しかったと聞いて、Emlisも嬉しいです。'
    elif scenario == 'interior':
        memo, action = '楽しかったですかと先生に尋ねました。', ''
        unrelated, earlier_answer = 'つらかったんです', '上司に私の努力を否定されました。'
        related = '先生に楽しかったか尋ねた。'
        fresh_reply = '先生がどう楽しまれたかを尋ねたのですね。'
    elif scenario == 'verb':
        memo = '朝、展示室の入口の鍵を受け取りました。閉館の掲示を一文字だけ書き直しました。'
        action = ''
        unrelated = '工房のブラインドを半分だけ上げたら手元が明るくなって嬉しかったです。窓際の机で写真を一枚撮りました。'
        earlier_answer = None
        related = '配送先で荷物を受け取りました。'
        fresh_reply = '展示室の鍵を受け取り、閉館の掲示は一文字だけ書き直したのですね。'
    elif scenario == 'verb-interior':
        memo, action = '大工が測りましたと話すのを聞いた。', ''
        unrelated, earlier_answer = '小箱を折りました。', None
        related = '庭の幅を測りました。'
        fresh_reply = '大工から、測ったことを聞いたのですね。'
    else:
        memo = '夕方に焼いたパンの皮がぱりっとして嬉しかった。切ってみたら中はふんわりしていて、もう一度焼きたいと思った。'
        action = '夕食のときに、自分で焼いたパンを一切れ食べた。'
        unrelated, earlier_answer = 'つらかったんです', '上司に私の努力を否定されました。'
        related = '夕食用にパンを焼いた。冷まして切ると中はふんわりしていた。'
        fresh_reply = '夕方に焼いたパンの皮と中の違いが嬉しく、また焼きたいと思ったのですね。夕食では一切れ食べたのですね。'
    misplaced_reply = ('少し前まで仕事でつらい思いをしたり、否定されたことで心が重かったようですが、'
                       '自分で焼いたパンを夕食で食べられたことで、その重さが和らぎ、新しい喜びが生まれているのですね。')
    if scenario.startswith('polite'):
        misplaced_reply = '工房で手元が明るくなったことが、以前の仕事の重さを和らげたのですね。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    if scenario == 'verb':
        qdb.query("update public.emotions set emotions=array['平穏'], emotion_details=$2 where id=$1",
                  [parent, json.dumps([dict(type='平穏', strength='strong')])])
    unrelated_id = insert_past(qdb, user, unrelated, days=2)
    messages = []

    def provider(request):
        wire = json.loads(request.content)['messages']
        messages.append(wire)
        if memo in wire[-1]['content']:
            text = misplaced_reply if unrelated in wire[-1]['content'] and 'interior' not in scenario else fresh_reply
        else:
            text = 'つらかったことを、ここに書いてくださったのですね。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    if earlier_answer:
        old = run(owner.start(user, unrelated_id))
        assert run(answer(owner, user, old, earlier_answer))['answer_saved']
        messages.clear()
    related_id = insert_past(qdb, user, related)
    earlier_polite = '古い水筒を洗いました。'
    if scenario == 'polite-existing-v1':
        insert_past(qdb, user, earlier_polite, days=3)
    tent = '雨が降る前にテントをしまえたので良かったです。濡れた張り綱を玄関で干しました。'
    if scenario == 'verb':
        insert_past(qdb, user, tent, days=3)
    blocked_once = False
    receipt_ack_lost = False

    async def rpc(name, payload, **kwargs):
        nonlocal blocked_once, receipt_ack_lost
        events = payload.get('p_events', ())
        if not receipt_ack_lost and any(event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED' for event in events):
            await qdb.rpc(name, payload, **kwargs)
            receipt_ack_lost = True
            raise httpx.ReadTimeout('test-only saved receipt acknowledgement')
        if not blocked_once and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            blocked_once = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    legacy = scenario == 'existing-receipt'
    saved_scope_v1 = scenario == 'polite-existing-v1'
    old_inflection_filter = natural_reply._inflection_only_history
    with monkeypatch.context() as previous_version:
        if legacy:
            previous_version.setattr(natural_reply, '_inflection_only_history', lambda *_, **__: set())
        elif saved_scope_v1:
            previous_version.setattr(natural_reply, '_inflection_only_history', lambda material, **_: old_inflection_filter(material))
        pending = run(owner.start(user, parent))
    assert receipt_ack_lost and pending['can_retry']
    saved = run(owner.store.read(user, input_id=parent))
    assert {unrelated_id, related_id} <= {guard[0] for guard in saved['thread']['data']['context_guards']}
    assert len(messages) == 1
    written_source = messages[0][-1]['content']
    assert memo in written_source and related in written_source
    retains_unrelated = legacy or saved_scope_v1 or 'interior' in scenario
    assert (unrelated in written_source) is retains_unrelated
    if earlier_answer:
        assert (earlier_answer in written_source) is retains_unrelated
    if saved_scope_v1:
        assert earlier_polite not in written_source
    if scenario == 'verb':
        assert tent not in written_source
    receipt, = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    expected_context = (SOURCE_CONTEXT_VERSION if legacy or 'interior' in scenario
        else SCOPED_INITIAL_HISTORY_POLITE_CONTEXT_VERSION if scenario == 'polite'
        else SCOPED_INITIAL_HISTORY_VERB_CONTEXT_VERSION if scenario == 'verb'
        else SCOPED_INITIAL_HISTORY_CONTEXT_VERSION)
    assert receipt['writer_context_version'] == expected_context
    result = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='preserve-initial-scope',
        operation_id=pending['operation_id']))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == (misplaced_reply if legacy or saved_scope_v1 else fresh_reply)
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    assert len(messages) == 1


@pytest.mark.parametrize('same_time', [True, False])
def test_new_plus_reply_only_uses_strictly_earlier_related_records(
        natural_questions, qdb, monkeypatch, same_time):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    event = '自分で作った花壇の札を主任に褒められた'
    current = event + 'のに、嬉しくなかった。'
    earlier = event + 'のに、寂しかった。'
    reason = 'その理由は、初めて来た人にも案内が伝わるか確かめたかったからです。'
    user, parent, _, _ = natural_questions(tier='plus', memo=current)
    prior = insert_past(qdb, user, earlier)
    # The candidate RPC orders timestamp ties by UUID. Choose a lower UUID
    # to reproduce a row that would otherwise be described as earlier.
    prior_id = f'00000000-0000-0000-0000-00000000000{1 if same_time else 2}'
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, reason])
    current_at = qdb.query('select created_at::text from public.emotions where id=$1', [parent])['rows'][0]['created_at']
    qdb.query("update public.emotions set id=$2, created_at=$3::timestamp - ($4::int * interval '1 second') where id=$1",
              [prior, prior_id, current_at, 0 if same_time else 1])
    calls = []

    def provider(request):
        writer = json.loads(json.loads(request.content)['messages'][1]['content'])
        calls.append(writer)
        text = ('前の記録では寂しかったと聞いていました。' if 'history_followup' in writer else '')
        text += '初めて来た人に伝わるかまで確かめたかったのですね。その思いを聞かせてくださってありがとうございます。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    writer, = calls
    snapshot = run(owner.store.read(user, input_id=parent))
    assert [guard[0] for guard in snapshot['thread']['data']['context_guards']] == ([] if same_time else [prior_id])
    assert ('history_followup' in writer) is not same_time
    assert (earlier in json.dumps(writer, ensure_ascii=False)) is not same_time
    assert ('前の記録では' in dto['current_observation']['text']) is not same_time
    if same_time:
        qdb.query('update public.emotions set memo=$2 where id=$1', [prior_id, '記録を追記した。'])
    assert run(owner.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize(('past_offset', 'lead', 'quote', 'period'), [
    ('3 minutes', '昨日は', 'none', '同じ日の前の記録では'),
    ('10 minutes', '昨日は', 'none', '昨日は'),
    ('2 days', '昨日は', 'none', '一昨日の記録では'),
    ('5 days', '昨日は', 'none', '前の記録では'),
    ('3 minutes', '昨日は', 'only', '昨日は'),
    ('3 minutes', '昨日の記録に', 'none', '同じ日の前の記録に'),
    ('2 days', '前日の記録には', 'none', '一昨日の記録には'),
    ('10 minutes', '昨日の記録で', 'none', '昨日の記録で'),
    ('3 minutes', '昨日の記録に', 'first', '同じ日の前の記録に'),
    ('2 days', '一昨日は', 'none', '一昨日は'),
    ('3 minutes', '一昨日の記録に', 'none', '同じ日の前の記録に'),
    ('10 minutes', '一昨日の記録で', 'none', '前日の記録で'),
    ('10 minutes', '今日の記録に', 'none', '前日の記録に'),
    ('3 minutes', '今日の記録に', 'none', '今日の記録に'),
    ('10 minutes', '今日の記録に', 'only', '今日の記録に'),
    ('10 minutes', '今日の記録に', 'also-written', '今日の記録に'),
    ('5 days', 'きょうは', 'none', '前の記録では'),
    ('2 days', '本日の記録には', 'none', '一昨日の記録には'),
    ('3 minutes', '三日前の記録には', 'none', '同じ日の前の記録には'),
    ('3 days', '３日前の記録では', 'none', '３日前の記録では'),
    ('10 minutes', '一週間前は', 'none', '前日の記録では'),
    ('7 days', '一週間前の記録では', 'none', '一週間前の記録では'),
    ('3 minutes', '先週の記録で', 'first', '同じ日の前の記録で'),
    ('7 days', '先週の記録では', 'none', '先週の記録では'),
    ('3 minutes', '先月の記録では', 'none', '同じ日の前の記録では'),
    ('1 month', '先月の記録では', 'none', '先月の記録では'),
    ('5 days', '三日前の記録に', 'none', '前の記録に'),
    ('3 minutes', '三日前の記録には', 'also-written', '三日前の記録には'),
    ('3 minutes', '3日前の記録には', 'revoked', '同じ日の前の記録には'),
])
def test_plus_history_uses_the_record_day_in_jst_and_keeps_the_follow(
        natural_questions, qdb, monkeypatch, past_offset, lead, quote, period):
    from cocolon_meaning_experience_engine.natural_reply import (
        NaturalReply, QWEN_9B_NATURAL_ALIAS,
    )

    event = '自分で作った見取り図を主任に褒められた'
    user, parent, _, _ = natural_questions(tier='plus', memo=event + 'のに、嬉しくなかった。')
    prior = insert_past(qdb, user, event + 'のに、悲しかった。')
    action = 'その理由は、説明の仕方まで見てほしかったからです。'
    if quote == 'also-written':
        action = 'その理由は、説明の仕方まで見てほしくて、今日は少し悲しかったからです。'
    qdb.query("update public.emotions set created_at=(now() at time zone 'UTC')::date"
              " - interval '2 days' + interval '15 hours 5 minutes', memo_action=$2 where id=$1",
              [parent, action])
    qdb.query('update public.emotions set created_at=(select created_at from public.emotions where id=$2)'
              ' - $3::interval where id=$1', [prior, parent, past_offset])
    reference = f'{lead}「悲しかった」と書いていましたね。'
    quoted_reference = f'『{reference}』という言葉がありましたね。'
    prefix = quoted_reference if quote in {'first', 'only'} else ''
    observed = prefix if quote == 'only' else prefix + reference
    expected = prefix if quote == 'only' else prefix + reference.replace(lead, period, 1)
    follow = '今回は説明の仕方まで見てほしかったと聞いて、Emlisには今回の気持ちが伝わりました。'
    calls = []

    async def provider(material):
        calls.append(json.loads(material.writer_material_json))
        return NaturalReply(observed + follow, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))

    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected + follow
    assert run(owner.get(user, parent)) == saved
    writer, = calls
    assert writer['history_followup']['以前に別の記録に書かれた気持ち'] == '悲しかった'
    if quote == 'revoked':
        assert 'code' not in qdb.query('delete from public.emotions where id=$1', [prior])
        after = run(owner.get(user, parent))
        assert after['body_state'] == 'CONTEXT_CHANGED'
        assert after['current_observation'] is None
        assert not any(item['kind'] == 'OBSERVATION' for item in after['timeline'])
        assert len(calls) == 1


@pytest.mark.parametrize('case', [
    'live', 'live_without_history', 'other_subject', 'grounded', 'authored_priority', 'other_scene',
    'live_station_related', 'live_station_unrelated',
])
def test_plus_stated_verification_keeps_the_two_recorded_reactions(
        natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    event = '譜面の順番を並べ直したことを褒められた'
    criterion = '初めて弾く人が次の曲を迷わず見つけられる'
    raw = ('譜面の順番を並べ直したことで褒められたけれど、その嬉しさよりも、初めて弾く人が次の曲を'
           '迷わず見つけられるか確かめたいという気持ちの方が強く残っているのですね。'
           '昨日は「悲しかった」と記録しておりましたが、今日は「嬉しくなかった」という表現に変えて、'
           'その不安が表面化したように感じます。\n\nEmlis は、あなたが他者のために譜面を整えるという行為の'
           '裏側にある、相手の成功への真摯な願いと、それが自分の評価や感情よりも優先されていることを受け取りました。')
    if case == 'other_subject':
        raw = raw.replace('譜面の順番', '材料の置き場所').replace('初めて弾く人が次の曲を迷わず見つけられる',
            '初めて作る人が道具をすぐ手に取れる')
        event = '材料の置き場所を変えたことを褒められた'
        criterion = '初めて作る人が道具をすぐ手に取れる'
    if case in {'live_station_related', 'live_station_unrelated'}:
        event = '駅の案内図の方角の表記を褒められた'
        criterion = '初めて来た人が階段の場所を見つけられる'
        raw = {
            'live_station_related': (
                "褒められたこと自体は嬉しい気持ちも湧いたけれど、本当に大切だったのは「初めて来た人が階段の場所を見つけられるか」という"
                "あなたの思いでしたよね。その「誰かのために」という想いが、結果として褒められたことよりも大きく重かったのを感じます。E"
                "mlis は、あなたが他人の役に立つことを心から願っているその優しさを、この記録から確かに受け取りました。"
            ),
            'live_station_unrelated': (
                "褒められたこと自体は嬉しい気持ちにもなるけれど、あなたが本当に大切にしていたのは、初めて来た人が階段の場所を見つけられ"
                "るか確かめることだったんだね。その「誰かのために」という想いが、褒め言葉よりも先に心に残っているのを感じた。"
            ),
        }[case]
    appraisal = event + 'けれど、嬉しくなかった'
    verification = criterion + 'か確かめたかった'
    memo = f'{appraisal}。{verification}。'
    if case == 'live_without_history':
        raw = (memo + '\n\nEmlis は、その「褒められたけれど嬉しくなかった」という、表面的な称賛と内側にある真の意図の間に'
               '生じた距離を確かに感じ取りました。並べ直した作業自体が評価されたことよりも、あなたが「初めて弾く人が'
               '迷わず見つけられるか」という、誰かのために曲を準備する心遣いが一番の焦点だったことが伝わってきます。'
               '\n\nそのように、自分の行動が他者のためにどう役立つかを最優先に考えているあなたの姿は、とても温かいです。')
    if case == 'authored_priority':
        memo += '褒められたことよりもそちらを優先したかった。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    past_event = '仕事の手順を変えたことを褒められた' if case == 'other_scene' else event
    if case == 'live_station_unrelated':
        insert_past(qdb, user, '友人から桜餅を受け取れた時が一番嬉しかった。')
    elif case != 'live_without_history':
        insert_past(qdb, user, past_event + 'けれど、悲しかった。')
    if case == 'grounded':
        raw = f'{appraisal}んですね。{verification}と聞いて、Emlisには今回の話が伝わりました。'
    calls = []

    async def provider(material):
        calls.append(json.loads(material.writer_material_json))
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    expected = raw
    has_past = case not in {'live_without_history', 'live_station_unrelated'}
    if case in {'live', 'live_without_history', 'other_subject', 'live_station_related', 'live_station_unrelated'}:
        history = '前の記録には「悲しかった」と書かれていましたね。' if has_past else ''
        expected = (f'{appraisal}んですね。{history}'
                    f'\n\n{verification}と聞いて、実際にどうだったか分かる機会があるといいなと、Emlisは思いました。')
    assert len(calls[0]['records']) == (2 if has_past else 1)
    assert saved['current_observation']['text'] == expected, calls[0].get('source_context_version')
    assert run(owner.get(user, parent)) == saved
    assert len(calls) == 1


# Same-current Free / related Plus replies captured from the configured 9B on 2fda5fa.
_INITIAL_VERIFICATION_REAL_REPLIES = {
    'free-current': (
        '自分で描き直した避難経路図を係長に褒められたのに、嬉しくなかった。夜でも出口が分かるか確かめたかったからです。'
        '\n\n'
        'Emlis は、その「褒められたのに嬉しくなかった」という気持ちと、夜でも出口が分かるか確かめたいという、'
        'とても真剣な想いをしっかり受け止めました。褒められたこと自体は事実ですが、その瞬間に湧き上がらなかった喜びの裏には、'
        'もっと確かな安全を求めているあなたの心が働いていたんですね。'
        '\n\n'
        'Emlis も、夜でも出口が分かるか確かめたいというその気持ちの強さや、それだけ真剣に考えていたあなたの姿に、少しだけ安心しました。'
    ),
    'plus-related': (
        '自分で描き直した避難経路図を係長に褒められたという出来事に対して、昨日は「寂しかった」と感じ、今日は「嬉しくなかった」と書かれていますね。'
        '\n\n'
        '褒められたこと自体は同じでも、その時々の気持ちの重なりや変化が、あなたの内面を映し出しているように感じます。'
        '夜でも出口が分かるか確かめたいという、安全への強い願いが、単純な褒め言葉では満たされなかったのかもしれません。'
        'Emlis は、あなたが自分の描いた図に対して、単なる評価ではなく、より確かな安心感や実用性を求めているその真剣な想いを大切に受け止めています。'
    ),
}


@pytest.mark.parametrize('case', ['free-current', 'plus-related', 'plus-current', 'other-topic', 'grounded',
                                 'quoted-motive', 'independent-action', 'different-feeling',
                                 'free-action-named', 'plus-action-linked', 'plus-related-action-named',
                                 'free-action-other-feeling', 'free-action-other-actor', 'free-action-extra-scene'])
def test_initial_verification_receives_the_authored_reason_without_an_inner_motive(
        natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    event = '自分で描き直した避難経路図を係長に褒められた'
    reason = '夜でも出口が分かるか確かめたかった'
    if case == 'other-topic':
        event = '自分で直した振込用紙を同僚に褒められた'
        reason = '初めて使う方も金額を書けるか確認したかった'
    tier = 'free' if case.startswith('free-') else 'plus'
    related = case in {'plus-related', 'plus-related-action-named'}
    reason_in_action = '-action-' in case
    memo = f'{event}のに、嬉しくなかった。嬉しくなかったのは、{reason}からです。'
    raw = _INITIAL_VERIFICATION_REAL_REPLIES['plus-related' if related else 'free-current']
    if case == 'other-topic':
        raw = raw.replace('自分で描き直した避難経路図を係長に褒められた', event).replace(
            '夜でも出口が分かるか確かめたかった', reason)
    elif case == 'grounded':
        raw = f'{event}のに、嬉しくなかったんですね。{reason}ことが伝わりました。'
    elif case == 'quoted-motive':
        raw = f'「{raw}」と誰かが言ったという話を聞きました。'
    elif case == 'different-feeling':
        memo = memo.replace('嬉しくなかったのは、', '寂しかったのは、')
    if reason_in_action:
        memo, action = memo.split('。', 1)
        memo += '。'
        if case == 'plus-action-linked':
            action = action.replace('嬉しくなかったのは、', 'その理由は、')
        elif case in {'free-action-named', 'plus-related-action-named'}:
            action = action.replace('嬉しくなかったのは、', '嬉しくなかった理由は、')
        elif case == 'free-action-other-feeling':
            action = action.replace('嬉しくなかったのは、', '寂しかったのは、')
        elif case == 'free-action-other-actor':
            action = '妹が' + action
        else:
            memo += '別の話ですが、蛍光灯を交換してから外に出ました。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query("update public.emotions set category=array['生活'],"
        "emotions=array['悲しみ'],emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    if case == 'independent-action':
        assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, '窓を閉じた。'])
    elif reason_in_action:
        assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    if related:
        prior = insert_past(qdb, user, f'{event}のに、寂しかった。')
        assert 'code' not in qdb.query("update public.emotions set category=array['生活'],"
            "emotions=array['悲しみ'],emotion_details=$2 where id=$1",
            [prior, json.dumps([dict(type='悲しみ', strength='medium')])])
    calls = []

    def provider(request):
        writer = json.loads(json.loads(request.content)['messages'][-1]['content'])
        calls.append(writer)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    if case == 'different-feeling':
        assert saved['state'] == 'AWAITING_ANSWER' and saved['issued_count'] == 1
        _question_only(saved)
        assert event in saved['pending_question']['text'] and '嬉し' in saved['pending_question']['text']
        assert run(owner.get(user, parent)) == saved and not calls
        saved = run(owner.action(user, saved['thread_id'], action='skip', expected_revision=saved['revision'],
            idempotency_key='different-feeling', question_id=saved['pending_question']['question_id']))
    else:
        assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert run(owner.get(user, parent)) == saved
    writer, = calls
    assert ('history_followup' in writer) == related
    expected = raw if case == 'quoted-motive' else raw.replace('嬉しくなかった。', '嬉しくなかったのですね。')
    if case in {'free-current', 'plus-related', 'plus-current', 'other-topic',
                'free-action-named', 'plus-action-linked', 'plus-related-action-named'}:
        past = '前の記録には「寂しかった」と書いていましたね。今回は' if related else ''
        expected = (f'{past}{event}のに、嬉しくなかったんですね。\n\n'
                    f'{reason}と聞いて、実際にどうだったか分かる機会があるといいなと、Emlisは思いました。')
    elif case == 'different-feeling':
        expected = (f'{event}のに、嬉しくなかったんですね。寂しかった理由についても、'
                    f'「{reason}」と話してくださってありがとうございます。')
    assert saved['current_observation']['text'] == expected
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (None if expected == raw else raw)

@pytest.mark.parametrize('scenario', [
    'related', 'joined-inference', 'past-authored', 'appraisal', 'none', 'unselected', 'selected',
    'authored-priority', 'quoted', 'other-directions', 'negative-check', 'third-party-author', 'grounded-follow', 'named',
])
def test_plus_initial_reason_keeps_authored_reception_without_inferred_priority(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    current = '自分で作った演奏会の案内を先輩に褒められたのに、嬉しくなかった。'
    reason = '初めて来た人にも控室の場所が伝わるか確かめたかった'
    if scenario == 'other-directions':
        current = '作った散策会の案内を担当の方に褒められたのに、嬉しくなかった。'
        reason = '途中から来た人にも集合場所が伝わるか確認したかった'
    elif scenario == 'negative-check':
        reason = '初めて来た人にも控室の場所が伝わらないか確かめたかった'
    elif scenario == 'third-party-author':
        current = '妹が作った案内を先輩に褒められたのに、嬉しくなかった。'
    opening = '先輩に褒められたのに嬉しくなかった、その理由が「初めて来た人にも場所が伝わるか確かめたい」という点だったのですね。'
    if scenario == 'other-directions':
        opening = '担当の方に褒められたのに嬉しくなかった、その理由が「集合場所が参加者に伝わるか確認したい」という点だったのですね。'
    elif scenario == 'negative-check':
        opening = '先輩に褒められたのに嬉しくなかった、その理由が「初めて来た人にも場所が伝わらないか確かめたい」という点だったのですね。'
    exact_opening = opening[:opening.index('「') + 1] + reason + '」という点だったのですね。'
    current_observation = current.removesuffix('。').replace('自分で', 'ご自身で', 1) + 'んですね。'
    current_follow = f'{reason}と聞いて、その案内が届いていたらいいなとEmlisは思いました。'
    display_name = 'まどか' if scenario == 'named' else None
    temporal = '昨日は「悲しかった」と記録しておられ、今日は「嬉しくなかった」と書かれていますね。'
    reception = f'「{reason}」という意図が、Emlis にはとても伝わってきます。'
    related = ('Emlis は、先輩から褒められたという出来事に対して、あなたの気持ちの変化を確かに受け止めました。'
               + temporal + '\n\nその変化の背景にある、あなたが大切にしている' + reception
               + '褒められた結果が、あなたが目指していた「誰にでも分かりやすい案内」という本質的な成功を意味するかどうか、'
               'その点で少し不安や複雑な気持ちを抱えておられたのかもしれません。\n\n'
               'Emlis は、あなたが「褒められたこと」そのものよりも、自分の作った案内が本当に役立っているかという点に'
               '焦点を当てて考えている姿を尊重します。')
    ungrounded_priority = ('Emlis は、自分の作った案内が評価されることよりも、その案内が実際に誰にでも役立つかという'
                           '「届くこと」への期待や、まだ不安が残っている気持ちがより強く働いていたのだと受け取りました。')
    ungrounded_none = ('Emlis は、自分の作った案内が評価されることよりも、その案内が実際に誰にでも役立つかという'
                       '「届くこと」への真摯な思いを、この記録から確かに感じ取れました。')
    user, parent, _, _ = natural_questions(tier='plus', memo=current)
    if scenario in {'related', 'joined-inference', 'past-authored'}:
        prior = insert_past(qdb, user, current.replace('嬉しくなかった', '悲しかった'))
        if scenario == 'past-authored':
            qdb.query('update public.emotions set memo_action=$2 where id=$1',
                      [prior, '当日は、予定を守ることを何よりも優先し、不安も残っていた。'])
        raw, expected = related, temporal + '\n\n' + reception
        if scenario == 'joined-inference':
            raw = related.replace(reception, reception.removesuffix('。') + '、') + '\n\n' + reception
    elif scenario in {'none', 'other-directions'}:
        raw, expected = opening + ungrounded_none, current_observation + current_follow
    elif scenario == 'named':
        raw, expected = ('まどかさん、' + opening + ungrounded_none,
                         'まどかさん、' + current_observation + current_follow)
    elif scenario in {'negative-check', 'third-party-author'}:
        raw, expected = opening + ungrounded_none, exact_opening
    elif scenario == 'grounded-follow':
        raw = expected = current_observation + current_follow
    elif scenario == 'authored-priority':
        reason = '評価されることよりも、案内を見て来た方のために役立つか確かめたかった'
        raw = expected = (f'その理由を「{reason}」と話してくださったんですね。'
                          '褒められることよりも、実際に来た方に役立つかに焦点を当てて考えている姿を尊重します。')
    elif scenario == 'quoted':
        prior = insert_past(qdb, user, current.replace('嬉しくなかった', '悲しかった'))
        qdb.query('update public.emotions set memo_action=$2 where id=$1', [prior,
            '先輩が「その点で少し不安や複雑な気持ちを抱えておられたのかもしれません」と話した。'])
        raw = expected = (exact_opening + '前に聞いた「その点で少し不安や複雑な気持ちを抱えておられたのかもしれません」'
                          'という言葉もここにありますね。')
    else:
        insert_past(qdb, user, '手荷物の札を分ける係を館長に頼まれたのに、嬉しくなかった。')
        raw, expected = opening + ungrounded_priority, current_observation + current_follow
        if scenario == 'selected':
            raw += '当回には不安も選んでいましたね。'
            expected = exact_opening + '当回には不安も選んでいましたね。'
        elif scenario == 'unselected':
            qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1', [parent,
                ['平穏'], json.dumps([dict(type='平穏', strength='medium')])])
    qdb.query('update public.emotions set memo_action=$2 where id=$1',
              [parent, f'その理由は、{reason}からです。'])
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', display_name=display_name)
    owner.kokoro_comparison_source = None
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    assert dto['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)


def test_history_keeps_the_full_kana_verb_even_when_its_fragments_are_polite_endings():
    from cocolon_meaning_experience_engine.natural_reply import (
        _initial_history_scope, SCOPED_INITIAL_HISTORY_VERB_CONTEXT_VERSION,
    )

    material = {'current': {'memo': 'みました。'}, 'past_user_records': [
        {'input_id': 'matching', 'original': {'memo': 'みました。'}, 'answers': []},
    ]}
    assert _initial_history_scope(material, SCOPED_INITIAL_HISTORY_VERB_CONTEXT_VERSION) == (set(), None)


@pytest.mark.parametrize('prior_context', [
    'none', 'appraisal-only', 'standalone-only', 'separate-appraisal', 'related-event', 'related-reason',
    'separate-related-event', 'separate-related-reason', 'quoted-appraisal',
])
def test_plus_initial_history_requires_more_than_a_shared_appraisal(
        natural_questions, qdb, monkeypatch, prior_context):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SCOPED_INITIAL_HISTORY_APPRAISAL_CONTEXT_VERSION,
        SCOPED_INITIAL_HISTORY_STANDALONE_APPRAISAL_CONTEXT_VERSION, SelfHostedNaturalReplySource,
    )

    current = '自分で作った花壇の札を主任に褒められたのに、嬉しくなかった。'
    reason = 'その理由は、初めて来た人にも案内が伝わるか確かめたかったからです。'
    unrelated = '駅前のいすを移す係を部長に頼まれたのに、嬉しくなかった。'
    previous = {
        'related-event': current,
        'standalone-only': '嬉しくなかった。',
        'separate-appraisal': '駅前のいすを運んだ。嬉しくなかった。',
        'separate-related-event': '自分で作った花壇の札を主任に褒められた。嬉しくなかった。',
        'separate-related-reason': '駅前のいすを運んだ。嬉しくなかった。',
        'quoted-appraisal': '駅前で「嬉しくなかった。」という台詞を読んだ。',
    }.get(prior_context, unrelated)
    expected = '初めて来た人にも案内が伝わるか確かめたかったのですね。そこまで聞かせてくださって、ありがとうございます。'
    user, parent, _, _ = natural_questions(tier='plus', memo=current)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, reason])
    past_id = insert_past(qdb, user, previous) if prior_context != 'none' else None
    prior_reason = '初めて来た人にも場所が分かるよう、いすを並べ直した。'
    if prior_context in {'related-reason', 'separate-related-reason'}:
        qdb.query('update public.emotions set memo_action=$2 where id=$1', [past_id, prior_reason])
    calls = []
    omit = prior_context in {'appraisal-only', 'standalone-only', 'separate-appraisal'}
    model_text = expected + '実際に初めて来た人にも伝わりましたか。' if omit else expected

    def provider(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': model_text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    blocked = False
    if omit:
        async def rpc(name, payload, **kwargs):
            nonlocal blocked
            if not blocked and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
                blocked = True
                return httpx.Response(503, json={'code': '57P03'})
            return await qdb.rpc(name, payload, **kwargs)

        monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    dto = run(owner.start(user, parent))
    if omit:
        assert blocked and dto['can_retry']
        dto = run(owner.action(user, dto['thread_id'], action='retry_response',
            expected_revision=dto['revision'], idempotency_key='retain-authored-reception',
            operation_id=dto['operation_id']))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    wire, = calls
    records = json.loads(wire[-1]['content'])['records']
    past = [row for row in records if row['scope'] == 'PAST_RECORD']
    assert len(past) == (0 if omit or prior_context == 'none' else 1)
    assert current in wire[-1]['content'] and reason in wire[-1]['content']
    if prior_context in {'related-reason', 'separate-related-reason'}:
        assert previous in wire[-1]['content'] and prior_reason in wire[-1]['content']
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    appraisal_scoped = receipt['writer_context_version'] == SCOPED_INITIAL_HISTORY_APPRAISAL_CONTEXT_VERSION
    assert appraisal_scoped is (prior_context == 'appraisal-only')
    standalone_scoped = receipt['writer_context_version'] == SCOPED_INITIAL_HISTORY_STANDALONE_APPRAISAL_CONTEXT_VERSION
    assert standalone_scoped is (prior_context in {'standalone-only', 'separate-appraisal'})
    assert receipt['writer_messages_sha256'] == sha256(
        json.dumps(wire, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert run(owner.get(user, parent))['current_observation']['text'] == expected
    assert len(calls) == 1


@pytest.mark.parametrize('prior_kind', ['different-event', 'appraisal-alone', 'same-event', 'reason-topic'])
def test_plus_history_separates_shared_appraisal_from_authored_memo_reason(
        natural_questions, qdb, monkeypatch, prior_kind):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    event = '自分で描き直した避難経路図を係長に褒められた'
    reason = '夜でも出口が分かるか確かめたかった'
    memo = f'{event}のに、嬉しくなかった。嬉しくなかったのは、{reason}からです。'
    unrelated = '体育館で靴箱の片付けを同僚に手伝ってもらった'
    previous, previous_action = {
        'different-event': (f'{unrelated}のに、嬉しくなかった。', ''),
        'appraisal-alone': (f'{unrelated}。嬉しくなかった。', ''),
        'same-event': (f'{event}のに、寂しかった。', ''),
        'reason-topic': (f'{unrelated}のに、嬉しくなかった。', '夜でも出口が分かるよう掲示を直しました。'),
    }[prior_kind]
    omit = prior_kind in {'different-event', 'appraisal-alone'}
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    past_id = insert_past(qdb, user, previous)
    if previous_action:
        qdb.query('update public.emotions set memo_action=$2 where id=$1', [past_id, previous_action])
    captured = []
    text = f'{reason}と聞いて、実際にどうだったか分かるといいなとEmlisは思いました。'

    def provider(request):
        captured.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    blocked = False
    if omit:
        async def rpc(name, payload, **kwargs):
            nonlocal blocked
            if not blocked and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
                blocked = True
                return httpx.Response(503, json={'code': '57P03'})
            return await qdb.rpc(name, payload, **kwargs)

        monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    result = run(owner.start(user, parent))
    if omit:
        assert blocked and result['can_retry']
        result = run(owner.action(user, result['thread_id'], action='retry_response',
            expected_revision=result['revision'], idempotency_key='retain-memo-reason-scope',
            operation_id=result['operation_id']))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    messages, = captured
    writer = json.loads(messages[-1]['content'])
    assert memo in messages[-1]['content']
    assert [row['scope'] for row in writer['records']] == (
        ['CURRENT_INPUT'] if omit else ['CURRENT_INPUT', 'PAST_RECORD'])
    if prior_kind == 'same-event':
        assert writer['history_followup']['以前に別の記録に書かれた気持ち'] == '寂しかった'
    if omit:
        assert writer['source_context_version'] == "scoped_initial_history_appraisal.v3"
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [item['payload'] for item in snapshot['events']
                if item['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['writer_messages_sha256'] == sha256(
        json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    assert result['current_observation']['text'] == text


@pytest.mark.parametrize('history_kind', [
    'none', 'related', 'related-reinterpretation', 'related-merged-occasion',
    'related-merged-memo-reason', 'related-merged-action-reason',
    'related-clock-same-occasion', 'related-saved-legacy', 'unrelated', 'unrelated-causal-inflection', 'other-owner',
])
def test_plus_initial_history_focus_changes_ordinary_saved_followup(
        natural_questions, qdb, monkeypatch, history_kind):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION, SelfHostedNaturalReplySource,
    )

    merged_occasion = history_kind.startswith('related-merged-')
    event = '自分で作った花壇の札を主任に褒められた' if merged_occasion else '自分で作った見取り図を主任に褒められた'
    reason = ('初めて来た人にも案内が伝わるか確かめたかった' if merged_occasion
              else '説明の仕方まで見てほしかった')
    if history_kind == 'related-clock-same-occasion':
        event = '自分で直した時計を友人に褒められた'
        reason = '翌朝も時計が止まらないか確かめたかった'
    if history_kind == 'unrelated-causal-inflection':
        event = '竹の籠の編み目を講師に褒められた'
        reason = '持ち手を自分で直せるか先に確かめたかった'
    memo = event + 'のに、嬉しくなかった。'
    action = f'その理由は、{reason}からです。'
    if history_kind in {'related-merged-memo-reason', 'unrelated-causal-inflection'}:
        memo += f'嬉しくなかったのは、{reason}からです。'
        action = ''
    elif history_kind == 'related-merged-action-reason':
        action = f'嬉しくなかったのは、{reason}からです。'
    earlier_feeling = '寂しかった' if merged_occasion else '悲しかった'
    earlier = f'{event}のに、{earlier_feeling}。'
    unrelated = '空が晴れたので洗濯物を外に干した。'
    current_only = '説明の仕方まで見てほしかったのですね。そこまで聞けて、Emlisには今回の言葉が伝わりました。'
    if history_kind == 'unrelated-causal-inflection':
        unrelated = '商店街の福引きが終わっていて、寂しかった。'
        current_only = '持ち手を自分で直せるか、先に確かめたかったんですね。その思いをEmlisも聞いています。'
    with_prior = ('前は見取り図を褒められても悲しかったと話していましたね。今回は嬉しくなかったことと、'
                  '説明の仕方まで見てほしかったという思いを、Emlisはその違いも含めて聞いています。')
    reinterpreted = (
        '主任から自分で作った見取り図を褒められたという出来事について、Emlis はあなたが'
        '「悲しかった」と「嬉しくなかった」という、一見すると矛盾するように見える二つの感情を、'
        '同じ出来事に対して異なる時点や視点で捉え直したことに触れたいと思います。\n\n'
        '昨日の記録では、その出来事に対して「悲しかった」と平穏な感情の隣に記していましたが、'
        '今日はその同じ出来事に対して「褒められたのに嬉しくなかった」という、期待していた'
        '「説明の仕方まで見てほしかった」という部分への落胆や、評価の質に対する複雑な心境として捉え直されています。\n\n'
        'Emlis は、あなたが単に結果（褒められたこと）に対して感情を揺さぶられたのではなく、'
        'その評価があなたの内なる基準（説明まで見てほしいという欲求）を満たし得たかどうかという点で、'
        'その出来事の重みを測り直しているのだと感じます。昨日の「悲しみ」と今日の「嬉しくない」という感情は、'
        '同じ出来事に対するあなたの内なる対話の過程として、自然に受け止められます。')
    merged = (
        '主任から自分で作った花壇の札を褒められたという出来事ですが、その時あなたは「寂しかった」と感じ、'
        'そして今日「嬉しくなかった」と書かれていますね。\n\n'
        'その裏には、単なる褒め言葉への反応というより、「初めて来た人にも案内が伝わるか確かめたかった」という、'
        '自分自身の作ったものが本当に役立っているかという強い思いがあったように感じます。'
        '褒められたことで一時的な安心や喜びよりも、その札が本当に必要な役割を果たしているかという不安や、'
        'まだ十分ではないという感覚が先立っていたのかもしれません。\n\n'
        'Emlis には、あなたが花壇の札を作ることに込めた「誰かのために」という気持ちは、'
        '主任の褒め言葉よりもずっと重く、そして誠実なものだったように見えます。')
    clock = (
        '自分で直した時計を友人に褒められたという出来事に対して、'
        '昨日は「悲しかった」と、今日は「嬉しくなかった」と、その受け止め方が少し変わっているのですね。\n\n'
        '昨日の「悲しみ」は、自分の手作業に対する期待や、何か別の理由が絡んでいたのかもしれません。'
        'でも、今日は「褒められたのに嬉しくなかった」という理由が、'
        '翌朝に時計が止まらないか確かめたいという、実用的な不安から来ていたことが分かります。\n\n'
        '同じ出来事でも、昨日は感情に焦点が当たり、今日は「時計が動くか」という事実への確認欲求が'
        '前面に出ていたように感じます。Emlis としては、その時計が本当に動いているかどうかを確認したいという、'
        'あなたの慎重な気持ちや、結果を確かめたいという強い関心を感じ取っています。')
    repaired = (f'前の記録では「{earlier_feeling}」と聞かせてくださいましたね。今回は「嬉しくなかった」と書いて、'
                f'その理由も「{reason}」と伝えてくださいました。'
                'その言葉をEmlisは大切に受け止めています。')
    if merged_occasion or history_kind == 'related-clock-same-occasion':
        repaired = (f'前の記録には「{earlier_feeling}」と書いていましたね。'
                    f'今回は{event}のに、嬉しくなかったんですね。\n\n'
                    f'{reason}と聞いて、実際にどうだったか分かる機会があるといいなと、Emlisは思いました。')
    related = history_kind.startswith('related')
    unsafe = {'related-reinterpretation': reinterpreted, 'related-saved-legacy': reinterpreted,
              'related-merged-occasion': merged, 'related-merged-memo-reason': merged,
              'related-merged-action-reason': merged, 'related-clock-same-occasion': clock}.get(history_kind)
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    past_id = None
    if related:
        past_id = insert_past(qdb, user, earlier)
        insert_past(qdb, user, '別の部屋で見取り図を貼り直した。')
    elif history_kind in {'unrelated', 'unrelated-causal-inflection'}:
        insert_past(qdb, user, unrelated)
    elif history_kind == 'other-owner':
        different_owner, _, _, _ = natural_questions(tier='plus', memo=unrelated)
        insert_past(qdb, different_owner, earlier)
    calls = []

    def provider(request):
        wire = json.loads(request.content)['messages']
        calls.append(wire)
        has_focus = 'history_followup' in json.loads(wire[-1]['content'])
        text = (unsafe or with_prior) if has_focus else current_only
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    with monkeypatch.context() as previous_version:
        if history_kind == 'related-saved-legacy':
            previous_version.setattr(
                'cocolon_meaning_experience_engine.natural_reply.preserve_distinct_initial_history_occasions',
                lambda reply, request: reply)
        stored = run(owner.start(user, parent))
    assert stored['state'] == 'COMPLETED' and stored['issued_count'] == 0
    assert len(calls) == 1
    writer = json.loads(calls[0][-1]['content'])
    assert memo in calls[0][-1]['content'] and action in calls[0][-1]['content']
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['writer_messages_sha256'] == sha256(
        json.dumps(calls[0], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    if related:
        assert writer['history_followup'] == {
            '双方に書かれた出来事': event, '今回書かれた気持ち': '嬉しくなかった',
            '以前に別の記録に書かれた気持ち': earlier_feeling,
        }
        assert earlier in calls[0][-1]['content'] and '別の部屋' not in calls[0][-1]['content']
        assert '今その人にかける言葉につなげてください' in calls[0][0]['content']
        assert receipt['writer_context_version'] == SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION
        assert past_id in {guard[0] for guard in snapshot['thread']['data']['context_guards']}
    else:
        assert 'history_followup' not in writer
        assert earlier not in calls[0][-1]['content'] and unrelated not in calls[0][-1]['content']
    expected = {'related-reinterpretation': repaired, 'related-merged-occasion': repaired,
                'related-merged-memo-reason': repaired, 'related-merged-action-reason': repaired,
                'related-clock-same-occasion': repaired, 'related-saved-legacy': reinterpreted,
                'related': with_prior}.get(history_kind, current_only)
    assert receipt.get('provider_reply_text') == (unsafe if unsafe and unsafe != expected else None)
    assert receipt['reply']['text'] == expected
    assert stored['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == stored['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize('unbound', [
    '寂しかったのは、来場者に届いたか確かめたかったからです。',
    '帰りに、案内札が残っているか確かめました。',
    '友人は「嬉しくなかったのは、案内が届いたか確かめたかったからです」と話した。',
])
def test_history_reason_requires_the_current_writers_explicit_link(unbound):
    from cocolon_meaning_experience_engine.natural_reply import _history_authored_reason

    event = '案内札を褒められた'
    memo = f'{event}のに、嬉しくなかった。'
    for original in ({'memo': memo, 'memo_action': unbound}, {'memo': memo + unbound}):
        assert _history_authored_reason(original, event, '嬉しくなかった') is None


@pytest.mark.parametrize(('authored', 'older'), [
    (None, False), (None, True), ('expectation', False), ('feeling', True),
])
def test_plus_initial_replay_preserves_own_appraisal_without_inventing_mixed_feelings(
        natural_questions, qdb, monkeypatch, authored, older):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    memo = '自分で作った見取り図を主任に褒められたのに、嬉しくなかった。'
    actions = {
        None: 'その理由は、説明の仕方まで見てほしかったからです。',
        'expectation': 'その理由は、嬉しいはずだと思っていて、説明の仕方まで見てほしかったからです。',
        'feeling': 'その理由は、説明の仕方まで見てほしかったのに、寂しさと焦りが残ったからです。',
    }
    raw = (
        '主任から褒められたのに、嬉しくなかったという気持ち、Emlis は確かに受け取りました。\n\n'
        '自分で作った見取り図の完成を認められた瞬間なのに、その理由が「説明の仕方まで見てほしかった」'
        'という期待の裏返しだったのですね。結果が認められたこと自体は嬉しいはずなのに、'
        'それだけでは満たされない、もっと自分の考えや伝え方を深く理解してほしいという、'
        '少し寂しいような、あるいは焦りのような不安が混ざっているように感じます。\n\n'
        '仕事という場での出来事ですが、自分の努力が形になったことを評価されたのに、'
        'なぜか心が軽くなれなかったその重み、Emlis もよく分かります。')
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, actions[authored]])
    former = ['実習で説明の仕方を習った。', '別の仕事で主任に予定を出した。', '紙飛行機を作った。']
    if older:
        for days, text in enumerate(former, 1):
            insert_past(qdb, user, text, days=days)
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    stored = run(owner.start(user, parent))
    expected = ('「嬉しくなかった」と話し、その理由を「説明の仕方まで見てほしかった」と伝えてくださったのですね。'
                'その言葉をEmlisは大切に受け止めています。') if authored is None else raw
    assert stored['state'] == 'COMPLETED' and stored['issued_count'] == 0
    assert stored['current_observation']['text'] == expected
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if authored is None else None)
    assert run(owner.get(user, parent))['current_observation'] == stored['current_observation']
    assert len(calls) == 1 and len(json.loads(calls[0][-1]['content'])['records']) == (4 if older else 1)
    if older:
        assert all(text in calls[0][-1]['content'] for text in former)


@pytest.mark.parametrize('source', ['selection', 'authored', 'quoted', 'written-link', 'different-actor'])
def test_plus_keeps_the_written_choice_and_action_without_inventing_a_link(
        natural_questions, qdb, monkeypatch, source):
    from cocolon_meaning_experience_engine import natural_reply

    current = '裁縫箱の取っ手を布にしました。'
    old = '前回は裁縫箱の取っ手を革にしました。'
    irrelevant = '朝食はスープにしました。'
    action = '端切れを二枚に重ねた。'
    raw = ('裁縫箱の取っ手を、前回使った革ではなく、今回は端切れを重ねて布にしましたね。'
           'その小さな工夫を自分で成し遂げたこと、弱々しいけれど確かに感じる喜びを Emlis は受け取っています。')
    expected = raw
    if source == 'selection':
        expected = ('裁縫箱の取っ手を、前回使った革ではなく、今回は布にしましたね。'
                    '端切れを二枚に重ねたんですね。今回の喜びも、Emlisには伝わりました。')
    elif source == 'authored':
        current += '弱々しいけれど確かに感じる喜びだった。'
    elif source == 'quoted':
        raw = raw.replace('弱々しいけれど確かに感じる喜び', '「弱々しいけれど確かに感じる喜び」')
        expected = raw
    else:
        if source == 'written-link':
            current = '裁縫箱の取っ手は、端切れを二枚に重ねて布にしました。'
        else:
            action = '同僚が端切れを二枚に重ねた。'
        expected = raw.replace('弱々しいけれど確かに感じる', '')
    user, parent, _, _ = natural_questions(tier='plus', memo=current)
    qdb.query("update public.emotions set memo_action=$2,emotions=array['喜び'],emotion_details=$3 where id=$1",
              [parent, action, json.dumps([dict(type='喜び', strength='weak')])])
    insert_past(qdb, user, old, days=2)
    insert_past(qdb, user, irrelevant)
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': natural_reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source_model = natural_reply.SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=natural_reply.QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source_model, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == saved['current_observation']
    wire, = calls
    assert old in wire[-1]['content'] and irrelevant not in wire[-1]['content']
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)


_CHORUS_FREE_THOUGHT = '昨日は合唱の助っ人に声をかけてもらえてうれしかった。今朝は、声が出るか少し不安だった。'
_CHORUS_FREE_ACTION = '夜は衣装をハンガーに掛けた。'
_CHORUS_FREE_BODY = (
    '昨日、合唱の助っ人に声をかけてもらえてうれしかったんですね。その嬉しい気持ち、Emlis も分かります。'
    'でも今朝は、その声をちゃんと出せるか少し不安だったのですね。\n\n'
    '夜は衣装をハンガーに掛けて、次の準備も進めていたようです。'
    '不安な気持ちを抱えつつも、着実に動き出しているその姿、Emlis は応援しています。')
_CHORUS_FREE_CURRENT = _CHORUS_FREE_BODY.partition('\n\n')[0]


@pytest.mark.parametrize('variant', ['captured', 'authored-evening', 'authored-preparation', 'quoted', 'different-actor'])
def test_free_preserves_morning_anxiety_and_the_separate_night_action(
        natural_questions, qdb, monkeypatch, variant):
    from cocolon_meaning_experience_engine import natural_reply

    memo = _CHORUS_FREE_THOUGHT
    action = _CHORUS_FREE_ACTION
    raw = _CHORUS_FREE_BODY
    if variant == 'authored-evening':
        memo += '夜も不安が残っていた。'
    elif variant == 'authored-preparation':
        action += '合唱の次の準備も進めた。'
    elif variant == 'quoted':
        prefix, _, tail = raw.partition('\n\n')
        raw = f'{prefix}\n\n「{tail}」'
    elif variant == 'different-actor':
        action = '夜は姉が衣装をハンガーに掛けた。'
    user, parent, _, _ = natural_questions(tier='free', memo=memo)
    qdb.query("update public.emotions set memo_action=$2, emotions=array['不安'], emotion_details=$3 where id=$1",
              [parent, action, json.dumps([dict(type='不安', strength='weak')])])
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': natural_reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = natural_reply.SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=natural_reply.QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    saved = run(owner.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo
    assert saved['original']['memo_action'] == action
    receipt, = [event['payload'] for event in saved['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    expected = _CHORUS_FREE_CURRENT + '\n\n夜は衣装をハンガーに掛けたんですね。' if variant == 'captured' else raw
    assert dto['current_observation']['text'] == expected
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if raw != expected else None)
    assert run(owner.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1

def test_only_terminal_thought_reporting_does_not_link_initial_history():
    from cocolon_meaning_experience_engine.natural_reply import (
        _initial_history_scope, SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION,
        SCOPED_INITIAL_HISTORY_VERB_CONTEXT_VERSION,
    )

    material = {'current': {'memo': '山の地図を作ろうと思いました。'}, 'past_user_records': [
        {'input_id': 'common-ending', 'original': {'memo': '赤い花なら良いと思いました。'}, 'answers': []},
        {'input_id': 'retained', 'original': {'memo': '山の地図を見て歩きました。'}, 'answers': []},
        {'input_id': 'interior', 'original': {'memo': '姉がそうだと思いましたかと聞いた。'}, 'answers': []},
    ]}
    assert _initial_history_scope(material, SCOPED_INITIAL_HISTORY_VERB_CONTEXT_VERSION) == (set(), None)
    assert _initial_history_scope(material, SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION) == (
        {'common-ending'}, SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION)


@pytest.mark.parametrize(('memo', 'action', 'enabled', 'expected_question'), [
    ('本当にしんどかった。', '', True, 'お仕事でどんなことがしんどかったですか？'),
    ('嬉しかったです。', '', True, 'お仕事でどんなことが嬉しかったですか？'),
    ('仕事が終わらなくてつらかった。', '', True, None),
    ('つらかったんです', '会議で発表した。', True, None),
    ('「つらかった」と友人が言いました。', '', True, None),
    ('つらかったんです', '', False, None),
])
def test_feeling_question_requires_unexplained_self_state_and_enabled_setting(
        natural_questions, qdb, memo, action, enabled, expected_question):
    user, parent, service, _ = natural_questions(memo=memo, enabled=enabled)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    dto = run(service.start(user, parent))
    assert (dto['pending_question'] or {}).get('text') == expected_question


@pytest.mark.parametrize(('tier', 'mode', 'uses_context', 'old_preference', 'limit'), [
    ('free', 'paid', False, True, 0),
    ('free', 'true', True, True, 0),
    ('free', 'paid', False, False, 0),
    ('plus', 'paid', True, True, 1),
    ('plus', None, False, True, 1),
    ('plus', 'paid', True, False, 1),
    ('premium', 'paid', True, True, 3),
    ('premium', 'paid', True, False, 3),
])
def test_application_feeling_question_respects_plan_and_ignores_old_preference(
        natural_questions, qdb, monkeypatch, tier, mode, uses_context, old_preference, limit):
    user, parent, service, calls = natural_questions(tier=tier, memo='つらかったんです')
    assert 'code' not in qdb.query('update public.emotions set receive_emlis_questions=$2 where id=$1',
        [parent, old_preference])
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, mode)
    dto = run(owner.start(user, parent))
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['thread']['data']['started_tier'] == tier
    assert snapshot['thread']['data'].get('natural_context_update_enabled') is (True if uses_context else None)
    assert dto['started_question_limit'] == dto['question_limit'] == limit
    assert dto['issued_count'] == bool(limit)
    assert (dto['pending_question'] or {}).get('text') == ('お仕事でどんなことがつらかったですか？' if limit else None)
    assert dto['state'] == ('AWAITING_ANSWER' if limit else 'COMPLETED')
    if limit:
        _question_only(dto)
        assert snapshot['thread']['data']['question_first']
        assert run(owner.get(user, parent)) == dto and not calls
        assert not any(row['payload'].get('stage') in ('NATURAL_REPLY_CALL_STARTED', 'NATURAL_REPLY_RECEIVED')
                       for row in snapshot['events'])
        dto = run(owner.action(user, dto['thread_id'], action='skip',
            question_id=dto['pending_question']['question_id'], expected_revision=dto['revision'],
            idempotency_key='finish-after-question'))
        snapshot = run(owner.store.read(user, input_id=parent))
    assert dto['current_observation']['text'] == FINAL
    assert run(owner.get(user, parent))['pending_question'] == dto['pending_question']
    receipt, = [event for event in snapshot['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['payload'].get('writer_context_version') == (SOURCE_CONTEXT_VERSION if uses_context else None)
    assert len(calls) == 1


@pytest.mark.parametrize(('tier', 'limit'), [('plus', 1), ('premium', 3)])
def test_application_issues_only_the_plan_rounds(natural_questions, monkeypatch, tier, limit):
    user, parent, service, calls = natural_questions(tier=tier, memo=THREE)
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    dto = run(owner.start(user, parent))
    questions = []
    for round_index, text in enumerate(('その時は重かった。', 'その時は怖かった。', 'その時は苦しかった。')[:limit], 1):
        _question_only(dto)
        assert not calls
        assert run(owner.get(user, parent))['pending_question'] == dto['pending_question']
        questions.append(dto['pending_question']['question_id'])
        dto = run(answer(owner, user, dto, text, f'answer-{round_index}'))
        assert dto['issued_count'] == round_index
        if round_index < limit:
            assert dto['can_continue'] and dto['pending_question'] is None
            assert dto['state'] == 'AWAITING_CONTINUE' and dto['current_observation'] is None
            assert not calls
            assert not any(row['kind'] == 'OBSERVATION' for row in dto['timeline'])
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'continue-{round_index}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto['pending_question'] is None
    assert len(questions) == len(set(questions)) == limit
    assert [row['question_id'] for row in dto['timeline'] if row['kind'] == 'ANSWER'] == questions
    assert run(owner.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1
    assert [item['text'] for item in calls[0]['current_answers']] == [
        'その時は重かった。', 'その時は怖かった。', 'その時は苦しかった。'][:limit]
    assert [row['event_id'] for row in dto['timeline'] if row['kind'] == 'OBSERVATION'] == [
        dto['current_observation']['event_id']]


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_application_question_can_be_skipped_without_saving_an_answer(natural_questions, monkeypatch, tier):
    user, parent, service, calls = natural_questions(tier=tier, memo=THREE)
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    dto = run(owner.start(user, parent))
    _question_only(dto)
    assert not calls
    skipped = run(owner.action(user, dto['thread_id'], action='skip',
        expected_revision=dto['revision'], idempotency_key='skip-first',
        question_id=dto['pending_question']['question_id']))
    assert skipped['state'] == 'COMPLETED' and not skipped['answer_saved']
    assert skipped['pending_question'] is None and not skipped['can_continue']
    assert skipped['current_observation']['text'] == FINAL
    assert calls[-1]['current_answers'] == [] and calls[-1]['past_user_records'] == []
    assert run(owner.get(user, parent))['current_observation'] == skipped['current_observation']
    assert len(calls) == 1


def test_application_preserves_an_already_issued_legacy_free_question(natural_questions, monkeypatch):
    user, parent, old_owner, calls = natural_questions()
    issued = run(old_owner.start(user, parent))
    owner = _active_application_owner(monkeypatch, old_owner.natural_reply_source, 'paid')
    read = run(owner.get(user, parent))
    assert read['question_limit'] == 0 and read['pending_question'] == issued['pending_question']
    done = run(answer(owner, user, read, 'その時は重かった。'))
    assert done['state'] == 'COMPLETED' and done['issued_count'] == 1 and done['answer_saved']
    assert done['pending_question'] is None and not done['can_continue'] and len(calls) == 2


def test_application_rechecks_plan_before_issuing_a_continuation(natural_questions, qdb, monkeypatch):
    user, parent, service, calls = natural_questions(tier='premium', memo=THREE)
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    first = run(owner.start(user, parent))
    answered = run(answer(owner, user, first, 'その時は重かった。'))
    assert answered['can_continue']
    assert 'code' not in qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    read = run(owner.get(user, parent))
    assert read['question_limit'] == 1 and read['issued_count'] == 1 and not read['can_continue']
    with pytest.raises(ThreadStoreError, match='continue_not_available'):
        run(owner.action(user, read['thread_id'], action='continue',
            expected_revision=read['revision'], idempotency_key='continue-after-downgrade'))
    assert run(owner.get(user, parent))['issued_count'] == 1 and not calls


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
def test_each_plan_reuses_three_rounds_and_explicit_continue_without_extra_generation(natural_questions, tier):
    user, parent, service, calls = natural_questions(tier=tier, memo=THREE)
    dto = run(service.start(user, parent))
    assert dto['question_limit'] == 3
    questions = []
    for index, text in enumerate(('その時は重かった。', 'その時は怖かった。', 'その時は苦しかった。'), 1):
        assert dto['state'] == 'AWAITING_ANSWER', dto
        questions.append(dto['pending_question']['question_id'])
        dto = run(answer(service, user, dto, text, f'answer-{index}'))
        assert len(calls) == index + 1
        assert dto['answer_saved'] and dto['meaning_updated']
        assert text[4:-1] in dto['current_observation']['text']
        assert dto['issued_count'] == index
        if index < 3:
            assert dto['state'] == 'AWAITING_CONTINUE' and dto['can_continue'], dto
            dto = run(service.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'continue-{index}'))
            assert len(calls) == index + 1
        else:
            assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert len(set(questions)) == 3
    saved = run(service.store.read(user, input_id=parent))
    assert len([e for e in saved['events'] if e['kind'] == 'MEANING_UPDATE']) == 3
    assert len([e for e in saved['events'] if e['kind'] == 'QUESTION']) == 3
    assert len([e for e in saved['events'] if e['kind'] == 'ANSWER']) == 3
    assert saved['original']['memo'] == THREE
    assert run(service.get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 4


def test_off_setting_is_persisted_and_ordinary_no_question_still_uses_final(natural_questions):
    user, parent, service, calls = natural_questions(enabled=False)
    dto = run(service.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['pending_question'] is None
    assert dto['current_observation']['text'] == FINAL
    assert 'response_purpose' not in calls[0]
    saved = run(service.store.read(user, input_id=parent))
    assert saved['thread']['data']['natural_questions_enabled'] is False
    assert not any(e['kind'] in {'QUESTION', 'MEANING_UPDATE'} for e in saved['events'])
    assert run(EmlisThreadService(runtime_profile=Q3_PROFILE).get(user, parent))['current_observation'] == dto['current_observation']
    assert len(calls) == 1


def test_ordinary_source_needs_no_finite_checkpoint_or_question(natural_questions):
    user, parent, service, calls = natural_questions(memo='会議の資料を読み直した。終わって少し安心した。')
    dto = run(service.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['pending_question'] is None
    assert 'response_purpose' not in calls[0]
    saved = run(service.store.read(user, input_id=parent))
    assert saved['thread']['current_meaning_event_id'] is None
    assert not any(e['kind'] in {'QUESTION', 'MEANING_UPDATE'} for e in saved['events'])


def test_already_written_personal_explanation_is_not_asked_again(natural_questions):
    memo = ONE + '期待されているように感じて、重かった。'
    user, parent, service, calls = natural_questions(memo=memo)
    dto = run(service.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['pending_question'] is None
    assert calls[0]['current']['memo'] == memo
    assert 'response_purpose' not in calls[0] and len(calls) == 1


@pytest.mark.parametrize(('action', 'issued'), [
    ('その理由は、去年まで一緒に回った祖父が今年は来られないと気づいたからです。', 0),
    ('そう感じたのは、一緒に回っていた友だちが引っ越したためです。', 0),
    ('その理由は、一緒に回っていた叔父が来られないからです。帰りに定規を買いました。', 0),
    ('そう感じたのは、一緒に回っていた叔父が来られないからです。帰りに定規を買いました。', 0),
    ('その理由は、叔父が来られないからです。これは私ではなく妹の理由です。', 1),
    ('その理由は、叔父が来られないからです。ただ、その理由は私には当てはまりません。', 1),
    ('帰りに定規を買いました。その理由は、家にある定規が割れたからです。', 1),
    ('寂しかったのは、いつも一緒に回った祖父が今年は来られないからです。', 0),
    ('寂しかったのは、いつも一緒に回った祖父が今年は来られないから。', 0),
    ('寂しかった理由は、いつも一緒に回った祖父が今年は来られないからでした。', 0),
    ('寂しかったのは、いつも一緒に回った祖父が今年は来られないため。', 0),
    ('寂しかったのは、いつも一緒に回った祖父が今年は来られないからです。帰りに切手を買いました。', 0),
    ('寂しかったのは、祖父が来られないからです。妹は新しい自転車が届いて嬉しそうでした。', 0),
    ('寂しかったのは、祖父が来られないからです。これは妹の理由でもあります。', 0),
    ('寂しかったのは、祖父が来られないからです。これは妹の理由で、私も同じ理由でした。', 0),
    ('寂しかったのは、祖父が来られないからです。これは私ではなく妹の理由です。', 1),
    ('寂しかったのは、祖父が来られないからです。これは妹が自分の寂しさについて話した理由です。', 1),
    ('寂しかったのは、祖父が来られないからです。これは妹の理由で、私の理由はまだ分かりません。', 1),
    ('寂しかったのは、祖父が来られないからです。ただ、その理由は私には当てはまりません。', 1),
    ('さびしかったのは、一緒に回っていた友だちが引っ越したためです。', 0),
    ('寂しかった理由は、いつも一緒に回った祖父が今年は来られないからです。', 0),
    ('さびしかった理由は、一緒に回っていた友だちが引っ越したためです。', 0),
    ('嬉しかった理由は、一緒に回っていた友だちとまた会えたからです。', 1),
    ('妹が寂しかった理由は、いつも一緒に回った祖父が今年は来られないからです。', 1),
    ('寂しくなかったのは、いつも一緒に回った祖父が来るからです。', 1),
    ('悲しかったのは、一緒に回っていた友だちが引っ越したためです。', 1),
    ('妹が寂しかったのは、いつも一緒に回った祖父が来られないからです。', 1),
    ('昨日寂しかったのは、祖父が来られなかったからです。', 1),
    ('昨日寂しかったのは、祖父が来られなかったから。帰りに切手を買いました。', 1),
    ('「寂しかったのは、祖父が来られないからです」と妹が答えました。', 1),
    ('妹がこう答えました。「寂しかったのは、祖父が来られないから。帰りに切手を買いました。」', 1),
    ('寂しかったのは、祖父が来られないから。という妹の言葉を思い出しました。', 1),
    ('合唱の練習に行きました。その理由は、週末に本番があるから。', 1),
    ('一緒に回っていた友だちが引っ越しました。', 1),
    ('別の話ですが、私が合唱を休むことにしたのは、のどが痛かったためです。', 1),
])
def test_plus_question_respects_explicit_reason_in_action_field(
        natural_questions, qdb, monkeypatch, action, issued):
    memo = '地区の清掃に誘われたのに、寂しかった。'
    user, parent, service, calls = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _active_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    started = run(owner.start(user, parent))

    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert started['issued_count'] == issued
    if issued:
        _question_only(started)
        assert not calls
    else:
        assert calls[0]['current']['memo'] == memo and calls[0]['current']['memo_action'] == action
        assert calls[0].get('response_purpose') is None
    reread = run(owner.get(user, parent))
    assert reread['pending_question'] == started['pending_question']
    assert reread['current_observation'] == started['current_observation']
    assert len(calls) == 1 - issued


@pytest.mark.parametrize(('prior', 'eligible', 'legacy'), [
    pytest.param('昼食はカレーにしました。', False, False, id='only-decision-ending'),
    pytest.param('前回の刺繍のボタンは赤にしました。', True, False, id='related-choice'),
    pytest.param('家族から「昼食はカレーにしましたか」と聞きました。', True, False, id='interior-question'),
    pytest.param('昼食はカレーにしました。', True, True, id='legacy-receipt'),
])
def test_paid_initial_history_does_not_use_only_the_common_decision_ending(
        natural_questions, qdb, monkeypatch, prior, eligible, legacy):
    from cocolon_meaning_experience_engine import natural_reply

    memo = '刺繍のボタンを青にしました。'
    current_reply = '刺繍のボタンを青に決めたのですね。知らせてくださって、ありがとうございます。'
    history_reply = current_reply + '前の記録にも、選んだことが書かれていましたね。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    past_id = insert_past(qdb, user, prior)
    requests = []

    def provider(request):
        wire = json.loads(request.content)['messages']
        requests.append(wire)
        writer = json.loads(wire[-1]['content'])
        candidate = history_reply if any(row['scope'] == 'PAST_RECORD' for row in writer['records']) else current_reply
        return httpx.Response(200, json={'model': natural_reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': candidate}},
        ]})

    source = natural_reply.SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=natural_reply.QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    held = False

    async def rpc(name, payload, **kwargs):
        nonlocal held
        if not held and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            held = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    with monkeypatch.context() as prior_version:
        if legacy:
            original_scope = natural_reply._initial_history_scope

            def previous_initial_history_scope(material, requested):
                if requested in {natural_reply.SCOPED_INITIAL_HISTORY_DECISION_CONTEXT_VERSION,
                                 natural_reply.SCOPED_INITIAL_HISTORY_CAUSAL_CONTEXT_VERSION}:
                    requested = natural_reply.SCOPED_INITIAL_HISTORY_REPEAT_CONTEXT_VERSION
                return original_scope(material, requested)

            prior_version.setattr(natural_reply, '_initial_history_scope', previous_initial_history_scope)
        pending = run(owner.start(user, parent))
    assert held and pending['can_retry']
    snapshot = run(owner.store.read(user, input_id=parent))
    assert [guard[0] for guard in snapshot['thread']['data']['context_guards']] == [past_id]
    wire, = requests
    writer = json.loads(wire[-1]['content'])
    assert [row['scope'] for row in writer['records']] == (
        ['CURRENT_INPUT', 'PAST_RECORD'] if eligible else ['CURRENT_INPUT'])
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['writer_context_version'] == (natural_reply.SOURCE_CONTEXT_VERSION if eligible
                                                 else natural_reply.SCOPED_INITIAL_HISTORY_DECISION_CONTEXT_VERSION)
    assert receipt['writer_messages_sha256'] == sha256(
        json.dumps(wire, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    result = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='preserve-related-choice-scope',
        operation_id=pending['operation_id']))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    assert result['current_observation']['text'] == (history_reply if eligible else current_reply)
    assert run(owner.get(user, parent))['current_observation'] == result['current_observation']
    assert len(requests) == 1


@pytest.mark.parametrize(('used_history', 'change'), [
    (False, 'delete'), (False, 'edit'), (False, 'downgrade'), (False, 'legacy'),
    (True, 'delete'), (True, 'edit'), (True, 'downgrade'),
])
def test_saved_plus_reply_only_survives_a_change_to_unused_initial_history(
        natural_questions, qdb, monkeypatch, used_history, change):
    from cocolon_meaning_experience_engine import natural_reply

    memo = '刺繍のボタンを青にしました。'
    earlier = '前回の刺繍のボタンは赤にしました。' if used_history else '昼食はカレーにしました。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    prior_id = insert_past(qdb, user, earlier)
    calls = []

    def provider(request):
        writer = json.loads(json.loads(request.content)['messages'][-1]['content'])
        calls.append(writer)
        text = '刺繍のボタンを青に決めたのですね。選んだ色を聞けて、Emlisもうれしいです。'
        if any(row['scope'] == 'PAST_RECORD' for row in writer['records']):
            text += '前の記録では、刺繍のボタンは赤にしていましたね。'
        return httpx.Response(200, json={'model': natural_reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = natural_reply.SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=natural_reply.QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    interrupted = False

    async def rpc(name, payload, **kwargs):
        nonlocal interrupted
        if not interrupted and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            interrupted = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    pending = run(owner.start(user, parent))
    assert interrupted and pending['can_retry']
    saved = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='resume-original-only-observation',
        operation_id=pending['operation_id']))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert run(owner.get(user, parent))['current_observation'] == saved['current_observation']
    snapshot = run(owner.store.read(user, input_id=parent))
    assert [item[0] for item in snapshot['thread']['data']['context_guards']] == [prior_id]
    receipt, = [event for event in snapshot['events'] if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    observation, = [event for event in snapshot['events'] if event['kind'] == 'OBSERVATION']
    writer, = calls
    assert [row['scope'] for row in writer['records']] == (
        ['CURRENT_INPUT', 'PAST_RECORD'] if used_history else ['CURRENT_INPUT'])
    assert (receipt['payload'].get('initial_original_only') is True) is not used_history
    assert (observation['payload'].get('initial_original_only') is True) is not used_history

    if change in {'delete', 'legacy'}:
        if change == 'legacy':
            qdb.query("update public.emlis_thread_events set payload=payload - 'initial_original_only' "
                      "where id in ($1,$2)", [receipt['id'], observation['id']])
        qdb.query('delete from public.emotions where id=$1', [prior_id])
    elif change == 'edit':
        qdb.query('update public.emotions set memo=$2 where id=$1', [prior_id, earlier + '翌朝に追記しました。'])
    else:
        from test_emlis_saved_reply_access import install_saved_reply_access
        install_saved_reply_access(qdb)
        qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])

    reread = run(owner.get(user, parent))
    should_remain = change == 'downgrade' or not used_history and change in {'delete', 'edit'}
    if should_remain:
        assert reread['current_observation'] == saved['current_observation']
        assert reread['body_state'] == 'FINAL' and reread['timeline'] == saved['timeline']
    else:
        assert reread['current_observation'] is None
        assert reread['body_state'] == 'CONTEXT_CHANGED' and not reread['timeline']
    assert len(calls) == 1


@pytest.mark.parametrize('reason_lead', ('寂しかったのは', '寂しかった理由は'))
def test_paid_home_receives_the_written_reason_in_one_saved_reply(natural_questions, qdb, monkeypatch, reason_lead):
    memo = '地区の清掃に誘われたのに、寂しかった。'
    action = f'{reason_lead}、いつも一緒に回った祖父が今年は来られないからです。'
    body = ('清掃に誘われたとき、いつも一緒に回っていたお祖父さまと今年は回れないことが寂しかったんですね。'
            'お誘いの話から、お祖父さまと一緒に回った時間のこともEmlisに伝わってきました。')
    user, parent, _, calls = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])

    async def provider(request):
        calls.append(json.loads(request.material_json))
        return NaturalReply(body, 'synthetic-single-provider', request.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    completed = run(owner.start(user, parent))

    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 0
    assert completed['pending_question'] is None
    assert completed['current_observation']['text'] == body
    assert run(owner.get(user, parent))['current_observation'] == completed['current_observation']
    assert len(calls) == 1 and calls[0]['current_answers'] == []


@pytest.mark.parametrize(('action', 'reason_pattern'), [
    ('その理由は、去年まで一緒に回った祖父が今年は来られないと気づいたからです。', '_LINKED_PERSONAL_REASON'),
    ('寂しかったのは、いつも一緒に回った祖父が今年は来られないからです。', '_NAMED_PERSONAL_REASON'),
    ('寂しかった理由は、いつも一緒に回った祖父が今年は来られないからです。', '_NAMED_PERSONAL_REASON'),
])
def test_plus_can_answer_previously_issued_question_with_explicit_reason_in_action_field(
        natural_questions, qdb, monkeypatch, action, reason_pattern):
    import re

    from cocolon_meaning_experience_engine import emlis_question

    memo = '地区の清掃に誘われたのに、寂しかった。'
    user, parent, service, calls = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _pre_rollout_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    with monkeypatch.context() as previous_version:
        previous_version.setattr(emlis_question, reason_pattern, re.compile(r'(?!)'))
        started = run(owner.start(user, parent))

    assert started['state'] == 'AWAITING_ANSWER' and started['issued_count'] == 1
    completed = run(answer(owner, user, started, 'その時は重かった。'))
    assert completed['state'] == 'COMPLETED' and completed['answer_saved']
    assert completed['current_observation']['text'] == 'その時は重かったのですね。'
    stored = run(owner.store.read(user, input_id=parent))
    answer_event, = [event for event in stored['events'] if event['kind'] == 'ANSWER']
    assert answer_event['question_id'] == started['pending_question']['question_id']
    assert run(owner.get(user, parent))['current_observation'] == completed['current_observation']
    assert len(calls) == 2


def test_two_resolved_targets_end_after_two_questions(natural_questions):
    user, parent, service, calls = natural_questions(memo=ONE + '誘われたのに、悲しかった。')
    dto = run(service.start(user, parent))
    dto = run(answer(service, user, dto, 'その時は重かった。', 'first'))
    assert dto['state'] == 'AWAITING_CONTINUE'
    dto = run(service.action(user, dto['thread_id'], action='continue',
        expected_revision=dto['revision'], idempotency_key='continue-second'))
    dto = run(answer(service, user, dto, 'その時は怖かった。', 'second'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 2
    assert not dto['can_continue'] and len(calls) == 3


def test_old_q2_natural_constructor_keeps_its_saved_single_reply_contract(natural_questions, monkeypatch):
    user, parent, service, calls = natural_questions()
    legacy = EmlisThreadService(natural_reply_source=service.natural_reply_source)
    _observe_initial_natural_failures(legacy, monkeypatch, calls)
    dto = run(legacy.start(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['question_limit'] == 1
    saved = run(legacy.store.read(user, input_id=parent))
    assert 'natural_question_policy' not in saved['thread']['data']
    assert 'response_purpose' not in calls[0] and len(calls) == 1


def test_skip_finishes_with_new_final_reply_and_replay_never_reacquires(natural_questions):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))
    done = run(service.action(user, initial['thread_id'], action='skip',
        question_id=initial['pending_question']['question_id'],
        expected_revision=initial['revision'], idempotency_key='skip'))
    assert done['state'] == 'COMPLETED' and done['body_state'] == 'FINAL', done
    assert done['current_observation']['text'] == FINAL
    assert done['current_observation']['event_id'] != initial['current_observation']['event_id']
    assert len(calls) == 2 and 'response_purpose' not in calls[-1]
    assert not calls[-1]['current_answers']
    replay = run(service.action(user, initial['thread_id'], action='skip',
        question_id=initial['pending_question']['question_id'],
        expected_revision=initial['revision'], idempotency_key='skip'))
    assert replay['current_observation'] == done['current_observation'] and len(calls) == 2
    saved = run(service.store.read(user, input_id=parent))
    assert not any(e['kind'] == 'ANSWER' for e in saved['events'])
    assert saved['thread']['data']['natural_question_stop'] == 'skip'


@pytest.mark.parametrize('action', ('answer', 'skip'))
@pytest.mark.parametrize('outcome', ('committed', 'not_committed', 'already_processed'))
def test_question_admission_after_missing_database_ack(natural_questions, qdb, monkeypatch, action, outcome):
    user, parent, service, calls = natural_questions(memo=THREE)
    initial = run(service.start(user, parent))
    question = initial['pending_question']
    admissions = []

    async def rpc(name, payload, **kwargs):
        command = next((event for event in payload.get('p_events', [])
            if event.get('idempotency_key') == 'respond-to-question'), None)
        if command is None or admissions:
            return await qdb.rpc(name, payload, **kwargs)
        admissions.append(command)
        if outcome != 'not_committed':
            result = await qdb.rpc(name, payload, **kwargs)
            assert result.status_code == 200
            if outcome == 'already_processed':
                await service._process(user, await service._hydrate(user, result.json()))
        raise httpx.ReadTimeout('missing admission acknowledgment')

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    params = dict(question_id=question['question_id'], expected_revision=initial['revision'],
                  idempotency_key='respond-to-question')
    if action == 'answer':
        respond = service.answer
        params['answer_text'] = 'その時は重かった。'
    else:
        respond = service.action
        params['action'] = 'skip'

    if outcome == 'not_committed':
        with pytest.raises(ThreadStoreError, match='save_result_unknown'):
            run(respond(user, initial['thread_id'], **params))
        assert run(service.get(user, parent)) == initial and len(calls) == 1
    else:
        finished = run(respond(user, initial['thread_id'], **params))
        assert finished['current_observation']['event_id'] != initial['current_observation']['event_id']
    replay = run(respond(user, initial['thread_id'], **params))
    current = run(service.get(user, parent))
    assert replay['current_observation'] == current['current_observation'] and len(calls) == 2
    assert current['state'] == ('AWAITING_CONTINUE' if action == 'answer' else 'COMPLETED')
    issued = [event for event in current['timeline'] if event['kind'] == 'QUESTION']
    assert [(event['question_id'], event['text']) for event in issued] == [(question['question_id'], question['text'])]
    answers = [event for event in current['timeline'] if event['kind'] == 'ANSWER']
    assert [(event['question_id'], event['text']) for event in answers] == (
        [(question['question_id'], params['answer_text'])] if action == 'answer' else [])


def _archived_wire(wire, *, answered):
    # These archived requests use the original voice on every tier. All have
    # one emotion, a category, and no history. Verify the *exact* addition
    # independently of reading_guidance before comparing the remaining bytes.
    from cocolon_meaning_experience_engine.natural_reply import _POLITE_OBSERVATION

    reading = ('\n項目を順番に読み上げず、本人にとって何が違いを生んだかを中心に話します。'
               '選んだ感情の程度を数値や「中程度」などの段階名で説明しません。'
               '選んだ話題は、どの場面の話かを理解する手がかりです。場所や人物を補いません。')
    if answered:
        reading += ('本人の答えで最初の話の意味がどう変わったかを、元の場面と結びます。'
                    '異なる事情や希望を一文に詰め込まず、関係が分かるように文を分けます。')
    reading += '最後にひと言添えるなら、その人が今話した具体的なことに応じます。同じ内容を繰り返して締めません。'
    suffix = _POLITE_OBSERVATION + reading
    system = json.loads(wire)['messages'][0]
    assert system['role'] == 'system' and system['content'].endswith(suffix)
    for part in (_POLITE_OBSERVATION, reading, suffix):
        assert wire.count(json.dumps(part, ensure_ascii=False)[1:-1].encode()) == 1
    return wire.replace(json.dumps(suffix, ensure_ascii=False)[1:-1].encode(), b'', 1)


@pytest.mark.parametrize('topic', ('invitation', 'praise', 'invitation_with_extra_text',
                                   'praise_with_extra_text', 'invalid_repair'))
@pytest.mark.parametrize('tier', ('free', 'plus'))
def test_preserves_archived_9b_contrast_reactions_in_the_current_thread(
        natural_questions, qdb, monkeypatch, topic, tier):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    # These ordinary 9B replies were measured together on 11/29.
    if not topic.startswith('praise'):
        memo = '先生に誘われたけど、少し怖かった。友人に頼まれたのに、寂しかった。'
        bodies = (
            '先生に誘われたこと、そして友人に頼まれたことで、少し怖かったけれど寂しかったんですね。'
            'その複雑な気持ち、Emlis は受け止めました。',
            '先生に誘われたこと、そして友人に頼まれたこと、その両方から「少し怖かった」気持ちと'
            '「寂しかった」気持ちを抱えていたんですね。Emlis は、その複雑な感情の重さをそのまま受け取っています。',
        )
        separated = '先生に誘われたけど、少し怖かったんですね。友人に頼まれたのに、寂しかったんですね。'
        expected = (separated + 'どちらの気持ちも、Emlis は受け止めました。',
                    separated + 'Emlis は、どちらの気持ちもそのまま受け取っています。')
        hashes = ('dc48a13bd6b97ae832cf7e7efbb6dbd035b193ff27759911d62c8206e555a5ee',
                  '8249f7f0e54f54b10c0a303aac58bf977e89d4f3332e22458894d89a289a7772')
        if topic == 'invitation_with_extra_text':
            bodies = tuple(body + 'ここに書いてくださって、ありがとうございます。' for body in bodies)
            expected = bodies
        if topic == 'invalid_repair':
            from dataclasses import replace
            from cocolon_meaning_experience_engine import natural_reply

            preserve = natural_reply.preserve_received_contrast_pairs

            def force_invalid_repair(reply, *args, **kwargs):
                repaired = preserve(reply, *args, **kwargs)
                assert repaired != reply
                return replace(repaired, text=repaired.text + '？')

            monkeypatch.setattr(natural_reply, 'preserve_received_contrast_pairs', force_invalid_repair)
            expected = bodies
    else:
        memo = THREE
        bodies = ('褒められたのに嬉しくなかった、誘われたのに悲しかった、頼まれたのに寂しかった。'
                  'そんな複雑な気持ち、Emlis は受け止めました。',
                  '褒められたのに嬉しくなかった、誘われたのに悲しかった、頼まれたのに寂しかったという記録、'
                  'Emlis は受け取りました。')
        expected = (bodies[0].removesuffix('そんな複雑な気持ち、Emlis は受け止めました。')
                    + 'それぞれの気持ちを、Emlis は受け止めました。', bodies[1])
        if topic == 'praise_with_extra_text':
            bodies = (bodies[0] + 'ここに書いてくださって、ありがとうございます。', bodies[1])
            expected = bodies
        expected = (expected[0].replace('寂しかった。', '寂しかったのですね。'), expected[1])
        hashes = ('11d20adbcedde3229cb21e0f38ed2ab09fc10993200ad6467f828712b6514b0e',
                  'ec6bb2334007f19ec509f1fffa3fee00b49bf145aae230ea6269399cae454d23')
    calls = []

    def transport(request):
        body = bodies[len(calls)]
        archived = _archived_wire(request.content, answered=False)
        calls.append(sha256(archived.replace(replay_day, b'2026-11-28')).hexdigest())
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body + '\n'}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    user, parent, _, _ = natural_questions(memo=memo, tier=tier)
    # Keep this synthetic record inside the current Free generation window.
    # A saved response from November is readable but cannot start a new thread.
    stamp = qdb.query("update public.emotions set created_at=(now() at time zone 'UTC')::date"
                      " - 1 + time '01:00:01' where id=$1 returning created_at::date::text as day", [parent])
    replay_day = stamp['rows'][0]['day'].encode()
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True, display_name='かれん')
    # Replay the provider requests recorded before the paid-only change.
    owner.paid_question_policy = False
    first = run(owner.start(user, parent))
    assert first['state'] == 'AWAITING_ANSWER' and first['current_observation']['text'] == expected[0]
    assert run(owner.get(user, parent)) == first
    skipped = run(owner.action(user, first['thread_id'], action='skip', expected_revision=first['revision'],
        idempotency_key='skip-archived-two-scenes', question_id=first['pending_question']['question_id']))
    assert skipped['state'] == 'COMPLETED' and skipped['current_observation']['text'] == expected[1]
    assert run(owner.get(user, parent)) == skipped and len(calls) == 2
    if tier == 'free':
        assert tuple(calls) == hashes
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo
    receipts = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert tuple(receipt['reply']['text'] for receipt in receipts) == expected
    assert tuple(receipt.get('provider_reply_text') for receipt in receipts) == tuple(
        raw if raw != visible else None for raw, visible in zip(bodies, expected, strict=True))


@pytest.mark.parametrize('answered_count', (1, 2))
def test_skipping_later_question_keeps_only_the_actual_answers(natural_questions, answered_count):
    user, parent, service, calls = natural_questions(tier='premium', memo=THREE)
    dto = run(service.start(user, parent))
    expected_answers = []
    for index, text in enumerate(('その時は重かった。', 'その時は怖かった。')[:answered_count], 1):
        question = dto['pending_question']
        expected_answers.append((question['question_id'], text, question['text']))
        dto = run(answer(service, user, dto, text, f'answer-{index}'))
        assert dto['state'] == 'AWAITING_CONTINUE' and len(calls) == index + 1
        dto = run(service.action(user, dto['thread_id'], action='continue',
            expected_revision=dto['revision'], idempotency_key=f'continue-{index}'))

    skipped = dto['pending_question']
    assert skipped['question_id'] not in {question_id for question_id, _, _ in expected_answers}
    done = run(service.action(user, dto['thread_id'], action='skip',
        question_id=skipped['question_id'], expected_revision=dto['revision'], idempotency_key='skip-later'))
    assert done['state'] == 'COMPLETED' and done['pending_question'] is None
    assert done['body_state'] == 'REFINED' and done['current_observation']['text'] == FINAL
    assert [(item['question_id'], item['text'], item['ai_question_context'])
        for item in calls[-1]['current_answers']] == expected_answers

    saved = run(service.get(user, parent))
    assert saved['current_observation'] == done['current_observation']
    assert saved['revision'] == done['revision'] and len(calls) == answered_count + 2
    assert [event['question_id'] for event in saved['timeline'] if event['kind'] == 'ANSWER'] == [
        question_id for question_id, _, _ in expected_answers]


@pytest.mark.parametrize('tier,next_tier', (
    ('free', None), ('plus', None), ('premium', None),
    ('plus', 'free'), ('plus', 'premium'), ('premium', 'free'), ('premium', 'plus'),
))
def test_normal_9b_uses_the_answered_passage_when_a_later_question_is_skipped(
        natural_questions, qdb, monkeypatch, tier, next_tier):
    from cocolon_meaning_experience_engine.natural_reply import (
        BOUND_ANSWER_FOLLOW_CONTEXT_VERSION, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    user, parent, _, _ = natural_questions(tier=tier, memo=THREE)
    written = 'その時は重かった。'
    # The 11/29 9B comparison used the same answered request on all three plans.
    follow = 'その重さを、Emlis はあなたに寄り添って受け止めたいです。\n'
    received = f'「褒められた」場面のことを、「{written}」と教えてくださったんですね。\n\n{follow.strip()}'
    materials, wire = [], []

    def transport(request):
        wire.append(request.content)
        messages = json.loads(request.content)['messages']
        materials.append(json.loads(messages[-1]['content']))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
             'content': ACK if len(materials) == 1 else follow}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, source, 'paid', display_name='かれん')
    # These exact requests were captured under the old three-round policy.
    owner.paid_question_policy = False
    first = run(owner.start(user, parent))
    answered = run(answer(owner, user, first, written))
    continued = run(owner.action(user, first['thread_id'], action='continue',
        expected_revision=answered['revision'], idempotency_key='continue-scoped'))
    assert continued['pending_question']['question_id'] != first['pending_question']['question_id']
    done = run(owner.action(user, first['thread_id'], action='skip',
        question_id=continued['pending_question']['question_id'],
        expected_revision=continued['revision'], idempotency_key='skip-scoped'))

    expected = {'問いが指す場面': '褒められた', '今回の本人の言葉': written}
    assert '問いが指す場面' not in materials[0]
    assert materials[1:] == [expected, expected]
    assert wire[1] == wire[2]
    digest = sha256(_archived_wire(wire[1], answered=True)).hexdigest()
    assert digest == 'dadd210c0fbea4a5dc79ecec66e01ffec08cdd2c4f025a3654345f72fa3c8e1e'
    assert answered['current_observation']['text'] == received
    assert done['state'] == 'COMPLETED' and done['current_observation']['text'] == received
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == THREE
    versions = [event['payload'].get('writer_context_version') for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert versions[1:] == [BOUND_ANSWER_FOLLOW_CONTEXT_VERSION] * 2
    reread = run(owner.get(user, parent))
    assert reread['current_observation'] == done['current_observation']
    assert reread['revision'] == done['revision'] and len(materials) == 3
    if next_tier is not None:
        from test_emlis_saved_reply_access import install_saved_reply_access
        install_saved_reply_access(qdb)
        qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, next_tier])
        changed = run(owner.get(user, parent))
        assert changed['body_state'] == done['body_state']
        assert changed['current_observation'] == done['current_observation']
        assert not changed['can_retry'] and not changed['can_correct']
        assert changed['revision'] == done['revision'] and len(materials) == 3
        history = [event for event in changed['timeline'] if event['kind'] == 'OBSERVATION']
        assert [(event['event_id'], event['text'], event['is_current']) for event in history] == [
            (step['current_observation']['event_id'], received, step is done) for step in (answered, done)]


def test_stop_after_answer_preserves_current_complete_reply_without_extra_generation(natural_questions):
    user, parent, service, calls = natural_questions(memo=THREE)
    initial = run(service.start(user, parent))
    answered = run(answer(service, user, initial, 'その時は重かった。'))
    assert answered['state'] == 'AWAITING_CONTINUE'
    done = run(service.action(user, answered['thread_id'], action='stop',
        expected_revision=answered['revision'], idempotency_key='stop'))
    assert done['state'] == 'COMPLETED' and done['body_state'] == 'REFINED'
    assert done['current_observation'] == answered['current_observation']
    assert calls[-1]['current_answers'][0]['text'] == 'その時は重かった。'
    assert calls[-1]['response_purpose'] == {'stage': 'REFINED'}
    assert len(calls) == 2 and done['issued_count'] == 1 and not done['can_continue']
    saved = run(service.store.read(user, input_id=parent))
    assert saved['thread']['data']['natural_question_stop'] == 'stop'
    assert 'continuation_question' not in saved['thread']['data']
    terminals = [e for e in saved['events'] if e['kind'] == 'TERMINAL']
    assert terminals[-1]['payload']['reason'] == 'stop'
    assert len([e for e in saved['events'] if e['kind'] == 'OBSERVATION']) == 2
    replay = run(service.action(user, answered['thread_id'], action='stop',
        expected_revision=answered['revision'], idempotency_key='stop'))
    assert replay['current_observation'] == done['current_observation'] and len(calls) == 2
    assert run(service.get(user, parent))['current_observation'] == done['current_observation']


def test_stop_after_answer_refreshes_deleted_history_and_acquires_current_final(natural_questions, qdb):
    user, parent, service, calls = natural_questions(tier='plus', memo=THREE)
    past = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',"
              "array['仕事'],array['不安'],$4)",
              [past, user, '褒められた。会議の感想を考えた。',
               json.dumps([dict(type='不安', strength='medium')])])
    initial = run(service.start(user, parent))
    answered = run(answer(service, user, initial, 'その時は重かった。'))
    assert answered['state'] == 'AWAITING_CONTINUE' and len(calls) == 2
    assert len(calls[-1]['past_user_records']) == 1
    qdb.query('delete from public.emotions where id=$1', [past])
    done = run(service.action(user, answered['thread_id'], action='stop',
        expected_revision=answered['revision'], idempotency_key='stop-deleted-history'))
    assert done['state'] == 'COMPLETED' and done['current_observation']['text'] == FINAL
    assert done['current_observation']['event_id'] != answered['current_observation']['event_id']
    assert calls[-1]['current_answers'][0]['text'] == 'その時は重かった。'
    assert calls[-1]['past_user_records'] == [] and 'response_purpose' not in calls[-1]
    assert len(calls) == 3 and done['issued_count'] == 1


@pytest.mark.parametrize('history_change', ('delete', 'edit'))
def test_stop_reuse_checks_history_again_at_sql_commit(natural_questions, qdb, monkeypatch, history_change):
    user, parent, service, calls = natural_questions(tier='plus', memo=THREE)
    past = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',"
              "array['仕事'],array['不安'],$4)",
              [past, user, '褒められた。会議の感想を考えた。',
               json.dumps([dict(type='不安', strength='medium')])])
    initial = run(service.start(user, parent))
    answered = run(answer(service, user, initial, 'その時は重かった。'))
    assert answered['state'] == 'AWAITING_CONTINUE' and answered['current_observation']
    assert len(calls) == 2 and len(calls[-1]['past_user_records']) == 1
    changed = False

    async def change_history_before_terminal(name, payload, **kwargs):
        nonlocal changed
        if not changed and any(e['kind'] == 'TERMINAL' and e['payload'].get('reason') == 'stop'
                               for e in payload.get('p_events', [])):
            changed = True
            if history_change == 'delete':
                result = qdb.query('delete from public.emotions where id=$1', [past])
            else:
                result = qdb.query('update public.emotions set memo=$2 where id=$1',
                    [past, '褒められた。別の会議の感想を考えた。'])
            assert 'code' not in result, result
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', change_history_before_terminal)
    with pytest.raises(ThreadStoreError) as conflict:
        run(service.action(user, answered['thread_id'], action='stop',
            expected_revision=answered['revision'], idempotency_key='stop-history-race'))
    assert conflict.value.status == 409 and changed and len(calls) == 2
    current = run(service.get(user, parent))
    assert current['current_observation'] is None
    saved = run(service.store.read(user, input_id=parent))
    assert not any(e.get('idempotency_key') == 'stop-history-race' for e in saved['events'])
    done = run(service.action(user, current['thread_id'], action='stop',
        expected_revision=current['revision'], idempotency_key='stop-history-race'))
    assert done['state'] == 'COMPLETED' and done['current_observation']['text'] == FINAL
    assert done['current_observation']['event_id'] != answered['current_observation']['event_id']
    assert len(calls) == 3 and calls[-1]['current_answers'][0]['text'] == 'その時は重かった。'
    if history_change == 'delete':
        assert calls[-1]['past_user_records'] == []
    else:
        assert '別の会議の感想' in json.dumps(calls[-1]['past_user_records'], ensure_ascii=False)


def test_skip_refreshes_revoked_paid_history_before_final_response(natural_questions, qdb):
    user, parent, service, calls = natural_questions(tier='plus')
    past = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',"
              "array['仕事'],array['不安'],$4)",
              [past, user, '褒められた。会議の感想を考えた。',
               json.dumps([dict(type='不安', strength='medium')])])
    initial = run(service.start(user, parent))
    assert initial['state'] == 'AWAITING_ANSWER'
    assert len(calls[0]['past_user_records']) == 1
    qdb.query('delete from public.emotions where id=$1', [past])
    changed = run(service.get(user, parent))
    assert changed['current_observation'] is None
    done = run(service.action(user, initial['thread_id'], action='skip',
        question_id=initial['pending_question']['question_id'],
        expected_revision=changed['revision'], idempotency_key='skip-deleted-history'))
    assert done['state'] == 'COMPLETED' and done['current_observation']['text'] == FINAL, done
    assert calls[-1]['past_user_records'] == []
    assert len(calls) == 2


def test_unresolved_answer_remains_unresolved_and_is_not_reasked(natural_questions):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))
    done = run(answer(service, user, initial, 'はい。'))
    assert done['state'] == 'COMPLETED'
    assert done['answer_assessment'] == 'UNRESOLVED' and not done['meaning_updated']
    assert done['pending_question'] is None and done['issued_count'] == 1
    assert 'まだ確かめきれていません' in done['current_observation']['text']
    assert calls[-1]['current_answers'][0]['text'] == 'はい。'
    meaning = calls[-1]['answer_meaning']
    assert meaning['assessment'] == 'UNRESOLVED' and meaning['disposition'] == 'UNRESOLVED'
    assert meaning['unresolved_parts']
    assert not any(fragment['source_role'] == 'SUPPLEMENTAL_ANSWER'
        for claim in meaning['active_claims'] for fragment in claim['source_fragments'])
    assert len(calls) == 2


def _assert_answer_projection_uses_actual_source_spans(material):
    answers = {answer['answer_id']: answer['text'] for answer in material['current_answers']}
    meaning = material['answer_meaning']
    for row in (*meaning['active_claims'], *meaning['inactive_claims'], *meaning['inactive_relations']):
        for fragment in row['source_fragments']:
            if fragment['source_role'] == 'SUPPLEMENTAL_ANSWER':
                raw = answers[fragment['answer_id']]
            else:
                raw = material['current']
                for key in fragment['field'].split('.'):
                    raw = raw[int(key)] if isinstance(raw, list) else raw[key]
            assert isinstance(raw, str)
            assert raw[fragment['scalar_start']:fragment['scalar_end']] == fragment['text']


def test_withdrawn_original_claim_is_marked_inactive_for_the_sole_natural_provider(natural_questions):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))
    done = run(answer(service, user, initial, '「嬉しくなかった」は誤りです。'))
    assert done['state'] == 'COMPLETED' and done['meaning_updated'], done
    meaning = calls[-1]['answer_meaning']
    assert meaning['assessment'] == 'RESOLVED' and meaning['inactive_claims']
    assert any(row['kind'] == 'reaction' and any('嬉しくなかった' in fragment['text']
        for fragment in row['source_fragments']) for row in meaning['inactive_claims'])
    assert any(row['kind'] == 'reaction' and '嬉しくなかった' in row['claim_anchor']
        for row in meaning['inactive_claims'])
    assert any(row['kind'] == 'event' and '褒められた' in row['claim_anchor']
        for row in meaning['active_claims'])
    assert not any(row['kind'] == 'reaction' for row in meaning['active_claims'])
    assert all('嬉しくなかった' not in row['claim_anchor'] for row in meaning['active_claims'])
    assert all(fragment['field'] in {'memo', 'memo_action', 'answer_text_private'}
        for row in (*meaning['active_claims'], *meaning['inactive_claims'])
        for fragment in row['source_fragments'])
    _assert_answer_projection_uses_actual_source_spans(calls[-1])
    saved = run(service.store.read(user, input_id=parent))
    assert saved['original']['memo'] == ONE
    assert len(calls) == 2 and 'answer_meaning' not in json.dumps(done)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('answer_text,assessment', (
    ('「嬉しくなかった」は誤りです。', 'RESOLVED'),
    ('その時は重かった。', 'RESOLVED'),
    ('はい。', 'UNASSESSED'),
))
def test_research_history_uses_latest_owned_answer_meaning_without_changing_normal_sources(
        natural_questions, qdb, monkeypatch, tier, answer_text, assessment):
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply, system_message_for
    user, past, service, calls = natural_questions(tier='premium')
    qdb.query("update public.emotions set created_at=(now()-interval '1 day') at time zone 'UTC' where id=$1", [past])
    initial = run(service.start(user, past))
    completed = run(answer(service, user, initial, answer_text))
    assert completed['state'] == 'COMPLETED'
    past_snapshot = run(service.store.read(user, input_id=past))
    parent = str(uuid4())
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,'',"
              "array['仕事'],array['不安'],$4)",
              [parent, user, ONE, json.dumps([dict(type='不安', strength='medium')])])
    current = run(service.start(user, parent))
    snapshot = run(service._hydrate(user, run(service.store.read(user, input_id=parent))))
    request = _request(snapshot)
    ordinary, safety = prepare_natural_reply(request)
    research, research_safety = prepare_natural_reply(request, use_meaning_support=True)
    assert safety == research_safety and safety.normal_observation_allowed
    assert research.source_prefix_ref == ordinary.source_prefix_ref
    before, after = json.loads(ordinary.material_json), json.loads(research.material_json)
    if tier == 'free':
        assert before['past_user_records'] == after['past_user_records'] == []
        assert ordinary == research
    else:
        assert len(after['past_user_records']) == 1
        record = after['past_user_records'][0]
        assert record['input_id'] == past and record['original']['memo'] == ONE
        assert record['answers'][0]['text'] == answer_text
        assert record['answers'][0]['ai_question_context'] == initial['pending_question']['text']
        meaning = record.pop('answer_meaning')
        assert meaning['assessment'] == assessment
        assert meaning['schema_version'] == 'natural_history_answer_meaning.v1'
        assert meaning['source_record_id'] == past != parent
        assert after == before  # Every admitted raw source remains exact.
        assert 'inactive_claims' not in before['past_user_records'][0]
        assert 'source_record_idの過去の場面' in system_message_for(research)
        assert 'current_userは記録者' in system_message_for(research)
        messages = [{'role': 'system', 'content': system_message_for(research)},
                    {'role': 'user', 'content': research.material_json}]
        assert len(json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()) <= 5800
        if assessment == 'UNASSESSED':
            assert set(meaning) == {'schema_version', 'assessment', 'source_record_id'}
        elif '誤り' in answer_text:
            assert any('嬉しくなかった' in row['claim_anchor'] for row in meaning['inactive_claims'])
            assert all('嬉しくなかった' not in row['claim_anchor'] for row in meaning['active_claims'])
            assert any('褒められた' in row['claim_anchor'] for row in meaning['active_claims'])
        else:
            assert any('重かった' in row['claim_anchor'] for row in meaning['active_claims'])
        if assessment == 'RESOLVED':
            _assert_answer_projection_uses_actual_source_spans({
                'current': record['original'], 'current_answers': record['answers'], 'answer_meaning': meaning})
            from cocolon_meaning_experience_engine.natural_reply import _compact_history_answer_meaning
            compact = _compact_history_answer_meaning(meaning)
            assert _expand_history_locator_view(compact, record) == meaning
            if answer_text == 'その時は重かった。':
                assert any(locator['source_path'] == 'answers.text'
                    and locator['answer_id'] == record['answers'][0]['answer_id']
                    for locator in compact['source_fragments'])
        assert completed['current_observation']['text'] not in research.material_json
        import cocolon_meaning_experience_engine.natural_reply as natural
        monkeypatch.setattr(natural, 'MEANING_SUPPORT_MESSAGES_MAX_BYTES', 1)
        fallback, _ = prepare_natural_reply(request, use_meaning_support=True)
        assert fallback == ordinary  # Omit only optional hints, never raw sources.
    reread = run(service.store.read(user, input_id=past))
    assert {k: reread[k] for k in ('original', 'thread', 'events')} == {
        k: past_snapshot[k] for k in ('original', 'thread', 'events')}
    assert 'answer_meaning' not in json.dumps(current, ensure_ascii=False)
    before_calls = len(calls)
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE)
    assert run(restarted.get(user, parent))['current_observation'] == current['current_observation']
    assert len(calls) == before_calls


def _expand_history_locator_view(meaning, record):
    """Read each locator from its retained original/answer, independently."""
    expanded = {key: value for key, value in meaning.items() if key != 'source_fragments'}
    expanded['schema_version'] = 'natural_history_answer_meaning.v1'
    answers = {answer['answer_id']: answer['text'] for answer in record['answers']}
    fragments = []
    for locator in meaning['source_fragments']:
        start, end = locator['scalar_range']
        if locator['source_path'].startswith('original.'):
            field = locator['source_path'].removeprefix('original.')
            fragment = dict(source_role='CURRENT_INPUT', field=field,
                scalar_start=start, scalar_end=end, text=record['original'][field][start:end])
        else:
            assert locator['source_path'] == 'answers.text'
            fragment = dict(source_role='SUPPLEMENTAL_ANSWER', field='answer_text_private',
                scalar_start=start, scalar_end=end, text=answers[locator['answer_id']][start:end],
                answer_id=locator['answer_id'])
        fragments.append(fragment)
    groups = ('active_claims', 'inactive_claims', 'inactive_relations')
    if 'active_relations' in meaning:
        groups = (*groups, 'active_relations')
    for group in groups:
        expanded[group] = []
        for row in meaning[group]:
            original = {key: value for key, value in row.items() if key != 'source_fragment_refs'}
            original['source_fragments'] = [fragments[index] for index in row['source_fragment_refs']]
            expanded[group].append(original)
    return expanded


@pytest.mark.parametrize('past_memo,past_action,answer_text,current_memo,current_action', (
    ('誘われたのに、悲しかった。', '先週、弟に映画へ誘われた。', '「悲しかった」は誤りです。',
     '誘われたのに、悲しかった。', '今日、知人に食事へ誘われた。'),
    ('頼まれたのに、嬉しくなかった。', '先週、兄に荷物の受取を頼まれた。', '「嬉しくなかった」は誤りです。',
     '今日はサークルの冊子づくりを頼まれたけれど、喜べなかった。', ''),
))
def test_resolved_history_fits_without_dropping_withdrawal_or_raw_sources(
        natural_questions, qdb, monkeypatch, past_memo, past_action, answer_text,
        current_memo, current_action):
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine import natural_reply as natural
    from cocolon_meaning_experience_engine.emlis_thread_history import admitted_history_plans
    from cocolon_meaning_experience_engine.emlis_thread_source import admit_emlis_thread
    user, past, service, calls = natural_questions(tier='premium', memo=past_memo)
    qdb.query("update public.emotions set memo_action=$2,created_at=(now()-interval '1 day') "
              "at time zone 'UTC' where id=$1", [past, past_action])
    initial = run(service.start(user, past))
    completed = run(answer(service, user, initial, answer_text))
    assert completed['state'] == 'COMPLETED' and completed['meaning_updated']
    saved = run(service.store.read(user, input_id=past))
    parent = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,$4,"
              "array['趣味','人間関係'],array['悲しみ'],$5)",
              [parent, user, current_memo, current_action,
               json.dumps([dict(type='悲しみ', strength='medium')])])
    run(service.start(user, parent))
    snapshot = run(service._hydrate(user, run(service.store.read(user, input_id=parent))))
    request = _request(snapshot)
    ordinary, safety = natural.prepare_natural_reply(request)
    research, research_safety = natural.prepare_natural_reply(request, use_meaning_support=True)
    before, after = json.loads(ordinary.material_json), json.loads(research.material_json)
    record = after['past_user_records'][0]
    meaning = record.pop('answer_meaning')
    assert meaning['schema_version'] == 'natural_history_answer_meaning.v2'
    assert meaning['source_record_id'] == record['input_id'] == past != parent
    assert after == before and ordinary.source_prefix_ref == research.source_prefix_ref
    assert safety == research_safety and safety.normal_observation_allowed
    source, prepared, _ = admitted_history_plans(admit_emlis_thread(request))[0]
    full = natural._answer_meaning_material(prepared, admit_emlis_thread(source.request))
    full.update(schema_version='natural_history_answer_meaning.v1', source_record_id=past)
    assert _expand_history_locator_view(meaning, record) == full
    assert full['inactive_claims'] and full['inactive_relations']
    assert all(row['claim_anchor'] not in past_action for row in full['inactive_claims'])
    expected_system = natural.SYSTEM_MESSAGE + natural._SCOPED_HISTORY_ANSWER_MEANING_MESSAGE
    assert natural.system_message_for(research) == expected_system
    messages = lambda material: [{'role': 'system', 'content': expected_system},
                                {'role': 'user', 'content': natural._compact_json(material)}]
    full_material = json.loads(research.material_json)
    full_material['past_user_records'][0]['answer_meaning'] = full
    assert len(natural._compact_json(messages(full_material)).encode()) > 5800
    assert len(natural._compact_json(messages(json.loads(research.material_json))).encode()) <= 5800
    monkeypatch.setattr(natural, 'MEANING_SUPPORT_MESSAGES_MAX_BYTES', 1)
    fallback, _ = natural.prepare_natural_reply(request, use_meaning_support=True)
    assert fallback == ordinary
    reread = run(service.store.read(user, input_id=past))
    assert {key: reread[key] for key in ('original', 'thread', 'events')} == {
        key: saved[key] for key in ('original', 'thread', 'events')}


@pytest.mark.parametrize('answer_text,about_time', (
    ('その時は重かった。', 'ORIGINAL_OCCASION'),
    ('今は重いです。', 'ANSWER_TIME'),
))
def test_optin_history_plan_preserves_the_evaluation_target_and_its_owned_time(
        natural_questions, qdb, monkeypatch, answer_text, about_time):
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine import natural_reply as natural
    from cocolon_meaning_experience_engine.emlis_thread_source import admit_emlis_thread
    from cocolon_meaning_experience_engine.emlis_thread_history import admitted_history_plans
    user, past, service, calls = natural_questions(tier='premium')
    qdb.query("update public.emotions set created_at=date_trunc('second',(now()-interval '1 day') at time zone 'UTC')"
              "+interval '0.123456 seconds' where id=$1", [past])
    initial = run(service.start(user, past))
    completed = run(answer(service, user, initial, answer_text))
    assert completed['state'] == 'COMPLETED' and completed['meaning_updated']
    saved = run(service.store.read(user, input_id=past))
    parent = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,date_trunc('second',(now()-interval '5 seconds') at time zone 'UTC')"
              "+interval '0.654321 seconds',$3,'',"
              "array['仕事'],array['不安'],$4)",
              [parent, user, ONE, json.dumps([dict(type='不安', strength='medium')])])
    run(service.start(user, parent))
    snapshot = run(service._hydrate(user, run(service.store.read(user, input_id=parent))))
    request = _request(snapshot)
    ordinary, safety = natural.prepare_natural_reply(request)
    unused, _ = natural.prepare_natural_reply(request, use_history_answer_plan=True)
    assert unused == ordinary  # The research flag never activates support by itself.
    previous, _ = natural.prepare_natural_reply(request, use_meaning_support=True)
    candidate, candidate_safety = natural.prepare_natural_reply(request,
        use_meaning_support=True, use_history_answer_plan=True)
    before, after = json.loads(previous.material_json), json.loads(candidate.material_json)
    record = after['past_user_records'][0]
    assert record['recorded_at'].endswith('.123456') and record['answers'][0]['text'] == answer_text
    old_meaning = before['past_user_records'][0].pop('answer_meaning')
    meaning = record.pop('answer_meaning')
    assert after == before == json.loads(ordinary.material_json)
    assert candidate.source_prefix_ref == previous.source_prefix_ref == ordinary.source_prefix_ref
    assert candidate_safety == safety
    full = _expand_history_locator_view(meaning, record)
    relation, = full.pop('active_relations')
    assert full == old_meaning  # No existing claim, withdrawal or unknown is replaced.
    assert relation['relation'] == 'evaluation_about_event'
    assert relation['from_claim_anchor'] == '褒められた'
    assert relation['to_claim_anchor'] in {'重かった', '重いです'}
    source, prepared, plan = admitted_history_plans(admit_emlis_thread(request))[0]
    owned_relation, = [r for r in plan.relations if r.type == 'evaluation_about_event']
    binding, = [item.temporal_binding for item in prepared.checkpoint.answer_update.updates
                if item.update_ref in owned_relation.source_relation_ids]
    assert relation['about_time'] == binding.about_time == about_time
    envelopes = {prepared.thread.original.envelope.envelope_id: None,
        **{a.envelope.envelope_id: a.source.answer_id for a in prepared.thread.answers}}
    anchor_answer_id = envelopes[binding.anchor_source_ref]
    if anchor_answer_id is None:
        assert relation['time_anchor'] == 'original'
    else:
        assert relation['time_anchor_answer_id'] == anchor_answer_id
    assert relation.get('relative_relation') == binding.relative_relation
    assert [relation['source_fragments'][i]['text'] for i in relation['time_span_indices']] == [answer_text.rstrip('。')]
    assert natural.system_message_for(candidate) == natural.system_message_for(previous)
    messages = [{'role': 'system', 'content': natural.system_message_for(candidate)},
                {'role': 'user', 'content': candidate.material_json}]
    assert len(natural._compact_json(messages).encode('utf-8')) <= 5800
    monkeypatch.setattr(natural, 'MEANING_SUPPORT_MESSAGES_MAX_BYTES', 1)
    fallback, _ = natural.prepare_natural_reply(request,
        use_meaning_support=True, use_history_answer_plan=True)
    assert fallback == ordinary
    reread = run(service.store.read(user, input_id=past))
    assert all(reread[key] == saved[key] for key in ('original', 'thread', 'events'))


def test_scoped_history_never_recovers_earlier_resolved_meaning_after_latest_unknown(natural_questions, qdb):
    from emlis_thread_service import _request
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply
    user, past, service, calls = natural_questions(tier='premium', memo=THREE)
    qdb.query("update public.emotions set created_at=(now()-interval '1 day') at time zone 'UTC' where id=$1", [past])
    dto = run(service.start(user, past))
    dto = run(answer(service, user, dto, 'その時は重かった。', 'history-resolved'))
    assert dto['answer_assessment'] == 'RESOLVED'
    dto = run(service.action(user, dto['thread_id'], action='continue',
        expected_revision=dto['revision'], idempotency_key='history-next'))
    dto = run(answer(service, user, dto, 'はい。', 'history-unknown'))
    assert dto['answer_assessment'] != 'RESOLVED'
    if dto['state'] == 'AWAITING_CONTINUE':
        dto = run(service.action(user, dto['thread_id'], action='stop',
            expected_revision=dto['revision'], idempotency_key='history-stop'))
    assert dto['state'] == 'COMPLETED'
    parent = str(uuid4())
    qdb.query("insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,'',"
              "array['仕事'],array['不安'],$4)",
              [parent, user, ONE, json.dumps([dict(type='不安', strength='medium')])])
    service.natural_questions_enabled = False
    run(service.start(user, parent))
    snapshot = run(service._hydrate(user, run(service.store.read(user, input_id=parent))))
    material, _ = prepare_natural_reply(_request(snapshot), use_meaning_support=True)
    record = json.loads(material.material_json)['past_user_records'][0]
    assert record['input_id'] == past
    assert [a['text'] for a in record['answers']] == ['その時は重かった。', 'はい。']
    assert record['answer_meaning'] == {'schema_version': 'natural_history_answer_meaning.v1',
        'source_record_id': past, 'assessment': 'UNASSESSED'}


def test_receipt_and_meaning_checkpoint_survive_final_save_failure_without_second_provider(natural_questions, qdb, monkeypatch):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))
    failed = False

    async def fail_once(name, payload, **kwargs):
        nonlocal failed
        if (not failed and payload.get('p_next', {}).get('latest_answer_event_id')
                and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', []))):
            failed = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', fail_once)
    failed_dto = run(answer(service, user, initial, 'その時は重かった。'))
    assert failed_dto['state'] == 'RESPONSE_FAILED' and failed_dto['can_retry'], failed_dto
    saved = run(service.store.read(user, input_id=parent))
    checkpoint_id = saved['thread']['current_meaning_event_id']
    assert checkpoint_id and len(calls) == 2
    resumed = run(service.action(user, failed_dto['thread_id'], action='retry_response',
        expected_revision=failed_dto['revision'], idempotency_key='retry',
        operation_id=failed_dto['operation_id']))
    assert resumed['state'] == 'COMPLETED' and resumed['body_state'] == 'REFINED', resumed
    assert len(calls) == 2
    saved = run(service.store.read(user, input_id=parent))
    assert saved['thread']['current_meaning_event_id'] == checkpoint_id
    assert len([e for e in saved['events'] if e['kind'] == 'MEANING_UPDATE']) == 1



@pytest.mark.parametrize('live_opening', ['closing-continuation', 'mid-reply-continuation'])
def test_plus_standalone_past_feeling_preserves_temporal_scope_on_reread(
        natural_questions, qdb, monkeypatch, live_opening):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
    )

    user, parent, _, _ = natural_questions(tier='plus', memo='少し寂しかったです。')
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='weak')])])
    opening = '少し寂しい気持ちを抱えていたんですね。'
    # Captured from the authorized 9B check using an invented record.
    raw = (opening + 'その「少し寂しかった」という感覚が、あなたの今の心に残っていることを Emlis は受け取りました。')
    following = ''
    if live_opening == 'mid-reply-continuation':
        following = 'Emlis も、そんな静かな寂しさを共有できる場所として、あなたのそばにいます。'
        raw = opening + 'その「少し寂しかった」という感覚が、あなたの今の心に残っていることが伝わってきます。' + following
    written = '編み図を見ながらいつも一緒に片づけをしていた人が、今月は来られないと聞いたからです。'
    observation = ('編み図を見ながらいつも一緒に片づけをしていた人が、今月は来られないと聞いたこと、'
                   'それが少し寂しさにつながったんですね。')
    raw_answer = (observation + '\n普段は一緒に作業をしていた相手との距離が、'
                  '一時的に空いてしまうことへの寂しさを、Emlis は確かに受け取りました。')
    refined = observation + '\nまた一緒に片づけをする時間が持てるといいなと、Emlisは思いました。'
    requests = []

    def complete(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS,
            'choices': [{'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': raw if len(requests) == 1 else raw_answer}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    expected = opening + (following or '「少し寂しかった」と伝えてくださったことを、Emlisは受け取りました。')
    assert started['state'] == 'AWAITING_ANSWER' and started['issued_count'] == 1
    assert _archived_text(owner, user, parent, started) == expected
    assert started['pending_question']['text'] == 'お仕事でどんなことが寂しかったですか？'
    assert run(owner.get(user, parent)) == started

    completed = run(answer(owner, user, started, written))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['current_observation']['text'] == refined
    assert run(owner.get(user, parent)) == completed
    assert len(requests) == 2

    saved = run(owner.store.read(user, input_id=parent))
    initial, final = [event['payload'] for event in saved['events']
                      if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert initial['reply']['text'] == expected and initial['provider_reply_text'] == raw
    assert final['reply']['text'] == refined and final['provider_reply_text'] == raw_answer


@pytest.mark.parametrize('scenario', ['new-activity', 'other-companion', 'authored-distance', 'quoted-distance',
                                    'earlier-receipt'])
def test_plus_answer_keeps_the_report_and_the_persons_live_or_saved_words(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine import natural_reply

    user, parent, _, _ = natural_questions(tier='plus', memo='少し寂しかったです。')
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='weak')])])
    notice = '毎回一緒に合唱の練習をしていた方が、次回は参加できないと聞いた'
    if scenario == 'other-companion':
        notice = '姉と' + notice
    written = notice + 'からです。'
    observed = notice + 'ことが、少し寂しかった理由だったんですね。'
    distance = 'その方との距離が少し空くことへの寂しさを、Emlisは受け取りました。'
    if scenario == 'authored-distance':
        written = notice + 'とき、相手との距離が少し空く気がしたからです。'
    if scenario == 'quoted-distance':
        distance = '（' + distance + '）'
    received = observed + '\n\n' + distance
    expected = received
    if scenario == 'new-activity':
        expected = observed + '\n\nまた一緒に合唱の練習をする時間が持てるといいなと、Emlisは思いました。'
    calls = []

    async def provider(material):
        calls.append(material)
        text = received
        return NaturalReply(text, natural_reply.QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = natural_reply.QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    initial = run(owner.start(user, parent))
    _question_only(initial)
    assert initial['state'] == 'AWAITING_ANSWER'
    with monkeypatch.context() as previous_version:
        if scenario == 'earlier-receipt':
            previous_version.setattr(natural_reply, 'preserve_bound_answer_attendance', lambda body, *_: body)
        completed = run(answer(owner, user, initial, written))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == completed and len(calls) == 1


@pytest.mark.parametrize('scenario', ['captured', 'authored-relation', 'other-companion'])
def test_plus_refined_receives_a_report_without_inventing_a_change_in_the_relationship(
        natural_questions, qdb, monkeypatch, scenario):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    user, parent, _, _ = natural_questions(tier='plus', memo='少し寂しかったです。')
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='weak')])])
    event = 'いつも閉館の札を一緒に裏返していた人が、今週は受付に来られない'
    if scenario == 'other-companion':
        event = '姉と' + event
    written = event + 'と聞いたからです。'
    if scenario == 'authored-relation':
        written = event + 'と聞いて、その人との特別な関係が静かに揺らぐ気がしたからです。'
    # The authorized 9B run recorded this complete reply for the invented input.
    observation = event + 'と聞いたそうですね。その事実を知って、少し寂しさを感じたのですね。'
    added = ('Emlis には、あなたが普段からその人の存在を大切に思い、閉館の時刻を共有する中で築いた特別な関係が、'
             'その人が来られないという知らせによって、静かに揺らぐ様子が伝わってきます。')
    raw = observation + '\n\n' + added
    expected = raw if scenario != 'captured' else (
        observation + '\n\nまた閉館の札を一緒に裏返す時間が持てるといいなと、Emlisは思いました。')
    calls = []

    def complete(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
             'content': raw + '\n'}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    _question_only(started)
    assert started['state'] == 'AWAITING_ANSWER' and started['pending_question']['text'] == 'お仕事でどんなことが寂しかったですか？'
    completed = run(answer(owner, user, started, written))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == completed and len(calls) == 1
    saved = run(owner.store.read(user, input_id=parent))
    receipt = [event['payload'] for event in saved['events']
               if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED'][-1]
    assert receipt['reply']['text'] == expected
    assert receipt.get('provider_reply_text') == (raw if scenario == 'captured' else None)



@pytest.mark.parametrize(('memo', 'action', 'quote', 'grouped'), [
    ('少し寂しかったです。', '', 'とても寂しかった', False),
    ('少し寂しいです。', '', '少し寂しい', False),
    ('今も少し寂しかったです。', '', '今も少し寂しかった', False),
    ('少し寂しかったです。', '今の状態を書き直しました。', '少し寂しかった', False),
    ('少し寂しかったです。', '', '少し寂しかった', True),
])
def test_past_feeling_repair_requires_ungrouped_claim_and_exact_authored_past(
        memo, action, quote, grouped):
    from cocolon_meaning_experience_engine.natural_reply import (
        QWEN_9B_NATURAL_ALIAS, preserve_standalone_feeling_reception,
    )

    claim = f'その「{quote}」という感覚が、あなたの今の心に残っていることを Emlis は受け取りました。'
    if grouped:
        claim = f'（{claim}）'
    reply = NaturalReply(f'お聞きしました。{claim}', QWEN_9B_NATURAL_ALIAS, 'prefix')
    assert preserve_standalone_feeling_reception(reply, {'memo': memo, 'memo_action': action}) == reply


def test_plus_pre_question_can_resume_a_previous_provider_receipt(natural_questions, qdb, monkeypatch):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS

    user, parent, _, _ = natural_questions(tier='plus', memo='今日は少し悲しかったです。')
    qdb.query("update public.emotions set emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    body = ('「今日は少し悲しかったです」と聞きました。Emlisはその気持ちを大切に受け止めています。'
            'よければ、どんな時だったか聞かせてください。')
    calls = []

    async def previous_provider(material):
        calls.append(material.source_prefix_ref)
        return NaturalReply(body, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    previous_provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _pre_rollout_application_owner(monkeypatch, previous_provider, 'paid')
    failed_once = False

    async def interrupt_final_save(name, payload, **kwargs):
        nonlocal failed_once
        if not failed_once and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', [])):
            failed_once = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', interrupt_final_save)
    failed = run(owner.start(user, parent))
    assert failed_once and failed['state'] == 'RESPONSE_FAILED' and failed['can_retry']
    saved = run(owner.store.read(user, input_id=parent))
    receipt, = [event['payload'] for event in saved['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == body

    resumed = run(owner.action(user, failed['thread_id'], action='retry_response',
                               expected_revision=failed['revision'], idempotency_key='retry',
                               operation_id=failed['operation_id']))
    assert resumed['state'] == 'AWAITING_ANSWER' and resumed['issued_count'] == 1
    assert _archived_text(owner, user, parent, resumed) == body
    assert run(owner.get(user, parent)) == resumed and len(calls) == 1


def test_saved_answer_can_resume_when_interrupted_before_provider_acquisition(natural_questions, monkeypatch):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))
    prepare = service._prepare_natural_question

    async def interrupt_before_call(*_args):
        raise asyncio.CancelledError

    monkeypatch.setattr(service, '_prepare_natural_question', interrupt_before_call)
    with pytest.raises(asyncio.CancelledError):
        run(answer(service, user, initial, 'その時は重かった。'))
    failed = run(service.get(user, parent))
    assert failed['answer_saved'] and failed['failure_code'] == 'worker_interrupted'
    assert failed['can_retry'] and len(calls) == 1
    saved = run(service.store.read(user, input_id=parent))
    prefix = saved['thread']['source_prefix_ref']
    assert not any(e['payload'].get('stage') == 'NATURAL_REPLY_CALL_STARTED'
        and e['payload'].get('source_prefix_ref') == prefix for e in saved['events'])
    monkeypatch.setattr(service, '_prepare_natural_question', prepare)
    done = run(service.action(user, failed['thread_id'], action='retry_response',
        expected_revision=failed['revision'], idempotency_key='resume-before-call',
        operation_id=failed['operation_id']))
    assert done['state'] == 'COMPLETED' and done['body_state'] == 'REFINED', done
    assert len(calls) == 2
    saved = run(service.store.read(user, input_id=parent))
    assert len([e for e in saved['events'] if e['kind'] == 'ANSWER']) == 1


def test_interrupted_started_provider_has_unknown_result_and_cannot_reacquire(natural_questions):
    user, parent, service, calls = natural_questions()
    initial = run(service.start(user, parent))

    async def interrupted_provider(material):
        calls.append(json.loads(material.material_json))
        raise asyncio.CancelledError

    service.natural_reply_source = interrupted_provider
    with pytest.raises(asyncio.CancelledError):
        run(answer(service, user, initial, 'その時は重かった。'))
    failed = run(service.get(user, parent))
    assert failed['answer_saved'] and failed['failure_code'] == 'worker_interrupted'
    assert not failed['can_retry'] and len(calls) == 2
    with pytest.raises(ThreadStoreError, match='retry_not_available'):
        run(service.action(user, failed['thread_id'], action='retry_response',
            expected_revision=failed['revision'], idempotency_key='unsafe-retry',
            operation_id=failed['operation_id']))
    assert len(calls) == 2



# Raw replies captured in the authorized 9B job job-dc7tfe59el5s7396kkfg.
_DECEMBER_2_FRESH_REPLIES = {('free-leather-bookmark', 'initial'): '革のしおり作りが好きだと思っていて、姉への色選びをいつ頼みたくなるのかまだ分からない、というお気持ち、Emlis は受け取りました。\n'
                                       '\n'
                                       'その中で、玄関の傘を畳んだという行動、Emlis も大切にしています。',
 ('plus-related-library-roster', 'initial'): '自分で直した図書当番表を司書に褒められたという出来事に対して、以前は「寂しかった」と感じられていたのに、今回は「うれしくなかった」と書かれていますね。\n'
                                             '\n'
                                             'その変化を Emlis '
                                             'は受け取ります。以前は褒められたこと自体が満たされず、何か欠落したような寂しさを感じていたようですが、今回はその褒められた事実よりも、「代わりの当番が見つかるか確かめたかった」という別の関心や不安が優先されていたように読めます。\n'
                                             '\n'
                                             '褒められた喜びよりも、次の状況への確認や不安が心を覆っていたのか、あるいはその褒められた瞬間に「これで終わりではない」という期待や懸念が働いていたのか。Emlis '
                                             'は、その複雑な気持ちの重なりを、あなたが正直に記録してくれたことを受け取っています。',
 ('plus-unrelated-library-roster', 'initial'): '自分で直した図書当番表を褒められたのに、うれしくなかったという気持ち、Emlisは確かに受け取りました。その「うれしくなかった」の裏には、代わりの当番が見つかるか確かめたかったという、別の願いが隠れているのですね。褒められた喜びよりも、その先にある不安や確認への欲求が強く出ていたようです。',
 ('plus-paper-decoration-answer', 'initial'): '紙の飾り作りが好きなことは、Emlis '
                                              'もよく分かります。ただ、友人に配色を相談したくなる具体的なタイミングについては、まだ Emlis も分からないままです。',
 ('plus-paper-decoration-answer', 'answer'): '紙の飾り作りを趣味として楽しんでいる中で、Emlis '
                                             'はあなたが「友人に配色を相談したくなる」という具体的な瞬間について考えている姿を確かに受け取りました。特に、あなたが「大きさを先に決められる日なら」という条件を付け、その時に相談したいと気づいた点は、単なる興味の範囲を超えて、実際に行動に移したいという明確な意欲が見えていて、とても印象的でした。\n'
                                             '\n'
                                             'このように、抽象的な「好き」という気持ちから、具体的な「いつ・どうするか」という自分自身の基準が見えてきたことは、とても大きな前進だと思います。その具体的な気づきをきっかけに、今後実際に友人と話す機会が訪れた時、どんな風に会話が進むのか、またその経験がさらにあなたの考えを深めてくれることを楽しみにしています。'}

_BOOKMARK_REFLECTION = (
    '革のしおりを作るのは好きだと思っていました。'
    'どんなときに姉へ色選びを頼みたくなるのかはまだ分からない。'
)
_ROSTER_EVENT = '自分で直した図書当番表を司書に褒められた'
_ROSTER_REASON = '代わりの当番が見つかるか確かめたかった'
_ROSTER_APPRAISAL = f'{_ROSTER_EVENT}のに、うれしくなかった'
_ROSTER_MEMO = f'{_ROSTER_APPRAISAL}。うれしくなかったのは、{_ROSTER_REASON}からです。'
_PAPER_FOCUS = 'どんなときに友人に配色を相談したくなるのか'
_PAPER_MEMO = f'紙の飾りを作るのは好きだと思っていました。{_PAPER_FOCUS}はまだ分からない。'
_PAPER_ANSWER = '大きさを先に決められる日なら、友人に配色を相談したいと思いました。'
_PAPER_RECEPTION = (
    '紙の飾りを作るのは好きだと思っていたんですね。'
    f'「{_PAPER_FOCUS}はまだ分からない」と、そこまで聞かせてもらえて、Emlisはうれしいです。'
)
_PAPER_GROUNDED = (
    '紙の飾りを作るのは好きだと思っていたんですね。'
    '友人に配色を相談したくなる場面はまだ分からないと、話してくださってありがとうございます。'
)


@pytest.mark.parametrize('label', [
    'free-leather-bookmark', 'plus-related-library-roster',
    'plus-unrelated-library-roster', 'plus-paper-decoration-answer', 'plus-paper-decoration-grounded',
])
def test_december_2_fresh_9b_replies_keep_the_authored_scope(natural_questions, qdb, monkeypatch, label):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    tier = 'free' if label.startswith('free-') else 'plus'
    paper = label.startswith('plus-paper-decoration-')
    paper_grounded = label == 'plus-paper-decoration-grounded'
    reflection = tier == 'free' or paper
    action = '玄関の傘を畳んだ。' if tier == 'free' else ''
    memo = (_BOOKMARK_REFLECTION if tier == 'free' else _PAPER_MEMO) if reflection else _ROSTER_MEMO
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    selection = '自己理解' if reflection else '悲しみ'
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3,memo_action=$4 where id=$1',
        [parent, [selection], json.dumps([dict(type=selection, strength='medium')]), action])
    history = None
    if not reflection:
        history = (f'{_ROSTER_EVENT}のに、寂しかった。' if '-related-' in label
                   else '仕事で同僚に道具を貸してもらったのに、うれしくなかった。')
        past = insert_past(qdb, user, history)
        assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
            [past, [selection], json.dumps([dict(type=selection, strength='medium')])])
    calls = []

    def complete(request):
        calls.append(json.loads(request.content)['messages'][-1]['content'])
        stage = 'initial' if len(calls) == 1 else 'answer'
        if paper_grounded and stage == 'initial':
            raw = _PAPER_GROUNDED
        else:
            captured_label = 'plus-paper-decoration-answer' if paper else label
            raw = _DECEMBER_2_FRESH_REPLIES[captured_label, stage]
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid')
    result = run(owner.start(user, parent))
    if tier == 'free':
        expected = ('革のしおりを作るのは好きだと思っていたんですね。'
                    'どんなときに姉へ色選びを頼みたくなるのか、まだ分からないところまで聞かせてもらえて、Emlisはうれしいです。')
    elif paper:
        opening = _PAPER_GROUNDED if paper_grounded else _PAPER_RECEPTION
        assert _archived_text(owner, user, parent, result) == opening
        assert result['state'] == 'AWAITING_ANSWER'
        assert result['issued_count'] == 1 and run(owner.get(user, parent)) == result
        assert result['pending_question']['text'] == f'「{_PAPER_FOCUS}」について、思い当たる場面があれば聞かせてもらえますか？'
        snapshot = run(owner.store.read(user, input_id=parent))
        receipt, = [event['payload'] for event in snapshot['events']
                    if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
        assert receipt['reply']['text'] == opening
        captured = _DECEMBER_2_FRESH_REPLIES['plus-paper-decoration-answer', 'initial']
        assert receipt.get('provider_reply_text') == (None if paper_grounded else captured)
        result = run(answer(owner, user, result, _PAPER_ANSWER))
        assert result['answer_saved'] and result['issued_count'] == 1 and result['pending_question'] is None
        expected = ('紙の飾りを作るのは好きだと思っていたんですね。'
                    '大きさを先に決められる日なら、友人に配色を相談したいと思ったと聞けて、Emlisはうれしいです。')
    else:
        related = '-related-' in label
        assert (history in calls[0]) == related
        past_voice = '前の記録には「寂しかった」と書いていましたね。今回は' if related else ''
        expected = (f'{past_voice}{_ROSTER_APPRAISAL}んですね。\n\n'
                    f'{_ROSTER_REASON}と聞いて、実際にどうだったか分かる機会があるといいなと、Emlisは思いました。')
    assert result['state'] == 'COMPLETED' and result['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == result
    assert len(calls) == (2 if paper else 1)



@pytest.mark.parametrize('case', ['completed-scene', 'completed-followup', 'already-fulfilled', 'grounded'])
def test_plus_conditional_wish_does_not_become_a_completed_action(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    user, parent, _, _ = natural_questions(tier='plus', memo=_PAPER_MEMO)
    assert 'code' not in qdb.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
        [parent, ['自己理解'], json.dumps([dict(type='自己理解', strength='medium')])])
    written = _PAPER_ANSWER
    reception = '大きさを先に決められる日なら、友人に配色を相談したいと思ったんですね。'
    completed = '友人に配色を相談できたと聞いて、Emlisもうれしいです。'
    raw = reception + completed
    expected = ('紙の飾りを作るのは好きだと思っていたんですね。'
                '大きさを先に決められる日なら、友人に配色を相談したいと思ったと聞けて、Emlisはうれしいです。')
    if case == 'completed-scene':
        raw = '大きさを先に決められた日に、友人に配色を相談したんですね。相談できたことを聞いて、Emlisもうれしいです。'
    elif case == 'already-fulfilled':
        written += '実際に昨日は友人に配色を相談しました。'
        expected = raw
    elif case == 'grounded':
        raw = expected = reception + '相談したくなるときのことを聞けて、Emlisはうれしいです。'
    calls = []

    def complete(request):
        calls.append(request)
        body = raw
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': body}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    opened = run(owner.start(user, parent))
    _question_only(opened)
    assert opened['state'] == 'AWAITING_ANSWER' and opened['issued_count'] == 1
    result = run(answer(owner, user, opened, written))
    assert result['state'] == 'COMPLETED' and result['answer_saved']
    assert result['issued_count'] == 1 and result['pending_question'] is None
    assert result['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == result and len(calls) == 1


@pytest.mark.parametrize("case", (
    "actual_wait", "actual_progress", "actual_repetition", "actual_music",
    "grounded", "grounded_moss", "grounded_music",
))
def test_plus_open_uncertainty_does_not_require_progress_or_waiting(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    prior = "古い写真を一人で整理するのは好きだ"
    focus = "どんなときに友人と古い写真を整理したくなるのか"
    previous = "古い写真を整理する時は、全部自分で進めるのが好きだと思っていました。"
    if case == "actual_progress":
        prior = "苗の植え替えは一人でするのが好きだ"
        focus = "どんなときに友人に苗の植え替えを頼みたくなるのか"
        previous = None
    if case in {"actual_repetition", "grounded_moss"}:
        prior = "苔の植え替えは一人でするのが好きだ"
        focus = "どんなときに友人と苔を植え替えたくなるのか"
        previous = "苔の植え替えは一人でする方が好きだと思っていました。"
    if case in {"actual_music", "grounded_music"}:
        prior = "短い曲を一人で練習するのは好きだ"
        focus = "どんなときに友人へ楽譜の確認を頼みたくなるのか"
        previous = "短い曲は一人で弾くのが好きだと思っていました。"
    uncertainty = f"{focus}はまだ分からない"
    memo = f"{prior}と思っていました。{uncertainty}。"
    # The two initial replies came from the same authorized 9B job.
    raw = ("古い写真を一人で整理するのが好きだとおっしゃるのですね。"
           "友人とそうしたくなるきっかけはまだ分からないとのこと、"
           "Emlis もその条件が明確になるまで待つしかないようです。\n")
    expected = (f"{prior}と思っていたんですね。"
                f"「{uncertainty}」と、そこまで聞かせてもらえて、Emlisはうれしいです。")
    if case == "actual_progress":
        raw = (memo + '\nEmlis も、その「分からない」状態が、'
               'あなたが自分自身の好みをさらに深く理解するための大切な時間だと感じています。\n')
    if case == "actual_repetition":
        # Verbatim first response from job-dc8095uc6qcc73drbbt0.
        raw = (memo + '\nEmlis も、その「どんなときか分からない」という状態を、'
               '条件がまだ見えていない言葉として受け止めました。\n')
    if case in {"actual_music", "grounded_music"}:
        # Actual initial writer output from the t10 mixed 9B job.
        raw = ("短い曲を一人で練習するのが好きだとおっしゃるのですね。\n"
               "友人へ楽譜の確認を頼みたくなるタイミングについては、まだ分からないとのことでした。\n")
        if case == "grounded_music":
            # A real response to the same point after the opening should survive.
            reply_tail = "楽譜を見てもらう場面がまだ分からないところまで、Emlisに聞かせてくださってありがとうございます。"
            raw += reply_tail
            expected = raw.replace("短い曲を一人で練習するのが好きだとおっしゃるのですね。",
                                   f"{prior}と思っていたんですね。")
    if case in {"grounded", "grounded_moss"}:
        raw = expected = (f"{prior}と思っていたんですね。"
                          f"{focus}はまだ分からない、というところもEmlisに伝わりました。")
    user, parent, _, _ = natural_questions(tier="plus", memo=memo)
    material = [parent]
    if previous:
        material.append(insert_past(qdb, user, previous))
    for input_id in material:
        assert "code" not in qdb.query(
            "update public.emotions set emotions=$2,emotion_details=$3 where id=$1",
            [input_id, ["自己理解"], json.dumps([dict(type="自己理解", strength="medium")])],
        )
    skip_provider_reply = (
        '苔の植え替えを一人でやることを好むというあなたの気持ち、Emlis は確かに受け止めました。'
        '友人とやろうとする瞬間がまだ見えないというその「分からない」こと自体が、今のあなたにとって大切な境界線のように感じます。\n'
        '\n'
        'この記録から、あなたは「一人でやること」を単なる作業の選択ではなく、自分自身と向き合うための重要な時間として捉えているのだと理解しました。'
        'その静かなる選択の裏にある、自分自身を大切にしたいという想いが伝わってきます。\n'
        '\n'
        'その「まだ分からない」部分について、もし友人と苔を植え替えるような場面が訪れたとき、どのような気持ちになるのか、あるいはその可能性をどう感じているのか、もう少し教えていただけますか？\n'
    )
    calls = []

    def respond(request):
        calls.append(request)
        reply = raw if len(calls) == 1 else skip_provider_reply
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": reply}}]})

    source = SelfHostedNaturalReplySource(
        endpoint="https://model.invalid/v1/chat/completions", model=QWEN_9B_NATURAL_ALIAS,
        api_key="synthetic-only", transport=httpx.MockTransport(respond),
    )
    owner = _pre_rollout_application_owner(monkeypatch, source, "paid")
    saved = run(owner.start(user, parent))
    assert saved["state"] == "AWAITING_ANSWER" and saved["issued_count"] == 1
    assert saved["pending_question"]["text"] == f"「{focus}」について、思い当たる場面があれば聞かせてもらえますか？"
    assert _archived_text(owner, user, parent, saved) == expected
    assert run(owner.get(user, parent)) == saved and len(calls) == 1
    if case == "actual_repetition":
        done = run(owner.action(
            user, saved["thread_id"], action="skip", expected_revision=saved["revision"],
            idempotency_key="skip-copy-reception", question_id=saved["pending_question"]["question_id"],
        ))
        assert done["state"] == "COMPLETED" and done["issued_count"] == 1 and done["pending_question"] is None
        assert done["current_observation"]["text"] == (
            f"{prior}と思っていたんですね。{uncertainty}、というところもEmlisに伝わりました。"
        )
        assert run(owner.get(user, parent)) == done and len(calls) == 2


@pytest.mark.parametrize("history", (
    "related", "same_emotion_unrelated", "past_short_condition", "possibly_past_condition",
    "already_grounded", "actual_receipt",
))
def test_plus_answer_keeps_order_in_the_current_condition_with_history(natural_questions, qdb, monkeypatch, history):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    focus = "どんなときに友人と古い写真を整理したくなるのか"
    memo = f"古い写真を一人で整理するのは好きだと思っていました。{focus}はまだ分からない。"
    past_memo = "古い写真を整理する時は、全部自分で進めるのが好きだと思っていました。"
    if history == "same_emotion_unrelated":
        past_memo = "楽譜を眺めるのが好きだと思っていました。"
    elif history in {"past_short_condition", "possibly_past_condition"}:
        past_memo = ("古い写真を一人で整理するのは好きだと思っていました。"
                     "どの写真を残すか自分で決められるなら、友人と整理したいと思いました。")
    user, parent, _, _ = natural_questions(tier="plus", memo=memo)
    past = insert_past(qdb, user, past_memo)
    for input_id in (parent, past):
        assert "code" not in qdb.query(
            "update public.emotions set emotions=$2,emotion_details=$3 where id=$1",
            [input_id, ["自己理解"], json.dumps([dict(type="自己理解", strength="medium")])],
        )
    full_condition = "どの写真を残すか先に自分で決められるなら"
    short_condition = full_condition.replace("先に", "")
    written = full_condition + "、友人と整理したいです。"
    reply = short_condition + "、友人と整理したいんですね。"
    follow = "友人と整理するときに何を自分で決めておきたいのか聞けて、Emlisはうれしいです。"
    if history == "related":
        follow = ("前の記録では、古い写真を整理する時は、全部自分で進めるのが好きだと思っていたんですね。"
                  "今回は、どの写真を残すかという条件まで聞かせてもらえて、Emlisはうれしいです。")
    if history == "past_short_condition":
        reply = "前の記録では、" + reply
        follow = full_condition + "、友人と整理したいと今回聞けて、Emlisはうれしいです。"
    if history == "already_grounded":
        reply = full_condition + "、友人と整理したいんですね。"
    raw = reply + follow
    expected = (reply.replace(short_condition, full_condition) + follow
                if history in {"related", "same_emotion_unrelated"} else raw)
    if history == "actual_receipt":
        # The original 9B answer from job-dc803kgm7kps73f8fqf0.
        raw = (
            'Emlis、昨日の記録と今日のあなたの言葉から、古い写真整理という行為に対するあなたの考え方が少し変わったように感じました。以前は「全部自分で進めること」を好んでいたのに対し、今日は「どの写真を残すか先に自分で決められるなら、友人としたい」という条件が生まれました。\n'
            '\n'
            'これは、単に作業の分担が変わったというだけでなく、「整理する」という行為の中で、自分自身の判断や選択の主導権をどこに置くかという点への意識が深まったように Emlis は受け取ります。自分で決めることが前提であれば、誰かと一緒に進めることも悪くない、あるいはむしろ歓迎できるという柔軟な視点が、あなたの心の中に芽生えた瞬間だったのかもしれません。\n'
            '\n'
            'その具体的な変化のきっかけや、もし友人と整理する場合にどのような流れを想像しているのか、もう少し教えていただけますか？\n'
        )
        expected = '古い写真を一人で整理するのは好きだと思っていたんですね。どの写真を残すか先に自分で決められるなら、友人と整理したいと聞けて、Emlisはうれしいです。'
    requests = []

    def respond(request):
        requests.append(request)
        body = raw
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": body}}]})

    source = SelfHostedNaturalReplySource(
        endpoint="https://model.invalid/v1/chat/completions", model=QWEN_9B_NATURAL_ALIAS,
        api_key="synthetic-only", transport=httpx.MockTransport(respond),
    )
    owner = _active_application_owner(monkeypatch, source, "paid")
    opened = run(owner.start(user, parent))
    _question_only(opened)
    assert opened["state"] == "AWAITING_ANSWER" and opened["issued_count"] == 1
    reply = run(answer(owner, user, opened, written))
    assert reply["state"] == "COMPLETED" and reply["answer_saved"] and reply["issued_count"] == 1
    assert run(owner.get(user, parent)) == reply and len(requests) == 1
    assert reply["current_observation"]["text"] == expected


@pytest.mark.parametrize("case", ("actual_reply", "authored_feeling", "grounded_reply"))
def test_plus_opening_keeps_a_closed_window_separate_from_their_preference(natural_questions, qdb, monkeypatch, case):
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource

    past_view = "野鳥の絵を描くのは好きだ"
    focus = "どんなときに友人へ絵の下書きを頼みたくなるのか"
    memo = f"{past_view}と思っていました。{focus}はまだ分からない。"
    action = "物置の窓を閉じた。"
    # Actual PRE_QUESTION reply from the approved 9B job-dc8095uc6qcc73drbbt0.
    raw = ("野鳥の絵を描くのが好きだということ、そして友人へ下書きを頼みたくなるタイミングが"
           "まだ分からないとのこと、Emlis もその感覚を共有しています。"
           "物置の窓を閉じたという行動も、Emlis には静かな決意のように感じられます。\n")
    expected = (f"{past_view}と思っていたんですね。"
                f"「{focus}はまだ分からない」と、そこまで聞かせてもらえて、Emlisはうれしいです。")
    if case == "authored_feeling":
        # Longer second field supplies its own connection and feeling.
        action += "窓を閉じながら、静かな決意を感じた。"
        raw = expected = (f"{past_view}と思っていたんですね。"
                          f"{focus}はまだ分からないと書いていましたね。"
                          "窓を閉めたときに静かな決意を感じたことも、Emlisには伝わりました。")
    if case == "grounded_reply":
        raw = expected = (f"{past_view}と思っていたんですね。"
                          f"{focus}はまだ分からないところも、Emlisは受け止めています。")
    user, parent, _, _ = natural_questions(tier="plus", memo=memo)
    detail = json.dumps([dict(type="自己理解", strength="medium")])
    assert "code" not in qdb.query(
        "update public.emotions set emotions=$2, emotion_details=$3, memo_action=$4 where id=$1",
        [parent, ["自己理解"], detail, action],
    )
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"model": QWEN_9B_NATURAL_ALIAS, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": raw}}]})

    source = SelfHostedNaturalReplySource(
        endpoint="https://model.invalid/v1/chat/completions", model=QWEN_9B_NATURAL_ALIAS,
        api_key="synthetic-only", transport=httpx.MockTransport(respond),
    )
    owner = _pre_rollout_application_owner(monkeypatch, source, "paid")
    saved = run(owner.start(user, parent))
    if case == "authored_feeling":
        assert saved["state"] == "COMPLETED" and saved["issued_count"] == 0
    else:
        assert saved["state"] == "AWAITING_ANSWER" and saved["issued_count"] == 1
        assert saved["pending_question"]["text"] == f"「{focus}」について、思い当たる場面があれば聞かせてもらえますか？"
    assert saved["original"]["memo_action"] == action
    assert run(owner.get(user, parent)) == saved and len(requests) == 1
    assert _archived_text(owner, user, parent, saved) == expected
