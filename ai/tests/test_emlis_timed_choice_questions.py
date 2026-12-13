"""Keep dates, immediate replies and hypothetical deadlines distinct in saved conversations."""

from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,focus', [
    ('先輩から清掃の当番を頼まれた。', 'その場で引き受けた。', '清掃の当番をその場で引き受けた'),
    ('今朝、店長に週末の出勤を頼まれた。', '断った。', '今朝頼まれた週末の出勤を断った'),
    ('同僚に棚卸しを頼まれて、すぐに断った。', '', '棚卸しをすぐに断った'),
    ('友人に明日の食事に誘われた。', '行かないことにした。', '明日の食事に行かないことにした'),
    ('友達に映画に誘われて、すぐに断った。', '', '映画の誘いをすぐに断った'),
    ('来月から英会話を始めることにした。', '', '来月から英会話を始める'),
    ('毎朝ピアノの練習を続けることにした。', '', '毎朝ピアノの練習を続ける'),
    ('次の演奏会には出ないことにしました。', '', '次の演奏会には出ない'),
    ('明日から自転車で通勤することにした。', '', '明日から自転車で通勤する'),
    ('久々に陶芸を再開することにした。', '', '久々に陶芸を再開する'),
    ('来週から合唱の練習を再開しようと決めました。', '', '来週から合唱の練習を再開しよう'),
    ('友人から観劇に誘われた。', '行くことにした。', '観劇に誘われて、行くことにした'),
    ('先輩に地域の清掃に誘われて、参加しないと伝えました。', '', '地域の清掃に誘われて、参加しないと伝えた'),
    ('先日、姉から科学館に誘われた。', '行かないと伝えた。', '先日、姉から科学館に誘われて、行かないと伝えた'),
    ('後輩から秋祭りの手伝いを頼まれ、断った。', '', '秋祭りの手伝いを断った'),
    ('今年は作品展に応募することにしました。', '', '今年は作品展に応募する'),
    ('講習会に申し込もうと決めました。', '', '講習会に申し込もう'),
    ('来月から二人暮らしを始めることにした。', '', '来月から二人暮らしを始める'),
])
def test_question_keeps_whose_choice_what_and_when(tier, memo, action, focus):
    thread, plan, question = choose(memo, action, tier=tier)
    assert question and focus in question.prompt_private
    assert question.prompt_private.count('？') == 1
    assert len(question.decision.supporting_evidence_refs) == (2 if action else 1)
    bind(thread, plan, question)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace(focus, '昨日の別の予定')))


@pytest.mark.parametrize('memo,action', [
    ('弟は来週から水泳を始めることにした。', ''),
    ('来月から英会話を始めたい。', ''),
    ('合唱団の練習を休むことにした。', '熱があるからです。'),
    ('仕事で忙しいから次の演奏会には出ないことにした。', ''),
    ('来月から書道を始めることにしたと聞いた。', ''),
    ('先週、上司に会議の準備を頼まれた。', '同僚がその場で引き受けた。'),
    ('今朝、店長に週末の出勤を頼まれた。', '予定があるからすぐに断った。'),
    ('今日、同僚から資料作りを頼まれたら、その場で断ることにした。', ''),
    ('友人から来週の食事に誘われた。', '行けたら行きたい。'),
    ('久しぶりに陶芸を再開したい。', ''),
    ('姉が来月から合唱を再開することにした。', ''),
    ('体調が戻ったら合唱を再開することにした。', ''),
    ('同僚から観劇に誘われた。', '行った。'),
    ('友人に登山に誘われて、弟が行くことにした。', ''),
    ('友人から観劇に誘われた。', '時間があるので行くと決めた。'),
    ('先日、兄から登山に誘われた。', '妹が行くと伝えた。'),
    ('後輩から秋祭りの手伝いを頼まれ、兄が断った。', ''),
    ('来年の作品展に応募したい。', ''),
    ('娘が講習会に申し込むことにした。', ''),
    ('講習会に申し込むことにした。', '参加費が安いからです。'),
])
def test_another_actor_explanation_or_unmade_choice_does_not_prompt(memo, action):
    assert not completed_reply(memo, action)
    assert not choose(memo, action)[-1]


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_asking_and_skipping_a_dated_request_keep_its_actual_reply(natural_questions, qdb, monkeypatch, tier):
    user, parent, _, _ = natural_questions(tier=tier, memo='昨日、同僚から懇親会の準備を頼まれた。')
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, '断りました。'])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto == run(owner.get(user, parent))
    if tier != 'free':
        _question_only(dto)
        assert dto['pending_question']['text'] == '昨日頼まれた懇親会の準備を断ったとき、何が決め手になりましたか？'
        dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                               question_id=dto['pending_question']['question_id'], idempotency_key='skip-dated'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert '昨日、同僚から懇親会の準備を頼まれて、断った' in dto['current_observation']['text']
    assert not dto['answer_saved'] and dto == run(owner.get(user, parent))


@pytest.mark.parametrize('tier,finish', [
    ('plus', 'answer'), ('premium', 'answer'), ('premium', 'overlap'), ('premium', 'skip')])
def test_only_an_explicit_role_and_schedule_comparison_opens_the_hypothetical(
        natural_questions, qdb, monkeypatch, tier, finish):
    user, parent, _, _ = natural_questions(tier=tier, memo='先輩に展示会の受付を頼まれた。')
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, 'その場で引き受けた。'])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    limit = 1 if tier == 'plus' else 3
    rounds = [
        ('展示会の受付をその場で引き受けたとき、何が決め手になりましたか？', '先輩の力になりたいと思ったからです。'),
        ('職場で別の人から展示会の受付を頼まれたら、何を基準に返事を決めますか？', '同僚だったら、予定を見てから返事します。'),
        ('もし先輩から展示会の受付を頼まれて、先約と重なっていたら、どう返事をしますか？',
         '先約と重なったら断ると思います。' if finish == 'overlap' else '先約があれば断ると思います。'),
    ]
    for n, (prompt, words) in enumerate(rounds[:limit], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompt
        if n == 3 and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip-if'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < limit:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert 'その場で引き受けた' in text and '先輩の力になりたいと思った' in text
    assert ('予定を見てから返事する' in text) == (tier == 'premium')
    assert ('もし先輩からの同じ依頼が先約と重なったら、断ると思っている' in text) == (
        tier == 'premium' and finish in ('answer', 'overlap'))
    assert '責任感' not in text and '？' not in text and '断った' not in text
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'OBSERVATION'] == [text]
    assert dto == run(owner.get(user, parent))


def test_an_isolated_wish_or_uncertain_schedule_is_not_a_boundary():
    event = completed_reply('店長から発注を頼まれた。', 'その場で引き受けた。')
    for answer_text in ['店長を助けたい。', '店長を助けたいからかもしれません。', 'まだ分かりません。']:
        assert not decision_step(event, [answer_text], True)
    first = '店長を助けたいからです。'
    assert decision_step(event, [first], True)[0] == 'boundary'
    assert not decision_step(event, [first, '同僚なら予定を確認するかもしれません。'], True)
    second = '後輩からのお願いなら、ひとまず予定を確認します。'
    assert decision_step(event, [first, second], True)[0] == 'prior_commitment'
