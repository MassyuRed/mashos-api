"""A decision made today is not evidence of doing it or of its effect."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from cocolon_meaning_experience_engine.natural_reply import _routine_reply
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


WAKE = '明日から朝は六時に起きることにした。'
JOURNAL = '今週から寝る前に日記をつけることにした。'
LUNCH = '平日のお昼にお弁当を持っていくことにした。'
STRETCH = 'お風呂上がりに軽くストレッチすることにした。'
WALK = '出勤前に近所を少し歩くことにした。'


@pytest.mark.parametrize('memo,goal,condition,action', [
    ('来週からは朝6時半に起きることにしました。', '朝に余裕を持ちたくて。', '休日です。', '七時半です。'),
    ('平日は早起きすると決めました。', '生活リズムを整えたいから。', '前日に夜更かしした日です。', '８時に起床します。'),
    ('毎晩日記をつけることにした。', '一日を振り返りたくて。', '疲れた日です。', '一行だけ書きます。'),
    ('今夜からは日記を付けることにしました。', '気持ちを整理したいからです。', '余裕がないとき。', '書きません。'),
    ('お風呂あがりに軽いストレッチをすることにした。', '体をほぐしたくて。', '帰りが遅いとき。', '休みます。'),
    ('朝は近所を散歩することにした。', '気分転換したくて。', '雨なら。', '家で体操をします。'),
])
def test_short_reasons_and_separate_answers(memo, goal, condition, action):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, categories=['生活'])
        assert 'どんな理由' in q.prompt_private
        bind(thread, plan, q)
        assert not choose(memo, tier=tier, categories=['生活'], emotion='自己理解')[2]
    event = completed_reply(memo, '')
    assert decision_step(event, [goal], False)[0] == 'boundary'
    kind, prompt = decision_step(event, [goal, condition], False)
    assert kind == 'alternative' and '雨は、' not in prompt
    assert not decision_step(event, [goal, condition, action], False)
    text = _routine_reply(event, [goal, condition, action], dict(memo=memo, emotions=['平穏']))
    assert goal.removesuffix('。').removesuffix('からです').removesuffix('から') in text
    assert not any(s in text for s in ('たくてから', 'ますという', 'ませんという', 'ですという', 'たくてという'))
    if action == '七時半です。':
        assert '七時半に起きる' in text
    if action == '書きません。':
        assert '書かない' in text


@pytest.mark.parametrize('memo,answers', [
    (WAKE, ['母が朝に余裕を持ちたいからです。']),
    (WAKE, ['朝に余裕ができた。']),
    (WAKE, ['一日を振り返りたくて。']),
    (WAKE, ['朝に余裕を持ちたいから。', '休日は母が六時に起きます。']),
    (JOURNAL, ['何となく。']),
    (JOURNAL, ['日記を書きたくて。']),
    (JOURNAL, ['友人が一日を振り返りたくて。']),
    (JOURNAL, ['一日を振り返りたいから。', '疲れた日は姉が一行書きます。']),
    (STRETCH, ['体をほぐしたくて。', '帰りが遅い日は父が休みます。']),
    (WALK, ['気分転換したくて。', '雨なら休むかもしれない。']),
])
def test_do_not_extend_an_unrelated_or_hypothetical_answer(memo, answers):
    assert not decision_step(completed_reply(memo, ''), answers, False)


@pytest.mark.parametrize('memo', [WAKE, JOURNAL, STRETCH, LUNCH])
def test_do_not_ask_for_a_known_reason_or_another_persons_choice(memo):
    for other in ('妹は' + memo, '父が' + memo, '節約したいから、' + memo, memo[:-1] + 'と聞いた。',
                  memo.replace('した。', 'したい。'), memo + 'やっぱりやめた。'):
        assert not completed_reply(other, '')
    assert not completed_reply(memo, '朝に余裕を持ちたいからです。')


def test_keep_the_registered_before_change_question_while_improving_its_wording():
    event = completed_reply('明日からお弁当を作ることにした。', '')
    answers = ['食費を節約したいからです。', '寝坊した朝はパンを買います。']
    old = '「寝坊した朝はパンを買います」とのことですが、食事の準備を決めるときに何を大切にしていますか？'
    assert decision_step(event, answers, False, issued_prompt=old) == ('criterion', old)
    current = decision_step(event, answers, False)
    assert current[1] == '「寝坊した朝はパンを買います」と伺いました。食事の準備をするとき、何を大切にしていますか？'
    assert decision_step(event, answers, False, issued_prompt=old.replace('パン', 'おにぎり')) == current


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,label,strength,feeling,answers,focus,words', [
    (WAKE, '不安', 'weak', '少し不安な気持ち',
     ('朝に余裕を持ちたいから。', '前の晩に帰りが遅かった日です。', '七時に起きます。'),
     ('六時に起きる', '起きる時刻を変える', '何時に起きようと'), ('朝に余裕を持ちたい', '前の晩に帰りが遅かった日', '七時に起きる')),
    (JOURNAL, '平穏', 'strong', 'とても穏やかな気持ち',
     ('一日を振り返りたいからです。', '疲れた日は一言だけ書きます。', '無理なく続けることを大切にしています。'),
     ('寝る前に日記をつける', '日記のつけ方を変える', '日記をつけるうえで'), ('一日を振り返りたい', '疲れた日は一言だけ書く', '無理なく続けること')),
    (LUNCH, '喜び', 'medium', 'うれしい気持ち',
     ('お昼代を節約したいからです。', '朝、時間がない日はおにぎりを買います。', '手軽さを大切にしています。'),
     ('平日のお昼に', '食事の準備を変える', '食事の準備をするとき'), ('お昼代を節約したい', '時間がない日はおにぎりを買う', '手軽さ')),
    (STRETCH, '平穏', 'medium', '穏やかな気持ち',
     ('体をほぐしたいからです。', '帰りが遅い日は休みます。', '体調を優先しています。'),
     ('お風呂上がりに', '体の動かし方を変える', '体を動かすか休むか'), ('体をほぐしたい', '帰りが遅い日は休む', '体調を優先')),
    (WALK, '喜び', 'weak', '少しうれしい気持ち',
     ('気分転換したいからです。', '雨なら家でヨガをします。', '自分のペースで続けることを大切にしています。'),
     ('出勤前に近所を', '体の動かし方を変える', '体の動かし方を選ぶ'), ('気分転換したい', '雨なら家でヨガをする', '自分のペースで続けること')),
])
def test_completed_timeline_and_observation(tier, limit, memo, label, strength, feeling, answers, focus, words,
                                            natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, memo, '', ['生活'], label, strength)
    calls = []
    owner = _replay(monkeypatch, '日記をもう書き始めたのですね。弱々しい不安を乗り越えたのですね。', calls)
    dto = run(owner.start(user, key))
    for i, reply in enumerate(answers[:limit]):
        _question_only(dto)
        assert not calls and dto == run(owner.get(user, key))
        ask = dto['pending_question']['text']
        assert focus[i] in ask and ask.count('？') == 1
        dto = run(answer(owner, user, dto, reply, f'answer-{i}'))
        if i + 1 < limit:
            assert dto['can_continue'] and not dto['current_observation']
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{i}'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    text = dto['current_observation']['text']
    assert memo[:-1] in text and feeling in text
    assert not any(term in text for term in ('弱々しい', '乗り越えた', 'もう書き始めた', 'ますという', '？'))
    for i, word in enumerate(words, 1):
        assert (word in text) == (i <= limit)
