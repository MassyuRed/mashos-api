"""A single displayed question should identify which choice the writer is explaining."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.emlis_question import (
    completed_reply, decision_step, legacy_question_prompt, same_question_prompt,
)
from test_emlis_question_wording import bind, choose
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,now,old', [
    ('課長に懇親会の会計を頼まれた。', '断ることにしました。',
     '懇親会の会計を断ることにしたときの決め手は何でしたか？', '断ることにした決め手は何でしたか？'),
    ('同僚に会議の記録を頼まれた。', '引き受けると伝えた。',
     '会議の記録を引き受けると伝えたときの決め手は何でしたか？', '引き受けると伝えた決め手は何でしたか？'),
    ('上司に来月の当番を頼まれた。', '返事を保留しました。',
     '来月の当番を頼まれたとき、返事を保留したのはどうしてですか？', '返事を保留したとき、何が決め手になりましたか？'),
])
def test_named_choice_and_prior_question_keep_the_same_source(tier, memo, action, now, old):
    thread, plan, question = choose(memo, action, tier=tier)
    assert question.prompt_private == now
    assert now.count('？') == 1 and legacy_question_prompt(now) == old
    bind(thread, plan, question)
    bind(thread, plan, replace(question, prompt_private=old))
    changed = '棚卸し' + now[now.index('を'):]
    assert not same_question_prompt(changed, now)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private=changed))


@pytest.mark.parametrize('choice', [
    '来月からフランス語を勉強する', '来年から手話を習う', '今週から陶芸を学ぶ',
    '来週で書道をやめる', '今月でダンスのレッスンを辞める',
])
def test_study_and_end_dates_remain_part_of_the_choice(choice):
    thread, plan, question = choose(choice + 'ことにした。')
    assert question.prompt_private == f'「{choice}」と決めたのは、どんな理由からですか？'
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,action,focus', [
    ('来秋から語学の勉強を始めることにした。', '', '来秋から語学の勉強を始める'),
    ('来年の夏から水泳を習うことにしました。', '', '来年の夏から水泳を習う'),
    ('祖父母から旅行に誘われた。', '行くことにした。', '旅行に行くことにした'),
    ('両親に食事に誘われた。', '行かないと伝えた。', '食事に行かないと伝えた'),
    ('同僚から展示の準備を頼まれた。', '今回は保留した。', '展示の準備を頼まれて、今回は保留したのはどうしてですか？'),
    ('後輩に送別会の幹事を頼まれて、一旦保留しました。', '', '送別会の幹事を頼まれて、一旦保留した'),
])
def test_occasion_and_reply_are_both_grounded(memo, action, focus):
    thread, plan, question = choose(memo, action)
    assert focus in question.prompt_private and question.prompt_private.count('？') == 1
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,action', [
    ('今回は保留した。', ''),
    ('先輩から送別会の準備を頼まれた。', '同僚が保留した。'),
    ('先輩から送別会の準備を頼まれた。', '予定が分からないので今回は保留した。'),
    ('来春から姉が語学を学ぶことにした。', ''),
    ('両親が友人に食事に誘われて、行くことにした。', ''),
])
def test_hold_needs_a_request_and_the_writers_own_unexplained_choice(memo, action):
    assert not completed_reply(memo, action)
    assert not choose(memo, action)[-1]


@pytest.mark.parametrize('memo', [
    '姉が来週で書道をやめることにした。', '来月から手話を習いたい。',
    '英語を勉強したいと思った。', '家族が引っ越すので今月で書道をやめることにした。',
    '母から来週で水泳を辞めることにしたと聞いた。',
])
def test_study_or_quitting_does_not_override_authorship_or_a_reason(memo):
    assert not choose(memo)[-1]


def test_only_a_matching_context_can_use_a_day_as_an_attendance_condition():
    answer = ['友達に会いたかったからです。', '仕事の日は行きません。']
    event = completed_reply('友達から来週の散歩に誘われた。', '行くことにした。')
    second = decision_step(event, answer[:1], False)
    third = decision_step(event, answer, False)
    assert second == ('boundary', '来週の散歩のお誘いに、今回とは違う返事をするとしたら、どんなときですか？')
    assert third == ('criterion', '「仕事の日は行きません」とのことですが、誘いに応じるかどうかを決めるとき、何を大切にしていますか？')
    assert not decision_step(event, [answer[0], '平日は家で運動する。'], False)
    task = completed_reply('課長に会議の記録を頼まれた。', '引き受けた。')
    assert not decision_step(task, ['仕事だからです。', answer[1]], True)


def test_schedule_followup_replays_the_precise_version_that_was_issued():
    event = completed_reply('上司に会議の記録を頼まれた。', '引き受けた。')
    answers = ['仕事だからです。', '同僚なら予定を確認します。']
    current = decision_step(event, answers, True)
    assert current == ('criterion', '会議の記録を頼まれて予定を確かめるとき、返事を決めるうえで何を大切にしていますか？')
    assert decision_step(event, answers, True, issued_prompt=current[1]) == current
    old = legacy_question_prompt(current[1])
    assert decision_step(event, answers, True, issued_prompt=old) == ('criterion', '予定を確かめるとき、何を大切にしていますか？')


def test_newly_named_tasks_are_specific_through_saved_premium_questions(natural_questions, qdb, monkeypatch):
    user, parent, _, _ = natural_questions(tier='premium', memo='同僚から会議の記録を頼まれた。')
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, '引き受けると伝えた。'])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    for n, (prompt, words, previous) in enumerate([
        ('会議の記録を引き受けると伝えたときの決め手は何でしたか？', '同僚を助けたかったからです。',
         '引き受けると伝えた決め手は何でしたか？'),
        ('職場で別の人から会議の記録を頼まれたら、何を基準に返事を決めますか？', '上司なら予定を確認します。',
         '職場で別の人から同じことを頼まれたら、どんなふうに返事を決めますか？'),
        ('もし同僚から会議の記録を頼まれて、先約と重なっていたら、どう返事をしますか？', '先約があれば断ると思います。',
         'もし同僚から同じことを頼まれて、先約と重なっていたら、どう返事をしますか？'),
    ], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompt
        assert legacy_question_prompt(prompt) == previous
        dto = run(answer(owner, user, dto, words, f'pick-{n}'))
        if n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3
    assert dto == run(owner.get(user, parent))
    assert len([e for e in dto['timeline'] if e['kind'] == 'OBSERVATION']) == 1
