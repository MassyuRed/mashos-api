"""A change of circumstances can leave the action, not the reason, open."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind
from test_emlis_routine_questions import start, WALK, PHONE


COMMUTE = '来週から自転車で会社に行くことにした。'
LUNCH = '明日からお弁当を作ることにした。'
REASON = '通勤中にも体を動かしたかったからです。'
SAVING = '昼食代を節約したかったからです。'


@pytest.mark.parametrize('memo,subject', [
    (COMMUTE, '来週から自転車で会社に行く'),
    ('私は毎朝、会社まで歩いて行くことにしました。', '毎朝、会社まで歩いて行く'),
    ('来月から職場まで自転車で通うことにしました。', '来月から職場まで自転車で通う'),
    ('平日は自転車で勤務先まで行くことにした。', '平日は自転車で勤務先まで行く'),
    ('来週から通勤は自転車にすることにした。', '来週から通勤は自転車にする'),
    ('明日から歩いて通勤することにした。', '明日から歩いて通勤する'),
    ('来週から自転車通勤にすることにした。', '来週から自転車通勤にする'),
    (LUNCH, '明日からお弁当を作る'),
    ('来週からお昼は自炊することにした。', '来週からお昼は自炊する'),
    ('平日の昼食はお弁当にすることにしました。', '平日の昼食はお弁当にする'),
    ('職場に弁当を持って行くことにした。', '職場に弁当を持って行く'),
])
def test_personal_choice_with_time(memo, subject):
    for level in ('Q3_PLUS', 'Q3_PREMIUM'):
        t, p, q = choose(memo, tier=level, emotion='平穏', categories=('生活',))
        assert q.prompt_private == subject + 'ことにしたのは、どんな理由からですか？'
        bind(t, p, q)
        assert not choose(memo, tier=level, emotion='自己理解', categories=('生活',))[2]


@pytest.mark.parametrize('memo,action', [
    ('姉が職場まで歩いて行くことにした。', ''), ('雨が降ったらバスで会社に行くことにした。', ''),
    ('会社へ自転車で行った。', ''), ('職場まで歩いて行きたい。', ''),
    ('来週から自転車で会社に行くことにしたと聞いた。', ''), (COMMUTE, REASON),
    ('通勤時間を短くしたいので自転車で会社に行くことにした。', ''),
    ('妹は毎朝お弁当を作ることにした。', ''), ('お弁当を作ろうか迷っている。', ''),
    ('昼食代を節約したくて、明日からお弁当を作ることにした。', ''), (LUNCH, SAVING),
    ('明日からお弁当を作ることにしたらいいのに。', ''), ('お弁当を作った。', ''),
])
def test_no_invented_decision_or_request_for_known_reason(memo, action):
    assert not completed_reply(memo, action)
    for level in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=level, emotion='平穏', categories=('生活',))[2]


@pytest.mark.parametrize('memo,words', [
    (COMMUTE, ['母が体を動かしたかったからです。']), (COMMUTE, ['体を動かしました。']),
    (COMMUTE, [REASON, '雨の日は母がバスで通勤します。']), (COMMUTE, [REASON, 'もうやめます。']),
    (LUNCH, ['食費が減りました。']), (LUNCH, ['友達が節約したいからです。']),
    (LUNCH, [SAVING, '疲れたら会社に行きません。']), (LUNCH, [SAVING, '今は答えたくないです。']),
])
def test_unrelated_answers_and_declines_end_the_exchange(memo, words):
    assert not decision_step(completed_reply(memo, ''), words, False)


@pytest.mark.parametrize('memo,reason,when,expected', [
    (COMMUTE, REASON, '雨が降ったら。', '雨が降ったら、どのように通勤しようと考えていますか？'),
    (LUNCH, SAVING, '朝に時間がない時です。', '朝に時間がないときは、食事をどう用意したいですか？'),
    (WALK, '健康のためです。', '忙しい日。', '忙しい日は、一駅分歩く代わりに、どう過ごしたいですか？'),
    (PHONE, 'よく眠りたいからです。', '翌日が休みなら。', '翌日が休みのときは、どんなふうに過ごしたいですか？'),
])
def test_condition_does_not_imply_action(memo, reason, when, expected):
    event = completed_reply(memo, '')
    assert decision_step(event, [reason, when], False) == ('alternative', expected)
    assert not decision_step(event, [reason, when, 'わかりません。'], False)


@pytest.mark.parametrize('tier,memo,answers,finish,expected', [
    ('free', COMMUTE, [], 'none', ''),
    ('plus', LUNCH, [SAVING], 'answer', '昼食代を節約したかった'),
    ('premium', COMMUTE, [REASON, '雨の日です。'], 'stop', '「雨の日」'),
    ('premium', COMMUTE, [REASON, '雨の日です。'], 'skip', '「雨の日」'),
    ('premium', COMMUTE, [REASON, '雨の日です。', '今はまだわかりません。'], 'answer', 'そのときにどうするか'),
    ('premium', COMMUTE, [REASON, '雨の日です。', '答えたくありません。'], 'answer', 'ここで伺うのを終わり'),
    ('premium', COMMUTE, [REASON, '雨の日です。', 'バスで通勤します。'], 'answer', '雨の日は、バスで通勤する'),
    ('premium', COMMUTE, [REASON, '雨の日です。', '地下鉄です。'], 'answer', '雨の日は、地下鉄で通勤する'),
    ('premium', COMMUTE, [REASON, '雨の日です。', '母は車です。'], 'answer', '「母は車です」'),
    ('premium', LUNCH, [SAVING, '朝に時間がないときです。', 'コンビニでおにぎりを買います。'],
     'answer', '朝に時間がないときは、コンビニでおにぎりを買う'),
    ('premium', COMMUTE, [REASON, '雨の日は電車で通勤します。', '無理なく続けることを大切にしています。'],
     'answer', '無理なく続けることを大切にしている'),
])
def test_conditional_answer_on_its_own_turn(natural_questions, qdb, monkeypatch, tier, memo, answers, finish, expected):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    saved = []
    for n, words in enumerate(answers, 1):
        _question_only(dto)
        issued = dto['pending_question']
        prompt = issued['text']
        assert dto == run(owner.get(user, parent))
        assert prompt.count('？') == 1
        if n == 1:
            assert memo[:-1] in prompt
        if n == 2:
            assert ('通勤の方法' if memo == COMMUTE else '食事の準備') in prompt
        if n == 3:
            if '電車' in answers[1]:
                assert '電車で通勤' in prompt and '何を大切に' in prompt
            elif memo == COMMUTE:
                assert prompt == '雨の日は、どのように通勤しようと考えていますか？'
            else:
                assert prompt == '朝に時間がないときは、食事をどう用意したいですか？'
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        saved.append((issued['question_id'], words))
        if tier == 'premium' and n < 3:
            _awaiting_next(dto)
            action = 'stop' if n == len(answers) and finish == 'stop' else 'continue'
            dto = run(owner.action(user, dto['thread_id'], action=action, expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{n}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                               question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto['issued_count'] == len(answers) + int(finish == 'skip')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    if answers:
        text = dto['current_observation']['text']
        assert expected in text and memo[:-1] in text and '穏やか' in text
        assert answers[0].removesuffix('からです。') in text
        assert ('バス' in text) == ('バスで通勤します。' in answers)
        assert not any(w in text for w in ('責任感', '通勤した', '買った', '？'))


def test_previously_closed_second_answer_stays_closed(natural_questions, qdb, monkeypatch):
    from cocolon_meaning_experience_engine import emlis_question

    with monkeypatch.context() as old:
        old.setattr(emlis_question, 'routine_condition', lambda detail, words: None)
        user, parent, owner, dto = start(natural_questions, qdb, old, 'premium', WALK)
        dto = run(answer(owner, user, dto, '健康のためです。', 'answer-1'))
        _awaiting_next(dto)
        dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                               idempotency_key='continue-1'))
        dto = run(answer(owner, user, dto, '雨の日です。', 'answer-2'))
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 2
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))


BIKE = '自転車で通勤することにした。'


@pytest.mark.parametrize('legacy_turn', [0, 1, 2, 3])
def test_commute_retains_old_questions_and_accepts_new_answers(
        natural_questions, qdb, monkeypatch, legacy_turn):
    import re
    from cocolon_meaning_experience_engine import emlis_question

    old_words = ['体を動かしたかったからです。', '雨の日は歩きます。', '無理なく続けることを大切にしています。']
    fresh_words = [REASON, '雨の日です。', 'バスで通勤します。']
    answers = old_words if legacy_turn >= 2 else fresh_words
    prompts = [
        '「自転車で通勤する」と決めたのは、どんな理由からですか？',
        '「自転車で通勤する」という選択を変えるとしたら、どんなときですか？' if legacy_turn >= 2 else
        '「自転車で通勤する」とのことですが、通勤の方法を変えるとしたら、どんなときですか？',
        '「雨の日は歩きます」という選び方で、特に大切にしていることは何ですか？' if legacy_turn == 3 else
        '「雨の日は歩きます」とのことですが、通勤の方法を決めるときに何を大切にしていますか？' if legacy_turn == 2 else
        '雨の日は、どのように通勤しようと考えていますか？',
    ]
    with monkeypatch.context() as old:
        if legacy_turn:
            old.setattr(emlis_question, '_ROUTINE', re.compile('(?!)'))
        user, parent, owner, dto = start(natural_questions, qdb, old, 'premium', BIKE)
        for n in range(max(0, legacy_turn - 1)):
            _question_only(dto)
            assert dto['pending_question']['text'] == prompts[n]
            dto = run(answer(owner, user, dto, answers[n], f'answer-{n}'))
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{n}'))
    owner = _decision_owner(monkeypatch)
    for n in range(max(0, legacy_turn - 1), 3):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert dto['pending_question']['text'] == prompts[n]
        dto = run(answer(owner, user, dto, answers[n], f'answer-{n}'))
        if n < 2:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == answers
    text = dto['current_observation']['text']
    assert '体を動かしたかった' in text and '雨の日' in text and '責任感' not in text
    if legacy_turn >= 2:
        assert '歩く' in text and '無理なく続ける' in text and 'バス' not in text
    else:
        assert 'バスで通勤する' in text and '歩く' not in text
