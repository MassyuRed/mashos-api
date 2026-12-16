"""When and why someone chooses to study can be separate or answered together."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind
from test_emlis_routine_questions import start
from test_emlis_routine_conditions import COMMUTE, REASON


ENGLISH = '朝食の後に英語を勉強することにした。'
REVIEW = '毎朝、英単語を復習することにした。'
SPEAK = '英語を話せるようになりたかったからです。'
REMEMBER = '単語を忘れないようにしたかったからです。'
WHEN = '朝に時間がないときです。'


@pytest.mark.parametrize('memo,scope', [
    (ENGLISH, '朝食の後に英語を勉強する'),
    (REVIEW, '毎朝、英単語を復習する'),
    ('私は毎朝、学校に行く前に英単語を覚えることにしました。', '毎朝、学校に行く前に英単語を覚える'),
    ('明日から毎朝10分、英語を勉強することにした。', '明日から毎朝10分、英語を勉強する'),
    ('出勤前に単語を10分ずつ復習することに決めました。', '出勤前に単語を10分ずつ復習する'),
    ('毎晩、試験勉強を30分することにしました。', '毎晩、試験勉強を30分する'),
    ('夕食後に授業の復習をすることにした。', '夕食後に授業の復習をする'),
    ('平日は放課後に数学の問題を解くことにした。', '平日は放課後に数学の問題を解く'),
    ('私は通勤中に資格の勉強をすることにした。', '通勤中に資格の勉強をする'),
    ('毎朝、プログラミングを復習することにした。', '毎朝、プログラミングを復習する'),
])
def test_choice_preserves_time_subject_and_duration(memo, scope):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, tier=tier, emotion='平穏', categories=('生活',))
        assert scope in question.prompt_private and question.prompt_private.endswith('どんな理由からですか？')
        bind(thread, plan, question)
        assert choose(memo, tier=tier, emotion='自己理解', categories=('生活',))[2] is None


@pytest.mark.parametrize('memo,action', [
    ('姉は毎朝、英単語を復習することにした。', ''), ('先生が朝食の後に英語を勉強することにした。', ''),
    ('朝食の後に英語を勉強することにしたと聞いた。', ''), ('毎朝、英単語を復習した。', ''),
    ('試験に合格したくて、出勤前に資格の勉強をすることにした。', ''),
    ('朝食の後に英語を勉強しようと思った。', ''), ('朝食の後に英語を勉強することにしたらどうですか？', ''),
    ('毎朝、英単語を復習することにしたい。', ''), ('毎朝、単語を復習するか迷った。', ''),
    ('朝に時間があれば、勉強をすることにした。', ''), (ENGLISH + 'やっぱりやめた。', ''),
    (REVIEW, REMEMBER), (ENGLISH, SPEAK), ('朝食の後に誰かの問題を解くことにした。', ''),
])
def test_no_question_about_someone_else_or_known_decision(memo, action):
    assert not completed_reply(memo, action)
    assert choose(memo, action, tier='Q3_PREMIUM', emotion='平穏', categories=('生活',))[2] is None


@pytest.mark.parametrize('words', [
    ['母が英語を話せるようになりたかったからです。'], ['数学が好きです。'], ['中国語を話せるようになりたいからです。'],
    ['英語を話せるようになりました。'], ['今は答えたくないです。'], [SPEAK, 'まだわかりません。'],
    [SPEAK, '姉は夜に復習します。'], [SPEAK, '朝に時間がないときは、夜に勉強します。'],
    [SPEAK, '残業がある日は翌朝にします。'], [SPEAK, '寝坊した日です。昼休みに勉強します。'],
])
def test_stop_when_no_remaining_question(words):
    assert not decision_step(completed_reply(ENGLISH, ''), words, False)


def test_no_assumption_about_choice_of_time():
    untimed = completed_reply('英語を勉強することにした。', '')
    assert not decision_step(untimed, [SPEAK], False)
    event = completed_reply(ENGLISH, '')
    assert decision_step(event, [SPEAK], False) == (
        'boundary', '「朝食の後に英語を勉強する」とのことですが、勉強する時間帯を変えるとしたら、どんなときですか？')
    assert decision_step(event, [SPEAK, WHEN], False) == (
        'alternative', '朝に時間がないときは、いつ勉強しようと考えていますか？')


@pytest.mark.parametrize('tier,memo,answers,finish,expected', [
    ('free', ENGLISH, [], 'none', ()),
    ('plus', REVIEW, [], 'skip', ()),
    ('plus', REVIEW, [REMEMBER], 'answer', ('単語を忘れないようにしたかった',)),
    ('premium', ENGLISH, [SPEAK], 'stop', ('英語を話せるようになりたかった',)),
    ('premium', ENGLISH, [SPEAK, WHEN], 'skip', ('英語を話せるようになりたかった', '「朝に時間がないとき」')),
    ('premium', ENGLISH, [SPEAK, WHEN, '夜に勉強します。'], 'answer', ('朝に時間がないときは、夜に勉強する',)),
    ('premium', ENGLISH, [SPEAK, WHEN, '夜です。'], 'answer', ('朝に時間がないときは、夜に勉強する',)),
    ('premium', ENGLISH, [SPEAK, '朝に時間がないときは、夜に勉強します。'], 'answer',
     ('朝に時間がないときは夜に勉強する',)),
    ('premium', REVIEW, [REMEMBER, '寝坊した日です。昼休みに復習します。'], 'answer',
     ('寝坊した日は、昼休みに復習する',)),
    ('premium', COMMUTE, [REASON, '雨の日です。バスで通勤します。'], 'answer', ('雨の日は、バスで通勤する',)),
    ('premium', COMMUTE, [REASON, '雨の日はバスで通勤します。安全を大切にしています。'], 'answer',
     ('雨の日はバスで通勤する', '安全を大切にしている')),
    ('premium', COMMUTE, [REASON + '雨の日はバスで通勤します。'], 'answer',
     ('雨の日は、バスで通勤する', '体を動かしたかった')),
])
def test_saved_reply_matches_only_the_answers_that_were_given(natural_questions, qdb, monkeypatch, tier, memo, answers,
                                                            finish, expected):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    saved = []
    for n, words in enumerate(answers, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        issued = dto['pending_question']
        assert issued['text'].count('？') == 1
        saved.append((issued['question_id'], words))
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < len(answers) or finish in ('stop', 'skip'):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if finish == 'stop' else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'choice-{n}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                               question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == len(answers) + int(finish == 'skip')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    assert len([e for e in dto['timeline'] if e['kind'] == 'OBSERVATION']) == 1
    text = dto['current_observation']['text']
    assert all(s in text for s in expected), text
    if tier != 'free':
        assert memo[:-1] in text and '穏やか' in text
        assert not any(s in text for s in ('責任感', '復習したの', '勉強したの', '通勤したの', '？'))
    if memo == ENGLISH and answers:
        assert '英語を話せるようになりたかった' in text
        assert ('夜に勉強' in text) == any('夜' in w for w in answers)


@pytest.mark.parametrize('memo,action,prepared,answers', [
    (ENGLISH, '英語の参考書を買った。', '英語の参考書を買った', [SPEAK, WHEN, '夜です。']),
    (REVIEW, '単語帳を用意しました。', '単語帳を用意した', [REMEMBER]),
    ('明日からお弁当を作ることにした。', 'お弁当箱を買いました。', 'お弁当箱を買った', []),
    (COMMUTE, '自転車を購入しました。', '自転車を購入した', [REASON, '雨の日です。', '電車です。']),
])
def test_preparation_is_not_the_reason_or_the_chosen_action(natural_questions, qdb, monkeypatch, memo, action,
                                                           prepared, answers):
    thread, plan, question = choose(memo, action)
    assert len(question.decision.supporting_evidence_refs) == 2
    bind(thread, plan, question)
    user, parent, _, _ = natural_questions(tier='premium' if len(answers) == 3 else 'plus', memo=memo)
    qdb.query('update public.emotions set memo_action=$2 where id=$1', [parent, action])
    owner = _decision_owner(monkeypatch)
    dto = run(owner.start(user, parent))
    _question_only(dto)
    assert memo[:-1] in dto['pending_question']['text'] and prepared not in dto['pending_question']['text']
    for n, words in enumerate(answers):
        if n:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{n}'))
        _question_only(dto)
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
    if not answers:
        dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                               question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert prepared in text and memo[:-1] in text and '不安' in text, text
    assert not any(s in text for s in ('責任感', '通勤した', '復習した', '勉強した', 'お弁当を作った'))
    if answers:
        assert answers[0].removesuffix('からです。') in text
    if len(answers) == 3:
        assert ('夜に勉強する' if memo == ENGLISH else '電車で通勤する') in text


@pytest.mark.parametrize('memo,action', [
    (ENGLISH, '母が英語の参考書を買った。'), (ENGLISH, '数学の問題集を買った。'),
    (ENGLISH, '参考書を買いたい。'), (ENGLISH, '試験に備えたかったので参考書を買った。'),
    (ENGLISH, '参考書を買った。やっぱりやめた。'), (REVIEW, '単語帳を買えなかった。'),
    (COMMUTE, '母は自転車を買った。'), (COMMUTE, '自転車を借りようと思う。'),
])
def test_distinct_preparation_does_not_trigger_a_choice_question(memo, action):
    assert not completed_reply(memo, action)
    assert choose(memo, action, tier='Q3_PREMIUM', emotion='平穏', categories=('生活',))[2] is None


@pytest.mark.parametrize('already_answered', [True, False])
def test_earlier_first_question_can_be_answered_but_completed_reply_stays_closed(
        natural_questions, qdb, monkeypatch, already_answered):
    import re
    from cocolon_meaning_experience_engine import emlis_question

    with monkeypatch.context() as old:
        old.setattr(emlis_question, '_ROUTINE', re.compile('(?!)'))
        user, parent, owner, dto = start(natural_questions, qdb, old, 'premium', '毎朝、英語を勉強することにした。')
        _question_only(dto)
        if already_answered:
            dto = run(answer(owner, user, dto, SPEAK, 'prior-answer'))
            assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    owner = _decision_owner(monkeypatch)
    assert dto == run(owner.get(user, parent))
    if not already_answered:
        dto = run(answer(owner, user, dto, SPEAK, 'new-answer'))
        _awaiting_next(dto)
        dto = run(owner.action(user, dto['thread_id'], action='stop',
                               expected_revision=dto['revision'], idempotency_key='stop'))
        assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, parent))
        assert '英語を話せるようになりたかった' in dto['current_observation']['text']
