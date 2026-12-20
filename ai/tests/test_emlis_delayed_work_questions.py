"""Keep the writer's reason for waiting distinct from the reason for the eventual reply."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, delayed_work_reason, delayed_work_reply, other_work_reason
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose

REQUEST = '上司から新しい仕事を頼まれた。'
HOLD = '私はいったん返事を保留した。'
CHECK = '私は予定を確認したかったので、いったん返事を保留した。'
YES = '翌日、私は引き受けた。'
NO = '翌日、私は断った。'
BUSY = '翌日、私は先約があったので断った。'
ASK_HOLD = '上司から新しい仕事を頼まれたとき、いったん返事を保留したのはどうしてですか？'
ASK_YES = '上司から新しい仕事を頼まれて返事を保留したあと、翌日に引き受けたのはどうしてですか？'
ASK_NO = '上司から新しい仕事を頼まれて返事を保留したあと、翌日に断ったのはどうしてですか？'


@pytest.mark.parametrize('memo,action,focus,span', [
    (REQUEST + HOLD, YES, ASK_YES, 3), (REQUEST + CHECK, NO, ASK_NO, 3),
    (REQUEST, HOLD + BUSY, ASK_HOLD, 2), (REQUEST, CHECK + YES, ASK_YES, 3),
    (REQUEST, HOLD + NO, ASK_NO, 3), (REQUEST + HOLD + YES, '', ASK_YES, 3),
    ('上司から資料の確認を頼まれた。', '返事を保留して、翌日引き受けた。', '翌日に引き受けた', 2),
    ('上司に会議の進行役を頼まれた。私はいったん返事を保留した。', '翌日、引き受けた。', '会議の進行役', 3),
    ('昨日、先輩から当番を頼まれた。', '私はいったん返事を保留して、今日、断りました。', '今日、断った', 2),
    ('課長から研修の受付を依頼された。', 'その場では返事を保留した。翌朝、私は引き受けることにした。', '翌朝、引き受けることにした', 3),
    ('同僚に棚卸しを頼まれて、返事を保留した。', '後日、僕は断ることにした。', '後日、断ることにした', 2),
    ('上司に会場の設営を頼まれた。', '私は一度返事を保留しました。次の日に引き受けました。', '次の日に引き受けた', 3),
    ('上司から見積書の作成を頼まれた。私は返答を保留した。', '翌日、私は時間が取れたので引き受けた。', '返答を保留したのは', 2),
    ('上司から資料作りを頼まれて、私はいったん返事を保留した。', '翌日、資料作りを引き受けた。', '資料作りを頼まれて', 2),
    ('上司から仕事を頼まれた。', '私は予定を確認したかったので返事を保留した。翌日、引き受けると伝えた。', '翌日に引き受けると伝えた', 3),
    ('部長に休日出勤を頼まれました。', '私は返事を保留しました。翌日、断りました。', '翌日に断った', 3),
])
def test_ask_only_about_the_unexplained_reply(memo, action, focus, span):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier)
        bind(thread, plan, question)
        assert focus in question.prompt_private and question.prompt_private.count('？') == 1
        selected, = [n for n in plan.nuclei if n.nucleus_id in question.decision.affected_meaning_refs]
        assert selected.source_span_ids == (f's{span}',)
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')


@pytest.mark.parametrize('memo,action', [
    (REQUEST + CHECK, BUSY), (REQUEST, CHECK + '翌日、私は時間が取れたので引き受けた。'),
    (REQUEST + HOLD, '翌日、後輩が引き受けた。'), (REQUEST + '同僚が返事を保留した。', YES),
    (REQUEST + HOLD, '翌日、私は司会を引き受けた。'), (REQUEST + HOLD, '翌日、私は引き受けるか迷った。'),
    (REQUEST + HOLD, '翌日、私は断るつもりだ。'), (REQUEST + HOLD, '翌日、私は引き受けたらしい。'),
    (REQUEST, '私は返事を保留した。翌日、提案を撤回された。'),
    (REQUEST + HOLD, YES + '時間があったからです。予定を確かめたかったからです。'),
    (REQUEST + HOLD, YES + '「違う」と誰かが言った。'), (REQUEST + HOLD, YES + '訂正。断ったのは同僚だった。'),
    (REQUEST + '同僚が困っていたので、先輩が返事を保留した。', YES),
    (REQUEST + HOLD, NO + '別の仕事を引き受けた。'), ('私は上司に新しい仕事を頼んだ。' + HOLD, YES),
    (REQUEST + HOLD, '翌日、上司が忙しかったので後輩が引き受けた。'),
    (REQUEST + HOLD, '翌日、やっぱり気が変わり保留したので引き受けた。'),
    (REQUEST + HOLD, '翌日、頼まれたのは同僚だったので断った。'),
])
def test_no_question_when_both_are_explained_or_a_third_claim_changes_the_binding(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier)[2]


def test_the_answer_does_not_cross_the_day_boundary():
    first = completed_reply(REQUEST, HOLD + BUSY)
    last = completed_reply(REQUEST, CHECK + YES)
    assert not delayed_work_reason(first, '断ったのは先約があったからです。')
    assert not delayed_work_reason(last, '保留したのは予定を確認したかったからです。')
    assert other_work_reason(first[2]['delayed_work'], '翌日に断ったのは先約があったからです。') == ('先約があった',) * 2
    assert other_work_reason(last[2]['delayed_work'], 'いったん保留したのは予定を確認したかったからです。') == ('予定を確認したかった',) * 2
    assert not other_work_reason(first[2]['delayed_work'], '同僚が断ったのは先約があったからです。')
    assert not other_work_reason(first[2]['delayed_work'], '先月断ったのは先約があったからです。')
    assert delayed_work_reason(first, '予定を確認したかったからです。') == '予定を確認したかった'
    full = delayed_work_reply((REQUEST + CHECK + BUSY).rstrip('。'))
    assert full.hold_reason == '予定を確認したかった' and full.choice_reason == '先約があった'


INTEREST = [
    (ASK_YES, '一度やってみたかった仕事だった。'),
    ('やってみたかった仕事でも、どんなときなら返事が変わりそうですか？', '先約があれば断ります。'),
    ('「先約があれば断ります」とのことですが、そう決めるときに何を大切にしていますか？', '家族との約束を大切にしています。'),
]
CONSIDERATION = [
    (ASK_HOLD, '後輩が答えやすくなると思ったからです。'),
    ('「後輩が答えやすくなる」と思ったのは、どんなことからですか？', '後輩が何度もこちらを見ていたからです。'),
    ('新しい仕事を頼まれたとき、後輩の答えやすさを気にかけたのはどうしてですか？', '自分で決める余地を残したかったからです。'),
]


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
@pytest.mark.parametrize('ask_hold', [False, True])
def test_two_replies_survive_continue_stop_skip_and_readback(natural_questions, qdb, monkeypatch, tier, count, finish, ask_hold):
    user, parent, _, _ = natural_questions(tier=tier, memo=REQUEST)
    action, rounds = (HOLD + BUSY, CONSIDERATION) if ask_hold else (CHECK + YES, INTEREST)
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
    assert '上司から新しい仕事' in text and 'いったん返事を保留した' in text and '不安' in text
    assert '責任感' not in text and '？' not in text
    if ask_hold:
        assert '翌日に断ったのは、先約があった' in text and '引き受けた' not in text
        for n, term in enumerate(['後輩が答えやすくなる', '何度もこちらを見ていた', '自分で決める余地'], 1):
            assert (term in text) == (len(saved) >= n)
            if term in text:
                assert text.index(term) < text.index('翌日')
    else:
        assert '予定を確認したくて' in text and '翌日に引き受けた' in text
        assert '先約があった' not in text and '断った' not in text
        assert ('一度やってみたかった' in text) == bool(saved)
        assert ('先約があれば断る' in text) == (len(saved) >= 2)
        assert ('家族との約束を大切にしている' in text) == (len(saved) == 3)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('action,prompt,words,known,unwritten,disposition', [
    (CHECK + YES, ASK_YES, '保留したのは予定を確認したかったからです。', '予定を確認した', '引き受けたのは', 'NO_MATERIAL_UPDATE'),
    (HOLD + BUSY, ASK_HOLD, '断ったのは先約があったからです。', '先約があった', '先約があったので、いったん', 'NO_MATERIAL_UPDATE'),
    (CHECK + YES, ASK_YES, '保留したのは家族と相談したかったからです。', '予定を確認した', '引き受けたのは', 'UNRESOLVED'),
])
def test_a_reason_for_the_other_day_is_not_borrowed(natural_questions, qdb, monkeypatch, tier,
                                                    action, prompt, words, known, unwritten, disposition):
    user, parent, _, _ = natural_questions(tier=tier, memo=REQUEST)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    assert dto['pending_question']['text'] == prompt
    dto = run(answer(owner, user, dto, words, 'other-day'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto['issued_count'] == 1
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'ANSWER'] == [words]
    text = dto['current_observation']['text']
    assert text.count(known) == 1 and unwritten not in text and '責任感' not in text
    assert 'いったん返事を保留した' in text and '翌日' in text
    assert not dto['meaning_updated']
    snapshot = run(owner.store.read(user, input_id=parent))
    update, = [entry['payload']['answer_update'] for entry in snapshot['events'] if entry['kind'] == 'MEANING_UPDATE']
    assert update['disposition'] == disposition
