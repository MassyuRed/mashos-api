"""Measured progress is not a verdict. All cases here are synthetic."""
import pytest

from cocolon_meaning_experience_engine import personal_progress as progress
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions


def entry(memo='少し悔しい。でも、嬉しい。', action='目標は5キロ。今日は3キロ走れた。', labels=('趣味',)):
    return dict(memo=memo, memo_action=action, category=list(labels), emotions=['喜び', '悲しみ'],
                emotion_details=[dict(type='喜び', strength='strong'), dict(type='悲しみ', strength='weak')])


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('current,answers,details,quantities', [
    (entry('妹の目標は30問。私の目標は20問。私は練習問題を16問解けた。少し悔しいけど、うれしい。', '', ('学習',)),
     ['苦手な問題が解けたこと', '前は解き方が分からなかったから', '明日は続きをやりたい'],
     ('苦手な問題', '解き方', '明日'), ('20問', '16問')),
    (entry(action='友達の目標は10キロ。私の目標は6キロ。今日は4キロ走れた。'),
     ['前より楽に走れたこと', '毎日少しずつ練習してきたから', '次は5キロ走りたい'],
     ('前より楽', '少しずつ練習', '5キロ'), ('6キロ', '4キロ')),
    (entry(action='当初の目標は12キロ。途中で目標を8キロに変えた。今日は7キロ走れた。'),
     ['途中で歩かずに走れたこと', '前は途中で歩いていたから', '次は同じ距離を走りたい'],
     ('歩かず', '前は', '同じ距離'), ('8キロ', '7キロ', '12キロから8キロに')),
    (entry('少し残念だけど、うれしい。', '今日は原稿を900字書けた。最初の目標は1500字。途中で1000字に変更した。', ('仕事',)),
     ['やっと書き始められたこと', 'ずっと後回しにしていたから', '今日はここまでにしたい'],
     ('やっと', '後回し', '一区切り'), ('1000字', '900字', '1500字', '仕事', '原稿')),
    (entry('うれしいけど少し残念。', '報告書を今日は40分で6ページ書けた。目標は9ページ。', ('仕事',)),
     ['初めて一人で書けたことです', '今までは上司に手伝ってもらっていたから', '明日は残りを仕上げたい'],
     ('初めて一人で', '上司', '明日'), ('9ページ', '6ページ', '40分', '仕事')),
    (entry(action='今日は30分で5キロ走れた。目標は8キロだった。'),
     ['前より楽に走れたこと', '毎日少しずつ練習してきたから', '次は6キロ走りたい'],
     ('前より楽', '少しずつ練習', '6キロ'), ('8キロ', '5キロ', '30分')),
    (entry('少し悔しいけど、うれしい。', '練習問題を25問中17問解けた。', ('学習',)),
     ['苦手な問題が解けたこと', '前は解き方が分からなかったから', '今日はここまでにしたい'],
     ('苦手な問題', '解き方', '一区切り'), ('25問', '17問')),
    (entry(action='目標は8キロ。今日は30分で4キロ走れた。'),
     ['前より楽に走れたことです', '毎日練習してきたから', '次は6キロ走りたい'],
     ('前より楽', '毎日練習', '6キロ'), ('8キロ', '4キロ', '30分で')),
    (entry(action='目標は6キロ。今日は10分歩いてから4キロ走った。'),
     ['途中で歩かずに走れたこと', '前は途中で歩いていたから', '次は5キロ走りたい'],
     ('歩かず', '前は', '5キロ'), ('6キロ', '4キロ', '10分歩いてから')),
    (entry('うれしいけど少し残念。', '報告書を10ページ書くつもりで、45分で7ページ書いた。', ('仕事',)),
     ['初めて一人で書けたことです', '以前は先輩に手伝ってもらっていたから', '明日は残りを自分で仕上げたいです'],
     ('初めて一人で', '先輩', '明日'), ('10ページ', '7ページ', '45分', '仕事')),
    (entry(), ['途中で歩かずに走れたこと', '前は途中で歩いていたから', '次は4キロ走りたいです'],
     ('歩かず', '前は', '4キロ'), ('5キロ', '3キロ')),
    (entry(), ['前より楽に走れたことです', '毎日練習してきたから', 'しばらくは同じ距離を走りたい'],
     ('前より楽', '毎日練習', '同じ距離'), ('5キロ', '3キロ')),
    (entry('うれしいけど少し残念。', '動画を3本編集する予定で、2本編集した。', ('仕事', '人間関係')),
     ['時間内に2本できたこと', '初めてだったから', '明日続きをやりたいです'],
     ('時間内', '初めて', '明日'), ('3本', '2本', '仕事')),
    (entry('目標は1000字。今日は600字書けた。少し悔しいけど、嬉しい。', ''),
     ['やっと書き始められたこと', 'ずっと先延ばしにしていたから', '今日はここまでにしたい'],
     ('やっと', '先延ばし', '一区切り'), ('1000字', '600字')),
])
def test_different_milestones(natural_questions, qdb, monkeypatch, tier, limit, current, answers, details, quantities):
    user, parent, service, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    questions = []
    for i, response in enumerate(answers[:limit]):
        if i:
            dto = _continue(service, user, dto)
        assert not dto['current_observation'] and dto == run(service.get(user, parent))
        question = dto['pending_question']['text']
        assert question not in questions and question.endswith('？')
        if not i:
            assert quantities[1] in question and 'うれし' in question
        questions.append(question)
        dto = run(answer(service, user, dto, response, f'progress-{i}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    assert dto['issued_count'] == limit and dto == run(service.get(user, parent))
    text = dto['current_observation']['text']
    assert all(word in text for word in (*quantities, 'とてもうれしい', '少し'))
    assert '一人で40分で' not in text and '一人で45分で' not in text
    assert not any(word in text for word in ('しか', '？', '失敗', '証拠', '複雑な気持ち'))
    if not limit:
        assert text.count('。') <= 2
    if '途中で目標を' in current['memo_action']:
        assert text.count('んですね。') <= 1
    if '妹の目標' in current['memo']:
        assert '30問' not in text + ''.join(questions)
    if '友達の目標' in current['memo_action']:
        assert '10キロ' not in text + ''.join(questions)
    if '25問中' in current['memo_action']:
        assert '目標' not in text and '届かず' not in text
    for i, fragment in enumerate(details):
        assert (fragment in text) == (i < limit)


@pytest.mark.parametrize('index', range(3))
def test_stop_at_a_milestone(natural_questions, qdb, monkeypatch, index):
    user, parent, service, dto = _start(qdb, natural_questions, monkeypatch, 'premium', entry())
    for i, response in enumerate(['前より楽に走れたことです', '毎日練習してきたから'][:index]):
        dto = run(answer(service, user, dto, response, f'progress-{i}'))
        dto = _continue(service, user, dto)
    dto = run(service.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                             expected_revision=dto['revision'], idempotency_key=f'progress-skip-{index}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto == run(service.get(user, parent))
    text = dto['current_observation']['text']
    assert ('前より楽' in text) == bool(index)
    assert ('毎日練習' in text) == (index == 2)
    assert '同じ距離' not in text and '？' not in text


@pytest.mark.parametrize('action', ['目標は5キロ。今日は20分で3ページ書いた',
                                    '目標は40分。今日は30分で10分歩いた', '目標は5キロ。10分走ってから3キロ走った',
                                    '目標は5キロ。20分で妹が3キロ走れた', '目標は5キロ。妹が今日は3キロ走れた', '目標は5キロ。今日は3キロ走りたい',
                                    '友達の目標は10キロ。今日は4キロ走れた',
                                    '目標は9キロ。目標は5キロ。今日は4キロ走れた',
                                    '昨日の目標は8キロ。今日の目標は5キロ。昨日は3キロ走れた',
                                    '当初の目標は12キロ。途中で目標を8分に変えた。今日は7分走れた',
                                    '目標は10ページ。今日は本を8ページ解けた',
                                    '目標は8キロ。明日は4キロ走りたい',
                                    '今日は資料を8枚作る予定だった。実際に読めたのは6枚',
                                    '目標は5キロ。今日は3分走れた', '昨日の目標は5キロ。今日は3キロ走れた',
                                    '5キロ走る予定で、3キロ歩いた', '目標は5キロ。今日は5キロ走れた',
                                    '5キロ走るつもりで、3キロ走ったと同僚が言った', '目標は5キロ。3キロ走れなかった'])
def test_unrelated_endpoints_are_not_compared(action):
    assert progress.read(entry(action=action)) is None


def test_previous_record_requires_the_same_setting_and_action():
    current = entry()
    old = entry(action='目標は5キロ。今日は2キロ走れた')
    prior = dict(current=current, past_user_records=[dict(original=old)])
    text = progress.receive(prior, '5キロを走り切りましたね。')
    assert all(x in text for x in ['前回は2キロ', '今回は3キロ', '5キロ'])
    assert not progress.receive(dict(prior, current=entry(labels=('仕事',))), '')
    assert not progress.receive(dict(prior, interpretation_corrections=['訂正']), '')
    assert not progress.receive(dict(prior, watashi_map_reception=['別の場面']), '')
    assert not progress.read(entry('とても悔しいけど嬉しい。'))
    scores = {'weak': 1, 'medium': 2, 'strong': 3}
    comparison = dict(current={'喜び': 'strong', '悲しみ': 'weak'}, previous={'喜び': 'medium'}, same_day=False)
    assert '喜びは大きく' in progress.chart(current, '本文', comparison, scores)
    assert not progress.chart(current, '本文', dict(comparison, previous_day_id='not-available'), scores)


def test_an_unknown_answer_does_not_supply_a_reason():
    scene = progress.experience('少し悔しいけど嬉しい', '目標は5キロ。今日は3キロ走れた')
    assert not progress.prompt(scene, progress.rows(scene, ['まだわかりません']))
    assert not progress.rows(scene, ['時間内に5キロ走れたこと'])
    assert not progress.rows(scene, ['前より楽に書けたこと'])
    assert not progress.rows(scene, ['妹が走れたこと'])
    assert not progress.rows(scene, ['前より楽に走れたこと', '毎日練習してきたから', '次は4問解きたい'])
    assert not progress.rows(scene, ['まだうまく言えません', '毎日練習してきたから'])


def test_spaces_near_numbers_do_not_erase_readable_punctuation_or_change_counts():
    source = dict(current=entry())
    body = progress.receive(source, '')
    polished = body.replace('届かず', '届かず、')
    assert progress.receive(source, polished.replace('3キロ', ' 3 キロ')) == polished
    for invalid in ('30キロ', '３キロ', '歩いた', '6 キロ', '3キロしか'):
        assert progress.receive(source, polished.replace('3キロ', invalid)) == body


@pytest.mark.parametrize('text', [
    '弟が今日は5キロ走れた。目標は8キロ。', '今日は5キロ走りたかった。目標は8キロ。',
    '今日は5キロ走れた。明日の目標は8キロ。', '今日は5キロ走れなかった。目標は8キロ。',
    '今日は5キロ走れた。目標は8分。', '練習問題を25問中17ページ読んだ。',
    '今日はギターを5ページ読めた。目標は10ページ。', '25問中17問解けたと先生が言った。',
])
def test_read_only_compatible_goals_and_results(text):
    assert not progress.read(entry(action=text))


def test_previous_totals_cannot_become_a_goal_or_another_setting():
    current = entry(action='練習問題を25問中17問解けた。', labels=('学習',))
    old = entry(action='練習問題を25問のうち12問解けた。', labels=('学習',))
    pair = dict(current=current, past_user_records=[dict(original=old)])
    text = progress.receive(pair, '')
    assert text and '目標' not in text and '12問' in text and '17問' in text
    assert progress.receive(dict(pair, current=dict(current,category=['仕事'])), '') is None
    assert progress.receive(dict(pair, current=dict(current, memo_action='練習問題を25問解く予定で、17問解けた。')), '') is None


@pytest.mark.parametrize('verb,past,able', [('走る', '走った', '走れた'), ('歩く', '歩いた', '歩けた')])
@pytest.mark.parametrize('term,total,amount,unit', [('今週', '六', '四', 'キロ'), ('今月', '５０', '７', 'ｋｍ'), ('今週', '3', '5', 'km')])
def test_period_intention_is_not_a_daily_target(verb, past, able, term, total, amount, unit):
    current = dict(memo_action=f'{term}は{total}{unit}{verb}つもりで、今日は{amount}{unit}{past}。',
                   emotions=['喜び'], emotion_details=[dict(type='喜び', strength='medium')])
    easier = progress.period_reply(dict(current, memo=f'前は二{unit}でも苦しかった。今日は楽に{able}のが嬉しい。'))
    decision = progress.period_reply(dict(current, memo='初めて自分で止め時を決められたのが嬉しい。'))
    assert '楽に' in easier and '止め時' not in easier
    assert 'ご自身で止め時' in decision and '楽に' not in decision
    for reply in (easier, decision):
        assert amount + unit in reply
        assert not any(x in reply for x in ('届か', '達成', '限界', '体力', '悔し', '残念', '足り'))


@pytest.mark.parametrize('event', ['今日は六キロ走るつもりで、今日は四キロ走った。', '今週は六キロ走るつもりで、今日は四キロ歩いた。',
                                   '今週は六キロ歩くつもりで、今日は四分歩いた。', '兄は今週は六キロ走るつもりで、今日は四キロ走った。'])
def test_no_cross_period_rewrite_without_consistent_units_and_actions(event):
    current = dict(memo_action=event, memo='初めて自分で止め時を決められたのが嬉しい。',
                   emotions=['喜び'], emotion_details=[dict(type='喜び', strength='medium')])
    assert progress.period_reply(current) is None
