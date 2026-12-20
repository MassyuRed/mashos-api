"""A reply to one of two requests cannot supply a reason for the other one."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose

REQUEST = '上司から会議の進行と議事録の作成を頼まれた。'
YES = '私は会議の進行を引き受けた。'
NO = '議事録の作成は断った。'
WANTED = '私は一度やってみたかったので、会議の進行を引き受けた。'
OCCUPIED = '先約があったので、議事録の作成は断った。'
CHANGE_NO = YES + '議事録の作成も引き受けた。訂正、議事録の作成は断った。'
CHANGE_YES = '私は会議の進行を断った。議事録の作成も断った。訂正、会議の進行は引き受けた。'
ASK_YES = '上司からの二つの依頼のうち、会議の進行を引き受けたのはどうしてですか？'
ASK_NO = '上司からの二つの依頼のうち、議事録の作成を断ったのはどうしてですか？'


@pytest.mark.parametrize('memo,action,focus,span', [
    (REQUEST, YES + NO, ASK_YES, 2), (REQUEST, WANTED + NO, ASK_NO, 3),
    (REQUEST, YES + OCCUPIED, ASK_YES, 2), (REQUEST + YES, NO, ASK_YES, 2),
    (REQUEST + YES + NO, '', ASK_YES, 2),
    (REQUEST + '私は議事録の作成を断った。', '会議の進行は引き受けた。', ASK_YES, 3),
    (REQUEST, '私は議事録の作成を引き受けた。会議の進行は断った。', '議事録の作成を引き受けた', 2),
    ('部長から研修の準備と当日の受付を頼まれた。', '私は研修の準備を引き受けた。当日の受付は断った。', '研修の準備を引き受けた', 2),
    ('先輩から資料作りと発表を頼まれました。', '私は資料作りを引き受けました。発表は断りました。', '資料作りを引き受けた', 2),
    (REQUEST, '私は会議の進行を引き受け、議事録の作成は断った。', ASK_YES, 2),
    (REQUEST, '私は会議の進行は引き受けたが、議事録の作成は断った。', ASK_YES, 2),
    (REQUEST, CHANGE_NO, ASK_NO, 4), (REQUEST, CHANGE_YES, ASK_YES, 4),
    (REQUEST, YES + '議事録の作成は先約があったので断った。', ASK_YES, 2),
    (REQUEST, YES + '議事録の作成を断った。', ASK_YES, 2),
    (REQUEST + '私は両方とも引き受けた。', '訂正、議事録の作成は断った。', ASK_NO, 3),
    (REQUEST + '私は両方とも断った。', '訂正、会議の進行は引き受けた。', ASK_YES, 3),
    (REQUEST, '私は議事録の作成を断り、会議の進行を引き受けた。', ASK_YES, 2),
])
def test_one_open_reason_for_a_named_reply(memo, action, focus, span):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier)
        bind(thread, plan, question)
        assert focus in question.prompt_private and question.prompt_private.count('？') == 1
        selected, = [row for row in plan.nuclei if row.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{span}',)
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')


@pytest.mark.parametrize('action', [
    '私は両方とも引き受けた。訂正、どちらかは断った。',
    WANTED + OCCUPIED, YES + '後輩は議事録の作成を断った。', YES + '資料の整理は断った。',
    YES + '会議の進行を断った。', YES + '議事録の作成は断るつもりだ。', '同僚は会議の進行を引き受けた。' + NO,
    YES + NO + '前言を取り消した。', '私は議事録の作成を引き受けるか迷った。' + NO,
    YES + NO + '訂正、議事録の作成は引き受けた。', '私は会議の進行を引き受けなかった。' + NO,
    YES + NO + 'これは先輩の話だ。', YES + '議事録の作成は断ったそうだ。',
    YES + '議事録の作成は断ったかもしれない。', YES + NO + '会議の進行も断った。',
    YES + NO + '実は頼まれたのは同僚だった。', '私は会議の進行を引き受けることにしたい。' + NO,
    YES + '議事録の作成も引き受けた。訂正、議事録の作成は先約があったので断った。',
])
def test_no_open_question_when_the_pair_is_explained_or_unresolved(action):
    assert not completed_reply(REQUEST, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(REQUEST, action, tier=tier)[2]


@pytest.mark.parametrize('words', [
    'まだ分かりません。', '議事録の作成を断ったのは先約があったからです。',
    '断ったのは別の予定があったからです。', '会議の進行を断ったのは別の予定があったからです。',
    '同僚が断ったのは別の予定があったからです。', '上司が引き受けたかったからです。',
])
def test_second_question_does_not_borrow_someone_elses_reason(words):
    assert not decision_step(completed_reply(REQUEST, YES + OCCUPIED), [words], True)


INTEREST = [
    (ASK_YES, '一度やってみたかった仕事だった。'),
    ('もう一度会議の進行を頼まれたら、どんなときに返事が変わりそうですか？', '先約があれば断ります。'),
    ('「先約があれば断ります」とのことですが、会議の進行を頼まれたとき、何を大切にして返事を決めますか？', '家族との約束を大切にしています。'),
]
LIMIT = [
    (ASK_NO, '時間に余裕がなかったからです。'),
    ('もう一度議事録の作成を頼まれたら、どんなときに返事が変わりそうですか？', '余裕があれば引き受けます。'),
    ('「余裕があれば引き受けます」とのことですが、議事録の作成を頼まれたとき、何を大切にして返事を決めますか？', '仕事の質を大切にしています。'),
]


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('ask_accept', [False, True])
def test_keep_the_two_tasks_distinct_until_reread(natural_questions, qdb, monkeypatch, tier, count, finish, ask_accept):
    user, parent, _, _ = natural_questions(tier=tier, memo=REQUEST)
    action, rounds = (YES + OCCUPIED, INTEREST) if ask_accept else (WANTED + NO, LIMIT)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    saved = []
    for n, (prompt, words) in enumerate(rounds[:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompt
        if n == count and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
            break
        saved.append((dto['pending_question']['question_id'], words))
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < count or finish == 'stop':
            _awaiting_next(dto)
            assert dto == run(owner.get(user, parent))
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert [(r['question_id'], r['text']) for r in dto['timeline'] if r['kind'] == 'ANSWER'] == saved
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'OBSERVATION'] == [text]
    assert '会議の進行' in text and '議事録の作成' in text and '不安' in text
    assert '責任感' not in text and '？' not in text
    assert text.index('会議の進行') < text.index('引き受け') < text.index('議事録の作成') < text.index('断っ')
    if ask_accept:
        assert '先約があっ' in text
        terms = ('やってみたかった', '先約があれば断る', '家族との約束')
    else:
        assert 'やってみたかった' in text
        terms = ('時間に余裕がなかった', '余裕があれば引き受ける', '仕事の質')
    for n, term in enumerate(terms, 1):
        assert (term in text) == (len(saved) >= n)


@pytest.mark.parametrize('action,prompt,words,known,disposition', [
    (WANTED + NO, ASK_NO, '会議の進行を引き受けたのは一度やってみたかったからです。', 'やってみたかった', 'NO_MATERIAL_UPDATE'),
    (YES + OCCUPIED, ASK_YES, '断ったのは先約があったからです。', '先約', 'NO_MATERIAL_UPDATE'),
    (YES + OCCUPIED, ASK_YES, '議事録の作成を断ったのは予定があったからです。', '先約', 'UNRESOLVED'),
])
def test_no_cross_assignment(natural_questions, qdb, monkeypatch, action, prompt, words, known, disposition):
    user, parent, _, _ = natural_questions(tier='premium', memo=REQUEST)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto['pending_question']['text'] == prompt
    dto = run(answer(owner, user, dto, words, 'other-task'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto['issued_count'] == 1
    assert dto == run(owner.get(user, parent)) and not dto['meaning_updated']
    assert dto['current_observation']['text'].count(known) == 1
    snapshot = run(owner.store.read(user, input_id=parent))
    update, = [entry['payload']['answer_update'] for entry in snapshot['events'] if entry['kind'] == 'MEANING_UPDATE']
    assert update['disposition'] == disposition
