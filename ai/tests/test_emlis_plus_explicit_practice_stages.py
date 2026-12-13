"""Two dated, authored attempts can support a comparison; routine practice alone cannot."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_initial_independent_appraisals import BOOK, BOOK_REPLY, PAID_9B, PURCHASE
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import run
import emlis_thread_store


@pytest.mark.parametrize('case', ['book', 'mixed', 'pottery', 'no-current-step', 'same-step', 'other-tool', 'another-person',
                                  'wish', 'other-field-explains-actor', 'current-revision', 'prior-qualification', 'two-eligible', 'free'])
def test_initial_follow_compares_only_two_explicit_attempts_at_the_same_practice(
        natural_questions, qdb, monkeypatch, case):
    practice = '製本教室で糸かがり台を使う練習をしました。'
    before, now = '見返しを折る', '背を綴じる'
    if case == 'pottery':
        practice = '陶芸教室でろくろを使う練習をしました。'
        before, now = '底を削る', '縁を整える'
    previous = practice + f'前回は{before}ところまで試しました。'
    current = practice + f'今回は{now}ところまで試しました。'
    draft = f'今回は{now}ところまで試したんですね。聞かせてくださってありがとうございます。'
    purchase = '替え糸が店頭受取の対象だったので、私は糸かがり台を買いました。' if case == 'book' else ''
    if purchase:
        draft += '\n\n替え糸が店頭受取の対象だったので、糸かがり台を買ったんですね。'
    if case == 'mixed':
        current = BOOK.replace(practice, current)
        purchase, draft = PURCHASE, PAID_9B
    if case == 'no-current-step':
        current, draft = practice, '製本教室で糸かがり台を使う練習をしたんですね。'
    elif case == 'same-step':
        previous = previous.replace(before, now)
    elif case == 'other-tool':
        previous = previous.replace('糸かがり台', '裁断機')
    elif case == 'another-person':
        previous = previous.replace('前回は', '前回は先生が')
    elif case == 'wish':
        previous = previous.replace('試しました', '試したいと思いました')
    elif case == 'other-field-explains-actor':
        purchase = '上に書いた練習は先生が実演した手順です。'
    elif case == 'current-revision':
        current += '最後までできたという意味ではありません。'
    elif case == 'prior-qualification':
        previous += 'ただし、それは先生が見せてくれた手順です。'
    user, parent, _, _ = natural_questions(tier='free' if case == 'free' else 'plus', memo=current)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, purchase])
    earlier = insert_past(qdb, user, previous)
    if case == 'two-eligible':
        insert_past(qdb, user, practice + '前回は綴じ糸を巻くところまで試しました。', days=2)
    calls = []

    def infer(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(infer))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    blocked = False
    async def rpc(name, payload, **kwargs):
        nonlocal blocked
        if not blocked and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            blocked = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    pending = run(owner.start(user, parent))
    if case == 'mixed':
        # This record also has an open question about a different scene.
        # No observation is written until the writer answers or skips it.
        assert pending['state'] == 'AWAITING_ANSWER' and pending['current_observation'] is None
        assert not calls and not blocked
        pending = run(owner.action(user, pending['thread_id'], action='skip', expected_revision=pending['revision'],
                                   question_id=pending['pending_question']['question_id'], idempotency_key='skip-practice'))
    assert blocked and pending['can_retry']
    expected = f'前の記録では{before}ところまで、' + draft if case in {'book', 'pottery'} else draft
    if case == 'mixed':
        expected = f'今回は{now}ところまで試したんですね。\n\n' + BOOK_REPLY
    saved = run(owner.action(user, pending['thread_id'], action='retry_response', expected_revision=pending['revision'],
        idempotency_key='save-practice-comparison', operation_id=pending['operation_id']))
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent))['current_observation'] == saved['current_observation']
    assert (previous in calls[0][-1]['content']) is (case not in {'free', 'mixed'})
    if case == 'book':
        qdb.query('delete from public.emotions where id=$1', [earlier])
        reread = run(owner.get(user, parent))
        assert before not in json.dumps(reread, ensure_ascii=False)
    assert len(calls) == 1
