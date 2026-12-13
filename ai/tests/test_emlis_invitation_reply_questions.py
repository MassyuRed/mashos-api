"""Confirm the reason for the actual reply, including a decline, a hold, or no decision yet."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_question_wording import choose, bind
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,focus', [
    ('友達から陶芸体験に誘われた。', '今回は断りました。', '陶芸体験の誘いを今回は断った'),
    ('昨日先輩から資料の確認を頼まれた。', '引き受けた。', '昨日頼まれた資料の確認を引き受けた'),
    ('今朝課長から会場の準備を頼まれた。', 'その場で引き受けました。', '今朝頼まれた会場の準備をその場で引き受けた'),
    ('上司から、社内報の編集をお願いされた。', 'その場で引き受けた。', '社内報の編集をその場で引き受けた'),
    ('同僚に明日のシフトを代わってほしいと言われました。', '断りました。', '明日のシフトを代わってほしいと言われたとき、断った'),
    ('同期に明日の当番を代わってくれないかと頼まれた。', '引き受けました。', '明日の当番を代わってくれないかと頼まれたとき、引き受けた'),
    ('友人から夕食に誘われた。', '断った。', '夕食の誘いを断った'),
    ('母から日曜の昼食に誘われた。', '返事を保留しました。', '日曜の昼食に誘われて、返事を保留したのは、どうしてですか？'),
    ('友達に登山に誘われた。', '断った。', '登山の誘いを断った'),
    ('同僚にフットサルに誘われた。', '断りました。', 'フットサルの誘いを断った'),
    ('大学の同級生から夏祭りに誘われた。', 'その場で断りました。', '夏祭りの誘いをその場で断った'),
    ('先輩から演劇の鑑賞に誘われた。', '返事をいったん保留した。', '演劇の鑑賞に誘われて、返事をいったん保留した'),
    ('友達から水族館へ誘われた。', '行くことにした。', '水族館に誘われて、行くことにした'),
    ('友人にワークショップへ誘われて、断った。', '', 'ワークショップの誘いを断った'),
    ('知人から散策に誘われて、今回は断った。', '', '散策の誘いを今回は断った'),
    ('部長から資料の作成を頼まれた。', '返事は保留した。', '資料の作成を頼まれたとき、返事を保留した'),
    ('会社で上司からシフト変更を頼まれた。', '承諾した。', 'シフト変更を承諾した'),
    ('高校の友人から遊園地に誘われた。', '断ることにした。', '遊園地の誘いを断ることにした'),
    ('上司から締切の変更をお願いされた。', '返事は保留した。', '締切の変更を頼まれたとき、返事を保留した'),
    ('姉から旅行の計画を頼まれた。', 'いったん返事を保留しました。', '旅行の計画を頼まれたとき、いったん返事を保留した'),
    ('先月後輩から校正を頼まれた。', '断った。', '先月頼まれた校正を断った'),
    ('先週友達から花火大会に誘われた。', '行かないと伝えました。', '先週、友達から花火大会に誘われて、行かないと伝えた'),
    ('昨日兄からキャンプに誘われた。', '断りました。', '昨日、兄からキャンプに誘われて、断った'),
    ('同僚からバスケットボールに誘われた。', '断ると伝えました。', 'バスケットボールの誘いを断ると伝えた'),
    ('昨日、同僚からラーメンに誘われた。', '断った。', '昨日、同僚からラーメンに誘われて、断った'),
    ('今日友人から観劇に誘われ、返事は保留した。', '', '今日、友人から観劇に誘われて、返事を保留した'),
    ('今朝職場の先輩から受付を頼まれた。', '手伝うことにした。', '今朝頼まれた受付を手伝うことにした'),
    ('今日、友人からラジオの収録に誘われて、参加すると答えました。', '', '今日、友人からラジオの収録に誘われて、参加すると答えた'),
    ('友達からバドミントンに誘われて、参加を見送りました。', '', 'バドミントンへの参加を見送った'),
    ('友達から海水浴に誘われた。', '行くか迷っている。', '海水浴に行くかどうかを考えるとき、何が気になっていますか？'),
])
def test_actual_reply_has_a_named_object_and_binds_in_history(tier, memo, action, focus):
    thread, plan, question = choose(memo, action, tier=tier)
    assert question and focus in question.prompt_private
    assert question.prompt_private.count('？') == 1
    assert len(question.decision.supporting_evidence_refs) == 1 + bool(action)
    bind(thread, plan, question)
    bind(replace(thread, control=replace(thread.control, capability_snapshot='Q3_FREE')), plan, question)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private=question.prompt_private.replace(focus, '別の話')))


@pytest.mark.parametrize('memo,action', [
    ('友人から夕食に誘われた。', '体調が悪くて今回は断りました。'),
    ('母から日曜の昼食に誘われた。', '友人が返事を保留しました。'),
    ('友達に登山に誘われた。', '断りたい。'),
    ('同僚にフットサルに誘われた。', '断りましたと聞いた。'),
    ('友達に今度の土曜日に映画に行こうと誘われた。', '姉が断りました。'),
    ('友達からランチに誘われた。', '母は今回は断りました。'),
    ('部長から資料の作成を頼まれた。', '同僚が返事は保留した。'),
    ('会社で上司からシフト変更を頼まれた。', '上司が承諾した。'),
    ('高校の友人から遊園地に誘われた。', '行けるなら行こうと思う。'),
    ('上司から締切の変更をお願いされた。', '仕事の状況を知りたいので返事は保留した。'),
    ('先月後輩から校正を頼まれたら、断る。', ''),
    ('昨日兄からキャンプに誘われたら断ったかも。', ''),
    ('昨日兄から何かに誘われ、断った。', ''),
    ('職場の同僚に母が花見に誘われて、断った。', ''),
    ('同僚からバスケットボールに誘われた。', '断ってほしいと伝えました。'),
    ('友達から海水浴に誘われた。', '妹は行くか迷っている。'),
    ('友達から海水浴に誘われた。', '時間がないので行くか迷っている。'),
    ('友達から海水浴に誘われたら、行くか迷っている。', ''),
])
def test_no_other_actor_reported_or_already_explained_decision(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


@pytest.mark.parametrize('tier,finish', [('free', None), ('plus', 'answer'), ('premium', 'answer'),
                                          ('premium', 'skip'), ('premium', 'stop')])
def test_unknown_outing_name_does_not_erase_the_reason_or_turn_a_condition_into_attendance(
        natural_questions, qdb, monkeypatch, tier, finish):
    user, parent, _, _ = natural_questions(tier=tier, memo='友達から陶芸体験に誘われた。')
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action=$2, category=array['趣味'], emotions=array['悲しみ'], emotion_details=$3 where id=$1",
        [parent, '今回は断りました。', json.dumps([dict(type='悲しみ', strength='medium')])])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    rounds = [
        ('陶芸体験の誘いを今回は断ったとき、何が決め手になりましたか？', '疲れていたからです。'),
        ('陶芸体験のお誘いに、今回とは違う返事をするとしたら、どんなときですか？', '余裕があるときは行きます。'),
        ('「余裕があるときは行きます」とのことですが、誘いに応じるかどうかを決めるとき、何を大切にしていますか？',
         '自分の時間を大切にしています。')]
    maximum = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    for n, (question, words) in enumerate(rounds[:maximum], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == question
        if n == 3 and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip-third'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < maximum:
            _awaiting_next(dto)
            stopping = finish == 'stop' and n == 2
            dto = run(owner.action(user, dto['thread_id'], action='stop' if stopping else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'progress-{n}'))
            if stopping:
                break
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == (2 if finish == 'stop' else maximum)
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert [row['text'] for row in dto['timeline'] if row['kind'] == 'OBSERVATION'] == [text]
    assert '陶芸体験' in text and '断った' in text and '悲し' in text
    assert ('疲れていた' in text) == (tier != 'free')
    assert ('余裕があるときは行く' in text) == (tier == 'premium')
    assert ('自分の時間' in text) == (tier == 'premium' and finish == 'answer')
    assert all(s not in text for s in ('責任感', '行った', '参加した', '？'))


@pytest.mark.parametrize('tier,finish', [('free', None), ('plus', 'answer'), ('premium', 'skip')])
def test_an_unresolved_invitation_never_supplies_a_decision(natural_questions, qdb, monkeypatch, tier, finish):
    user, parent, _, _ = natural_questions(tier=tier, memo='友達から海水浴に誘われた。')
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, '行くか迷っている。'])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    if finish:
        _question_only(dto)
        assert dto['pending_question']['text'] == '海水浴に行くかどうかを考えるとき、何が気になっていますか？'
        if finish == 'answer':
            dto = run(answer(owner, user, dto, '帰りのバスに間に合うかが気になります。', 'bus'))
        else:
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip-first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(bool(finish))
    text = dto['current_observation']['text']
    assert '海水浴に行くかどうか、迷っている' in text
    assert ('帰りのバスに間に合うか' in text) == (finish == 'answer')
    assert all(bad not in text for bad in ('引き受けた', '断った', '決めた'))
    assert dto == run(owner.get(user, parent))


def test_outing_followup_keeps_the_subject_and_reconstructs_only_the_two_previous_prompts():
    event = completed_reply('友達から食事に誘われた。', '断りました。')
    answers = ['疲れていたからです。', '余裕があるときは行く。']
    previous = ['お誘いへの返事が変わるのは、どんなときですか？', '「余裕があるときは行く」と判断するとき、何を大切にしていますか？']
    for n, old in enumerate(previous, 1):
        current = decision_step(event, answers[:n], False)
        assert ('食事のお誘い' if n == 1 else '誘いに応じるかどうか') in current[1]
        assert decision_step(event, answers[:n], False, issued_prompt=old)[1] == old
        assert decision_step(event, answers[:n], False, issued_prompt='別の誘いについての問い') == current
    assert decision_step(event, ['仕事で疲れていたからです。', '翌日が休みなら行きます。'], False)[0] == 'criterion'
    assert not decision_step(event, ['分かりません。'], False)
    assert not decision_step(event, ['仕事で疲れていたからです。', '翌日が休みなら母は行きます。'], False)
    assert not decision_step(event, ['仕事で疲れていたからです。', '先約があったら引き受けます。'], False)


@pytest.mark.parametrize('modifier', ['急', '直前', '無理'])
def test_timing_and_manner_of_an_invitation_are_not_places_to_go(modifier):
    memo = f'友人から{modifier}に誘われた。'
    for action in ('断った。', '行くか迷っている。', '行くことにした。'):
        thread, plan, question = choose(memo, action, tier='Q3_PREMIUM')
        assert f'{modifier}に誘われ' in question.prompt_private
        bind(thread, plan, question)
    answer = ['疲れていたからです。']
    event = completed_reply(memo, '断った。')
    assert decision_step(event, answer, False)[1].startswith('友人からまた誘われたら')
    older = completed_reply(memo, '行くことにした。')
    assert older[1].startswith(f'{modifier}に誘われて、行くことにした')
    old_prompt = f'{modifier}のお誘いに、今回とは違う返事をするとしたら、どんなときですか？'
    assert decision_step(older, answer, False, issued_prompt=old_prompt)[1] == old_prompt
    assert decision_step(event, answer, False, issued_prompt=old_prompt)[1] != old_prompt
