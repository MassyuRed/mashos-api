"""The person who asked for help does not know yet whether the helper can say yes."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step, help_detail
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next
from test_emlis_question_wording import choose, bind
from test_emlis_q2_application import answer, run
from test_emlis_unsaid_questions import start

MEMO = '引っ越しの準備が思うように進まなかった。'
ACTION = '友人に手伝いを頼んだ。'
ROUNDS = [
    ('引っ越しの準備で、ご友人に手伝いを頼んだ決め手は何でしたか？', '一人では間に合わないと思ったからです。'),
    ('一人では間に合わないと思ったとき、頼む相手にそのご友人を選んだのはどうしてですか？', '無理なら断ってくれると思ったからです。'),
    ('「無理なら断ってくれると思った」とのことですが、人に手伝いを頼むとき、どんなことを大切にしていますか？',
     '相手に無理をさせないことです。')]


@pytest.mark.parametrize('tier,finish,count,answered', [
    ('free', 'complete', 0, 0), ('plus', 'answer', 1, 1), ('plus', 'skip', 1, 0),
    ('premium', 'stop', 1, 1), ('premium', 'skip', 2, 1), ('premium', 'stop', 2, 2),
    ('premium', 'skip', 3, 2), ('premium', 'answer', 3, 3)])
def test_a_request_keeps_separate_predictions_and_value(natural_questions, qdb, monkeypatch, tier, finish, count, answered):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, MEMO, ACTION)
    for i, (prompt, text) in enumerate(ROUNDS[:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompt
        if finish == 'skip' and i == count:
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key=f'skip-{i}'))
            break
        dto = run(answer(owner, user, dto, text, f'answer-{i}'))
        if tier == 'premium' and i < 3:
            _awaiting_next(dto)
            action = 'stop' if i == count else 'continue'
            dto = run(owner.action(user, dto['thread_id'], action=action, expected_revision=dto['revision'],
                                   idempotency_key=f'progress-{i}'))
    assert dto['issued_count'] == count and dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert '引っ越しの準備' in text and '友人に手伝いを頼んだ' in text and '不安' in text
    assert ('間に合わないと思' in text) == (answered >= 1)
    assert ('無理なら断ってくれる' in text) == (answered >= 2)
    assert ('相手に無理をさせないこと' in text) == (answered == 3)
    assert all(w not in text for w in ('引き受けた', '間に合わなかった', '間に合った', '断った', '手伝ってくれた', '？'))


@pytest.mark.parametrize('number,answer_text', [
    (1, 'まだ分かりません。'), (1, '妹が間に合わないと思ったからです。'), (1, '今は一人でできます。'),
    (2, '母なら断ってくれると思ったからです。'), (2, 'まだ分かりません。'), (3, '今は分かりません。')])
def test_no_new_questions_for_a_different_actor_time_or_unknown(natural_questions, qdb, monkeypatch, number, answer_text):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', MEMO, ACTION)
    for i, (_, text) in enumerate(ROUNDS[:number], 1):
        _question_only(dto)
        dto = run(answer(owner, user, dto, answer_text if i == number else text, f'answer-{i}'))
        if i < number:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'progress-{i}'))
    assert dto['issued_count'] == number and dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert '相手に無理をさせないこと' not in text
    if '分かりません' in answer_text:
        assert '今は分からない' in text and '手伝いを頼んだ' in text
        assert ('間に合わないと思' in text) == (number >= 2)
        assert ('無理なら断ってくれる' in text) == (number == 3)


@pytest.mark.parametrize('memo,action,words,unexpected', [
    ('報告書の書き方が分からなかった。', '先輩に相談した。', '先輩に相談した', '相談に乗ってくれた'),
    ('先輩に相談するか迷った。', '結局、一人で進めた。', '一人で進めた', '相談した'),
    ('会議の資料を一人で作った。', '', '会議の資料を一人で作った', '相談した'),
    ('同僚に相談しようか迷った。', '結局、相談した。', '同僚に相談した', '一人で進めた'),
    ('友達に手伝ってほしいと言えなかった。', '', '手伝ってほしいと言えなかった', '手伝いを頼んだ'),
    ('部屋の片付けが全然進まなかった。', '家族に手伝ってもらった。', '手伝ってもらった', '手伝いを頼んだ'),
    ('引っ越しの準備で困っている。', '友達に手伝ってもらえるか聞いた。', '手伝ってもらえるか聞いた', '手伝ってもらった'),
    ('一人でやるか誰かに頼むか迷っている。', '', '迷っている', '一人でやった'),
    ('転職のことで悩んでいる。', '家族にはまだ話していない。', 'まだ話していない', '話したくない'),
])
def test_initial_skip_keeps_the_performed_action(natural_questions, qdb, monkeypatch, memo, action, words, unexpected):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'plus', memo, action)
    _question_only(dto)
    dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                           question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert words in text and unexpected not in text and '責任感' not in text


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,phrase', [
    ('引っ越しの準備がなかなか進まない。', '友達に手伝ってほしいと頼んだ。', 'お友達に手伝ってほしいと頼んだ'),
    ('明日までの資料がまだできていない。', '同僚に手伝ってもらった。', '同僚に手伝ってもらったのは、どんなことですか？'),
    ('報告書の書き方が分からなかった。', '先輩に相談した。', '報告書の書き方について、先輩に相談した'),
    ('先輩に相談するか迷った。', '結局、一人で進めた。', '先輩に相談するか迷ったとき、一人で進めた'),
    ('友人に手伝いを頼んだ。', '', 'ご友人に手伝いを頼んだ'),
    ('会議の資料を一人で作った。', '', '会議の資料を一人で作った'),
    ('引っ越しの荷造りが終わらない。', '妹に手伝いをお願いした。', '引っ越しの荷造りで、妹さんに手伝いをお願いした'),
    ('初めての企画書、どう書けばいいか分からなかった。', '先輩に聞いた。', '初めての企画書について、先輩に聞いた'),
    ('来週の発表の準備、間に合うか不安。', '同期に相談してみた。', '来週の発表の準備について、同期に相談してみた'),
    ('部屋の片付けが全然進まなかった。', '家族に手伝ってもらった。', 'ご家族に手伝ってもらったのは、どんなことですか？'),
    ('急に仕事が増えた。', '同僚に助けを求めた。', '急に仕事が増えたとき、同僚に助けを求めた'),
    ('発表の準備が間に合うか不安だった。', '一人で進めた。', '発表の準備を一人で進めた'),
    ('仕事が終わらなかった。', '誰にも頼まずに一人で続けた。', '誰にも頼まずに一人で続けた'),
    ('今日、仕事で困ったことがあった。', '上司に相談した。', '仕事について、上司に相談した'),
    ('友達に手伝ってほしいと言えなかった。', '', '手伝ってほしいと言えなかったとき'),
    ('引っ越しの準備で困っている。', '友達に手伝ってもらえるか聞いた。', '手伝ってもらえるか聞いた'),
    ('帰ってから家事が山積みだった。', '夫に手伝ってほしいと伝えた。', '夫に手伝ってほしいと伝えた'),
    ('企画書を作っていて手が止まった。', '先輩に助けを求めた。', '手が止まったとき、先輩に助けを求めた'),
    ('明日の資料作りに手こずった。', '結局、自分でやった。', '明日の資料作りを自分でやった'),
    ('先輩に相談したかったけど声をかけられなかった。', '', '先輩に相談したかったけれど、声をかけられなかった'),
    ('友人に頼ろうか迷った。', 'やっぱり一人でやることにした。', 'ご友人に頼ろうか迷ったとき、一人でやることにした'),
    ('同僚に相談しようか迷った。', '結局、相談した。', '同僚に相談しようか迷っていたとき、相談する決め手'),
    ('一人でやるか誰かに頼むか迷っている。', '', '一人でやるか、誰かに頼むかを考えるとき'),
    ('週末のイベントの準備が進まなかった。', '友人に手を貸してほしいと頼んだ。', 'ご友人に手を貸してほしいと頼んだ'),
    ('夕飯の準備が大変だった。', '子どもに手伝いを頼んだ。', '夕飯の準備で、お子さんに手伝いを頼んだ'),
    ('課題が終わらない。', '友達に相談した。', '課題について、お友達に相談した'),
    ('仕事の進め方に迷った。', '自分で調べた。', '仕事の進め方について自分で調べた'),
    ('宿題が分からなかった。', 'お母さんに聞いてみた。', '宿題について、お母さんに聞いてみた'),
    ('後輩に資料の確認を頼んだ。', '', '後輩に資料の確認を頼んだ'),
    ('家の片付けを一人でやった。', '', '家の片付けを一人でやった'),
    ('子育てのことで悩んでいた。', '姉に相談しました。', '子育てについて、お姉さんに相談した'),
    ('昨日、妹に引っ越しの手伝いを頼みました。', '', '妹さんに引っ越しの手伝いを頼んだ'),
    ('転職のことで悩んでいる。', '家族にはまだ話していない。', '転職のことをご家族に話すかどうか'),
    ('親友に話を聞いてほしかった。', '連絡できずにいる。', '親友に連絡を取るうえで'),
])
def test_who_asked_who_received_help_and_who_worked_alone(tier, memo, action, phrase):
    thread, plan, question = choose(memo, action, tier=tier, categories=('人間関係',))
    assert question and phrase in question.prompt_private and question.prompt_private.count('？') == 1
    assert len(question.decision.supporting_evidence_refs) == 1 + bool(action)
    bind(thread, plan, question)
    with pytest.raises(ValueError, match='emlis_question_noncanonical'):
        bind(thread, plan, replace(question, prompt_private='どんな結果になりましたか？'))


@pytest.mark.parametrize('memo,action', [
    (MEMO, '友人に手伝いを頼まれた。'), ('母が一人で引っ越しの準備をしていた。', '妹に手伝いを頼んだ。'),
    ('友人が弟に手伝いを頼んだ。', ''), ('母が手伝ってほしいと言っていた。', '手伝った。'),
    (MEMO, '友達が手伝いを頼んだ。'), ('友達に手伝いを頼む予定だ。', ''), ('友人に手伝いを頼もうと思った。', ''),
    ('友達に手伝いを頼まなかった。', ''), ('友達に手伝ってと言われた。', ''),
    ('仕事が進まない。', '同僚に頼んだらどうかなと思った。'),
    (MEMO, '間に合わないと思ったから友人に頼んだ。'), ('同僚に手伝いを頼んだら断られた。', ''),
    ('手伝いを頼んだのは期限に間に合わないからだ。', ''), ('先輩に相談したらいいと言われた。', ''),
    ('友達に手伝いを頼めばよかった。', ''), ('職場の人が困っていた。', '手伝いを申し出た。'),
    ('友人に手伝いを頼んだと母が言った。', ''), (MEMO, '友人を手伝った。'),
    ('仕事で困ったら同僚に相談するつもりだ。', ''), ('相談したいことはもう解決した。', ''),
    ('家事が終わらなかったので、夫に洗い物を頼んだ。', ''), (MEMO, '後輩に報告書を頼んだ。'),
])
def test_no_unstated_request_and_no_question_about_an_explicit_reason(memo, action):
    assert choose(memo, action, categories=('人間関係',))[2] is None
    assert not completed_reply(memo, action)


@pytest.mark.parametrize('action,focus', [
    ('友人に手伝いを頼んだ。', '頼む相手にそのご友人を選んだのは'),
    ('母に助けを求めた。', '頼む相手にお母さんを選んだのは'),
    ('同僚に相談した。', '相談相手にその同僚を選んだのは'),
    ('先輩に聞いた。', '聞く相手にその先輩を選んだのは'),
    ('誰かに手伝いを頼んだ。', '頼む相手を決めるうえで、どんなことを考えましたか？'),
    ('周りの人に相談した。', '相談相手を決めるうえで、どんなことを考えましたか？'),
])
def test_person_selection_is_distinct_from_needing_help(action, focus):
    event = completed_reply(MEMO, action)
    first = 'このままだと期限に間に合わないと思った。'
    second = '難しければ断ってくれると思った。'
    assert focus in decision_step(event, [first], False)[1]
    assert second[:-1] in decision_step(event, [first, second], False)[1]
    assert '大切にしていますか？' in decision_step(event, [first, second], False)[1]
    assert not decision_step(event, [first, '妹なら断ってくれると思った。'], False)
    assert not decision_step(event, [first, '断られました。'], False)
    assert not decision_step(event, ['今なら一人でもできると思う。'], False)
    assert help_detail(event, '相手の都合を尊重することです。', 3)['text'] == '相手の都合を尊重すること'
    assert not help_detail(event, '相手の都合を尊重したと聞いた。', 3)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('memo,action,prompt,kept,unsupported', [
    ('なんか最近ずっと余裕がない。', '夫に家事をお願いした。', '家事をお願いしたとき、どんなことを考えていましたか？',
     '家事をお願いした', '手伝ってくれた'),
    ('考えても答えが出なかった。', '上司に相談することにした。', '上司に相談しようと決めたのは、何がきっかけでしたか？',
     '上司に相談することにした', '上司に相談した'),
    ('友人に相談に乗ってもらった。', '少し気が楽になった。', 'ご友人に相談に乗ってもらったとき、何か心に残っていることはありますか？',
     '少し気が楽になった', 'アドバイス'),
    ('気が重い。', '結局、誰にも相談できなかった。', '誰にも相談できなかったとき、何か気になっていたことはありますか？',
     '誰にも相談できなかった', '相談しなかった'),
])
def test_consultation_or_request_stays_at_its_recorded_stage(
        natural_questions, qdb, monkeypatch, tier, memo, action, prompt, kept, unsupported):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo, action)
    _question_only(dto)
    assert dto['pending_question']['text'] == prompt
    dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                           question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert kept in text and unsupported not in text and '責任感' not in text


@pytest.mark.parametrize('memo,action', [
    ('最近はもう限界で何もできない。', '夫に家事をお願いした。'),
    ('余裕がなくて家事を頼んだ。', ''), ('余裕がない。', '夫に家事をお願いされた。'),
    ('不安で眠れず、どうにもできない。', '誰にも相談できなかった。'),
    ('気が重い。', '心配させたくなくて、誰にも相談できなかった。'),
    ('友人に相談に乗ってもらった。', '親身に聞いてもらえたので少し気が楽になった。'),
    ('考えても答えが出なかった。', '先輩が上司に相談することにした。'),
    ('荷造りがなかなか進まず、姉に手伝ってもらった。', ''),
    ('家事がなかなか終わらなくて、パートナーに手伝いを頼んだ。', ''),
])
def test_avoid_overwhelm_and_reasking_an_explicit_reason(memo, action):
    assert choose(memo, action, categories=('人間関係',))[2] is None
