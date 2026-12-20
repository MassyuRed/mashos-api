"""Read what was chosen, the full object, and what (if anything) remains open."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind
from test_emlis_routine_questions import start


READ = '明日から、出勤前の朝7時に教材を読むことにした。'
REVIEW = '昼休みにテキストを10分だけ読み返すことにした。'
COMPOSE = '来月から、帰宅後の午後8時に作曲を練習することにした。'
RHYTHM = '水曜日にはリズムの取り方を練習することにした。'
LIBRARY = '来月から、休みの日は近くの図書館で参考書を読むことに決めた。'
SING = '毎晩、歌の息継ぎのタイミングを練習することにした。'
EXAM = '試験に備えたかったからです。'
IMPROVE = 'もっと上達したかったからです。'
WHEN = '朝に時間がないときです。'


@pytest.mark.parametrize('choice', [
    '土曜の夜には次の課題を練習する', '毎週火曜の朝に新しい曲を練習する',
    '毎週木曜の昼休みには英語の発音を練習する', '土曜の午前9時にフルートの練習をする',
    '放課後の午後４時から英語の教材を読む', '平日は帰宅後の夜の8時ごろに30分だけ運動する',
    '出勤前の朝7時に教材を読む', '授業の前に講義の資料を読む', '寝る前に数学の教科書を読み直す',
    '日曜の朝にピアノの指の動かし方を練習する', '毎日、放課後に30分だけ合唱の課題曲を練習する',
    '来週から土曜の午前中にフルートの曲を練習する', '平日の帰宅後の21時頃にはテキストを読み返す',
    '毎日、電車の中で研修の資料を読む', '毎朝、面接の受け答えを練習する',
    '毎朝、スピーチの間の取り方を練習する', '水曜日にはリズムの取り方を練習する',
    '来月から、休みの日は近くの図書館で参考書を読む', '毎晩、歌の息継ぎのタイミングを練習する',
    '毎週水曜、大学の自習室でテキストを読み返す', '朝は家の近くのカフェで、研修の資料を読む',
    '休日に駅前の喫茶店で教科書を読む', '木曜の夜に平泳ぎの足の動かし方を練習する',
    '毎朝、水泳の息継ぎを練習する', '午前8時ごろにダンスの手の動きを練習する',
])
def test_ask_one_question_with_the_whole_choice(choice):
    memo = f'私は{choice}ことにしました。'
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, emotion='平穏', categories=('生活',))
        assert q.prompt_private in (f'{choice}ことにしたのは、どんな理由からですか？',
                                    f'「{choice}」と決めたのは、どんな理由からですか？')
        bind(thread, plan, q)
        assert not choose(memo, tier=tier, emotion='自己理解', categories=('生活',))[2]


@pytest.mark.parametrize('memo,action', [
    ('土曜の夜には妹が次の課題を練習することにした。', ''), ('父は帰宅後の午後8時に資料を読むことにした。', ''),
    ('出勤前の朝7時に教材を読むことにしたと聞いた。', ''), ('帰宅後の午後8時に作曲を練習できなかった。', ''),
    ('毎朝、水彩画の色の塗り方を練習することにしたい。', ''), ('夜に資料を読むことにしたらどうかな？', ''),
    ('発表会に備えるため、水曜の夜にリズムの取り方を練習することにした。', ''),
    ('試験に備えたくて、朝食後に教材を読むことにした。', ''), ('帰ったら教材を読むことにした。', ''),
    ('母が毎日、電車の中で資料を読むことに決めた。', ''), ('面接の受け答えを練習してみた。', ''),
    ('母は近くの図書館で参考書を読むことに決めた。', ''), ('近所のカフェが空いていたら資料を読むことにした。', ''),
    ('兄が毎晩、歌の息継ぎを練習することにした。', ''), ('合唱の息継ぎを練習することにしたと聞いた。', ''),
    ('静かに勉強したいので、近くの図書館で参考書を読むことにした。', ''),
    (LIBRARY, '集中して読みたかったからです。'), (SING, '上手に歌えるようになりたかったからです。'),
    (READ, EXAM), (RHYTHM, IMPROVE), (COMPOSE + 'でもやっぱりやめた。', ''),
])
def test_no_reason_question_without_a_personal_open_choice(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, emotion='平穏', categories=('生活',))[2]


@pytest.mark.parametrize('memo,words', [
    ('毎日、電車の中で研修の資料を読むことにした。', [EXAM]),
    (LIBRARY, ['勉強に集中したかったからです。']),
    (RHYTHM, [IMPROVE]), ('週末に教材を10分読むことにした。', [EXAM]),
    (READ, ['妹が試験に備えたいからです。']), (READ, ['試験に合格しました。']),
    ('寝る前に英語の教材を読むことにした。', ['中国語を話せるようになりたいからです。']),
    (READ, [EXAM, '今は答えたくないです。']), (READ, [EXAM, '母は夜に読みます。']),
    (READ, [EXAM, '朝に時間がないときは、昼休みに教材を読みます。']),
    (READ, [EXAM, WHEN, '昼休みです。']), (COMPOSE, [IMPROVE, '帰宅が遅い日は休みます。']),
])
def test_only_continue_if_the_answer_leaves_a_real_gap(memo, words):
    event = completed_reply(memo, '')
    assert event and not decision_step(event, words, False)


@pytest.mark.parametrize('tier,memo,words,finish,expected', [
    ('free', READ, [], 'none', ''),
    ('plus', READ, [], 'skip', ''),
    ('plus', READ, [EXAM], 'answer', '試験に備えたかった'),
    ('plus', RHYTHM, [IMPROVE], 'answer', 'もっと上達したかった'),
    ('premium', LIBRARY, ['静かな場所で勉強したかったからです。'], 'answer', '静かな場所で勉強したかった'),
    ('premium', SING, ['上手に歌えるようになりたかったからです。', '残業がある日は翌朝に練習します。'],
     'answer', '残業がある日は翌朝に練習する'),
    ('premium', READ, [EXAM], 'stop', '試験に備えたかった'),
    ('premium', READ, [EXAM, WHEN], 'skip', '「朝に時間がないとき」'),
    ('premium', READ, [EXAM, WHEN, '昼休みです。'], 'answer', '朝に時間がないときは、昼休みに教材を読む'),
    ('premium', READ, [EXAM, '朝に時間がないときは、昼休みに教材を読みます。'], 'answer',
     '朝に時間がないときは昼休みに教材を読む'),
    ('premium', READ, [EXAM + '寝坊した日は、夕食後に読みます。'], 'answer', '寝坊した日は、夕食後に読む'),
    ('premium', COMPOSE, [IMPROVE, '翌朝に練習します。帰宅が遅くなった日です。'], 'answer',
     '帰宅が遅くなった日は、翌朝に練習する'),
    ('premium', REVIEW, ['授業の内容を復習したかったからです。', '予定がある日です。', '夜です。'], 'answer',
     '予定がある日は、夜にテキストを読み返す'),
    ('premium', REVIEW, [EXAM, '予定がある日は夜に読み返します。'], 'answer', '予定がある日は夜に読み返す'),
])
def test_observation_and_history_are_bound_to_completed_turns(natural_questions, qdb, monkeypatch,
                                                            tier, memo, words, finish, expected):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    prompts = [
        '明日から、出勤前の朝7時に教材を読むことにしたのは、どんな理由からですか？',
        '「明日から、出勤前の朝7時に教材を読む」とのことですが、読む時間帯を変えるとしたら、どんなときですか？',
        '朝に時間がないときは、いつ教材を読もうと考えていますか？',
    ]
    saved = []
    for number, reply in enumerate(words, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        question = dto['pending_question']
        if memo == READ:
            assert question['text'] == prompts[number - 1]
        if memo == REVIEW and number == 2:
            assert '読み返す時間帯を変えるとしたら' in question['text']
        if memo == REVIEW and number == 3:
            assert question['text'] == '予定がある日は、いつテキストを読み返そうと考えていますか？'
        saved.append((question['question_id'], reply))
        dto = run(answer(owner, user, dto, reply, f'answer-{number}'))
        if number < len(words) or finish in ('stop', 'skip'):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if finish == 'stop' else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'choice-{number}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and not dto['pending_question']
    assert dto['issued_count'] == len(words) + int(finish == 'skip')
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    final = dto['current_observation']['text']
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'OBSERVATION'] == [final]
    if tier != 'free':
        assert expected in final and memo[:-1] in final and '穏やか' in final
        assert not any(s in final for s in ('責任感', '勉強する', '練習したの', '読んだの', '？'))
        if words:
            assert words[0].split('からです。')[0] in final
