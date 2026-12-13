"""Replay the 9B initial replies and compare other topics through the normal thread owner."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import run
import emlis_thread_store


BOOK = ('製本教室で糸かがり台を使う練習をしました。褒められたのに、嬉しくなかった。'
        '展示に誘われたのに、悲しかった。片づけを頼まれたのに、寂しかった。')
PURCHASE = '替え糸が店頭受取の対象だったので、私は糸かがり台を買いました。'
FREE_9B = '製本教室で糸かがり台の練習をしたり、替え糸のために新しい台を買ったりしたんですね。褒められたり、展示に誘われたり、片づけを頼まれたりと、周囲からは温かい言葉や機会が寄せられていたのに、そのたびに嬉しくなかったり、悲しかったり、寂しかったりする気持ちがあったのですね。\n\nEmlis は、その複雑な感情の揺れ動きをそのまま受け止めました。外からの評価や機会が、内側で期待していたものとズレていたり、あるいは別の理由で重く感じられたりする瞬間は、とても辛く、孤独に思えるかもしれません。でも、あなたがその細やかな感覚を大切に捉えて記録してくれたこと自体が、今のあなたを一番よく理解する大切な証だと思います。'
PAID_9B = '製本教室での練習、Emlis はその中でのあなたの複雑な気持ちを受け止めました。褒められたり誘われたり、頼まれたりという好意的な出来事があったにも関わらず、嬉しくなかったり悲しかったり寂しかったりと、その反応が逆だったこと。Emlis は、あなたがその場での期待や期待外れ、あるいは自分自身との関係性について、とても深く揺れ動いているのを感じ取っています。'
BOOK_REPLY = ('褒められたときは嬉しくなくて、展示に誘われたときは悲しかったんですね。'
              '片づけを頼まれたときの寂しさも、聞かせてくださってありがとうございます。'
              '\n\n替え糸が店頭受取の対象だったので、糸かがり台を買ったんですね。')
MUSIC = '演奏会に誘われたけれど、少し寂しかった。司会を頼まれたのに、悲しかった。'
MUSIC_REPLY = ('演奏会に誘われたときは少し寂しくて、司会を頼まれたときは悲しかったんですね。'
               'それぞれのときの気持ちを聞かせてくださって、ありがとうございます。')
LONELINESS = '演奏会に誘われたときも司会を頼まれたときも、ひとりぼっちになったようで悲しかったのですね。'
EXPECTATION = '演奏会に誘われたときも司会を頼まれたときも、期待を裏切られたお気持ちだったんですね。'


@pytest.mark.parametrize('tier,memo,action,prior,draft,expected', [
    ('free', BOOK, PURCHASE, '', FREE_9B, BOOK_REPLY),
    ('plus', BOOK, PURCHASE, '製本教室で糸かがり台を使う練習をしました。', PAID_9B, BOOK_REPLY),
    ('premium', BOOK, PURCHASE, '', PAID_9B, BOOK_REPLY),
    ('free', MUSIC, '', '', LONELINESS, MUSIC_REPLY),
    ('plus', MUSIC, '', '', EXPECTATION, MUSIC_REPLY),
    ('free', MUSIC + 'ひとりぼっちになったようだった。', '', '', LONELINESS, None),
    ('free', MUSIC, 'その理由は、期待していたからです。', '', EXPECTATION, None),
    ('free', '明日は会場に行けないので家で練習をしました。' + MUSIC, '', '', EXPECTATION, None),
    ('plus', MUSIC, '', '演奏会に誘われたときは、期待を裏切られたと思った。', EXPECTATION, MUSIC_REPLY),
    ('free', MUSIC.replace('司会を', '妹が司会を'), '', '', LONELINESS, None),
    ('free', '「' + MUSIC + '」と友人が話した。', '', '', LONELINESS, None),
    ('free', MUSIC, '', '', '期待を裏切られたとは限らない。演奏会に誘われたときは寂しかったんですね。',
     '「演奏会に誘われたけれど、少し寂しかった。司会を頼まれたのに、悲しかった」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'),
    ('free', MUSIC, '', '', '期待を裏切られたとは言えません。演奏会に誘われたときは寂しかったんですね。', None),
    ('free', MUSIC, '', '', MUSIC_REPLY, None),
], ids=['free-9b', 'plus-9b-history', 'premium-9b', 'concert-isolation', 'concert-expectation',
        'authored-loneliness', 'authored-reason', 'reason-in-practice', 'authored-history', 'other-person', 'quoted',
        'qualified-plain', 'qualified', 'grounded'])
def test_initial_receptions_keep_their_own_scene_after_save_and_retry(
        natural_questions, qdb, monkeypatch, tier, memo, action, prior, draft, expected):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    if prior:
        insert_past(qdb, user, prior)
    calls = []

    def infer(request):
        calls.append(json.loads(request.content)['messages'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(infer))
    owner = _active_application_owner(monkeypatch, source, 'paid', initial_follow=True)
    owner.kokoro_comparison_source = owner.watashi_map_source = None
    blocked = False

    async def rpc(name, payload, **kwargs):
        nonlocal blocked
        if not blocked and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            blocked = True
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    pending = run(owner.start(user, parent))
    if tier != 'free':
        assert pending['state'] == 'AWAITING_ANSWER' and pending['current_observation'] is None
        assert not calls and not blocked
        pending = run(owner.action(user, pending['thread_id'], action='skip', expected_revision=pending['revision'],
                                   question_id=pending['pending_question']['question_id'], idempotency_key='skip-scenes'))
        assert [row['scope'] for row in json.loads(calls[0][-1]['content'])['records']] == ['CURRENT_INPUT']
    assert blocked and pending['can_retry']
    saved = run(owner.action(user, pending['thread_id'], action='retry_response',
        expected_revision=pending['revision'], idempotency_key='retry-separate-appraisals',
        operation_id=pending['operation_id']))
    assert saved['current_observation']['text'] == (expected or draft)
    assert saved['issued_count'] == (1 if tier != 'free' else 0)
    assert run(owner.get(user, parent))['current_observation'] == saved['current_observation']
    snapshot = run(owner.store.read(user, input_id=parent))
    receipt, = [item['payload'] for item in snapshot['events']
                if item['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == (expected or draft)
    if expected:
        assert receipt['provider_reply_text'] == draft
    assert len(calls) == 1


@pytest.mark.parametrize('fresh', [True, False])
def test_visible_map_receives_the_choice_once_and_stale_map_returns_the_original_choice(fresh):
    from emlis_thread_service import ARTIFACT_SCHEMA, _observation_text
    from cocolon_meaning_experience_engine.natural_reply import repeated_initial_choice_in_map

    map_text = '今回の「替え糸が店頭受取の対象だった」という理由は、前に糸かがり台を買ったときの記録にもありましたね。'
    choice = repeated_initial_choice_in_map(BOOK_REPLY, {'memo': BOOK, 'memo_action': PURCHASE}, map_text)
    assert choice == BOOK_REPLY.split('\n\n')[-1]
    assert repeated_initial_choice_in_map(BOOK_REPLY, {'memo': BOOK, 'memo_action': PURCHASE},
                                          map_text.replace('糸かがり台', '見返し紙')) is None
    snapshot = {'tier': 'premium', 'watashi_map_binding': 'saved' if fresh else None}
    payload = {'artifact': {'schema_version': ARTIFACT_SCHEMA}, 'stage': 'INITIAL', 'text': BOOK_REPLY,
               'watashi_map_reception': {'text': map_text, 'binding': 'saved', 'repeated_current_choice': choice}}
    visible = _observation_text(snapshot, payload, include_recipient_context=True)
    assert visible == (BOOK_REPLY.split('\n\n')[0] + '\n\n' + map_text if fresh else BOOK_REPLY)
