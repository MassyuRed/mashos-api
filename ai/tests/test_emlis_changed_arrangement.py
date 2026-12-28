"""Check what a change actually means to this person, including a partial conversation."""
from copy import deepcopy

import pytest
from cocolon_meaning_experience_engine import everyday_moment as moment
from test_emlis_everyday_moment import fields
from test_emlis_receiving_news import _continue, _input, _replay, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_receiving_news import qdb as qdb  # noqa: PLC0414

# Same endpoints or identical initial reports do not imply the same reason.
CASES = [
    ('ほっとした。', '説明会が土曜日から日曜日に変わった。', '生活', '平穏', 'medium',
     ('仕事と重ならずに済んだからです。', '前から参加したかったからです。', '当日はゆっくり話を聞きたいです。')),
    ('ほっとした。', '説明会が土曜日から日曜日に変わった。', '生活', '平穏', 'medium',
     ('娘と一緒に行けるからです。', '二人で話を聞きたかったからです。', '帰りに感想を話したいです。')),
    ('悲しかった。', '説明会が土曜日から日曜日に変わった。', '生活', '悲しみ', 'medium',
     ('娘の発表会と重なったからです。', 'どちらにも行きたかったからです。', '説明会の別の日程を確認したいです。')),
    ('少し不安。', '研修の集合場所が北口から南口に変わった。', '仕事', '不安', 'weak',
     ('迷わずに行けるか心配です。', '初めて行く場所だからです。', '前日に行き方を確認したいです。')),
    ('うれしい。', '打ち合わせが対面からオンラインに変わった。', '仕事', '喜び', 'medium',
     ('移動の時間を使えるからです。', '資料の見直しです。', '細かい数字を確認したいです。')),
    ('少し寂しい。', '打ち合わせが対面からオンラインに変わった。', '趣味', '悲しみ', 'weak',
     ('仲間と直接話せるのを楽しみにしていたからです。', '休憩時間の雑談です。', '次は会って話したいです。')),
    ('とてもうれしかった。', '合奏の練習が午前から午後に変わった。', '趣味', '喜び', 'strong',
     ('朝の準備に余裕ができたからです。', '楽器の手入れです。', '弦の状態を確かめたいです。')),
    ('不安です。', 'レポートの提出期限が金曜日から水曜日に変わりました。', '学習', '不安', 'medium',
     ('間に合うか心配です。', 'まだ集計が残っているからです。', '今日中に集計を終わらせたいです。')),
    ('とてもほっとした。', '面談の時間が十時から十一時に変わった。', '仕事', '平穏', 'strong',
     ('電車の乗り換えに余裕ができたからです。', '駅での移動です。', '慌てずに歩きたいです。')),
    ('うれしい。', '打ち合わせが対面からオンラインに変わった。', '趣味', '喜び', 'medium',
     ('離れて暮らす友達も参加できるからです。', '久しぶりに話せるからです。', '最近の活動を聞きたいです。')),
]

# Content available before any answer and after one, two, three answers.
FACTS = [
    ('土曜日から日曜日', '仕事と重ならず', '前から参加', 'ゆっくり話を聞'),
    ('土曜日から日曜日', '娘さんと一緒に', '二人で話を聞きたかった', '帰りに'),
    ('土曜日から日曜日', '娘さんの発表会', 'どちらにも行きたかった', '別の日程'),
    ('北口から南口', '迷わずに行けるか', '初めて行く場所', '前日'),
    ('対面からオンライン', '移動の時間', '資料の見直し', '細かい数字'),
    ('対面からオンライン', '仲間と直接', '休憩時間の雑談', '次は会って'),
    ('午前から午後', '朝の準備', '楽器の手入れ', '弦の状態'),
    ('金曜日から水曜日', '間に合うか', '集計が残っている', '今日中に'),
    ('十時から十一時', '電車の乗り換え', '駅での移動', '慌てずに'),
    ('対面からオンライン', '離れて暮らす友達', '久しぶりに話せる', '最近の活動'),
]
QUESTIONS = [
    ('ほっと', '説明会', '過ごし'), ('ほっと', '娘さん', '機会'), ('悲しかった', '二つの予定', '重なった今'),
    ('気がかり', '迷わずに', '今のうち'), ('うれしい', '時間', '資料の見直し'),
    ('寂しい', '楽しみに', '機会'), ('うれしかった', '朝の準備', '楽器の手入れ'),
    ('気がかり', '間に合うか', '今のうち'), ('ほっと', '電車の乗り換え', '駅での移動'),
    ('うれしい', '離れて暮らす友達', '機会'),
]
UNSUPPORTED = '急に期限が短くなり、準備に追われたんですね。'


def _start(monkeypatch, db, fixture, case, plan):
    memo, act, category, mood, level, _ = CASES[case]
    user, key = _input(fixture, db, plan, memo, act, [category], mood, level)
    calls = []
    owner = _replay(monkeypatch, UNSUPPORTED, calls)
    return owner, user, key, calls, run(owner.start(user, key))


def _check_body(case, text, turns):
    assert all((anchor in text) == (index <= turns) for index, anchor in enumerate(FACTS[case]))
    assert not any(s in text for s in ('短縮', '延期', '前倒し', '準備に追われ', 'キャンセル', '欠席',
                                        '気持ちの弱さ', '参加したん', 'うまくいった', '行けなかった', '？'))
    assert turns or (len(text) < 80 and text.count('。') <= 2)
    if case == 0:
        assert '娘' not in text
    if case == 1:
        assert '仕事' not in text
    if case in (4, 5, 9):
        assert ('趣味' in text) == (case != 4)
        assert ('お仕事' in text) == (case == 4)
    assert ['ほっと', 'ほっと', '悲しかった', '少し不安', 'うれし', '少し寂し', 'うれしかった',
            '不安', 'とてもほっと', 'うれし'][case] in text


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('case', range(len(CASES)))
def test_each_answer_changes_the_reading(natural_questions, qdb, monkeypatch, case, tier, limit):
    service, user, key, calls, dto = _start(monkeypatch, qdb, natural_questions, case, tier)
    prompts = []
    for i, text in enumerate(CASES[case][5][:limit]):
        if i:
            assert dto['can_continue']
            dto = _continue(service, user, dto)
        assert dto == run(service.get(user, key)) and not dto['current_observation'] and not calls
        prompt = dto['pending_question']['text']
        assert prompt not in prompts and prompt.count('？') == 1 and QUESTIONS[case][i] in prompt
        prompts.append(prompt)
        dto = run(answer(service, user, dto, text, f'answer-{i}'))
    assert dto == run(service.get(user, key)) and dto['state'] == 'COMPLETED'
    assert dto['issued_count'] == limit and not dto['can_continue'] and len(calls) == 1
    _check_body(case, dto['current_observation']['text'], limit)


@pytest.mark.parametrize('case', range(len(CASES)))
@pytest.mark.parametrize('turns', [0, 1, 2])
def test_stop_at_any_question(natural_questions, qdb, monkeypatch, case, turns):
    service, user, key, calls, dto = _start(monkeypatch, qdb, natural_questions, case, 'premium')
    for i, text in enumerate(CASES[case][5][:turns]):
        dto = run(answer(service, user, dto, text, f'next-{i}'))
        dto = _continue(service, user, dto)
    assert not calls
    dto = run(service.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                             expected_revision=dto['revision'], idempotency_key=f'skip-{turns}'))
    assert dto == run(service.get(user, key)) and dto['state'] == 'COMPLETED' and len(calls) == 1
    _check_body(case, dto['current_observation']['text'], turns)


@pytest.mark.parametrize('words', ['わかりません。', '今回はパスです。', '話したくない。', 'それは妹のことです。'])
def test_stop_on_refusal_or_redirect(natural_questions, qdb, monkeypatch, words):
    service, user, key, _, dto = _start(monkeypatch, qdb, natural_questions, 1, 'premium')
    dto = run(answer(service, user, dto, words, 'decline'))
    assert not dto['can_continue'] and dto['state'] == 'COMPLETED' and dto == run(service.get(user, key))


@pytest.mark.parametrize('record', [
    fields('うれしい。', '試験が土曜日から土曜日に変わった。'),
    fields('うれしい。', '試験が土曜日からオンラインに変わった。'),
    fields('うれしい。', '試験が土曜日から日曜日に変わるかもしれない。'),
    fields('うれしい。', '試験が土曜日から日曜日に変わったらしい。'),
    fields('うれしい。', '試験が土曜日から日曜日に変わらなかった。'),
    fields('うれしい。', '試験が土曜日から日曜日に変わったと聞いた。'),
    fields('うれしい。', '私は試験を土曜日から日曜日に変えた。'),
    fields('妹がうれしいと言った。', '試験が土曜日から日曜日に変わった。'),
    fields('会えるのでうれしい。', '試験が土曜日から日曜日に変わった。'),
    fields('ほっとした。', '試験が土曜日から日曜日に変わった。', '喜び'),
    fields('少しほっとした。', '試験が土曜日から日曜日に変わった。', '平穏', 'strong'),
])
def test_uncertainty_or_additional_meaning_uses_the_full_writer(record):
    assert not moment.read(record)
    assert not moment.receive({'current': record}, UNSUPPORTED)


@pytest.mark.parametrize('case', range(len(CASES)))
def test_question_ownership_and_eligibility(case):
    memo, act, category, mood, level, replies = CASES[case]
    current = dict(fields(memo, act, mood, level), category=[category])
    source = {'current': current}
    original = deepcopy(source)
    assert moment.messages(source)
    for key in ('past_user_records', 'prior_answers', 'interpretation_corrections', 'user_frame_feedback',
                'kokoro_comparison', 'watashi_map_reception'):
        assert not moment.messages(dict(source, **{key: [{}]}))
    wrong = {'text': replies[0], 'ai_question_context': '明日はどうしたいですか？'}
    assert not moment.receive(dict(source, current_answers=[wrong]), UNSUPPORTED)
    assert source == original


@pytest.mark.parametrize('why', ['実家まで電車で帰れるからです。', '午後は仕事が休みだからです。', '歩いて通える距離だからです。'])
def test_concrete_reason_without_a_remaining_question_can_end_early(natural_questions, qdb, monkeypatch, why):
    service, user, key, calls, dto = _start(monkeypatch, qdb, natural_questions, 0, 'premium')
    dto = run(answer(service, user, dto, why, 'complete'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and len(calls) == 1
    assert why.removesuffix('です。') in dto['current_observation']['text']
    assert dto == run(service.get(user, key))


@pytest.mark.parametrize('event,anchor', [
    ('座談会がオンラインから対面に変更になりました。', 'オンラインから対面'),
    ('リハーサルの場所が第一会議室から第二会議室に変更された。', '第一会議室から第二会議室'),
    ('試合が今週から来週に変わりました。', '今週から来週'),
    ('授業が来週の月曜から今週の金曜に変わった。', '来週の月曜から今週の金曜'),
    ('レッスンが13時から14時半に変わりました。', '13時から14時半'),
    ('合唱祭の日程は3月4日から2月28日に変わりました。', '3月4日から2月28日'),
])
def test_unseen_arrangements_preserve_direction_without_assuming_a_delay(event, anchor):
    source = {'current': fields('少し不安だった。', event, '不安', 'weak')}
    body = moment.receive(source, '来年に延期されたので、今も少し不安ですね。')
    assert anchor in body and '少し不安だった' in body and '延期' not in body and '今も' not in body and '今は' not in body


def test_acceptable_part_of_the_model_draft_is_independent_of_false_claims():
    memo, act, category, mood, level, replies = CASES[8]
    current = dict(fields(memo, act, mood, level), category=[category])
    scene = moment.read(current)
    question = scene.prompt
    turns = []
    for i, text in enumerate(replies):
        if i:
            question = moment.prompt(scene, moment.rows(scene, replies[:i]))[1]
        turns.append({'text': text, 'ai_question_context': question})
    good = '電車の乗り換えに余裕ができて、とてもほっとしたんですね。'
    raw = good + '駅での移動では、慌てずに歩けるようになりましたね。とても穏やかですね。'
    body = moment.receive({'current': current, 'current_answers': turns}, raw)
    assert good in body and '駅での移動' in body and '歩けますように' in body
    assert 'ようになりました' not in body and '穏やか' not in body


@pytest.mark.parametrize('reply', [
    '友達が一緒に行けるからです。', '娘がほっとしたからです。', '上司が会えるからです。',
    '私の話ではありません。', '参加できると言ったからです。', '予定が変わるなら行けるからです。',
])
def test_do_not_transfer_someone_elses_situation_or_issue_a_speculative_question(reply):
    memo, act, _, mood, level, _ = CASES[0]
    current = fields(memo, act, mood, level)
    scene = moment.read(current)
    assert not moment.prompt(scene, moment.rows(scene, [reply]))
    source = {'current': current, 'current_answers': [{'text': reply, 'ai_question_context': scene.prompt}]}
    assert not moment.receive(source, UNSUPPORTED)


@pytest.mark.parametrize('wish, expected', [
    ('自分の曲を弾きたいです。', '自分の曲を弾けますように'),
    ('祖母と歌いたいです。', '祖母と歌えますように'),
    ('仲間と踊りたいです。', '仲間と踊れますように'),
    ('友達の出番を見届けたいです。', '出番を見届けたい'),
    ('衣装を縫いたいです。', '衣装を縫いたい'),
])
def test_new_performance_date_leaves_a_wish_open(wish, expected):
    current = dict(fields('ほっとしました。', '発表会が来週から再来週に変更になりました。', '平穏', 'medium'),
                   category=['趣味'])
    scene = moment.read(current)
    replies = ['試験と重ならずに済んだからです。', 'ずっと参加したかったからです。', wish]
    turns = []
    for index, text in enumerate(replies):
        question = scene.prompt if not index else moment.prompt(scene, moment.rows(scene, replies[:index]))[1]
        turns.append(dict(text=text, ai_question_context=question))
    body = moment.receive(dict(current=current, current_answers=turns),
                          'ずっと参加したかった思いが叶い、実際に演奏できたんですね。')
    assert body and all(word in body for word in ('ずっと参加したかった', '試験と重ならずに済んで', expected))
    assert not any(word in body for word in ('叶', '演奏できた', '参加できた'))


def test_the_new_venue_does_not_imply_arrival():
    current = dict(fields('少し心配です。', '面接の会場が本館から別館に変更されました。', '不安', 'weak'),
                   category=['仕事'])
    scene = moment.read(current)
    replies = ['場所が分かるか心配です。', '初めて行く建物だからです。', '地図を確認したいです。']
    turns = []
    for i, text in enumerate(replies):
        question = scene.prompt if not i else moment.prompt(scene, moment.rows(scene, replies[:i]))[1]
        turns.append(dict(text=text, ai_question_context=question))
    body = moment.receive(dict(current=current, current_answers=turns), '無事に到着できて安心しましたね。')
    assert all(word in body for word in ('初めて行く建物', '本館から別館', '地図を確認できるといいですね'))
    assert '到着' not in body and '安心' not in body
