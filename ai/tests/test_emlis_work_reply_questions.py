"""An explicit writer in an action must not hide a decision or supply its reason."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


REQUEST = '上司から新しい仕事を頼まれた。'
ACCEPT = '私はその場で引き受けた。'
HOLD = '私はいったん返事を保留した。'
CHOICE = '上司から新しい仕事を頼まれたとき、その場で引き受けたのはどうしてですか？'
PAUSE = '上司から新しい仕事を頼まれたとき、いったん返事を保留したのはどうしてですか？'
ROLE = '部下ならすぐ応じるものだと思った。'
INTEREST = '一度やってみたかった仕事だった。'
EASE = '後輩が答えやすくなると思ったからです。'
LIMIT = ('「先約があれば断ります」とのことですが、そう決めるときに何を大切にしていますか？',
         '家族との約束を大切にしています。')
ROUNDS = {
    'role': [(CHOICE, ROLE), ('「部下ならすぐ応じるものだ」と考えていても、どんなときなら返事が変わりそうですか？',
                              '先約があれば断ります。'), LIMIT],
    'interest': [(CHOICE, INTEREST), ('やってみたかった仕事でも、どんなときなら返事が変わりそうですか？',
                                      '先約があれば断ります。'), LIMIT],
    'ease': [(PAUSE, EASE), ('「後輩が答えやすくなる」と思ったのは、どんなことからですか？',
                            '後輩が何度もこちらを見ていたからです。'),
             ('新しい仕事を頼まれたとき、後輩の答えやすさを気にかけたのはどうしてですか？',
              '自分で決める余地を残したかったからです。')],
}


@pytest.mark.parametrize('memo,action,expected', [
    (REQUEST, ACCEPT, CHOICE), (REQUEST, HOLD, PAUSE),
    (REQUEST, '私は引き受けることにした。', '上司から新しい仕事を頼まれたとき、引き受けることにしたのはどうしてですか？'),
    (REQUEST, '私は断ることにした。', '上司から新しい仕事を頼まれたとき、断ることにしたのはどうしてですか？'),
    (REQUEST, '自分が引き受けると伝えた。', '上司から新しい仕事を頼まれたとき、引き受けると伝えたのはどうしてですか？'),
    ('上司から資料の確認を頼まれた。', '私は返事を保留しました。', '上司から資料の確認を頼まれたとき、返事を保留したのはどうしてですか？'),
    ('上司から資料の確認を頼まれた。', '僕は引き受けました。', '上司から資料の確認を頼まれたとき、引き受けたのはどうしてですか？'),
    ('上司から資料の確認を頼まれた。私は引き受けることにした。', '', '上司から資料の確認を頼まれたとき、引き受けることにしたのはどうしてですか？'),
])
def test_explicit_writer_keeps_request_and_actual_action(memo, action, expected):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier)
        bind(thread, plan, question)
        assert question.prompt_private == expected
        assert len(question.decision.supporting_evidence_refs) == 2
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == ('s2',)


@pytest.mark.parametrize('action', [
    '後輩がその場で引き受けた。', '同僚は返事を保留した。', '私は一度やってみたかったので引き受けた。',
    '私はその場で引き受けたかった。', '私は明日引き受けるつもりだ。', '私は後輩の様子を見たかったので返事を保留した。',
    '「私は引き受けた」と後輩が話した。', '私は司会を引き受けた。', '私は引き受けるべきだと考えた。',
    '私は返事を保留した。後輩が先に答えたかったからです。',
])
def test_explained_unmade_or_other_persons_reply_stays_closed(action):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(REQUEST, action, tier=tier)[2]


def test_keep_the_conditions_for_following_a_work_answer():
    event = completed_reply(REQUEST, ACCEPT)
    hold = completed_reply(REQUEST, HOLD)
    assert not decision_step(event, [ROLE], False)
    assert not decision_step(hold, [ROLE], True)
    assert not decision_step(event, ['先輩は部下ならすぐ応じるものだと思った。'], True)
    assert not decision_step(event, [INTEREST, 'まだわかりません。'], True)
    assert not decision_step(event, [INTEREST, '先約があれば断ります。家族のためです。'], True)
    assert not decision_step(hold, [EASE, '先輩がこちらを見ていたからです。'], True)
    assert not decision_step(hold, [EASE, '自分で決める余地を残したかったからです。'], True)
    assert decision_step(hold, ['後輩が答えやすくなるかもしれないと思った。'], True)[1].startswith(
        '「後輩が答えやすくなるかもしれない」')


@pytest.mark.parametrize('tier,focus,count,finish', [
    ('free', 'ease', 0, 'complete'), ('free', 'interest', 0, 'complete'),
    ('plus', 'interest', 1, 'answer'), ('plus', 'role', 1, 'answer'), ('plus', 'ease', 1, 'answer'),
    ('premium', 'role', 3, 'answer'), ('premium', 'interest', 3, 'answer'), ('premium', 'ease', 3, 'answer'),
    ('premium', 'interest', 1, 'stop'), ('premium', 'role', 2, 'skip'), ('premium', 'ease', 3, 'skip'),
])
def test_work_question_chain_preserves_actual_hypothetical_and_inferred(
        natural_questions, qdb, monkeypatch, tier, focus, count, finish):
    user, parent, _, _ = natural_questions(tier=tier, memo=REQUEST)
    action = HOLD if focus == 'ease' else ACCEPT
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    written = []
    for n, (prompt, words) in enumerate(ROUNDS[focus][:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompt
        if n == count and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
            break
        written.append(words)
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < count or finish == 'stop':
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto['issued_count'] == count
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'ANSWER'] == written
    text = dto['current_observation']['text']
    assert '上司から新しい仕事を頼まれて' in text and '不安' in text
    assert '責任感' not in text and '？' not in text and '断った' not in text
    assert ('いったん返事を保留した' in text) == (focus == 'ease')
    assert ('その場で引き受けた' in text) == (focus != 'ease')
    assert ('部下ならすぐ応じるものだ' in text) == (ROLE in written)
    assert ('一度やってみたかった仕事だった' in text) == (INTEREST in written)
    assert ('後輩が答えやすくなる' in text) == (EASE in written)
    assert ('先約があれば断る' in text) == ('先約があれば断ります。' in written)
    assert ('家族との約束を大切にしている' in text) == (LIMIT[1] in written)
    assert ('何度もこちらを見ていた' in text) == (focus == 'ease' and len(written) >= 2)
    assert ('自分で決める余地' in text) == (focus == 'ease' and len(written) == 3)


@pytest.mark.parametrize('reply,expected', [
    ('自分の予定を確認したかったからです。', '自分の予定を確認したかった'),
    ('まだ分かりません。', 'そうした理由は、今はまだはっきりしない'),
])
def test_an_answer_can_end_the_hold_question_without_a_second_guess(
        natural_questions, qdb, monkeypatch, reply, expected):
    user, parent, _, _ = natural_questions(tier='premium', memo=REQUEST)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, HOLD])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto['pending_question']['text'] == PAUSE
    dto = run(answer(owner, user, dto, reply, 'hold-answer'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert '上司から新しい仕事を頼まれて、いったん返事を保留した' in text
    assert expected in text and '引き受け' not in text and '断った' not in text
