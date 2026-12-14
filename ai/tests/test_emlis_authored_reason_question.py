"""The first Emlis question respects the author's reason across the two memo fields."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine import emlis_question
from cocolon_meaning_experience_engine.emlis_answer_update import (
    build_updated_grounded_plan, prepare_emlis_meaning,
)
from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
)
from emlis_thread_service import _request
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_natural_reply_application import _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import answer, run


SCENE = '紙漉きの体験に誘われたのに、寂しかった。'
TIMED_SCENE = '紙漉きの体験に誘われたとき、寂しかった。'
REASON = '寂しかったのは、前に一緒に紙を漉いた姉が今月は来られないからです。'
FINISHED = ('紙漉きに誘われたとき、前に一緒に紙を漉いたお姉さんが今月は来られなくて寂しかったんですね。'
            'また一緒に紙を漉ける日があるといいなと、Emlisも思っています。')
SHORT_FINISHED = ('お姉さんが今月は来られないから、紙漉きに誘われたときも寂しかったんですね。'
                  'その理由まで話してくださって、お誘いがどう届いたかEmlisにも伝わってきました。')
OPENED = '紙漉きに誘われたとき、寂しさがあったんですね。'


@pytest.mark.parametrize(('tier', 'memo', 'action', 'issued'), [
    ('plus', REASON, SCENE, 0),
    ('plus', '私が寂しかった理由は、姉が今月は来られないためです。', SCENE, 0),
    ('plus', SCENE, REASON, 0),
    ('plus', SCENE + 'その理由は、姉が今月は来られないからです。', '', 0),
    ('plus', '妹が寂しかったのは、姉が今月は来られないからです。', SCENE, 1),
    ('plus', '昨日寂しかったのは、姉が紙を漉けなかったからです。', SCENE, 1),
    ('plus', '嬉しかったのは、姉に会えたからです。', SCENE, 1),
    ('plus', f'妹は「{REASON}」と話しました。', SCENE, 1),
    ('plus', REASON + 'ただ、その理由は私には当てはまりません。', SCENE, 1),
    ('plus', 'その理由は、姉が今月は来られないからです。' + SCENE, '', 1),
    ('plus', SCENE + 'その理由は、姉が今月は来られないからです。ただ、その理由は私には当てはまりません。', '', 1),
    ('plus', SCENE + '妹は「その理由は、姉が今月は来られないからです」と話しました。', '', 1),
    ('plus', SCENE + REASON, '', 0),
    ('plus', SCENE + REASON + 'ただ、その理由は私には当てはまりません。', '', 1),
    ('plus', SCENE + REASON + 'これは私ではなく妹の理由です。', '', 1),
    ('plus', SCENE + '妹が寂しかったのは、姉が今月は来られないからです。', '', 1),
    ('plus', SCENE + '昨日寂しかった理由は、姉が紙を漉けなかったからです。', '', 1),
    ('plus', TIMED_SCENE, '', 1),
    ('plus', TIMED_SCENE, REASON, 0),
    ('plus', TIMED_SCENE + REASON, '', 0),
    ('plus', TIMED_SCENE + '妹が寂しかったのは、姉が今月は来られないからです。', '', 1),
    ('free', TIMED_SCENE, '', 0),
    ('free', REASON, SCENE, 0),
    ('free', SCENE + REASON + 'ただ、その理由は私には当てはまりません。', '', 0),
], ids=['thought-reason', 'thought-first-person', 'action-reason', 'same-field-reason',
        'other-actor', 'different-time', 'different-feeling', 'quote', 'withdrawn', 'before-scene',
        'same-field-withdrawn', 'same-field-quote', 'same-field-named', 'same-field-named-withdrawn',
        'same-field-named-attributed', 'same-field-named-other-actor', 'same-field-named-other-time',
        'temporal-link', 'temporal-link-action-reason', 'temporal-link-thought-reason',
        'temporal-link-foreign-reason', 'temporal-link-free', 'free', 'free-withdrawn'])
def test_first_question_uses_authored_reason(natural_questions, qdb, monkeypatch, tier, memo, action, issued):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []
    final_text = FINISHED if REASON in memo or REASON == action else SHORT_FINISHED
    if tier == 'free' and not action:
        final_text = OPENED

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        text = OPENED if data.get('response_purpose', {}).get('stage') == 'PRE_QUESTION' else final_text
        return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == issued
    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    if issued:
        assert not calls and started['current_observation'] is None
        assert started['pending_question']['text'] == '紙漉きの体験に誘われたとき、どんなことに寂しさを感じましたか？'
    else:
        assert started['pending_question'] is None
        assert started['current_observation']['text'] == final_text
        assert calls[0]['current']['memo'] == memo and calls[0]['current']['memo_action'] == action
    original = run(owner.store.read(user, input_id=parent))['original']
    assert original['memo'] == memo and original['memo_action'] == action
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1 - issued


def test_question_issued_before_reason_fix_can_still_be_answered(natural_questions, qdb, monkeypatch):
    user, parent, service, _ = natural_questions(tier='plus', memo=REASON)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, SCENE])
    owner = _pre_rollout_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    with monkeypatch.context() as before_fix:
        before_fix.setattr(emlis_question, '_states_received_reaction_reason', lambda *args, **kwargs: False)
        started = run(owner.start(user, parent))
    question = started['pending_question']
    assert started['issued_count'] == 1 and question is not None
    assert run(owner.get(user, parent)) == started

    authored = 'その時は重かった。'
    completed = run(answer(owner, user, started, authored))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['pending_question'] is None
    assert any(event['kind'] == 'ANSWER' and event['text'] == authored for event in completed['timeline'])
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('action', ['answer', 'skip'])
def test_question_after_withdrawn_reason_can_be_completed_and_reopened(natural_questions, qdb, monkeypatch, action):
    memo = SCENE + REASON + 'ただ、その理由は私には当てはまりません。'
    user, parent, _, calls = natural_questions(tier='plus', memo=memo)
    authored = 'その時は重かった。'
    answer_reply = '紙漉きの体験に誘われたときは、重かったんですね。'

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        return NaturalReply(answer_reply if data.get('current_answers') else OPENED,
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started["current_observation"] is None and not calls
    question_id = started['pending_question']['question_id']
    if action == 'answer':
        completed = run(answer(owner, user, started, authored))
        answered, = [event for event in completed['timeline'] if event['kind'] == 'ANSWER']
        assert (answered['question_id'], answered['text']) == (question_id, authored)
        assert '重かった' in completed['current_observation']['text']
    else:
        completed = run(owner.action(user, started['thread_id'], action='skip',
            expected_revision=started['revision'], idempotency_key='skip-withdrawn-reason',
            question_id=question_id))
        assert not any(event['kind'] == 'ANSWER' for event in completed['timeline'])
        assert completed['current_observation']['text'] == OPENED
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    assert completed['pending_question'] is None
    assert run(owner.get(user, parent)) == completed
    assert len(calls) == 1


@pytest.mark.parametrize('legacy_opening', [False, True], ids=['single-observation', 'legacy-followup'])
def test_normal_9b_answer_receives_the_current_passage_after_a_withdrawal(
        natural_questions, qdb, monkeypatch, legacy_opening):
    memo = SCENE + REASON + 'ただ、その理由は私には当てはまりません。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    authored = 'その時は重かった。'
    follow = 'その重さを、Emlisはあなたに寄り添って受け止めたいです。'
    material = []

    def transport(request):
        messages = json.loads(request.content)['messages']
        material.append(json.loads(messages[-1]['content']))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant',
             'content': OPENED if legacy_opening and len(material) == 1 else follow}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    create_owner = _pre_rollout_application_owner if legacy_opening else _active_application_owner
    owner = create_owner(monkeypatch, source, 'paid')
    first = run(owner.start(user, parent))
    completed = run(answer(owner, user, first, authored))
    assert completed['state'] == 'COMPLETED' and completed['issued_count'] == 1
    if legacy_opening:
        assert material[1:] == [{'問いが指す場面': '紙漉きの体験に誘われた', '今回の本人の言葉': authored}]
        assert authored in completed['current_observation']['text']
        assert follow in completed['current_observation']['text']
    else:
        assert completed['current_observation']['text'] == follow
        writer, = material
        record, = writer['records']
        assert record['scope'] == 'CURRENT_INPUT'
        rows = record['unresolved_sources'] if record['active_state'] == 'PENDING' else record['active_fields']
        bound, = [row for row in rows if row['source_role'] == 'SUPPLEMENTAL_ANSWER']
        assert (bound.get('text') or bound['fields']['memo']) == authored
        assert bound['ai_question_context'] == first['pending_question']['text']
        assert emlis_question.received_question_event(bound['ai_question_context']) == '紙漉きの体験に誘われた'
    assert completed['original']['memo'] == memo
    assert run(owner.get(user, parent)) == completed


_EMBROIDERY_SCENE = '刺繍の見学に誘われたのに、寂しかった。'
_EMBROIDERY_REASON = '寂しかったのは、姉が来られないからです。'
_READING_SCENE = '紙芝居の読み手を頼まれたのに、悲しかった。'


@pytest.mark.parametrize(('tier', 'memo', 'target'), [
    ('free', _EMBROIDERY_SCENE + '嬉しかったのは、図案が届いたからです。', None),
    ('plus', _EMBROIDERY_SCENE + '嬉しかったのは、図案が届いたからです。', '刺繍の見学に誘われた'),
    ('premium', _EMBROIDERY_SCENE + '嬉しかったのは、図案が届いたからです。', '刺繍の見学に誘われた'),
    ('plus', '見本帳を開きました。' + _EMBROIDERY_SCENE + 'その理由は、姉が来られないからです。', None),
    ('premium', '見本帳を開きました。' + _EMBROIDERY_SCENE + _EMBROIDERY_REASON, None),
    ('plus', _EMBROIDERY_SCENE + _EMBROIDERY_REASON + _READING_SCENE, '紙芝居の読み手を頼まれた'),
    ('premium', _EMBROIDERY_SCENE + _EMBROIDERY_REASON + _READING_SCENE, '紙芝居の読み手を頼まれた'),
])
def test_received_question_keeps_the_explanation_and_answer_with_their_scenes(
        natural_questions, qdb, monkeypatch, tier, memo, target):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    written = 'その時は重かった。'
    opening = '刺繍の見学に誘われたときに、寂しかったんですね。'
    follow = f'{target}ときは重かったんですね。そのときのことを聞かせてくれてありがとうございます。'

    async def provider(material):
        body = json.loads(material.material_json)
        return NaturalReply(follow if body.get('current_answers') else opening,
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    first = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == first
    if target is None:
        assert first['state'] == 'COMPLETED' and first['issued_count'] == 0
        return
    question = first['pending_question']
    assert emlis_question.received_question_event(question['text']) == target
    assert 'どんな意味として' not in question['text']
    completed = run(answer(owner, user, first, written))
    assert completed['state'] == 'COMPLETED' and not completed['can_continue']
    assert completed['issued_count'] == 1 and completed['pending_question'] is None
    entry, = [event for event in completed['timeline'] if event['kind'] == 'ANSWER']
    assert (entry['question_id'], entry['text']) == (question['question_id'], written)
    assert completed['current_observation']['text'] == follow
    assert run(owner.get(user, parent)) == completed


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_retry_uses_the_stored_answer_after_legacy_scene_binding_failure(natural_questions, qdb, monkeypatch, tier):
    memo = _EMBROIDERY_SCENE + _EMBROIDERY_REASON + _READING_SCENE
    user, parent, service, calls = natural_questions(tier=tier, memo=memo)
    owner = _pre_rollout_application_owner(monkeypatch, service.natural_reply_source, 'paid')
    first = run(owner.start(user, parent))
    question_id = first['pending_question']['question_id']
    assert '紙芝居' in first['pending_question']['text']
    select = emlis_question.question_candidate

    # The old answer validator reconstructed the first event in source order.
    def replay_in_source_order(*args, **kwargs):
        kwargs.pop('replay_received_target', None)
        return select(*args, **kwargs)

    with monkeypatch.context() as legacy:
        legacy.setattr(emlis_question, 'question_candidate', replay_in_source_order)
        failed = run(answer(owner, user, first, 'その時は重かった。'))
    assert failed['state'] == 'RESPONSE_FAILED' and failed['answer_saved']
    assert run(owner.get(user, parent))['can_retry'] and len(calls) == 1
    stored = run(owner.store.read(user, input_id=parent))
    from emlis_thread_service import _retryable_received_scene_answer
    assert _retryable_received_scene_answer(stored)
    for excluded in (
            {**stored, 'tier': 'free'},
            {**stored, 'events': stored['events'] + [stored['events'][-1]]},
            {**stored, 'thread': {**stored['thread'], 'current_meaning_event_id': 'existing'}}):
        assert not _retryable_received_scene_answer(excluded)

    def retry():
        return run(owner.action(user, failed['thread_id'], action='retry_response',
            expected_revision=failed['revision'], idempotency_key='retry-saved-scene-answer',
            operation_id=failed['operation_id']))

    done = retry()
    assert done['state'] == 'COMPLETED' and '重かった' in done['current_observation']['text']
    assert run(owner.get(user, parent)) == done
    assert retry()['revision'] == done['revision']
    assert [(r['question_id'], r['text']) for r in done['timeline'] if r['kind'] == 'ANSWER'] == [
        (question_id, 'その時は重かった。')]
    assert done['issued_count'] == 1 and len(calls) == 2


@pytest.mark.parametrize('raw', [
    ('温室の水やりを頼まれた時、少し不安だったんですね。その不安の背景には、'
     '「温室を一人で開けたことがなかったから」という理由があったようです。\n\n'
     '頼まれたからといって、すぐに「重かった」と感じたり、一人で開けることに怯えたりするのは'
     '自然な反応だと思います。初めてのことだから、その重みを実感したのでしょう。'
     'Emlis は、その時のあなたの慎重な気持ちと、初めてのことへの少しの戸惑いを理解しました。'),
    ('温室の水やりを頼まれた時、少し怖かったんですね。鉢の数を先に数えて、その時は重かったそうです。'
     '温室を一人で開けたことがなかったからです。\n\n'
     'Emlis は、初めて一人で開けた温室の重さが、あなたの不安を形にしたのだと受け止めました。'),
], ids=['reassigned-to-opening-feeling', 'physical-weight'])
def test_plus_answer_keeps_the_authored_reason_on_the_issued_occasion(natural_questions, qdb, monkeypatch, raw):
    memo = '温室の水やりを頼まれたとき、少し怖かったです。'
    action = '鉢の数を先に数えました。'
    authored = 'その時は重かった。温室を一人で開けたことがなかったからです。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    def provider(request):
        wire = json.loads(request.content)
        calls.append(wire)
        text = raw if authored in wire['messages'][-1]['content'] else '温室の水やりを頼まれたとき、少し怖かったんですね。'
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    started = run(owner.start(user, parent))
    question = started['pending_question']
    assert not calls and started['current_observation'] is None
    assert question['text'] == '温室の水やりを頼まれたとき、どんなことに少し怖さを感じましたか？'
    final = run(answer(owner, user, started, authored))
    assert final['state'] == 'COMPLETED' and final['issued_count'] == 1 and final['pending_question'] is None
    entry, = [event for event in final['timeline'] if event['kind'] == 'ANSWER']
    assert (entry['question_id'], entry['text']) == (question['question_id'], authored)
    assert final['current_observation']['text'] == (
        '温室の水やりを頼まれたときは、重かったんですね。'
        '「温室を一人で開けたことがなかったから」と、そこまで聞かせてくださってありがとうございます。')
    assert final['original']['memo'] == memo and final['original']['memo_action'] == action
    assert run(owner.get(user, parent)) == final
    assert len(calls) == 1


@pytest.mark.parametrize('written_reason,action,raw,changed', [
    ('', '鉢の数を先に数えました。',
     '温室の水やりを頼まれたとき、少し怖かったんですね。'
     'その不安な気持ちを抱えながら、まずは鉢の数を数えるという行動で、状況を整理しようとしたのを感じます。'
     '\n\nEmlisには、その「少しの不安」が、未知の作業に対する自然な防衛反応として、とてもよく理解できます。'
     '数えることで、少しは安心できたかもしれませんね。', True),
    ('怖かったのは、温室を一人で開けたことがなかったからです。', '鉢の数を先に数えました。',
     '温室の水やりを頼まれたとき、一人で開けることがなかった温室に少し怖かったけれど、'
     '鉢の数を先に数えることで気持ちを整理したんですね。'
     'その「数える」という行動が、不安を前にしてあなたが取った最初のステップとして、とても大切に受け止めました。', True),
    ('', '気持ちを整理するために鉢の数を先に数えました。',
     '温室の水やりを頼まれたとき、少し怖かったんですね。鉢の数を先に数えることで気持ちを整理したんですね。', False),
    ('', '鉢の数を先に数えました。',
     '温室の水やりを頼まれたとき、少し怖かったんですね。鉢の数を先に数えたことも聞かせてくださり、ありがとうございます。', False),
], ids=['open-recorded', 'closed-recorded', 'authored-purpose', 'grounded'])
def test_plus_initial_preserves_action_without_unwritten_motive(
        natural_questions, qdb, monkeypatch, written_reason, action, raw, changed):
    memo = '温室の水やりを頼まれたとき、少し怖かったです。' + written_reason
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    if changed:
        cause = '温室を一人で開けたことがなかったから、' if written_reason else ''
        assert _archived_text(owner, user, parent, saved) == (
            f'{cause}温室の水やりを頼まれたときは、少し怖かったんですね。鉢の数を先に数えましたね。')
    else:
        assert _archived_text(owner, user, parent, saved) == raw
    assert saved['issued_count'] == (0 if written_reason else 1)
    assert (saved['original']['memo'], saved['original']['memo_action']) == (memo, action)
    assert run(owner.get(user, parent))['current_observation'] == saved['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize('related,raw', [
    (True, '講師から編み目を褒められたという出来事ですが、その時感じたのは「寂しさ」から「嬉しさ」ではなく'
           '「嬉しくなかった」という複雑な気持ちでしたね。\n\n昨日は褒められた事実自体が寂しさを呼び、'
           '今日は褒められたことへの期待が「持ち手を自分で直せるか先に確かめたい」という不安や焦りへと変わりました。'
           'どちらも褒められたことに対する、自分自身への厳しさや、まだ完成していないことへの懸念が表れているように感じます。'),
    (False, '竹の籠の編み目を褒められた時、嬉しくなかったという気持ち、Emlisは確かに受け取りました。'
            '講師の言葉が嬉しくない理由が「持ち手を自分で直せるか先に確かめたかったから」ということですね。'
            '褒められる喜びよりも、自分の技術や完成度を自分で確かめたいという、より大きな欲求や焦りが先に立っていたのですね。'
            'その「嬉しくない」感情の裏側にある、自分自身への厳しさや、まだ手放せない想いを感じます。'),
], ids=['related-recorded', 'unrelated-recorded'])
def test_plus_initial_keeps_a_written_verification_without_inventing_a_trait(
        natural_questions, qdb, monkeypatch, related, raw):
    event = '竹の籠の編み目を講師に褒められた'
    reason = '持ち手を自分で直せるか先に確かめたかった'
    memo = f'{event}のに、嬉しくなかった。嬉しくなかったのは、{reason}からです。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    insert_past(qdb, user, f'{event}のに、寂しかった。' if related else '商店街の福引きが終わっていて、寂しかった。')
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    assert saved['issued_count'] == 0
    assert saved['original']['memo'] == memo
    text = saved['current_observation']['text']
    assert f'{event}のに、嬉しくなかったんですね。' in text
    assert reason in text
    assert ('前の記録には「寂しかった」' in text) is related
    assert all(word not in text for word in ('厳しさ', '焦り', '期待', '福引き'))
    assert run(owner.get(user, parent))['current_observation'] == saved['current_observation']
    assert len(calls) == 1


LATER_EVENT = '担当の交代を伝えられた'
LATER_FEELING = LATER_EVENT + '直後、少し寂しかった。'


@pytest.mark.parametrize(('tier', 'memo', 'action', 'issued'), [
    ('plus', LATER_FEELING, '', 1),
    ('plus', LATER_EVENT + '直後に少し寂しかった。', '', 1),
    ('plus', LATER_EVENT + '際に少し寂しかった。', '', 1),
    ('plus', LATER_EVENT + 'ときに少し寂しかった。', '', 1),
    ('plus', '受付の際に' + LATER_EVENT + 'とき、少し寂しかった。', '', 1),
    ('plus', LATER_FEELING, '寂しかったのは、今の班でもう一度発表したかったからです。', 0),
    ('plus', LATER_FEELING + '寂しかったのは、今の班でもう一度発表したかったからです。', '', 0),
    ('plus', '妹は' + LATER_EVENT + '直後、少し寂しかったそうです。', '', 0),
    ('plus', LATER_EVENT + '直後、机を片づけた。', '', 0),
    ('plus', LATER_EVENT + '直後、少し嬉しかった。', '', 0),
    ('free', LATER_FEELING, '', 0),
], ids=['plus-open', 'plus-without-comma', 'occasion-without-comma', 'time-without-comma', 'nested-time',
        'explicit-reason-in-action', 'explicit-reason-in-memo', 'reported-appraisal',
        'action-without-appraisal', 'positive-appraisal', 'free'])
def test_temporally_bound_received_appraisal_followup(natural_questions, qdb, monkeypatch, tier, memo, action, issued):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        return NaturalReply('そのときのことを聞かせてくださり、ありがとうございます。',
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == issued
    assert started['state'] == ('AWAITING_ANSWER' if issued else 'COMPLETED')
    assert run(owner.get(user, parent)) == started
    if issued:
        question = started['pending_question']
        event = memo.partition('伝えられた')[0] + '伝えられた'
        assert emlis_question.received_question_event(question['text']) == event
        assert 'どんな意味として' not in question['text']
        written = '今の班で最後まで発表したかったので、寂しかったです。'
        done = run(answer(owner, user, started, written))
        assert (done['state'], done['issued_count'], done['pending_question']) == ('COMPLETED', 1, None)
        assert any(event['kind'] == 'ANSWER' and event['text'] == written for event in done['timeline'])
        assert run(owner.get(user, parent)) == done
    else:
        assert started['pending_question'] is None
    assert len(calls) == 1


DIRECT_MEMO = '担当の交代を伝えられた直後、少し寂しかった。'
DIRECT_ACTION = '班の資料を机に置きました。'
DIRECT_RAW = ('担当の交代を伝えられた直後、少し寂しかったという気持ち、Emlis は確かに受け取りました。'
              'その寂しさを抱えたまま、班の資料を机に置いたその一瞬の重みも、あなたの記録から伝わってきます。')


@pytest.mark.parametrize(('explanation', 'action', 'issued', 'expected'), [
    ('', DIRECT_ACTION, 1,
     '担当の交代を伝えられた直後、少し寂しかったんですね。班の資料を机に置きましたね。'),
    ('寂しかったのは、今の班でもう一度発表したかったからです。', DIRECT_ACTION, 0,
     '今の班でもう一度発表したかったから、担当の交代を伝えられた直後、少し寂しかったんですね。'
     '班の資料を机に置きましたね。'),
    ('', 'その寂しさを抱えたまま、班の資料を机に置きました。その一瞬は重かったです。', 1, DIRECT_RAW),
], ids=['carried-feeling-unwritten', 'authored-cause', 'authored-continuity'])
def test_plus_initial_preserves_received_time_and_an_independent_action(
        natural_questions, qdb, monkeypatch, explanation, action, issued, expected):
    memo = DIRECT_MEMO + explanation
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': DIRECT_RAW}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _pre_rollout_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    started = run(owner.start(user, parent))
    assert (started['issued_count'], _archived_text(owner, user, parent, started)) == (issued, expected)
    assert started['original']['memo'] == memo and started['original']['memo_action'] == action
    assert run(owner.get(user, parent)) == started
    assert len(calls) == 1


@pytest.mark.parametrize(('tier', 'memo', 'action', 'event'), [
    ('plus', '合唱のまとめを頼まれたのに、少し重かった。', '', '合唱のまとめを頼まれた'),
    ('plus', '予定の表を一枚印刷しました。', '手伝いに誘われた際に少し怖かった。', '手伝いに誘われた'),
    ('plus', '係の交代を知らされた直後、少し寂しかった。', '', '係の交代を知らされた'),
    ('plus', '展示を任されたとき、少し怖かった。', '', '展示を任された'),
    ('plus', '来週の発表に誘われたあと、少し怖かった。', '', '来週の発表に誘われた'),
    ('plus', '会議の担当を伝えられた直後、少し不安でした。', '', '会議の担当を伝えられた'),
    ('plus', '私の手紙に返事が来たとき、悲しかった。', '', '私の手紙に返事が来た'),
    ('plus', '妹の手紙に返事が来たとき、悲しかった。', '', None),
    ('plus', 'お礼の手紙に返事が来たとき、悲しかった。', '', None),
    ('plus', '会議の担当を伝えられた直後、少し不安でした。'
     '不安だったのは、準備の時間がなかったからです。', '', None),
    ('plus', '会議の担当を伝えられた直後、少し不安でした。',
     '不安だったのは、準備の時間がなかったからです。', None),
    ('plus', '妹は展示を任されたあと、少し怖かったそうです。', '', None),
    ('plus', '役員が展示を任されたのに、少し怖かった。', '', None),
    ('plus', '役員が合唱のまとめを頼まれたのに、少し重かった。', '', None),
    ('plus', '展示を任されたあと、古い額縁を戻しました。', '', None),
    ('free', '展示を任されたあと、少し怖かった。', '', None),
], ids=['whole-reception-clause', 'action-field-reaction', 'informed', 'assigned', 'after-link', 'nominal-feeling',
        'own-reply', 'someone-elses-reply', 'no-reply-recipient', 'nominal-reason-in-memo',
        'nominal-reason-in-action', 'foreign-actor', 'other-actor-assignment', 'unclear-action-actor',
        'no-feeling', 'free'])
def test_plus_question_follows_an_authored_received_scene(natural_questions, qdb, monkeypatch, tier, memo, action, event):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])

    async def provider(material):
        return NaturalReply('聞かせてくださったことを受け取りました。',
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == int(event is not None)
    if event:
        assert emlis_question.received_question_event(started['pending_question']['text']) == event
        assert 'どんな意味として' not in started['pending_question']['text']
        received = 'その時は、準備の時間が短いと感じました。'
        completed = run(answer(owner, user, started, received))
        assert (completed['state'], completed['issued_count'], completed['pending_question']) == ('COMPLETED', 1, None)
        assert run(owner.get(user, parent)) == completed
    else:
        assert started['pending_question'] is None and run(owner.get(user, parent)) == started


def test_plus_questions_a_precise_polite_uncertainty(natural_questions, qdb, monkeypatch):
    memo = '今は、どんな相手だと話したくなるか、自分でもまだ分かりません。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query("""update public.emotions set emotions=array['自己理解'],
        emotion_details='[{"type":"自己理解","strength":"medium"}]' where id=$1""", [parent])

    async def provider(material):
        return NaturalReply('話したくなる相手について、考えているんですね。',
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == 1
    assert started['pending_question']['text'] == '「どんな相手だと話したくなるか」について、思い当たる場面があれば聞かせてもらえますか？'
    assert run(owner.get(user, parent)) == started


@pytest.mark.parametrize(('tier', 'memo', 'action', 'event'), [
    ('plus', '稽古の代役を頼まれた瞬間に、少し怖かった。', '', '稽古の代役を頼まれた'),
    ('plus', '放送の当番を頼まれた後で、少し怖かった。', '', '放送の当番を頼まれた'),
    ('plus', '見学の担当を知らされた場面で、少し寂しかった。', '', '見学の担当を知らされた'),
    ('plus', '送迎を引き受けるよう頼まれた途端に少し怖かった。', '', '送迎を引き受けるよう頼まれた'),
    ('plus', '模擬店の会計を依頼されたとき、少し怖かった。', '', '模擬店の会計を依頼された'),
    ('plus', '放送の進行係に指名された直後、少し不安でした。', '', '放送の進行係に指名された'),
    ('plus', '発表順の変更を知らされた際、少し緊張しました。', '', '発表順の変更を知らされた'),
    ('plus', '同僚に訪問を頼まれたとき、少し不安になりました。', '', '同僚に訪問を頼まれた'),
    ('plus', '先週、勉強会の発表を頼まれたとき、少し怖かった。', '', '先週、勉強会の発表を頼まれた'),
    ('plus', '展示会の司会を任された。そのとき、少し怖かった。', '', '展示会の司会を任された'),
    ('plus', '清掃の当番を頼まれた。そのとき、少し寂しかった。', '本を棚に戻しました。', '清掃の当番を頼まれた'),
    ('plus', '駅の案内係を任された途端、少し怖かった。怖かったのは、駅で案内するのが初めてだったからです。', '', None),
    ('plus', '同僚に訪問を頼まれたとき、少し不安になりました。不安になったのは、面会したことがないからです。', '', None),
    ('plus', '発表順の変更を知らされた際、少し緊張しました。', '緊張したのは、話す時間が短くなったからです。', None),
    ('plus', '展示会の司会を任された。そのとき、少し怖かった。'
     '怖かったのは、最初に話す内容が決まっていなかったからです。', '', None),
    ('plus', '展示会の司会を任された。そのとき、少し怖かった。', '怖かったのは、原稿が手元にないからです。', None),
    ('plus', '展示会の司会を任された。帰宅してから、少し怖かった。', '', None),
    ('plus', '妹は展示会の司会を任された。そのとき、少し怖かったそうです。', '', None),
    ('plus', '部長が作業の進行係に指名された直後、少し不安だったそうです。', '', None),
    ('plus', 'もし稽古の代役を頼まれた瞬間に、少し怖くなったらどうするか考えた。', '', None),
    ('plus', '放送の当番を頼まれた瞬間、放送室の場所を書き留めました。', '', None),
    ('free', '稽古の代役を頼まれた瞬間に、少し怖かった。', '', None),
], ids=['moment', 'after', 'occasion', 'onset', 'requested', 'nominated', 'nervous', 'became-anxious',
        'authored-date', 'separate-reaction', 'separate-reaction-and-action', 'timed-known',
        'anxiety-known', 'nerves-known', 'paired-reason-in-memo', 'paired-reason-in-action',
        'separate-time', 'reported-actor', 'third-party', 'hypothetical', 'action-only', 'free'])
def test_plus_uses_the_authored_time_and_reaction_to_choose_a_question(
        natural_questions, qdb, monkeypatch, tier, memo, action, event):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    async def provider(material):
        calls.append(material)
        return NaturalReply('聞かせてくださったことを受け取りました。',
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == int(event is not None)
    assert (started['original']['memo'], started['original']['memo_action']) == (memo, action)
    assert run(owner.get(user, parent)) == started
    if event is None:
        assert started['state'] == 'COMPLETED' and started['pending_question'] is None and len(calls) == 1
        return
    question = started['pending_question']
    assert emlis_question.received_question_event(question['text']) == event
    assert 'どんな意味として' not in question['text']
    answered = 'その時は、準備の時間が足りるか分からなかったです。'
    completed = run(answer(owner, user, started, answered))
    assert (completed['state'], completed['issued_count'], completed['pending_question']) == ('COMPLETED', 1, None)
    entry, = [event for event in completed['timeline'] if event['kind'] == 'ANSWER']
    assert (entry['question_id'], entry['text']) == (question['question_id'], answered)
    assert run(owner.get(user, parent)) == completed
    assert len(calls) == 1


BASKET_APPRAISAL = '竹の籠の編み目を講師に褒められたのに、嬉しくなかった。'
BASKET_PRIOR = '竹の籠の編み目を講師に褒められたのに、寂しかった。'
BASKET_CHECK = '持ち手を自分で直せるか先に確かめたかった'
BASKET_WRITTEN_EFFORT = '何度も編み直した持ち手を自分で直せるか先に確かめたかった'
BASKET_WRITTEN_GOAL = '完成度に対する確実性を求めて、持ち手を自分で直せるか先に確かめたかった'
BASKET_OPENING = '竹の籠の編み目を講師に褒められたのに、嬉しくなかったんですね。'
BASKET_GROUNDED_GOAL = (BASKET_OPENING + '完成度に対する確実性を求めて、'
                       '持ち手を自分で直せるか先に確かめたかったことも聞かせてくださいましたね。')


@pytest.mark.parametrize(('previous', 'reason', 'draft', 'repair'), [
    (BASKET_PRIOR, BASKET_CHECK,
     '前回は「寂しかった」と感じ、今回は「嬉しくなかった」と記録されていますね。'
     '完成度に対する確実性を求める思いが働いて、内なる問いが、その瞬間の感情を覆い隠しているのかもしれません。'
     'Emlis は、その「確かめたい」という強い意欲を尊重します。', True),
    (BASKET_PRIOR, BASKET_CHECK,
     '昨日の寂しさは誰かと共有したいという切なさだったのに対し、'
     '今回は自分自身の技術への確信や完成への欲求が優先されていたように受け取れます。', True),
    ('', BASKET_CHECK,
     '褒められたこと自体は嬉しいはずなのに、持ち手を自分で直せるか先に確かめたいという'
     '不安や焦りが、その喜びを覆い隠していたのですね。', True),
    (BASKET_PRIOR, BASKET_WRITTEN_EFFORT,
     '今回は、何度も編み直した持ち手を自分で直せるか確かめたかったのですね。'
     'その場の不安や焦りがあなたの喜びを覆い隠していたのでしょう。', True),
    (BASKET_PRIOR, BASKET_CHECK,
     '前回と今回の言葉が重なり、自分自身への期待や確認が満たされなかったことへの落胆が表れています。', True),
    ('', BASKET_CHECK,
     '褒められた瞬間の喜びよりも、自分の技術や完成度に対する不安や確認の欲求が先に立ち、'
     'その結果として嬉しさが薄れてしまったのですね。', True),
    ('', '不安や確認の欲求が先に立ち、' + BASKET_CHECK,
     BASKET_OPENING + '不安や確認の欲求が先に立ち、' + BASKET_CHECK + 'のですね。', False),
    ('', '期待が満たされなかったことへの落胆もあり、' + BASKET_CHECK,
     BASKET_OPENING + '期待が満たされなかったことへの落胆もあり、' + BASKET_CHECK + 'のですね。', False),
    ('', BASKET_WRITTEN_GOAL, BASKET_GROUNDED_GOAL, False),
    (BASKET_PRIOR, BASKET_WRITTEN_GOAL,
     BASKET_GROUNDED_GOAL + '自分の技術への不安や確認への焦りがあったようですね。', True),
], ids=['paired-response', 'legacy-response', 'current-record-only', 'authored-effort',
        'unwritten-disappointment', 'unwritten-anxiety', 'written-anxiety', 'written-disappointment',
        'authored-goal', 'authored-goal-with-unwritten-feeling'])
def test_plus_preserves_the_authored_goal_or_effort_in_history_verification(
        natural_questions, qdb, monkeypatch, previous, reason, draft, repair):
    memo = BASKET_APPRAISAL + f'嬉しくなかったのは、{reason}からです。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    if previous:
        insert_past(qdb, user, previous)
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    saved = run(owner.start(user, parent))
    text = saved['current_observation']['text']
    if repair:
        prior = '前の記録には「寂しかった」と書いていましたね。今回は' if previous else ''
        assert text == (prior + BASKET_OPENING + f'\n\n{reason}と聞いて、'
                        '実際にどうだったか分かる機会があるといいなと、Emlisは思いました。')
    else:
        assert text == draft
    assert saved['original']['memo'] == memo
    assert saved['issued_count'] == 0 and saved['pending_question'] is None
    assert run(owner.get(user, parent)) == saved
    assert len(calls) == 1
    records = json.loads(calls[0]['messages'][-1]['content'])['records']
    assert [record['scope'] for record in records] == (['CURRENT_INPUT', 'PAST_RECORD'] if previous else ['CURRENT_INPUT'])


OPEN_READING = ('講座の途中で流れていた音楽が止まりました。窓側の机で前より落ち着いて読めました。'
                'その理由は自分でもまだ分かりません。')


@pytest.mark.parametrize(('tier', 'memo', 'action', 'witness'), [
    ('plus', OPEN_READING, '帰りにノートを引き出しに入れました。', '窓側の机で前より落ち着いて読めました'),
    ('plus', '会場に二種類の席がありました。奥の席を選びました。その決め手はまだ分かりません。', '', '奥の席を選びました'),
    ('plus', 'その案内係を引き受けませんでした。その理由はまだ分からない。', '', None),
    ('plus', '窓が開いていたので、奥の席を選びました。その理由はまだ分かりません。', '', None),
    ('plus', '窓が開いていたから奥の席を選びました。その理由はまだ分かりません。', '', None),
    ('plus', '窓が開きました。その理由は自分でもまだ分かりません。', '', None),
    ('plus', '妹が窓側の席を選びました。その決め手は自分にもまだ分かりません。', '', None),
    ('plus', '友人は「窓側の机で前より落ち着いて読めた」と言っていました。その理由はまだ分かりません。', '', None),
    ('plus', OPEN_READING, '静かになったから落ち着いて読めました。', None),
    ('plus', 'その理由は自分でもまだ分かりません。', '', None),
    ('free', OPEN_READING, '帰りにノートを引き出しに入れました。', None),
], ids=['felt-experience', 'performed-choice', 'choice-not-made', 'written-cause', 'written-cause-without-comma',
        'external-fact', 'someone-elses-choice', 'reported-feeling', 'reason-in-action', 'no-premise', 'free'])
def test_plus_asks_about_an_explicitly_open_experience_reason(
        natural_questions, qdb, monkeypatch, tier, memo, action, witness):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    calls = []

    async def provider(material):
        calls.append(json.loads(material.writer_material_json or material.material_json))
        text = ('周りが静かになったからなんですね。' if json.loads(material.material_json)['current_answers']
                else '聞かせてくださったことを受け取りました。')
        return NaturalReply(text, 'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert started['issued_count'] == int(witness is not None)
    assert (started['original']['memo'], started['original']['memo_action']) == (memo, action)
    assert run(owner.get(user, parent)) == started
    if witness is None:
        assert started['state'] == 'COMPLETED' and len(calls) == 1
        return
    question = started['pending_question']
    trigger = 'そう感じた' if memo == OPEN_READING else 'そうした'
    assert question['text'] == f'「{witness}」と書かれていますが、{trigger}きっかけに心当たりはありますか？'
    assert not calls and started['current_observation'] is None
    if memo == OPEN_READING:
        explained = '周りが静かになったからです。'
        completed = run(answer(owner, user, started, explained))
        assert (completed['state'], completed['issued_count'], completed['pending_question']) == ('COMPLETED', 1, None)
        entry, = [event for event in completed['timeline'] if event['kind'] == 'ANSWER']
        assert (entry['question_id'], entry['text']) == (question['question_id'], explained)
        assert completed['meaning_updated']
        assert '静かになったから' in completed['current_observation']['text']
        snapshot = run(owner.store.read(user, input_id=parent))
        checkpoint, = [event['payload'] for event in snapshot['events'] if event['kind'] == 'MEANING_UPDATE']
        prepared = prepare_emlis_meaning(_request(snapshot, checkpoint_ref=checkpoint['checkpoint_id']))
        relation, = [row for row in build_updated_grounded_plan(prepared).relations if row.type == 'user_stated_cause']
        assert relation.from_nucleus_id == prepared.accepted_nuclei[0].nucleus_id
        assert relation.to_nucleus_id == prepared.thread.control.question_control_context.pending_question.decision.affected_meaning_refs[0]
        assert run(owner.get(user, parent)) == completed


CURRENT_REASON = '少し怖い。なぜそう感じるのか、私にもよく分からない。'


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('memo,trigger,skip', [
    (CURRENT_REASON, 'そう感じる', False),
    ('何となく寂しい。なぜそう感じるのかは分からない。', 'そう感じる', False),
    ('私は今もずっと怖い。どうしてそう感じるのか自分でも分かりません。', 'そう感じる', True),
    ('少し怖い。なぜそう感じたのか、私にもよく分からない。', 'そう感じた', False),
])
def test_open_feeling_reason_keeps_the_authors_tense_across_restart(
        natural_questions, monkeypatch, tier, memo, trigger, skip):
    user, parent, _, calls = natural_questions(tier=tier, memo=memo)
    scene = memo.split('。')[0]
    explanation = '誰もいないからです。'
    received = '誰もいないからなんですね。'
    unresolved = '今もずっと怖くて、どうしてそう感じるのかは分からないんですね。'

    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        return NaturalReply(received if data['current_answers'] else unresolved,
                            'synthetic-single-provider', material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    opened = run(owner.start(user, parent))
    assert opened['issued_count'] == 1 and opened['current_observation'] is None
    question = opened['pending_question']
    assert question['text'] == f'「{scene}」と書かれていますが、{trigger}きっかけに心当たりはありますか？'
    restarted = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    assert run(restarted.get(user, parent)) == run(restarted.start(user, parent)) == opened
    assert not calls
    if skip:
        closed = run(restarted.action(user, opened['thread_id'], action='skip',
            expected_revision=opened['revision'], idempotency_key='skip-feeling-reason',
            question_id=question['question_id']))
        assert not any(event['kind'] == 'ANSWER' for event in closed['timeline'])
        assert not closed['meaning_updated'] and not calls[0]['current_answers']
    else:
        closed = run(answer(restarted, user, opened, explanation))
        entry, = [event for event in closed['timeline'] if event['kind'] == 'ANSWER']
        assert (entry['question_id'], entry['text']) == (question['question_id'], explanation)
        assert closed['meaning_updated']
        snapshot = run(restarted.store.read(user, input_id=parent))
        update, = [event['payload'] for event in snapshot['events'] if event['kind'] == 'MEANING_UPDATE']
        prepared = prepare_emlis_meaning(_request(snapshot, checkpoint_ref=update['checkpoint_id']))
        cause, = [row for row in build_updated_grounded_plan(prepared).relations if row.type == 'user_stated_cause']
        assert cause.from_nucleus_id == prepared.accepted_nuclei[0].nucleus_id
        assert cause.to_nucleus_id == prepared.thread.control.question_control_context.pending_question.decision.affected_meaning_refs[0]
    assert (closed['state'], closed['issued_count'], closed['pending_question']) == ('COMPLETED', 1, None)
    assert closed['current_observation']['text'] == (unresolved if skip else received)
    assert run(owner.get(user, parent)) == closed and len(calls) == 1


@pytest.mark.parametrize('tier,memo,action,enabled', [
    ('free', CURRENT_REASON, '', True),
    ('plus', CURRENT_REASON, '', False),
    ('premium', '母は少し怖い。なぜそう感じるのか、私にもよく分からない。', '', True),
    ('plus', '友人は「少し怖い」と話した。なぜそう感じるのかは分からない。', '', True),
    ('premium', '祖父は今も怖い。なぜそう感じるのか、私にもよく分からない。', '', True),
    ('plus', '太郎は悲しい。なぜそう感じるのかは分からない。', '', True),
    ('plus', '私は悲しくない。なぜそう感じるのかは分からない。', '', True),
    ('plus', 'もしそうなら怖い。なぜそう感じるのかは分からない。', '', True),
    ('plus', '私は机を選んだ。なぜそう感じるのかは分からない。', '', True),
    ('plus', '暗いから怖い。なぜそう感じるのかは分からない。', '', True),
    ('plus', '暗いので怖い。なぜそう感じるのかは分からない。', '', True),
    ('plus', '一人で歩くから怖い。なぜそう感じるのかは分からない。', '', True),
    ('premium', CURRENT_REASON, '怖いのは、誰もいないからです。', True),
])
def test_present_feeling_question_requires_an_open_self_reason_and_paid_questions(
        natural_questions, qdb, monkeypatch, tier, memo, action, enabled):
    user, parent, service, calls = natural_questions(tier=tier, memo=memo, enabled=enabled)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    # The opt-out switch belongs to the standalone runtime. The application
    # uses the paid plan policy, independent of this legacy preference.
    owner = (_active_application_owner(monkeypatch, service.natural_reply_source, 'paid', initial_follow=True)
             if enabled else service)
    result = run(owner.start(user, parent))
    assert (result['state'], result['issued_count'], result['pending_question']) == ('COMPLETED', 0, None)
    assert run(owner.get(user, parent)) == result and len(calls) == 1


@pytest.mark.parametrize('tier,memo,action,expected', [
    ('plus', '研究会で初めてまとめ役を任された時、胸が高鳴りました。', '',
     '「まとめ役」と聞いて、どんなことをイメージしましたか？'),
    ('plus', '地域の集まりで司会を頼まれて胸が高鳴った。', '',
     '「司会」と聞いて、どんなことをイメージしましたか？'),
    ('plus', '集会で司会を頼まれたとき少し不安だった。', '',
     '集会で司会を頼まれたとき、どんなことに少し不安を感じましたか？'),
    ('plus', '集会で司会を頼まれたとき少し不安だった。', '不安だったのは、原稿がなかったからです。', None),
    ('plus', '家で姉が司会を頼まれて胸が高鳴った。', '', None),
    ('plus', '会議で司会を頼まれて胸が高鳴った。', '自分にとって大事な機会だと思った。', None),
    ('plus', 'もし会議で進行役を頼まれたら胸が高鳴ると思う。', '', None),
    ('free', '会議で進行役を頼まれたとき、胸が高鳴った。', '', None),
])
def test_role_and_time_questions_survive_answer_and_reread(
        natural_questions, qdb, monkeypatch, tier, memo, action, expected):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])

    async def provider(material):
        return NaturalReply('お話を聞かせていただきました。', 'synthetic-single-provider',
                            material.source_prefix_ref)

    owner = _active_application_owner(monkeypatch, provider, 'paid')
    started = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == started
    assert (started['pending_question'] or {}).get('text') == expected
    if expected:
        completed = run(answer(owner, user, started, '全員の発言をまとめる場面を想像しました。'))
        assert completed['issued_count'] == 1 and completed['state'] == 'COMPLETED'
        assert run(owner.get(user, parent)) == completed
