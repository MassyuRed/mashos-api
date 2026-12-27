"""Check that the Premium reply goes no further than the actual issued questions."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import ACK, THREE, _question_only, natural_questions as natural_questions, qdb as qdb
from test_emlis_natural_reply_application import _active_application_owner, _pre_rollout_application_owner
from test_emlis_q2_application import answer, run


def _awaiting_next(dto):
    assert dto['state'] == 'AWAITING_CONTINUE' and dto['can_continue']
    assert not dto['pending_question'] and dto['current_observation'] is None
    assert not any(row['kind'] == 'OBSERVATION' for row in dto['timeline'])


def _finish_here(owner, user, dto):
    if dto['state'] == 'AWAITING_CONTINUE':
        _awaiting_next(dto)
        dto = run(owner.action(user, dto['thread_id'], action='stop',
            expected_revision=dto['revision'], idempotency_key='end-after-answer'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question']
    return dto


@pytest.mark.parametrize(('finish', 'extra'), [
    ('third-answer', 'どんな場面で苦しかったか、もう少し詳しく教えてほしいです。'),
    ('third-answer', 'その後はどうしましたか？'),
    ('third-answer', ''),
    ('skip-third', 'どんな場面で怖かったか、もう少し詳しく教えてほしいです。'),
    ('stop-after-two', 'どんな場面で怖かったか、もう少し詳しく教えてほしいです。'),
])
def test_premium_completion_keeps_answers_without_an_extra_body_question(natural_questions, monkeypatch, finish, extra):
    user, parent, _, _ = natural_questions(tier='premium', memo=THREE)
    written = ['その時は重かった。', 'その時は怖かった。', 'その時は苦しかった。']
    two_answers_reply = '褒められたときは重く、誘われたときは怖かったんですね。'
    three_answers_reply = two_answers_reply + '頼まれたときの苦しさも聞かせてくださったんですね。'
    complete_count = 3 if finish == 'third-answer' else 2
    # The draft omits the initial feelings. Keep the incomplete model text
    # separate from the grounded response shown and subsequently reread.
    draft = three_answers_reply if complete_count == 3 else two_answers_reply
    if extra:
        draft += '\n\n' + extra
    expected = '褒められたときは、嬉しくなくて、重く感じたんですね。'
    expected += ('誘われたときには悲しさと怖さを、頼まれたときには寂しさと苦しさを感じていたんですね。'
                 if complete_count == 3 else '誘われたときは、悲しくて、怖かったんですね。')
    requests = []

    def complete(request):
        requests.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    dto = run(owner.start(user, parent))
    questions = []
    for index, text in enumerate(written[:complete_count], 1):
        _question_only(dto)
        assert not requests
        questions.append(dto['pending_question'])
        dto = run(answer(owner, user, dto, text, f'premium-answer-{index}'))
        if index < complete_count or finish == 'skip-third':
            _awaiting_next(dto)
            assert not requests
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'premium-continue-{index}'))

    if finish == 'skip-third':
        _question_only(dto)
        assert not requests
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
            expected_revision=dto['revision'], idempotency_key='premium-skip-third'))
    elif finish == 'stop-after-two':
        dto = run(owner.action(user, dto['thread_id'], action='stop', expected_revision=dto['revision'],
            idempotency_key='premium-stop-after-two'))

    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == (2 if finish == 'stop-after-two' else 3)
    assert dto['current_observation']['text'] == expected
    assert [row['text'] for row in dto['timeline'] if row['kind'] == 'OBSERVATION'] == [expected]
    assert [event['question_id'] for event in dto['timeline'] if event['kind'] == 'ANSWER'] == [
        question['question_id'] for question in questions]
    assert run(owner.get(user, parent)) == dto
    assert len(requests) == 1

    record = json.loads(requests[-1][-1]['content'])['records'][0]
    if record['active_state'] == 'PENDING':
        answers = [(next(iter(source['fields'].values())), source['ai_question_context'])
                   for source in record['unresolved_sources'] if source['source_role'] == 'SUPPLEMENTAL_ANSWER']
    else:
        answers = [(field['text'], field['ai_question_context'])
                   for field in record['active_fields'] if field['source_role'] == 'SUPPLEMENTAL_ANSWER']
    assert answers == [(text, question['text']) for text, question in zip(written, questions)]


def _decision_owner(monkeypatch):
    def complete(request):
        # A fluent but ungrounded completion must not override the chosen act.
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '責任感から引き受けたのですね。'}}]})
    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, source, 'paid', display_name=None)
    owner.kokoro_comparison_source = None
    return owner


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,expected,open_reason', [
    ('上司に休日出勤を頼まれた。', '返事を保留しました。', '返事を保留した', True),
    ('先輩が返事を保留した。', '', '先輩が返事を保留した', False),
    ('友達に食事に誘われた。', '', '食事に誘われた', False),
    ('友人に映画に誘われた。', '断りました。', '映画の誘いを断った', True),
    ('後輩が断りづらくなるかもしれないと思った。', '返事を保留した。', 'かもしれないと思った', False),
])
def test_keeps_pending_decision_and_owner(natural_questions, qdb, monkeypatch, tier, memo, action, expected, open_reason):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert bool(dto['pending_question']) == (open_reason and tier != 'free')
    if dto['pending_question']:
        _question_only(dto)
        dto = run(answer(owner, user, dto, '後輩が断りづらくなるかもしれないと思ったからです。', 'reason'))
        assert dto['can_continue'] == (tier == 'premium')
        dto = _finish_here(owner, user, dto)
        assert 'かもしれないと思った' in dto['current_observation']['text']
    text = dto['current_observation']['text']
    assert expected in text and '引き受けた' not in text and '責任感' not in text
    assert dto == run(owner.get(user, parent))


@pytest.mark.parametrize('finish', ('answer', 'stop', 'skip'))
@pytest.mark.parametrize('memo,answers,second,third,final', [
    ('上司に休日出勤を頼まれた。返事を保留した。',
     ('後輩が断りづらくなるかもしれないと思ったからです。', '自分も先輩に助けてもらったからです。', 'その時はうれしかったです。'),
     'きっかけ', '先輩に助けてもらった', ('かもしれないと思った', '返事を保留した', 'うれしかった')),
    ('友人から読書会に誘われた。参加することにしました。',
     ('久しぶりに会いたかったからです。', '次の日が仕事のときは参加しません。', '睡眠時間を大切にしています。'),
     '読書会', '次の日が仕事', ('久しぶりに会いたかった', '次の日が仕事のときは参加しない', '睡眠時間を大切に')),
    ('友達に食事に誘われて、断った。',
     ('疲れてたから。', '余裕があるときは行く。', '自分の時間を大切にしてる。'),
     'お誘い', '余裕があるとき', ('疲れていた', '余裕があるときは行く', '自分の時間を大切に')),
    ('同僚に追加の作業を頼まれ、引き受けた。',
     ('仕事だから。', '先約があったら断る。', '先にした約束を大切にしてる。'),
     '返事が変わり', '先約があったら', ('仕事だから追加の作業を引き受けた', '先約があったら断る', '先にした約束を大切に')),
    ('同僚に追加の作業を頼まれ、引き受けた。',
     ('仕事だからです。', '先約があるときは断ります。', '先にした約束を大切にしています。'),
     '返事が変わり', '先約があるとき', ('仕事だから追加の作業を引き受けた', '先約があるときは断る', '先にした約束を大切に')),
    ('上司に休日出勤を頼まれて、引き受けました。',
     ('上司に頼まれたからです。', '仕事だからです。', '予定があるときは断ります。'),
     '仕事の依頼', '返事が変わり', ('上司に頼まれた', '仕事の依頼', '予定があるときは断る')),
])
def test_decision_questions_follow_authored_answers(natural_questions, monkeypatch, finish, memo, answers, second, third, final):
    user, parent, _, _ = natural_questions(tier='premium', memo=memo)
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    first = '休日出勤を頼まれたとき、返事を保留したのはどうしてですか？' if '返事を保留した' in memo else '決め手'
    for n, (expected, written) in enumerate(zip((first, second, third), answers, strict=True), 1):
        _question_only(dto)
        assert expected in dto['pending_question']['text'] and dto['issued_count'] == n
        if n == 3 and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                expected_revision=dto['revision'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, written, f'reply-{n}'))
        assert not dto['pending_question'] and dto == run(owner.get(user, parent))
        if n < 3:
            _awaiting_next(dto)
            stop = n == 2 and finish == 'stop'
            dto = run(owner.action(user, dto['thread_id'], action='stop' if stop else 'continue',
                expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
            if stop:
                break
    text = dto['current_observation']['text']
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == (2 if finish == 'stop' else 3)
    assert '責任感' not in text and '？' not in text
    if finish == 'answer':
        assert all(part in text for part in final)
    else:
        assert final[-1] not in text
    assert dto == run(owner.get(user, parent))


@pytest.mark.parametrize('words', ['母が自分の時間を大切にしてる', '友人は自分の時間を優先してる', '今思えば自分の時間を守りたい'])
def test_decision_value_is_not_inferred_from_another_actor_or_retrospective(words):
    from cocolon_meaning_experience_engine.emlis_question import _DECISION_VALUE
    assert not _DECISION_VALUE.fullmatch(words)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,expected,focus', [
    ('友人に食事に誘われて、行くことにした。', '', '行くことにした', '食事に行くことにした'),
    ('同僚にランチに誘われた。', '行くと返事をした。', '行くと返事をした', 'ランチに行くと返事をした'),
    ('先輩に飲み会に誘われた。', '参加することにしました。', '参加することにした', '飲み会に参加することにした'),
    ('友達に映画に誘われて、行かないことにした。', '', '行かないことにした', '映画に行かないことにした'),
    ('先輩から忘年会に誘われた。', '返事を保留した。', '返事を保留した', '返事を保留した'),
    ('友達に映画に誘われた。', '行きたいと思った。', '行きたいと思った', None),
    ('同僚に飲み会に誘われて、仲良くなりたかったので行くことにした。', '', '仲良くなりたかった', None),
    ('後輩が友人に食事に誘われて、行くことにした。', '', '後輩が友人から食事に誘われて、行くことにした', None),
])
def test_invitation_only_opens_a_question_for_the_writers_unexplained_choice(
        natural_questions, qdb, monkeypatch, tier, memo, action, expected, focus):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, category=array[$3::text], emotion_details=$4 where id=$1',
        [parent, action, '人間関係', json.dumps([dict(type='不安', strength='strong')])])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto == run(owner.get(user, parent))
    if tier == 'free' or not focus:
        assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and dto['issued_count'] == 0
    else:
        _question_only(dto)
        assert dto['pending_question']['text'] == f'{focus}とき、何が決め手になりましたか？'
        dto = run(answer(owner, user, dto, '久しぶりに会いたかったからです。', 'decision'))
        assert dto['can_continue'] == (tier == 'premium')
        dto = _finish_here(owner, user, dto)
        assert '久しぶりに会いたかった' in dto['current_observation']['text']
    text = dto['current_observation']['text']
    assert expected in text and 'とても不安' in text
    assert all(part not in text for part in ('責任感', '引き受けた', '参加した', '行った'))
    assert not dto['pending_question'] and dto == run(owner.get(user, parent))


@pytest.mark.parametrize('memo,action', [
    ('友人に食事に誘われた。', '行けたら行く。'),
    ('友達に映画に誘われた。', '妹は行くことにした。'),
    ('友達に映画に誘われた。', '行くことにしたい。'),
    ('友達に映画に誘われた。', '行った。'),
    ('友達に映画に誘われたら、行くことにしたい。', ''),
    ('友人に映画に誘われた。', '「行く」と妹が答えた。'),
    ('友人に映画に誘われて、行くことにした。', '休みだから。'),
])
def test_outing_requires_explicit_decision_and_no_other_explanation(memo, action):
    from cocolon_meaning_experience_engine.emlis_question import completed_reply
    assert completed_reply(memo, action) is None


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('days', [7, 400])
def test_invitation_keeps_an_accessible_previous_choice_separate_from_todays_reason(
        natural_questions, qdb, monkeypatch, tier, days):
    from test_emlis_natural_reply_application import insert_past

    user, parent, _, _ = natural_questions(tier=tier, memo='友人から読書会に誘われた。')
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1',
                                   [parent, '参加することにしました。'])
    previous = insert_past(qdb, user, '友人から読書会に誘われて、断りました。', days=days)
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    compare = tier == 'premium' or (tier == 'plus' and days == 7)
    assert run(owner.get(user, parent)) == dto
    limit = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    answers = ('久しぶりに会いたかったからです。', '次の日が仕事のときは参加しません。', '睡眠時間を大切にしています。')
    for n, words in enumerate(answers[:limit], 1):
        _question_only(dto)
        assert dto['issued_count'] == n
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        assert run(owner.get(user, parent)) == dto
        if n < 3 and tier == 'premium':
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    snapshot = run(owner.store.read(user, input_id=parent))
    assert [g[0] for g in snapshot['thread']['data'].get('context_guards', [])] == ([previous] if compare else [])
    text = dto['current_observation']['text']
    assert ('誘いを断った' in text) == compare
    assert '責任感' not in text and '参加することにした' in text and '参加した' not in text
    if limit:
        assert '久しぶりに会いたかった' in text
    if tier == 'premium':
        assert '次の日が仕事のときは参加しない' in text and '睡眠時間を大切に' in text


def test_history_comparison_requires_matching_unrevised_original_fields():
    from cocolon_meaning_experience_engine.natural_reply import _earlier_invitation, SOURCE_CONTEXT_VERSION
    original = dict(memo='友人から読書会に誘われて、行くことにした。')
    field = dict(field_path='memo', source_role='ORIGINAL_INPUT', text='友人から読書会に誘われて、断った。')
    now = dict(scope='CURRENT_INPUT', metadata=dict(category=['趣味']), active_state='RESOLVED')
    past = dict(now, scope='PAST_RECORD', active_fields=[field])
    writer = dict(source_context_version=SOURCE_CONTEXT_VERSION, records=[now, past])
    assert '誘いを断った' in _earlier_invitation(None, original, writer=writer)
    for delta in (dict(metadata=dict(category=['仕事'])), dict(correction_targets=['changed']),
                  dict(active_state='PENDING'), dict(source_updates=['updated']),
                  dict(active_fields=[dict(field, source_role='SUPPLEMENTAL_ANSWER')]),
                  dict(active_fields=[dict(field, text='先輩から読書会に誘われて、断った。')]),
                  dict(active_fields=[dict(field, text='友人から飲み会に誘われて、断った。')])):
        assert not _earlier_invitation(None, original, writer=dict(writer, records=[now, dict(past, **delta)]))


@pytest.mark.parametrize('tier,emotion', [
    ('free', '不安'), ('free', '喜び'), ('plus', '喜び'), ('plus', '不安'),
    ('premium', '喜び'), ('premium', '不安')])
def test_role_image_is_not_an_acceptance_or_an_outcome(natural_questions, qdb, monkeypatch, tier, emotion):
    memo = '自治会の集まりで初めて進行役を頼まれたとき、少し胸が高鳴りました。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set category=array[$2::text], emotion_details=$3, emotions=array[$4::text] where id=$1',
        [parent, '人間関係', json.dumps([dict(type=emotion, strength='strong')]), emotion])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    limit = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    assert dto['question_limit'] == limit
    selected = 'とてもうれしかった' if emotion == '喜び' else 'とても不安だった'
    if not limit:
        opening = dto['current_observation']['text']
        assert '自治会の集まりで初めて進行役を頼まれた' in opening and '少し胸が高鳴' in opening
        assert selected in opening and '引き受け' not in opening
    assert run(owner.get(user, parent)) == dto
    details = (
        ('「進行役」と聞いて、どんなことをイメージしましたか？', 'みんなが話しやすいようにする役だと思いました。', '話しやすいようにする役だと思った'),
        ('「みんなが話しやすいようにする役」だとしたら、ご自身はどんなふうに関わりたいですか？', '一人ずつ話を聞きたいです。', '一人ずつ話を聞きたい'),
        ('「一人ずつ話を聞きたい」というお気持ちの中で、大切にしていることは何ですか？', '一人ひとりの意見を大切にしています。', '一人ひとりの意見を大切にしている'))
    ids = []
    for n, (question, words, _) in enumerate(details[:limit], 1):
        _question_only(dto)
        issued = dto['pending_question']
        assert issued and issued['text'] == question and dto['issued_count'] == n
        ids.append(issued['question_id'])
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n == limit:
            text = dto['current_observation']['text']
            assert '責任感' not in text and '引き受けた' not in text and '話しやすくなった' not in text
            assert all(detail in text for _, _, detail in details[:n])
            assert '少し胸が高鳴った' in text and selected in text
        assert not dto['pending_question']
        assert run(owner.get(user, parent)) == dto
        if n < limit:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert len(set(ids)) == dto['issued_count'] == limit
    if limit:
        assert dto['meaning_updated']
    assert [e['question_id'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == ids


@pytest.mark.parametrize('answer_text', [
    '姉はみんなが話しやすいようにする役だと思いました。', 'みんなが話せるようになりました。',
    '話を聞く役かもしれません。', 'すでに話を聞きました。', '最初の説明は間違いです。'])
def test_another_speakers_image_or_a_result_cannot_start_a_role_chain(answer_text):
    from types import SimpleNamespace
    from cocolon_meaning_experience_engine.emlis_question import role_exchange
    fields = dict(memo='勉強会で司会を任されて、心臓がかなりドキドキしました。')
    q = SimpleNamespace(prompt_private='「司会」と聞いて、どんなことをイメージしましたか？',
                        decision=SimpleNamespace(target_kind='PERSONAL_RECEIVED_MEANING'))
    image = '話を聞く役だと思いました。'
    assert role_exchange(fields, [q], [image])[0] == 'role_image'
    assert role_exchange(fields, [q], [answer_text]) is None
    assert role_exchange(fields, [q, q], [image, '一人ずつ話を聞きたいです。']) is None


@pytest.mark.parametrize('tier,age,compare', [
    ('free', 7, False), ('plus', 7, True), ('plus', 400, False), ('premium', 400, True),
])
@pytest.mark.parametrize('answers,next_topic,third_topic,reason,alternative,priority', [
    (('部下として上司の力になりたかったからです。', '同僚からの依頼なら、まず予定を確認します。', '先にした約束を大切にしています。'),
     '別の人から新人研修の資料作り', '上司から新人研修の資料作りを頼まれて、先約と重なっていたら', '上司の力になりたかった', '同僚からの依頼なら、まず予定を確認する', '先にした約束'),
    (('資料作りそのものに興味があったからです。', '予定があるときは断ります。', '家族との時間を大切にしています。'),
     '興味のある仕事', '大切に', '資料作りそのものに興味があった', '予定があるときは断る', '家族との時間'),
    (('頼まれたら引き受けるものだと思っていたからです。', 'はい。', '先約があるときは断ります。'),
     '仕事の依頼', '返事が変わり', '引き受けるものだと思っていた', '仕事の依頼', '先約があるときは断る'),
])
def test_requested_work_decision_preserves_history_and_the_authors_criterion(
        natural_questions, qdb, monkeypatch, tier, age, compare, answers, next_topic, third_topic,
        reason, alternative, priority):
    from test_emlis_natural_reply_application import insert_past

    user, parent, _, _ = natural_questions(tier=tier, memo='上司から新人研修の資料作りを頼まれました。')
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2, emotion_details=$3 where id=$1',
        [parent, '引き受けることにしました。', json.dumps([dict(type='不安', strength='strong')])])
    insert_past(qdb, user, '上司に新人研修の資料作りを頼まれて、断りました。', days=age)
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    limit = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    assert dto == run(owner.get(user, parent))
    if not limit:
        text = dto['current_observation']['text']
        assert '上司' in text and 'とても不安' in text and '新人研修の資料作り' in text
        assert '引き受けることにした' in text and '引き受けた' not in text and '責任感' not in text
        assert ('断った' in text) == compare
    for n, words in enumerate(answers[:limit], 1):
        _question_only(dto)
        assert dto['issued_count'] == n
        assert ('決め手', next_topic, third_topic)[n - 1] in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        assert not dto['pending_question'] and dto == run(owner.get(user, parent))
        if n == limit:
            text = dto['current_observation']['text']
            assert '責任感' not in text and reason in text and ('断った' in text) == compare
        if n < limit:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'next-{n}'))
    assert dto['issued_count'] == limit and dto['state'] == 'COMPLETED'
    assert not dto['pending_question'] and not dto['can_continue']
    if limit == 3:
        assert alternative in text and priority in text


@pytest.mark.parametrize('memo,action,decision', [
    ('課長から展示会の設営を依頼された。', '引き受けないことにした。', '展示会の設営を引き受けないことにした'),
    ('店長から棚卸しを頼まれました。', '断ることにしました。', '棚卸しを断ることにした'),
    ('同僚に会場の準備を頼まれて、引き受けると伝えた。', '', '会場の準備を引き受けると伝えた'),
    ('業務の引き継ぎを断ると決めた。', '', '業務の引き継ぎを断ると決めた'),
    ('上司から資料作りを頼まれました。', '', None),
    ('上司から資料作りを頼まれました。', '引き受けようと思っています。', None),
    ('上司から資料作りを頼まれました。', '先輩が引き受けることにしました。', None),
    ('上司から資料作りを頼まれました。', '資料の確認を引き受けることにしました。', None),
    ('上司から資料作りを頼まれました。', '余裕があったので、引き受けることにしました。', None),
    ('資料作りを頼まれたら、引き受けることにします。', '', None),
    ('上司が資料作りを頼まれて、引き受けることにした。', '', None),
])
def test_requested_work_decision_never_infers_the_response_or_result(memo, action, decision):
    from cocolon_meaning_experience_engine.emlis_question import completed_reply
    bound = completed_reply(memo, action)
    assert (bound[0] if bound else None) == decision


@pytest.mark.parametrize('prior', ['同僚に資料作りを頼まれ、断った。', '上司に会場設営を頼まれ、断った。',
                                   '上司に資料作りを頼まれたら断る。', '上司に資料作りを頼まれて、同僚が断った。'])
def test_unrelated_request_never_supplies_previous_reply(prior):
    from cocolon_meaning_experience_engine.natural_reply import _earlier_invitation, SOURCE_CONTEXT_VERSION
    original = dict(memo='上司に資料作りを頼まれた。', memo_action='引き受けることにした。')
    field = dict(field_path='memo', source_role='ORIGINAL_INPUT', text=prior)
    now = dict(scope='CURRENT_INPUT', metadata=dict(category=['仕事']), active_state='RESOLVED')
    past = dict(now, scope='PAST_RECORD', active_fields=[field])
    writer = dict(source_context_version=SOURCE_CONTEXT_VERSION, records=[now, past])
    assert not _earlier_invitation(None, original, writer=writer)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,emotion,selected,answers,topic,reason,condition,priority', [
    ('今日は一人で過ごすことにした。', '平穏', 'とても穏やか',
     ('仕事で疲れていたからです。', '明日も仕事のときは早く寝ます。', '睡眠時間を大切にしています。'),
     '過ごし方', '仕事で疲れていた', '明日も仕事のときは早く寝る', '睡眠時間を大切に'),
    ('週末の旅行は見送ることにした。', '悲しみ', 'とても悲しい',
     ('家族との約束があったからです。', '先約がないときは行きます。', '家族との時間を大切にしています。'),
     '旅行に行くとしたら', '家族との約束があった', '先約がないときは行く', '家族との時間を大切に'),
    ('来月から朝に走ろうと決めた。', '喜び', 'とてもうれしい',
     ('体を動かしたかったからです。', '雨の日は家で運動します。', '無理なく続けることを大切にしています。'),
     '運動の仕方', '体を動かしたかった', '雨の日は家で運動する', '無理なく続けることを大切に'),
])
def test_daily_choices_remain_decisions_and_use_only_the_stated_reason(
        natural_questions, qdb, monkeypatch, tier, memo, emotion, selected, answers, topic, reason, condition, priority):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set category=array[$2::text], emotions=array[$3::text], emotion_details=$4 where id=$1',
        [parent, '生活', emotion, json.dumps([dict(type=emotion, strength='strong')])])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    if not dto['pending_question']:
        initial = dto['current_observation']['text']
        assert selected in initial and memo[:-1] in initial and reason not in initial and '責任感' not in initial
    assert dto == run(owner.get(user, parent))
    limit = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    for n, words in enumerate(answers[:limit], 1):
        _question_only(dto)
        assert dto['issued_count'] == n
        assert ('と決めたのは、どんな理由からですか？', topic, '大切に')[n - 1] in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        assert not dto['pending_question'] and dto == run(owner.get(user, parent))
        if n == limit:
            assert dto['meaning_updated']
            text = dto['current_observation']['text']
            assert reason in text and memo[:-1] in text and '責任感' not in text
            assert (condition in text) == (n >= 2) and (priority in text) == (n == 3)
        if n < limit:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'next-{n}'))
    assert dto['issued_count'] == limit and dto['state'] == 'COMPLETED'
    assert not dto['pending_question'] and not dto['can_continue']


@pytest.mark.parametrize('text', [
    '明日の朝は中央公園に行こうと決めた。', '日曜日の午後は家に帰ることにした。',
    '私は今日は一人で過ごすことにしました。', '来週から毎日歩こうと決めました。',
    '日曜日は自宅で読書することにした。', '今夜は早く寝ようと決めた。', '明日は外出しないことにしました。',
    '週末は散歩に行くことにした。', '家族との旅行を見送ることにしました。', '読書会には参加しないことにした。',
])
def test_more_than_one_way_to_write_a_daily_decision(text):
    from cocolon_meaning_experience_engine.emlis_question import completed_reply
    event, prompt, _ = completed_reply(text, '')
    assert event.endswith(('ことにした', 'と決めた')) and 'と決めたのは、どんな理由からですか？' in prompt


@pytest.mark.parametrize('memo,action', [
    ('仕事で疲れていたから今日は一人で過ごすことにした。', ''),
    ('今日は一人で過ごすことにした。', '仕事で疲れていたからです。'),
    ('母が明日の朝は中央公園に行こうと決めた。', ''),
    ('明日の朝は中央公園に行こうと決めた。', '友人と待ち合わせているからです。'),
    ('母が今日は一人で過ごすことにした。', ''),
    ('姉は週末の旅行は見送ることにした。', ''),
    ('週末の旅行は見送ることにしたと聞いた。', ''),
    ('今は旅行を見送りたい。', ''), ('一人で過ごしたいと考えた。', ''),
    ('明日から走ろうと決めたら教えてください。', ''), ('朝に走ろうかと思っている。', ''),
    ('来月から朝に走ろうと決めた。', '今朝は走りました。'),
    ('来月から朝に走ろうと決めたのは、健康のためです。', ''),
    ('来月から朝に走ろうと決めた。やっぱりやめた。', ''),
    ('今日は一人で過ごした。', ''), ('来月は走らないかもしれない。', ''),
])
def test_daily_decision_cannot_supply_a_missing_actor_or_strip_a_reason(memo, action):
    from cocolon_meaning_experience_engine.emlis_question import completed_reply
    assert not completed_reply(memo, action)


@pytest.mark.parametrize('event,reason,unrelated', [
    ('今日は一人で過ごすことにした', '仕事で疲れていたからです。', '同僚に頼まれたら断ります'),
    ('週末の旅行を見送ることにした', '気分転換したかったからです。', '先約がなかったら引き受けます'),
    ('資料作りを引き受けることにした', '上司の力になりたかったからです。', '雨の日は家で運動します'),
])
def test_follow_up_does_not_import_a_setting_from_a_different_decision(event, reason, unrelated):
    from cocolon_meaning_experience_engine.emlis_question import _decision_next, decision_boundary
    next_step = _decision_next(event, [reason], True)
    assert next_step and '運動' not in next_step[1]
    assert not decision_boundary(event, unrelated, True)
    assert not _decision_next(event, [reason, unrelated], True)


@pytest.mark.parametrize('case', ['middle', 'second', 'other_actor', 'question_only', 'malformed'])
def test_premium_decision_keeps_saved_answers_when_a_draft_adds_another_question(
        natural_questions, qdb, monkeypatch, case):
    user, parent, _, _ = natural_questions(tier='premium', memo='上司から新人研修の資料作りを頼まれました。')
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, emotions=array[$3::text], emotion_details=$4 where id=$1',
        [parent, '引き受けることにしました。', '喜び', json.dumps([dict(type='喜び', strength='strong')])])
    # Reproduce the question in the middle of a 9B response, with unsupported
    # claims on either side. Retaining just the opening would also be wrong.
    draft = ('責任感から引き受けましたね。家族との時間を確保できるタイミングで、'
             'バランスが取れていたからではないでしょうか。両立できたのですね。')
    written = ['資料作りそのものに興味があったからです。', '予定があるときは断ります。', '家族との時間を大切にしています。']
    if case == 'other_actor':
        written[-1] = '母が家族との時間を大切にしています。'
    elif case == 'question_only':
        draft = '決め手は何ですか？'
    elif case == 'malformed':
        draft = '「決め手は何ですか？両立できたのですね。'
    outputs = [ACK, ACK, draft, draft] if case == 'second' else [draft]
    calls = []

    def complete(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': outputs[len(calls) - 1]}}]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    factory = _pre_rollout_application_owner if case == 'second' else _active_application_owner
    owner = factory(monkeypatch, source, 'paid', display_name=None)
    owner.kokoro_comparison_source = None
    dto = run(owner.start(user, parent))
    questions = []
    for n, words in enumerate(written, 1):
        _question_only(dto)
        questions.append(dto['pending_question']['question_id'])
        pending = dto
        dto = run(answer(owner, user, pending, words, f'reply-{n}'))
        if n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert not dto['pending_question'] and not dto['can_continue'] and dto['issued_count'] == 3
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(zip(questions, written))
    assert dto == run(owner.get(user, parent))
    if case in {'middle', 'second'}:
        assert dto['state'] == 'COMPLETED' and dto['answer_saved']
        text = dto['current_observation']['text']
        assert all(s in text for s in ('資料作りそのものに興味があった', '予定があるときは断る', '家族との時間を大切に'))
        assert all(s not in text for s in ('責任感', '両立', 'タイミング', 'でしょうか', '？'))
        replay = run(answer(owner, user, pending, written[-1], 'reply-3'))
        for key in ('state', 'revision', 'current_observation', 'timeline', 'answer_saved', 'pending_question'):
            assert replay[key] == dto[key]
    else:
        assert dto['state'] == 'RESPONSE_FAILED' and not dto.get('current_observation')
    assert len(calls) == len(outputs)


@pytest.mark.parametrize('tier,third,rendered,previous', [
    ('free', None, None, False),
    ('plus', None, None, False),
    ('premium', '先約があるときは断ります。', '断るという', False),
    ('premium', '先約があれば引き受けると思います。', '引き受けると思っている', False),
    ('premium', '先にした約束を優先します。', '先にした約束を優先する', False),
    ('premium', '家族との約束を大切にしています。', '家族との約束を大切に', True),
])
def test_response_distinguishes_actual_choice_and_hypothetical_conflict(
        natural_questions, qdb, monkeypatch, tier, third, rendered, previous):
    from cocolon_meaning_experience_engine import emlis_question
    from test_emlis_natural_reply_application import insert_past
    task = '説明会で進行役' if not previous else '説明会の進行役'
    memo = '店長から' + ('' if previous else '、') + task + 'を頼まれました。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    prior = insert_past(qdb, user, f'店長に{task}を頼まれて、断りました。')
    for record, strength in [(prior, 'weak'), (parent, 'strong')]:
        assert 'code' not in qdb.query('update public.emotions set emotions=array[$2::text], emotion_details=$3 where id=$1',
            [record, '不安', json.dumps([dict(type='不安', strength=strength)])])
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1',
                                  [parent, '引き受けることにしました。'])

    async def chart(user_id, before, *, current_record, history_start_utc, source_id=None, **kwargs):
        assert user_id == user and source_id in (prior, None)
        return dict(version='emlis.kokoro.comparison.v1', revision='a' * 64, source_id=prior, same_day=False,
                    previous={'不安': 'weak'}, current={'不安': 'strong'})

    owner = _decision_owner(monkeypatch)
    owner.kokoro_comparison_source = chart
    dto = run(owner.start(user, parent))
    assert dto == run(owner.get(user, parent))
    if tier == 'free':
        text = dto['current_observation']['text']
        assert all(x in text for x in ('店長', task, '引き受けることにした', 'とても不安'))
        assert '引き受けた' not in text and '責任感' not in text and '先約' not in text
        assert '断った' not in text and '少しの不安' not in text
    limit = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    boundary = '同僚からの依頼なら、まず予定を確認します。' if previous else '同僚なら、先に予定を見てから決めます。'
    current_step = emlis_question.decision_step

    def previous_third(event, answers, work, **kwargs):
        # Only the third question is historical in this case. Reconstruct
        # the actual second question while checking its saved answer.
        if len(answers) == 2:
            return emlis_question._decision_next(event[0], answers, work)
        return current_step(event, answers, work, **kwargs)

    for n, words in enumerate(('店長の力になりたかったからです。', boundary, third)[:limit], 1):
        _question_only(dto)
        prompt = dto['pending_question']['text']
        final_topic = '予定を確かめるとき' if previous else 'もし店長から進行役を頼まれて、先約と重なっていたら'
        assert ('決め手', '別の人から', final_topic)[n - 1] in prompt
        with monkeypatch.context() as legacy:
            if previous and n == 2:
                # The next prompt is prepared when the answer is saved.
                legacy.setattr(emlis_question, 'decision_step', previous_third)
            dto = run(answer(owner, user, dto, words, f'response-{n}'))
        assert dto == run(owner.get(user, parent))
        if n == limit:
            text = dto['current_observation']['text']
            assert '店長の力になりたかった' in text and '責任感' not in text
            if n == 1:
                assert text.count('そのときより強く') == 1
                assert '少しの不安' not in text
        if n < limit:
            _awaiting_next(dto)
            with monkeypatch.context() as legacy:
                if previous and n == 2:
                    # Emit an already deployed prompt, then restore the new
                    # implementation before GET, answer and final replay.
                    legacy.setattr(emlis_question, 'decision_step', previous_third)
                dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                       idempotency_key=f'continue-{n}'))
            assert dto == run(owner.get(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit
    assert not dto['pending_question'] and not dto['can_continue']
    if third:
        assert rendered in text and '同僚' in text
        assert ('もし店長からの同じ依頼が先約と重なったら' in text) == (not previous)


@pytest.mark.parametrize('why,boundary,work,ask', [
    ('課長の力になりたかったから。', '先輩に頼まれたらスケジュールを確かめます。', True, True),
    ('課長の力になりたかったから。', '先輩から頼まれたら予定を確認してから返事をします。', True, True),
    ('上司の力になりたかったから。', '同僚なら予定を見ます。', True, False),
    ('課長の力になりたかったから。', '課長なら予定を見ます。', True, False),
    ('課長の力になりたかったから。', '同僚なら断ります。', True, False),
    ('課長の力になりたかったから。', '同僚なら予定を見ます。', False, False),
    ('課長の力になりたかったから。', '同僚なら友人が予定を見ます。', True, False),
])
def test_schedule_question_requires_two_distinct_roles_and_the_authors_schedule_check(why, boundary, work, ask):
    from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
    event = completed_reply('課長から会議の資料作りを頼まれ、引き受けた。', '')
    step = decision_step(event, [why, boundary], work)
    assert bool(step and step[0] == 'prior_commitment') == ask


@pytest.mark.parametrize('memo,action,expected', [
    ('上司から、式典で受付を頼まれた。', '断ることにしました。', '式典で受付を頼まれて、断ることにした'),
    ('同僚に研修で、進行役を頼まれた。', '引き受けないことにした。', '引き受けないことにした'),
    ('友達から、飲み会に誘われました。', '断ることにしました。', '飲み会に誘われて、断ることにした'),
    ('家族から、旅行に誘われた。', '参加することにした。', '旅行に誘われて、参加することにした'),
    ('週末は実家に帰ることにした。', '', '実家に帰ることにした'),
    ('仕事帰りに図書館に寄ることにした。', '', '図書館に寄ることにした'),
    ('今日は会社に行かないことにした。', '', '会社に行かないことにした'),
    ('今日は残業しないことにした。', '', '残業しないことにした'),
    ('明日は映画を見に行くことにしました。', '', '映画を見に行くことにした'),
    ('練習に行くか少し迷っている。', '', '練習に行くか少し迷っている'),
    ('明日の朝は中央公園に行こうと決めた。', '', '明日の朝は中央公園に行こうと決めた'),
])
def test_an_open_choice_keeps_qualification_and_asks_one_question(natural_questions, qdb, monkeypatch, memo, action, expected):
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto == run(owner.get(user, parent))
    assert dto['issued_count'] == 1 and dto['pending_question']['text'].count('？') == 1
    assert 'に断る' not in dto['pending_question']['text']
    _question_only(dto)
    dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
        question_id=dto['pending_question']['question_id'], idempotency_key='decline-decision-question'))
    assert dto['state'] == 'COMPLETED' and not dto['answer_saved']
    text = dto['current_observation']['text']
    assert expected in text and '責任感' not in text and '？' not in text


@pytest.mark.parametrize('memo,action,expected', [
    ('同僚が上司から、研修で司会を頼まれた。', '', '同僚の方が上司から'),
    ('同僚から、研修で司会を頼まれた。', '上司が引き受けました。', '上司が引き受けた'),
    ('上司から、式典で受付を頼まれた。', '家族との予定があるので断りました。', '家族との予定があるので、断った'),
    ('課長から、送別会で幹事を頼まれた。', '手伝いたいと思っています。', '手伝いたいと思っている'),
    ('上司から、会議の資料作りを頼まれたら引き受けることにした。', '', '頼まれたら引き受けることにした'),
    ('友人に、映画に誘われたらどうしよう。', '', '誘われたらどうしよう'),
    ('仕事で疲れたから、今日は会社に行かないことにした。', '', '疲れたから、今日は会社に行かないことにした'),
    ('兄が仕事帰りに図書館に寄ることにした。', '', 'お兄さんが仕事帰りに図書館に寄ることにした'),
])
def test_explained_or_nonpersonal_choices_do_not_create_new_motives(natural_questions, qdb, monkeypatch, memo, action, expected):
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto == run(owner.get(user, parent))
    assert dto['issued_count'] == 0 and not dto['pending_question']
    text = dto['current_observation']['text']
    assert expected in text and '責任感' not in text and '？' not in text


@pytest.mark.parametrize('tier,skip', [
    ('free', 0), ('plus', 0), ('premium', 1), ('premium', 2), ('premium', 3), ('premium', 0),
])
def test_listening_choice_keeps_interpretation_separate_from_the_speakers_wishes(
        natural_questions, qdb, monkeypatch, tier, skip):
    user, parent, _, _ = natural_questions(tier=tier, memo='同僚から相談されました。')
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, emotions=array[$3::text], emotion_details=$4 where id=$1',
        [parent, '助言はせずに、話を聞きました。', '不安', json.dumps([dict(type='不安', strength='strong')])])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto == run(owner.get(user, parent))
    if tier == 'free':
        text = dto['current_observation']['text']
        assert all(part in text for part in ('同僚から相談を受けて', '助言はせずに話を聞いた', 'とても不安'))
        assert '求めていない' not in text
    limit = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    chain = [
        ('助言はせずに話を聞いたのはどうして', '助言を求めていないと思ったからです。', '助言を求めていない'),
        ('相手のどんな言葉や様子', '解決策を聞かずに、つらかったことをずっと話していたからです。', '解決策を聞かずに'),
        ('相手が何を求めているかを考えたのは', '相談してくれたので、相手の求めることに応えたかったからです。', '応えたかった'),
    ]
    saved = []
    for n, (expected, words, _) in enumerate(chain[:limit], 1):
        _question_only(dto)
        question = dto['pending_question']
        assert question and expected in question['text'] and question['text'].count('？') == 1
        assert dto['issued_count'] == n
        if n == skip:
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=question['question_id'],
                expected_revision=dto['revision'], idempotency_key=f'skip-{n}'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        saved.append((question['question_id'], words))
        assert dto == run(owner.get(user, parent))
        if n < limit:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == (skip or limit)
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    text = dto['current_observation']['text']
    assert all(part not in text for part in ('責任感', '？', '求めていなかったのですね'))
    assert ('と思っ' in text) == bool(saved)
    for n, (_, _, phrase) in enumerate(chain):
        assert (phrase in text) == (n < len(saved))
    assert dto == run(owner.get(user, parent))


def test_listening_choice_does_not_assume_the_listener_or_invent_an_unanswered_reason():
    from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
    for memo, action in (
        ('姉が友人から相談された。', 'アドバイスは控えた。'),
        ('同僚から相談された。', '上司が助言を控えた。'),
        ('進路の相談を友人にした。', 'アドバイスを聞いた。'),
        ('後輩から相談されたら、助言はせずに話を聞きたい。', ''),
        ('同僚に相談された。', '疲れていたので、助言を控えた。'),
        ('部下から相談されたと聞いた。', '助言を控えた。'),
    ):
        assert completed_reply(memo, action) is None
    event = completed_reply('友人から進路の相談を受けて、アドバイスはしないで話を聞いた。', '')
    assert event and '友人から進路の相談' in event[0]
    answer1 = '友人が話を聞いてほしいだけだと思ったからです。'
    assert '話を聞いてほしいだけだ' in decision_step(event, [answer1], False)[1]
    assert not decision_step(event, ['分かりません。'], False)
    assert not decision_step(event, ['先輩が話を聞いてほしいと思ったから。'], False)
    assert not decision_step(event, [answer1, '先輩がずっと困ったことを話していた。'], False)


def test_listening_choice_starts_from_a_friends_consultation(natural_questions, monkeypatch):
    user, parent, _, _ = natural_questions(tier='premium', memo='友人の相談を聞いて、助言を控えた。')
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    for index, (prompt, words) in enumerate((
        ('助言を控えたのは', 'その人は助言を求めていないと思った。'),
        ('言葉や様子', '解決方法を一度も尋ねず、どんなにつらかったかをずっと話していたから。'),
        ('何を求めているか', '相談してくれたのだから、相手の求めることに応えたかった。'),
    ), 1):
        _question_only(dto)
        assert prompt in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, words, f'answer-{index}'))
        if index < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'next-{index}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['pending_question']
    assert all(word in dto['current_observation']['text'] for word in (
        '助言を控えた', '求めていない', 'と思った', '一度も尋ねず', '応えたかった'))
    assert dto == run(owner.get(user, parent))


@pytest.mark.parametrize('tier,days,compare', [('plus', 7, True), ('plus', 400, False), ('premium', 400, True)])
def test_listening_choice_keeps_earlier_advice_and_current_uncertainty_separate(
        natural_questions, qdb, monkeypatch, tier, days, compare):
    from test_emlis_natural_reply_application import insert_past

    user, parent, _, _ = natural_questions(tier=tier, memo='同僚に相談された。')
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, '助言を控えた。'])
    insert_past(qdb, user, '同僚から相談されて、アドバイスをしました。', days=days)
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    _question_only(dto)
    dto = run(answer(owner, user, dto, '話を聞いてほしいのかなと感じました。', 'answer-1'))
    if tier == 'premium':
        dto = run(owner.action(user, dto['thread_id'], action='continue',
            expected_revision=dto['revision'], idempotency_key='next'))
        assert 'ほしいのかな' in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, '分かりません。', 'answer-2'))
        assert dto['issued_count'] == 2 and '分からない' in dto['current_observation']['text']
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    text = dto['current_observation']['text']
    assert ('以前の記録' in text) == compare and '助言を控えた' in text
    assert '責任感' not in text and 'ほしいのかなと感じた' in text
    assert ('アドバイスをした' in text) == compare
    assert dto == run(owner.get(user, parent))


@pytest.mark.parametrize('change', [
    ('当番を頼まれた', '寂しかった', 'present', '苦しかった'),
    ('当番を頼まれた', '少し寂しかった', 'past', '苦しかった'),
    ('当番を頼まれた', '寂しかった', 'past', '苦しくなかった'),
    ('当番を頼まれた', '寂しかった', 'past', '寂しかった'),
])
def test_paired_reactions_do_not_flatten_a_change_of_time_degree_or_negation(change):
    from cocolon_meaning_experience_engine.answered_observation_scope import _paired_reactions
    assert not _paired_reactions([('誘われた', '悲しかった', 'past', '怖かった'), change])
