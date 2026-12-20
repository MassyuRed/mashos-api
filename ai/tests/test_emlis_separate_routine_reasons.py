"""Keep a person's stated reason on its own choice when asking about another one."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind
from test_emlis_routine_questions import start


LUNCH = '来週からお弁当を作ることにした。'
LUNCH_REASON = 'お弁当を作ることにしたのは、食費を節約したいからだ。'
BIKE = '月曜から自転車で通勤することにした。'
BOOK = '中国語の教科書を買った。'
READ = '毎週水曜の朝に中国語の教科書を読むことにした。'
PHONE = 'ぐっすり眠りたいので、寝る前はスマホを見ないことにした。'
WALK = '気分転換したくて、昼休みに職場の周りを歩くことにした。'
VOICE = '毎朝、歌う前に発声練習をすることにした。'
READING = WALK + BOOK + READ
COMMUTE = LUNCH + BIKE + LUNCH_REASON
STUDY = '試験に備えたかったからです。'
TRAINS = '満員電車を避けたかったからです。'
RAIN = '雨が降ったら。'
BUS = 'バスで通勤します。'


@pytest.mark.parametrize('memo,action,choice', [
    (LUNCH + '帰宅後にヨガをすることにした。お弁当を作るのは、節約したいからだ。', '', '帰宅後にヨガをすることにした。'),
    ('朝はお弁当を作ることにした。帰宅後にストレッチをすることにした。お弁当を作ることにした理由は、節約したいから。',
     '', '帰宅後にストレッチをすることにした。'),
    ('平日の朝、家で体操することにした。' + BIKE + '体操することにしたのは、気分転換したいから。', '', BIKE),
    ('昼食代を節約するために、お弁当を作ることにした。' + READ, '', READ),
    (VOICE + '平日はお弁当を持って行くことにした。お弁当を持って行くことにしたのは、食費を節約するためです。', '', VOICE),
    (LUNCH + '毎晩ピアノを練習することにした。ピアノを練習するのは発表会のためだ。', '', LUNCH),
    ('朝に図書館で法律の資料を読むことにした。' + LUNCH + LUNCH_REASON, '', '朝に図書館で法律の資料を読むことにした。'),
    ('来月から自炊することに決めた。' + BIKE + '自炊を決めたのは食費を節約したいからです。', '', BIKE),
    (COMMUTE, '', BIKE), (LUNCH + LUNCH_REASON + BIKE, '', BIKE), (BIKE + LUNCH + LUNCH_REASON, '', BIKE),
    (LUNCH + BIKE, LUNCH_REASON, BIKE), (LUNCH + BIKE + '来週から' + LUNCH_REASON, '', BIKE),
    (READING, '', READ), (BOOK + READ + WALK, '', READ), (READ + WALK, BOOK, READ),
    (BOOK + WALK, READ, READ), (WALK + READ + BOOK, '', READ), (READ + BOOK + WALK, '', READ),
    (PHONE + VOICE, '', VOICE), (VOICE + PHONE, '', VOICE),
    ('交通費を節約したかったので、来月から職場まで自転車で通うことにしました。' + LUNCH, '', LUNCH),
    ('試験に備えたいから、' + READ + VOICE, '', VOICE),
    (VOICE + LUNCH + '発声練習をすることにしたのは、喉を慣らしたかったからです。', '', LUNCH),
    (READ + LUNCH + '中国語の教科書を読むことにしたのは、試験に備えたいからだ。', '', LUNCH),
])
def test_target_only_the_unexplained_choice_and_keep_the_whole_context(memo, action, choice):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('生活',), emotion='平穏')
        assert question.prompt_private == choice[:-1] + 'のは、どんな理由からですか？'
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')
        [row] = [row for row in plan.nuclei if row.nucleus_id in question.decision.affected_meaning_refs]
        [span] = row.source_span_ids
        assert thread.resolver().resolve(span).raw_text == choice[:-1]
        bind(thread, plan, question)
        assert not choose(memo, action, tier=tier, categories=('生活',), emotion='自己理解')[2]


@pytest.mark.parametrize('memo', [
    LUNCH + BIKE + 'やめたのは節約したいから。', BIKE + READ + '読むのは試験のため。',
    LUNCH + BIKE + '通勤する理由は交通費を節約するため。', '母が朝ヨガをすることにした。' + PHONE,
    LUNCH + BIKE, LUNCH + BIKE + '食費を節約したいからだ。', LUNCH + BIKE + 'それは食費を節約したいからだ。',
    LUNCH + BIKE + LUNCH_REASON.replace('作る', '買う'), LUNCH + BIKE + LUNCH_REASON.replace('食費', '交通費'),
    LUNCH + BIKE + '母が' + LUNCH_REASON, '妹が' + COMMUTE, LUNCH + '父が' + BIKE + LUNCH_REASON,
    COMMUTE.replace('した。月曜', 'したと聞いた。月曜'), LUNCH_REASON + LUNCH + BIKE,
    COMMUTE.replace('自転車で通勤することにした。', '自転車で通勤しようか迷っている。'),
    COMMUTE + 'やっぱりやめた。', '母は' + READING, WALK + '姉が' + BOOK + READ,
    WALK + '数学の教科書を買った。' + READ, WALK + READ + 'やっぱりやめた。',
    WALK + '試験に備えたいので、' + READ, WALK + READ + STUDY, WALK + READ + VOICE,
    '試験に備えたいので、' + READ + '毎朝、英語を勉強することにした。',
    '運動不足を解消したいので、毎朝、公園を走ることにした。' + BIKE,
    PHONE + '寝る前はスマホを見ることにした。', LUNCH + '食費を節約したいので、明日から自炊することにした。',
])
def test_ambiguous_or_already_answered_choices_must_not_be_split(memo):
    assert not completed_reply(memo, '')
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, tier=tier, categories=('生活',), emotion='平穏')[2]


def test_premium_follows_the_commute_only_and_does_not_repeat_the_alternative():
    event = completed_reply(COMMUTE, '')
    step = decision_step(event, [TRAINS], False)
    assert '通勤の方法を変えるとしたら' in step[1] and 'お弁当' not in step[1]
    assert decision_step(event, [TRAINS, RAIN], False) == (
        'alternative', '雨が降ったら、どのように通勤しようと考えていますか？')
    assert not decision_step(event, [TRAINS, RAIN, BUS], False)
    followup = decision_step(event, [TRAINS, '雨が降ったら、バスで通勤します。'], False)
    assert followup[0] == 'criterion' and '通勤の方法を決めるときに何を大切に' in followup[1]
    for answer_text in ('分かりません。', '食費を節約したいからです。', '答えたくありません。', '母がそう言ったからです。'):
        assert not decision_step(event, [answer_text], False)


@pytest.mark.parametrize('tier,memo,replies,finish', [
    ('free', COMMUTE, [], 'none'), ('plus', READING, [], 'skip'), ('plus', READING, [STUDY], 'answer'),
    ('premium', COMMUTE, [TRAINS, RAIN, BUS], 'answer'),
    ('premium', COMMUTE, [TRAINS, '雨が降ったら、バスで通勤します。'], 'stop'),
    ('premium', COMMUTE, [TRAINS, '雨が降ったら、バスで通勤します。', '無理なく続けることを大切にしています。'], 'answer'),
    ('premium', COMMUTE, [TRAINS], 'stop'), ('premium', COMMUTE, [TRAINS, RAIN], 'skip'),
    ('premium', COMMUTE, ['分かりません。'], 'answer'),
    ('plus', COMMUTE, ['母が節約したかったからです。'], 'answer'),
    ('plus', READ + WALK + BOOK, [STUDY], 'answer'),
])
def test_saved_reply_places_each_reason_with_its_decision(natural_questions, qdb, monkeypatch, tier, memo, replies, finish):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    for n, words in enumerate(replies, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        dto = run(answer(owner, user, dto, words, f'reply-{n}'))
        if n < len(replies) or finish in ('stop', 'skip'):
            _awaiting_next(dto)
            stop = finish == 'stop' and n == len(replies)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if stop else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and not dto['can_continue']
    assert dto['issued_count'] == len(replies) + int(finish == 'skip')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == replies
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'OBSERVATION'] == [text]
    assert '穏やか' in text and '責任感' not in text and '？' not in text
    if memo == COMMUTE:
        assert '来週からお弁当を作ることにしたのは、食費を節約したいから' in text
        assert text.count('月曜から自転車で通勤することにした') == 1
        if replies and replies[0] == TRAINS:
            assert '満員電車を避けたかったので、月曜から自転車で通勤することにした' in text
        else:
            assert '満員電車' not in text and '母が節約したかったから、月曜' not in text
        assert ('バスで通勤する' in text) == any('バス' in r for r in replies)
    else:
        assert '職場の周りを歩くことにしたのは、気分転換したいから' in text
        assert '中国語の教科書を買った' in text and '毎週水曜の朝に中国語の教科書を読むことにした' in text
        assert ('試験に備えたかった' in text) == bool(replies)
