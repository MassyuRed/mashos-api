"""Check the actual dialogue, who spoke and what the answers can establish."""
from copy import deepcopy

import pytest

from cocolon_meaning_experience_engine import everyday_moment as moment
from test_emlis_everyday_moment import fields
from test_emlis_receiving_news import _continue, _input, _replay, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb


CASES = [
    ('ありがとうと言ってもらえてうれしかった。', '後輩に資料の作り方を教えた。', '仕事', '喜び', 'medium',
     ('やっと一人で作れたと話してくれたことです。', '前からずっと練習していたからです。', '次の資料は任せてみたいです。'),
     ('教え', '一人で作れた', '練習していた', '任せてみたい'), ('言ってもらった', '心に残った', '関わりたい')),
    ('やっとありがとうと言えた。', '母に電話した。', '人間関係', '喜び', 'strong',
     ('今まで恥ずかしくて言えなかったことです。', 'ずっとお弁当を作ってくれたからです。', '今度は直接伝えたいです。'),
     ('お母さんに電話', '恥ずかしくて', 'お弁当', '今度は直接'), ('言えるまで', 'ありがとう', '感謝')),
    ('ありがとうと言ってもらえた。', '母の買い物を手伝った。', '生活', '喜び', 'strong',
     ('母が笑ってくれたことです。', '最近は忙しそうにしていたからです。', '来週も手伝いたいです。'),
     ('お母さんの買い物', 'お母さんが笑って', '忙しそう', '来週も'), ('言ってもらった', '笑って', '一緒に')),
    ('喜んでくれてうれしかった。', '妹に手作りのマフラーを渡した。', '趣味', '喜び', 'strong',
     ('その場で巻いてくれたことです。', '似合うか心配していました。', 'また何か作ってあげたいです。'),
     ('手作りのマフラー', 'その場で巻いて', '似合うか', 'また何か'), ('様子', '渡す前', 'やってみたい')),
    ('返事が来なくて不安。', '友達に予定を送った。', '人間関係', '不安', 'medium',
     ('約束の日が明日なんです。', '会えるのを楽しみにしていたからです。', '今日中に予定を決めたいです。'),
     ('友達に予定', '約束の日が明日', '楽しみに', '今日中に'), ('返事', '気になる', '返事を待つ間')),
    ('まだ返事が来ない。', '見積書を送った。', '仕事', '不安', 'weak',
     ('金額の確認が間に合うかです。', '明日までに発注する必要があります。', '先に期限を伝えたいです。'),
     ('見積書', '金額の確認', '明日までに発注', '先に期限'), ('返事', 'いつまで', '返事を待つ間')),
    ('ありがとうと言われたけど、素直に喜べなかった。', '同僚の仕事を引き受けた。', '仕事', '悲しみ', 'medium',
     ('本当は断りたかったことです。', '自分の仕事も残っていたからです。', '次は断りたいです。'),
     ('素直に喜べず', '本当は断りたかった', '自分の仕事', '次は断りたい'), ('喜べなかった', '断りたい', '今度は')),
    ('ありがとうと言ってもらえたらうれしい。', '明日の準備をした。', '仕事', '喜び', 'medium',
     ('会議のことです。', '初めての担当なんです。', '無事に終えたいです。'),
     ('言ってもらえたら', '会議', '初めての担当', '無事に終えたい'), ('もらえたら', '準備', '終えられたら')),
]


def _start(monkeypatch, db, fixture, i, plan):
    memo, act, category, mood, level, *_ = CASES[i]
    user, key = _input(fixture, db, plan, memo, act, [category], mood, level)
    calls = []
    owner = _replay(monkeypatch, '母に褒められて、自信がついたのですね。', calls)
    return owner, user, key, calls, run(owner.start(user, key))


@pytest.mark.parametrize('plan,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('i', range(len(CASES)))
def test_each_completed_exchange_uses_only_its_own_actual_answers(natural_questions, qdb, monkeypatch, i, plan, limit):
    owner, user, key, calls, dto = _start(monkeypatch, qdb, natural_questions, i, plan)
    _, _, _, mood, degree, replies, anchors, cues = CASES[i]
    prompts = []
    for j, response in enumerate(replies[:limit]):
        if j:
            assert dto['can_continue']
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation'] and dto == run(owner.get(user, key))
        question = dto['pending_question']['text']
        assert question.count('？') == 1 and question not in prompts and cues[j] in question
        prompts.append(question)
        dto = run(answer(owner, user, dto, response, f'exchange-{j}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert dto['issued_count'] == limit and not dto['can_continue'] and len(calls) == 1
    body = dto['current_observation']['text']
    assert all((term in body) == (j <= limit) for j, term in enumerate(anchors))
    assert not any(word in body for word in ('褒められて', '自信', '中程度', 'Emlis', '無視され', '必要がありますので'))
    assert limit or (1 <= body.count('。') <= 2 and len(body) < 80)
    assert {'喜び': 'うれし', '不安': '不安', '悲しみ': '悲し'}[mood] in body
    if degree == 'weak':
        assert '少し不安' in body
    if i == 1:
        assert '言ってもらった' not in body and 'やっと' in body
    if i == 6:
        assert 'うれし' not in body
    if i == 7:
        assert not any(s in body for s in ('言ってもらった', '感謝された', '言ってもらえたのが'))


@pytest.mark.parametrize('record', [
    fields('ありがとうと言ってもらったらしい。', '友人の仕事を手伝った。'),
    fields('ありがとうと言われた。', '妹が友人の仕事を手伝った。'),
    fields('ありがとうと言われた。', '友達の仕事を手伝うつもりだった。'),
    fields('「ありがとう」と言われたけど、喜べなかった。', '妹の仕事を引き受けた。'),
    fields('やっとありがとうと言えた。', '母が電話した。'),
    fields('「ありがとうと言えた」と聞いた。', '母に電話した。'),
    fields('まだ返事が来ない。', '友人に予定を送った。'),
    fields('返事が来ないかもしれない。', '見積書を送った。', '不安'),
    fields('返事が来ない。', '見積書を送らなかった。', '不安'),
    fields('喜んでくれたら嬉しい。', '弟に帽子を渡した。'),
    fields('喜んでくれてうれしかった。', '母が弟に帽子を渡した。'),
])
def test_second_hand_or_contradictory_claims_need_the_full_reader(record):
    assert not moment.read(record)
    assert not moment.receive({'current': record}, 'うれしいですね。')


@pytest.mark.parametrize('text', ['父が笑ってくれたことです。', '母は嬉しそうです。', '母が悲しいと言ったことです。',
                                  '母が喜んでいたことです。', '母が買い物をしてくれたことです。'])
def test_observable_response_does_not_open_other_peoples_experiences(text):
    scene = moment.experience('ありがとうと言ってもらえた', '母の買い物を手伝った')
    assert moment.remembered_response(scene, '母が笑ってくれたことです。')
    assert not moment.remembered_response(scene, text)


@pytest.mark.parametrize('reply', ['もういいです。', '言いたくないです。', '秘密です。', '今は答えられません。', 'わかりません。'])
def test_skip_or_refusal_stops_premium(natural_questions, qdb, monkeypatch, reply):
    owner, user, key, _, dto = _start(monkeypatch, qdb, natural_questions, 2, 'premium')
    dto = run(answer(owner, user, dto, reply, 'stop'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto == run(owner.get(user, key))


@pytest.mark.parametrize('i', range(len(CASES)))
def test_material_for_another_person_or_a_different_prompt_cannot_be_reused(i):
    memo, action, category, mood, level, replies, *_ = CASES[i]
    current = dict(fields(memo, action, mood, level), category=[category])
    source = dict(current=current)
    scene = moment.read(current)
    assert moment.messages(source) and scene
    original = deepcopy(source)
    for key in ('past_user_records', 'kokoro_comparison', 'watashi_map_reception', 'interpretation_corrections'):
        assert not moment.messages(dict(source, **{key: [{}]}))
    wrong = dict(text=replies[0], ai_question_context='どこに行きましたか？')
    assert not moment.receive(dict(source, current_answers=[wrong]), 'うれしいですね。')
    assert source == original


@pytest.mark.parametrize('memo, action, mood, narrator', [
    ('「ありがとう」って言ってもらえて嬉しいです。', '兄に旅行のしおりを作りました。', '喜び', 'うれしい'),
    ('「ありがとう」と言えました。', '父に電話しました。', '喜び', 'お父さんに電話'),
    ('喜んでくれて嬉しいです。', '姉に花束を贈りました。', '喜び', '花束を贈って'),
    ('返信が来なくて不安です。', '先輩に資料を送りました。', '不安', '先輩に資料を送った'),
    ('ありがとうって言われたけれど喜べなかった。', '父の掃除を手伝いました。', '悲しみ', 'お父さんの掃除'),
])
def test_other_objects_people_and_polite_forms_are_preserved(memo, action, mood, narrator):
    source = dict(current=fields(memo, action, mood))
    assert narrator in moment.receive(source, '相手が怒っていたのですね。')


@pytest.mark.parametrize('action,reply', [
    ('母の買い物を手伝った', '父が笑ってくれたことです。'),
    ('母の友人に手紙を送った', '母が笑ってくれたことです。'),
    ('母に資料を送った', '母が喜んでいたことです。'),
    ('後輩に料理を教えた', '後輩は私を信じています。'),
    ('母の買い物を手伝った', '母も出かけたいです。'),
])
def test_a_remembered_gesture_stays_bound_to_the_person_and_first_turn(action, reply):
    scene = moment.experience('ありがとうと言ってもらえた', action)
    assert scene and not moment.rows(scene, [reply])
    assert not moment.rows(scene, ['楽しかったことです。', '母が笑ってくれたことです。'])
