"""A chosen routine, its timing and a hypothetical exception are distinct."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind
from test_emlis_routine_conditions import COMMUTE, REASON
from test_emlis_routine_questions import start
from test_emlis_study_schedule import ENGLISH, SPEAK, WHEN


PIANO = '毎朝、出勤前にピアノを15分練習することにした。'
REHEARSE = '上手に弾けるようになりたかったからです。'


@pytest.mark.parametrize('memo,subject', [
    (PIANO, '毎朝、出勤前にピアノを15分練習する'),
    ('私は夕食後にギターの練習をすることにしました。', '夕食後にギターの練習をする'),
    ('仕事が終わった後にバイオリンを練習することにした。', '仕事が終わった後にバイオリンを練習する'),
    ('休みの日の朝に発声練習を20分することに決めた。', '休みの日の朝に発声練習を20分する'),
    ('毎朝8時30分から10分ずつ手話を練習することにした。', '毎朝8時30分から10分ずつ手話を練習する'),
    ('毎週土曜日にスピーチを練習するって決めた。', '毎週土曜日にスピーチを練習する'),
    ('学校から帰ったあとに算数の復習をすることにしたよ。', '学校から帰ったあとに算数の復習をする'),
    ('平日の夜は資格の勉強をすることにした。', '平日の夜は資格の勉強をする'),
    ('夜の九時からスペイン語を勉強することにしたんです。', '夜の九時からスペイン語を勉強する'),
    ('毎朝、公園を２０分歩くことにした。', '毎朝、公園を２０分歩く'),
    ('昼休みに10分、近所を散歩することにした。', '昼休みに10分、近所を散歩する'),
    ('帰宅してから家でストレッチを10分することにした。', '帰宅してから家でストレッチを10分する'),
    ('毎朝、ラジオ体操をすることにしたんだ。', '毎朝、ラジオ体操をする'),
    ('寝る前に15分だけ読書をすることにした。', '寝る前に15分だけ読書をする'),
    ('平日にはドラムの練習をすることにした。', '平日にはドラムの練習をする'),
    ('夜の8時半から、お風呂に入る前に軽く運動することにした。', '夜の8時半から、お風呂に入る前に軽く運動する'),
    ('休日の夕方に新しい曲を30分練習することに決めた。', '休日の夕方に新しい曲を30分練習する'),
    ('入浴後、夜10時には苦手な発音を練習するって決めた。', '入浴後、夜10時には苦手な発音を練習する'),
])
def test_question_keeps_object_schedule_and_duration(memo, subject):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, emotion='平穏', categories=('生活',))
        assert subject in q.prompt_private and q.prompt_private.endswith('どんな理由からですか？')
        assert q.prompt_private.count('？') == 1
        bind(thread, plan, q)
        assert not choose(memo, tier=tier, emotion='自己理解', categories=('生活',))[2]


@pytest.mark.parametrize('memo,action', [
    ('父は毎朝ピアノを練習することにした。', ''), ('先生が夜に発声練習をするって決めた。', ''),
    ('夕食後にギターの練習をすることにしたらしい。', ''), ('毎朝ギターを練習するって決めたと聞いた。', ''),
    ('夜9時に練習することには決めていません。', ''), ('夕食後にピアノを練習した。', ''),
    ('時間があればピアノを練習することにした。', ''), ('朝食後に発声練習をすることにしたらどう？', ''),
    ('発表会に備えるため、ギターを10分練習することにした。', ''), ('帰ったら単語を復習することにした。', ''),
    ('休日には母が好きな曲を練習することにした。', ''),
    ('夕食後、午後8時には時間があれば発声練習をすることにした。', ''),
    ('週末には難しい曲を練習することにしたと聞いた。', ''),
    (PIANO + 'でもやっぱりやめた。', ''), (PIANO, REHEARSE),
])
def test_no_new_question_without_an_open_personal_choice(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, emotion='平穏', categories=('生活',))[2]


def test_repeated_practice_object_is_bound_to_the_authored_reason():
    event = completed_reply(PIANO, '')
    answer_text = 'ピアノがもっと上手になりたかったからです。'
    assert decision_step(event, [answer_text], False) == (
        'boundary', '「毎朝、出勤前にピアノを15分練習する」とのことですが、練習する時間帯を変えるとしたら、どんなときですか？')


def test_undecided_time_stays_an_open_choice():
    memo = '夜9時に練習しようか迷っている。'
    assert not completed_reply(memo, '')
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, emotion='平穏', categories=('生活',))
        assert q.prompt_private == '夜9時に練習しようかどうか、決めるうえで何が気になっていますか？'
        bind(thread, plan, q)


@pytest.mark.parametrize('memo,answers', [
    ('毎週土曜日にピアノを練習することにした。', [REHEARSE]),
    ('ピアノを1時間練習することにした。', [REHEARSE]),
    ('夜曲を練習することにした。', [REHEARSE]),
    (PIANO, ['ギターがもっと上手になりたいからです。']),
    (PIANO, ['妹が上手になりたいからです。']), (PIANO, ['今は答えたくないです。']),
    (PIANO, ['上手に弾けるようになりました。']), (PIANO, [REHEARSE, '今はわかりません。']),
    (PIANO, [REHEARSE, '弟は夜に練習します。']), (PIANO, [REHEARSE, '寝坊した日は夜に練習します。']),
    (PIANO, [REHEARSE, '残業がある日です。翌朝にします。']),
    (PIANO, [REHEARSE, '夜に練習するのは、時間がないときです。']),
    (PIANO, [REHEARSE, WHEN, '夕食後です。']),
])
def test_follow_up_needs_a_time_of_day_and_an_unanswered_question(memo, answers):
    event = completed_reply(memo, '')
    assert event and not decision_step(event, answers, False)


@pytest.mark.parametrize('tier,memo,answers,finish,retained', [
    ('free', PIANO, [], 'none', ''),
    ('plus', PIANO, [], 'skip', ''),
    ('plus', PIANO, [REHEARSE], 'answer', ''),
    ('premium', PIANO, [REHEARSE], 'stop', ''),
    ('premium', PIANO, [REHEARSE, WHEN], 'skip', '「朝に時間がないとき」'),
    ('premium', PIANO, [REHEARSE, WHEN, '夕食後です。'], 'answer', '朝に時間がないときは、夕食後に練習する'),
    ('premium', PIANO, [REHEARSE, WHEN, '19時30分にします。'], 'answer', '朝に時間がないときは、19時30分に練習する'),
    ('premium', PIANO, ['朝に時間がない時は夜に練習します。' + REHEARSE], 'answer', '朝に時間がないときは、夜に練習する'),
    ('premium', PIANO, [REHEARSE, WHEN + '夜に練習します。'], 'answer', '朝に時間がないときは、夜に練習する'),
    ('premium', PIANO, [REHEARSE, '夜に練習します。' + WHEN], 'answer', '朝に時間がないときは、夜に練習する'),
    ('premium', PIANO, [REHEARSE, '夜に練習するのは、' + WHEN], 'answer', '朝に時間がないときは、夜に練習する'),
    ('premium', ENGLISH, [SPEAK, '翌朝に勉強します。残業がある日です。'], 'answer', '残業がある日は、翌朝に勉強する'),
    ('premium', COMMUTE, [REASON, 'バスで通勤します。雨の日です。'], 'answer', '雨の日は、バスで通勤する'),
])
def test_only_issued_questions_enter_the_saved_observation(natural_questions, qdb, monkeypatch,
                                                           tier, memo, answers, finish, retained):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    prompts = (
        '毎朝、出勤前にピアノを15分練習することにしたのは、どんな理由からですか？',
        '「毎朝、出勤前にピアノを15分練習する」とのことですが、練習する時間帯を変えるとしたら、どんなときですか？',
        '朝に時間がないときは、いつ練習しようと考えていますか？',
    )
    saved = []
    for n, words in enumerate(answers, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        issued = dto['pending_question']
        if memo == PIANO:
            assert issued['text'] == prompts[n - 1]
        saved.append((issued['question_id'], words))
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < len(answers) or finish in ('stop', 'skip'):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if finish == 'stop' else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'choice-{n}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == len(answers) + int(finish == 'skip')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    text = dto['current_observation']['text']
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'OBSERVATION'] == [text]
    assert retained in text
    if tier != 'free':
        assert memo[:-1] in text and '穏やか' in text
        assert not any(s in text for s in ('練習したの', '通勤したの', '責任感', '？'))
        if answers:
            reason = {PIANO: REHEARSE, ENGLISH: SPEAK, COMMUTE: REASON}[memo]
            assert reason in answers[0] and reason.removesuffix('からです。') in text
        if memo == PIANO:
            assert ('朝に時間がない' in text) == any('朝に時間がない' in words for words in answers)
            assert '勉強する' not in text
