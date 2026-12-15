"""A choice, its stated purpose and a conditional alternative have different meanings."""
import json

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind


WALK = '仕事帰りに一駅分歩くことにした。'
PHONE = '今夜は寝る前にスマホを見ないことにした。'


@pytest.mark.parametrize('memo,focus', [
    (WALK, '仕事帰りに一駅分歩くことにした'),
    ('会社帰りに一駅手前で降りて歩くことにしました。', '会社帰りに一駅手前で降りて歩くことにした'),
    ('明日から、通勤のときに一駅分歩くことにした。', '明日から、通勤のときに一駅分歩くことにした'),
    ('毎朝、朝ごはんの後に近所を散歩することにした。', '毎朝、朝ごはんの後に近所を散歩することにした'),
    ('昼休みに会社の周りを歩くことにした。', '昼休みに会社の周りを歩くことにした'),
    ('今日から毎朝、川沿いを走ることに決めた。', '今日から毎朝、川沿いを走ることに決めた'),
    ('帰宅後に家でストレッチをすることに決めた。', '帰宅後に家でストレッチをすることに決めた'),
    (PHONE, '今夜は寝る前にスマホを見ないことにした'),
    ('寝る前はスマートフォンを使わないことにしました。', '寝る前はスマートフォンを使わないことにした'),
    ('私は毎晩、寝る前に読書をすることにしました。', '毎晩、寝る前に読書をすることにした'),
    ('今夜はスマホを見ずに早く寝ることにした。', '今夜はスマホを見ずに早く寝ることにした'),
    ('仕事の後はメールを見ないことにしました。', '仕事の後はメールを見ないことにした'),
])
def test_ask_about_the_decision_including_when_and_where(memo, focus):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, tier=tier, emotion='平穏', categories=('生活',))
        assert question.prompt_private == focus + 'のは、どんな理由からですか？'
        bind(thread, plan, question)
        assert not choose(memo, tier=tier, emotion='自己理解')[2]


@pytest.mark.parametrize('memo,action', [
    ('母が仕事帰りに一駅分歩くことにした。', ''), ('姉は毎朝、公園を散歩することにした。', ''),
    ('体を動かしたかったので、帰りは一駅分歩くことにした。', ''), ('昨日、一駅分歩いた。', ''),
    ('仕事帰りに一駅分歩いてみたい。', ''), ('会社帰りに一駅分歩くことにしたと聞いた。', ''),
    ('雨が降ったら家でストレッチをすることにした。', ''), ('毎朝、近所を散歩できなかった。', ''),
    ('寝る前にスマホを見ないことにしたらどうですか？', ''), (WALK + 'やっぱりやめた。', ''),
    ('家族が寝る前はスマホを見ないことにした。', ''), ('寝る前にスマホを見なかった。', ''),
    ('今夜はスマホを見ないと決めていない。', ''), ('眠れなかったから、今夜はスマホを見ないことにした。', ''),
    (WALK, '体を動かしたかったからです。'), (PHONE, 'ぐっすり眠りたかったからです。'),
])
def test_no_other_actor_hypothesis_or_known_reason(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, emotion='平穏', categories=('生活',))[2]


@pytest.mark.parametrize('memo,words', [
    (WALK, ['歩きたいです。']), (WALK, ['母が体を動かしたいからです。']),
    (PHONE, ['体を動かしたかったからです。']), (PHONE, ['よく眠れました。']),
    (WALK, ['運動不足を解消したいからです。', '雨の日は母が家で体操をします。']),
    (WALK, ['健康のためです。', '雨の日はテレビを見ます。']),
    (PHONE, ['睡眠の質を上げたいからです。', '雨の日は公園で体操をします。']),
])
def test_only_a_related_answer_can_open_the_next_turn(memo, words):
    event = completed_reply(memo, '')
    if len(words) == 2:
        assert decision_step(event, words[:1], False)
    assert not decision_step(event, words, False)


def start(natural_questions, qdb, monkeypatch, tier, memo):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    assert 'code' not in qdb.query(
        'update public.emotions set category=array[$2::text], emotions=array[$3::text], emotion_details=$4 where id=$1',
        [parent, '生活', '平穏', json.dumps([dict(type='平穏', strength='medium')])])
    owner = _decision_owner(monkeypatch)
    return user, parent, owner, run(owner.start(user, parent))


@pytest.mark.parametrize('tier,memo,finish,count', [
    ('free', WALK, 'none', 0), ('free', PHONE, 'none', 0), ('plus', WALK, 'skip', 1), ('plus', PHONE, 'answer', 1),
    ('premium', WALK, 'stop', 1), ('premium', PHONE, 'skip', 2), ('premium', WALK, 'stop', 2),
    ('premium', WALK, 'skip', 3), ('premium', PHONE, 'answer', 3), ('premium', WALK, 'answer', 3),
])
def test_actual_decision_and_possible_alternative(natural_questions, qdb, monkeypatch, tier, memo, finish, count):
    rounds = (
        ('一駅分歩くことにしたのは', '少し体を動かしたかったからです。', '少し体を動かしたかった'),
        ('体の動かし方を変えるとしたら', '雨の日は家でストレッチをします。', '雨の日は家でストレッチをする'),
        ('体の動かし方を選ぶときに何を大切に', '無理なく続けることを大切にしています。', '無理なく続けることを大切にしている'),
    ) if memo == WALK else (
        ('スマホを見ないことにしたのは', 'ゆっくり眠りたかったからです。', 'ゆっくり眠りたかった'),
        ('過ごし方を変えるとしたら', '休みの前日は音楽を聴きます。', '休みの前日は音楽を聴く'),
        ('過ごし方を決めるときに何を大切に', '自分の時間を大切にしています。', '自分の時間を大切にしている'),
    )
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    saved = []
    for n, (focus, words, _) in enumerate(rounds[:count], 1):
        _question_only(dto)
        issued = dto['pending_question']
        assert dto == run(owner.get(user, parent))
        assert focus in issued['text'] and issued['text'].count('？') == 1
        if n == count and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=issued['question_id'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        saved.append((issued['question_id'], words))
        if tier == 'premium' and n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    text = dto['current_observation']['text']
    assert memo[:-1] in text and '穏やか' in text
    assert not any(w in text for w in ('責任感', '歩いた', '眠れた', 'ストレッチをした', '？'))
    for n, (_, _, detail) in enumerate(rounds, 1):
        assert (detail in text) == (n <= len(saved))


@pytest.mark.parametrize('answers,expected', [
    (['今は分かりません。'], '理由は、今はまだはっきりしない'),
    (['健康のためです。', 'まだわかりません。'], 'どんなときに変えるか'),
    (['運動不足を解消したいからです。', '雪の日は家で体操をします。', '今は答えたくありません。'], 'ここで伺うのを終わり'),
])
def test_stop_on_unknown_or_declined_answer(natural_questions, qdb, monkeypatch, answers, expected):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', WALK)
    for n, words in enumerate(answers, 1):
        _question_only(dto)
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < len(answers):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert expected in text and '一駅分歩くことにした' in text and '責任感' not in text
    if len(answers) == 3:
        assert '運動不足を解消したい' in text and '雪の日は家で体操をする' in text


@pytest.mark.parametrize('subsequent', [
    ['体調次第です。'], ['母が歩くそうです。'], ['雨の日は家で体操をします。', '無理をしないことです。'],
])
def test_short_supplement_never_erases_answered_prefix(natural_questions, qdb, monkeypatch, subsequent):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', WALK)
    for n, words in enumerate(['少し体を動かしたかったからです。', *subsequent]):
        if n:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'next-{n}'))
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert '仕事帰りに一駅分歩くことにした' in text and '少し体を動かしたかった' in text
    assert '「' + subsequent[-1][:-1] + '」' in text
    assert '責任感' not in text and '歩いた' not in text
