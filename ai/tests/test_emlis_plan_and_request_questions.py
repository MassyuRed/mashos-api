"""Ask about the writer's plan, a held reply or a reaction at a named time."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import choose, bind


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,focus', [
    ('役員会の後、なぜか胸がざわざわした。', '', '役員会の後、胸がざわざわした'),
    ('授業参観の前、なぜかそわそわした。', '', '授業参観の前、そわそわした'),
    ('説明会の直後、なんだか心臓がどきどきしました。', '', '説明会の直後、心臓がどきどきした'),
    ('歓迎会のあと、なぜだかほっとした。', '', '歓迎会のあと、ほっとした'),
    ('部活の大会の後、胸がざわざわした。', '', '部活の大会の後、胸がざわざわした'),
    ('今週末から水彩画を始める予定。', '', '今週末から水彩画を始める'),
    ('後輩に発表の順番を代わってほしいと言われた。', '返事は保留した。', '返事を保留した'),
    ('昨日、同僚から来月の当番を代わってほしいと言われた。', '断った。', '昨日、同僚から来月の当番を代わってほしいと言われたとき、断った'),
    ('父から手紙が届いて、少し悲しかった。', '', '父から手紙が届いたとき、どんなことに少し悲しさを感じましたか？'),
    ('来年から弓道を始める予定です。', '', '来年から弓道を始める'),
    ('明日から書道を再開します。', '', '明日から書道を再開する'),
    ('来週からフランス語を習います。', '', '来週からフランス語を習う'),
    ('先輩から宿直を代わってほしいと頼まれました。', '返事をいったん保留しました。',
     '先輩から宿直を代わってほしいと頼まれたとき、返事をいったん保留した'),
    ('昨日、後輩に夜勤を代わってほしいと言われて、保留した。', '', '昨日、後輩から夜勤を代わってほしいと言われたとき'),
])
def test_question_does_not_infer_choice_or_cause(tier, memo, action, focus):
    thread, plan, question = choose(memo, action, tier=tier)
    assert question and focus in question.prompt_private
    assert question.prompt_private.count('？') == 1
    assert not any(x in question.prompt_private for x in ('決めた', '引き受けた', '不安', '緊張'))
    assert len(question.decision.supporting_evidence_refs) == 1 + bool(action)
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,action', [
    ('来月から友達が書道を始めます。', ''),
    ('母は来週からヨガを始めます。', ''),
    ('来月から茶道を始めます。', '資格を取りたいからです。'),
    ('明日からペン習字を始めるかもしれません。', ''),
    ('来月から絵を習う予定でした。', ''),
    ('役員会の後、母はなぜか胸がざわざわした。', ''),
    ('送別会の後、なんとなく胸がざわざわした。', '先輩に会えなくなるからです。'),
    ('説明会の前、なぜか胸がどきどきするかもしれません。', ''),
    ('上司に仕事を代わってほしいと伝えた。', '返事を保留した。'),
    ('先輩に仕事を代わってほしいと言われた。', '後輩が返事を保留した。'),
    ('友人に宿直を代わってほしいと言われた。', '先約があるので返事を保留した。'),
    ('今日、仕事を代わってほしいと言われたら返事を保留する。', ''),
])
def test_no_prompt_about_other_people_explained_or_tentative_choices(memo, action):
    assert not choose(memo, action)[2]


@pytest.mark.parametrize('memo,action,dialogue,expected', [
    ('同僚に仕事を代わってほしいと言われた。', '返事を保留した。', [
        ('同僚から仕事を代わってほしいと言われたとき、返事を保留したのはどうしてですか？', '先に予定を確認したかったからです。'),
        ('仕事を代わるかどうか決めるとき、予定のどんな点を確認しますか？', '先約があるときは断ります。'),
        ('「先約があるときは断ります」とのことですが、返事を決めるときに何を大切にしていますか？', '先にした約束を大切にしています。'),
    ], ['返事を保留した', '先に予定を確認したかった', '先約があるときは断る', '先にした約束']),
    ('来月から編み物を始めます。', '', [
        ('来月から編み物を始めるとのことですが、何かきっかけがありましたか？', '時間に余裕ができたからです。'),
        ('編み物を始める時期を変えるとしたら、どんなときですか？', '仕事が忙しくなったら延期します。'),
        ('「仕事が忙しくなったら延期します」とのことですが、時期を決めるときに何を大切にしていますか？',
         '自分のペースを大切にしています。'),
    ], ['時間に余裕ができた', '来月から編み物を始める', '仕事が忙しくなったら延期する', '自分のペース']),
    ('友人から音楽会に誘われて、行くことにした。', '', [
        ('音楽会に行くことにしたとき、何が決め手になりましたか？', '久しぶりに会いたかったからです。'),
        ('音楽会のお誘いに、今回とは違う返事をするとしたら、どんなときですか？', '家族との予定が重なったら行きません。'),
        ('「家族との予定が重なったら行きません」とのことですが、そのとき何を大切にして返事を決めますか？',
         '家族との時間を優先しています。'),
    ], ['音楽会に行くことにした', '久しぶりに会いたかった', '家族との予定が重なったら行かない', '家族との時間']),
])
def test_premium_later_questions_use_the_answer_and_preserve_hypotheticals(
        natural_questions, qdb, monkeypatch, memo, action, dialogue, expected):
    user, parent, _, _ = natural_questions(tier='premium', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    for n, (question, reply) in enumerate(dialogue, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == question
        dto = run(answer(owner, user, dto, reply, f'answer-{n}'))
        if n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    text = dto['current_observation']['text']
    for phrase in expected:
        assert phrase in text
    assert '責任感' not in text and '？' not in text
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'OBSERVATION'] == [text]
    assert dto == run(owner.get(user, parent))


def test_no_second_or_third_question_from_unsupported_reasons_or_unrelated_boundaries():
    event = completed_reply('来年から書道を始めます。', '')
    assert not decision_step(event, ['仕事だからです。'], True)
    assert not decision_step(event, ['仕事が落ち着いたからです。', '上司なら引き受けます。'], True)
    event = completed_reply('同僚から当番を代わってほしいと言われた。', '返事を保留した。')
    assert not decision_step(event, ['同僚を助けたいからです。'], True)
    assert not decision_step(event, ['先に予定を見たかったからです。', '先約があれば行きません。'], True)


@pytest.mark.parametrize('tier,finish', [('plus', 'answer'), ('premium', 'skip')])
def test_timed_reaction_keeps_the_authored_timing_without_an_inferred_cause(
        natural_questions, qdb, monkeypatch, tier, finish):
    import httpx
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
    from test_emlis_natural_reply_application import _active_application_owner

    user, parent, _, _ = natural_questions(tier=tier, memo='役員会の後、なぜか胸がざわざわした。')
    calls = []

    def complete(request):
        calls.append(request)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '緊張で胸がざわざわしたのですね。'}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(monkeypatch, provider, 'paid', display_name=None)
    owner.kokoro_comparison_source = None
    dto = run(owner.start(user, parent))
    _question_only(dto)
    assert not calls and dto['pending_question']['text'] == '役員会の後、胸がざわざわしたことに、何か心当たりはありますか？'
    if finish == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                               question_id=dto['pending_question']['question_id'], idempotency_key='skip-body'))
    else:
        dto = run(answer(owner, user, dto, '自分の発言が気になったからです。'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1
    text = dto['current_observation']['text']
    assert '役員会の後' in text and '胸がざわざわした' in text and '緊張' not in text
    assert ('自分の発言が気になった' in text) == (finish == 'answer')
    assert len(calls) == 1 and dto == run(owner.get(user, parent))


def test_original_qualified_feeling_keeps_both_historical_wordings_and_proof():
    from dataclasses import replace
    thread, plan, question = choose('部署の飲み会に誘われたのに、なんだか寂しかった。')
    assert question.prompt_private == '部署の飲み会に誘われたとき、どんなことに寂しさを感じましたか？'
    bind(thread, plan, question)
    for old in ['部署の飲み会に誘われたとき、ご自身の気持ちに影響したのは、どんなことですか？',
                '「部署の飲み会に誘われた」は、あなたにはどんな意味として届きましたか。']:
        bind(thread, plan, replace(question, prompt_private=old))
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace('寂しさ', '楽しさ')))
