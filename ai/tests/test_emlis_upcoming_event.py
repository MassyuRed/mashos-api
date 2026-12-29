"""Questions before a first day. All entries and answers are synthetic."""
import pytest

from cocolon_meaning_experience_engine import upcoming_event as events
from cocolon_meaning_experience_engine import purchase_outlook as buying
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions


def entry(memo='楽しみだけど、少し不安。', action='明日から新しい仕事が始まる。', category=('仕事',),
          joy='strong', worry='weak'):
    return dict(memo=memo, memo_action=action, category=list(category), emotions=['喜び', '不安'],
                emotion_details=[dict(type='喜び', strength=joy), dict(type='不安', strength=worry)])


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('current,answers,expected,topics', [
    (entry(category=('仕事', '人間関係')),
     ['職場の人とうまく話せるか', '新しい仕事を覚えることです', 'まずは自分から挨拶したいです'],
     ['職場の人', '仕事を覚える', '話すきっかけ'], ['気がかり', '楽しみ', '初日']),
    (entry('明日から新しい職場で働く。楽しみだけど、少し不安。', ''),
     ['みんなになじめるか', '新しい人に会えること', 'まだ何も準備していません'],
     ['なじめる', '新しい人に会える', '準備はまだ何もしていない'], ['気がかり', '楽しみ', '初日']),
    (entry('楽しみ。でも、緊張してる。', '明日、初めて発表する。', ('仕事',), 'medium', 'medium'),
     ['質問に答えられるかどうかです', '提案を聞いてもらえることです', '想定される質問を書き出しました'],
     ['質問に答えられるか', '提案を聞いてもらえる', '質問を書き出して'], ['緊張', '楽しみ', '本番']),
    (entry('楽しみだけど、ついていけるか不安。', '来月から英会話を始める。', ('学習',), 'medium', 'medium'),
     ['英語で話せるようになること', '毎日少しずつ練習したいです'],
     ['英語で話せる', '毎日少しずつ'], ['楽しみ', '準備']),
    (entry(), ['まだうまく言えません'], ['言葉にしにくい'], ['気がかり']),
])
def test_only_ask_what_is_open(natural_questions, qdb, monkeypatch, tier, limit, current, answers, expected, topics):
    user, parent, service, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    for i, response in enumerate(answers[:limit]):
        if i:
            dto = _continue(service, user, dto)
        assert not dto['current_observation'] and dto == run(service.get(user, parent))
        assert topics[i] in dto['pending_question']['text']
        dto = run(answer(service, user, dto, response, f'future-{i}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto['issued_count'] == min(len(answers), limit) and dto == run(service.get(user, parent))
    text = dto['current_observation']['text']
    assert '楽しみ' in text and '？' not in text and '証拠' not in text
    if not limit:
        assert text.count('。') <= 2
    for i, fact in enumerate(expected):
        assert (fact in text) == (i < limit)


@pytest.mark.parametrize('index', range(3))
def test_skip_honors_only_confirmed_answers(natural_questions, qdb, monkeypatch, index):
    user, parent, service, dto = _start(qdb, natural_questions, monkeypatch, 'premium', entry())
    for i, response in enumerate(['みんなになじめるか', '新しい人に会えること'][:index]):
        dto = run(answer(service, user, dto, response, f'future-{i}'))
        dto = _continue(service, user, dto)
    dto = run(service.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                             expected_revision=dto['revision'], idempotency_key=f'future-skip-{index}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto == run(service.get(user, parent))
    text = dto['current_observation']['text']
    assert ('みんなになじめるか' in text) == bool(index)
    assert ('新しい人に会える' in text) == (index == 2)
    assert '準備' not in text and '？' not in text


@pytest.mark.parametrize('action', ['妹が明日から新しい仕事を始める', '明日から新しい仕事を始めたい',
                                    '来週、初めて発表するかもしれない', '昨日、初めて発表した',
                                    '「明日から新しい仕事」と言われた', 'もし来週発表するなら', '明日発表しない'])
def test_never_invent_an_occasion(action):
    assert not events.read(entry(action=action))


@pytest.mark.parametrize('answer_text', ['妹が仕事を覚えられるか', '訂正。実は不安じゃない', 'もう済んだ',
                                         '先輩の心配です', 'みんなになじめるかと妹が言った', '「ついていけるか」'])
def test_do_not_lend_the_worry_to_another_person(answer_text):
    scene = events.experience('楽しみだけど少し不安', '明日からアルバイトを始める')
    assert not events.rows(scene, [answer_text])
    assert not events.rows(scene, ['まだ分かりません', '人前で話すのが初めてだから'])
    assert not events.rows(scene, ['仕事を覚えられるか', '新しい人に会えること', '妹が準備しました'])


def test_setting_and_chart_are_not_causes():
    for category, word in ((['趣味'], '趣味'), (['仕事', '人間関係'], '仕事'), (['学習'], '学びの場')):
        current = entry('楽しみだけど、少し緊張してる。', '明日、初めて発表する。', category)
        text = events.receive(dict(current=current), '準備をしてきた証拠ですね。')
        assert word in text and '少し緊張' in text and '準備' not in text
        assert not events.receive(dict(current=current, current_answers=[dict(ai_question_context='いつ？', text='仕事を覚えられるか')]), '')
    current = entry()
    same = dict(current={'喜び': 'strong', '不安': 'weak'}, previous={'不安': 'medium'}, same_day=True)
    scores = {'weak': 1, 'medium': 2, 'strong': 3}
    assert '不安は小さく' in events.chart(current, '本文', same, scores)
    assert not events.chart(current, '本文', dict(same, previous_day_id='removed'), scores)
    assert not events.read(entry(worry='medium'))
    assert not events.read(dict(current, emotions=['不安']))
    assert not events.receive(dict(current=current, interpretation_corrections=['訂正']), '')


def test_two_facts_already_written_and_a_different_past():
    memo = '新しい人に会えるのが楽しみだけど、みんなになじめるか不安'
    assert not events.experience(memo, '明日から新しい職場で働く')
    past = entry('楽しみだけど、みんなになじめるか少し不安。')
    current = entry()
    source = dict(current=current, past_user_records=[dict(original=past)])
    assert '以前' in events.receive(source, '')
    assert not events.receive(dict(source, past_user_records=[dict(original=dict(past, category=['趣味']))]), '')
    assert not events.receive(dict(source, past_user_records=[dict(original=past, answers=['古い回答'])]), '')


def test_trial_and_concern_in_the_follow_up():
    scene = buying.experience('楽しみだけど少し不安', '色鉛筆を買った')
    item = buying.parse(scene.feeling, scene.subject)
    rows = buying.answers_for(item, ['細かいところまで描けるか', '旅先の街並みを描きたいです', 'まずは窓を描いてみたいです'])
    short = buying._compose(item, rows[:1], '趣味', '')
    full = buying._compose(item, rows, '趣味', '')
    assert '色鉛筆で、細かなところ' in short and '窓' not in short
    assert '窓を描いてみるとき' in full and '旅先の街並み' in full and '描いた' not in full
