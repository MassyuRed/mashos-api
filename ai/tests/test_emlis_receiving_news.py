"""Separate invitations and assignments from acceptance, and fear from fact."""
import json

import pytest

from cocolon_meaning_experience_engine import receiving_news as news
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_preparation_voice import _input, _continue
from test_emlis_preparation_voice import natural_questions as natural_questions
from test_emlis_preparation_voice import qdb as qdb

_PRESENT = '上司から発表を任された。'
_BOTH = 'うれしいけど、不安もある。'
_WORRY = 'みんなの前で話すのが不安です。'
_STEPS = (_WORRY, '伝えたいことを自分の言葉で話したいです。', 'まずは原稿を書いてみたいです。')
_TRIP = ('断ったら嫌われそうだからです。', '一人の時間を大切にしたいです。', '今回は断りたいです。')
_WRONG = 'すでに引き受けたのですね。不安なのは、周囲に嫌われたからですね。'


def _details(label, degree):
    return dict(type=label, strength=degree)


def _fields(memo=_BOTH, action=_PRESENT, setting='仕事', *, joy='strong', worry='weak'):
    return dict(memo=memo, memo_action=action, category=[setting], emotions=['不安', '喜び'],
                emotion_details=[_details('不安', worry), _details('喜び', joy)])


def _start(db, fixture, monkeypatch, tier, fields):
    user, key = _input(fixture, db, tier, fields['memo'], fields['memo_action'], fields['category'], '喜び', 'strong')
    assert 'code' not in db.query('update public.emotions set emotions=$2,emotion_details=$3 where id=$1',
                                  [key, fields['emotions'], json.dumps(fields['emotion_details'])])
    owner = _replay(monkeypatch, _WRONG, [])
    return user, key, owner, run(owner.start(user, key))


@pytest.mark.parametrize('tier,count', [('free',0), ('plus',1), ('premium',3)])
@pytest.mark.parametrize('fields,answers,focus,detail,goal,step', [
    (_fields(), _STEPS, '発表', 'みんなの前', 'ご自身の言葉', '原稿'),
    (_fields('誘ってもらえて嬉しい。でも、不安。','友達に旅行に誘われた。','人間関係'),
     _TRIP, '旅行', '断ったら', '一人の時間', '今回は断りたい'),
    (_fields('楽しみ。でも少し不安。','先生から研究発表を任された。','学習'),
     ('質問に答えられるか心配です。','わかりやすく伝えたいです。','質問を想定して練習したいです。'),
     '研究発表', '質問に答えられる', 'わかりやすく', '練習'),
    (_fields('不安だけど、楽しみ。','友人に交流会に誘われた。','人間関係'),
     ('知り合いがいないからです。','一人でもゆっくり楽しみたいです。','少しだけ参加したいです。'),
     '交流会', '知り合い', 'ゆっくり', '少しだけ参加'),
    (_fields(joy='weak', worry='strong'), ('準備が間に合うか心配です。','準備の時間を確保したいです。','今週の予定を確認したいです。'),
     '発表', '準備が間に合う', '準備の時間', '今週の予定'),
], ids=['speech','invitation','questions','acquaintances','schedule'])
def test_answer_changes_the_follow_up(natural_questions, qdb, monkeypatch, fields, answers, focus, detail, goal, step, tier, count):
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, fields)
    prompts = []
    for i, response in enumerate(answers[:count]):
        if i:
            dto = _continue(owner, user, dto)
        assert not dto['current_observation'] and dto == run(owner.get(user, key))
        prompt = dto['pending_question']['text']
        assert prompt not in prompts and prompt.endswith('？')
        assert '大切にしたいという思いを大切に' not in prompt
        assert i or focus in prompt
        prompts.append(prompt)
        dto = run(answer(owner,user,dto,response,f'receive-{i}'))
    assert dto == run(owner.get(user,key)) and dto['issued_count'] == count
    assert dto['state'] == 'COMPLETED' and not dto['can_continue']
    text = dto['current_observation']['text']
    assert focus in text and '引き受けた' not in text and '嫌われた' not in text
    assert (detail in text) == bool(count)
    assert (goal in text and step in text) == (count == 3)
    if not count:
        assert text.count('。') <= 2


@pytest.mark.parametrize('count', [0,1,2])
def test_skip_preserves_the_other_answers(natural_questions,qdb,monkeypatch,count):
    user,key,owner,dto = _start(qdb,natural_questions,monkeypatch,'premium',_fields())
    for i, response in enumerate(_STEPS[:count]):
        dto = run(answer(owner,user,dto,response,f'receive-{i}'))
        dto = _continue(owner,user,dto)
    dto = run(owner.action(user,dto['thread_id'],action='skip',question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'],idempotency_key=f'skip-{count}'))
    assert dto == run(owner.get(user,key)) and dto['state'] == 'COMPLETED'
    body = dto['current_observation']['text']
    assert ('みんなの前' in body) == (count > 0)
    assert ('ご自身の言葉' in body) == (count == 2)
    assert '原稿' not in body


@pytest.mark.parametrize('fields', [
    _fields(action='上司が発表を任された。'), _fields(action='もし発表を任されたら。'),
    _fields(action='上司が「発表を任された」と言った。'), _fields('うれしいけど、不安はない。'),
    _fields('うれしいけど、とても不安。'), _fields('うれしい。訂正、不安です。'),
    dict(_fields(), emotions=['喜び']), dict(_fields(),emotion_details=[_details('不安','medium')]*2),
])
def test_contradiction_or_uncertain_speaker_stays_with_full_writer(fields):
    assert news.receive({'current':fields}, _WRONG) is None
    assert news.messages({'current':fields}) is None


def test_context_and_strength_are_attached_to_the_correct_subject():
    draft = '上司から発表を任されたことがとても嬉しい反面、少し不安もあるんですね。'
    assert news.receive({'current':_fields()},draft) == draft
    reverse = news.receive({'current':_fields(joy='weak',worry='strong')},draft)
    assert '少しうれしい' in reverse and 'とても不安' in reverse
    for setting, phrase in (('仕事','お仕事'),('学習','勉強')):
        fields = _fields(action='発表を任された。',setting=setting)
        assert phrase in news.receive({'current':fields}, _WRONG)
    assert 'お仕事' not in news.receive({'current':dict(fields,category=['仕事','学習'])},_WRONG)


def test_question_and_answer_must_correspond_and_history_must_be_related():
    fields = _fields()
    past = dict(fields, memo='不安です。',emotions=['不安'],emotion_details=[_details('不安','medium')])
    source = {'current':fields,'past_user_records':[{'original':past}]}
    assert '前に上司' in news.receive(source, _WRONG)
    past['category'] = ['趣味']
    assert '前に上司' not in news.receive(source, _WRONG)
    source['current_answers'] = [dict(text=_WORRY,ai_question_context='別の問いですか？')]
    assert not news.receive(source, _WRONG)


@pytest.mark.parametrize('when', ['同じ日の前の記録', '前日の記録'])
@pytest.mark.parametrize('worry,direction', [('weak','弱く'),('strong','強く')])
def test_chart_compares_only_the_verified_feeling(when, worry, direction):
    original = _fields(worry=worry)
    base = news.receive({'current': original}, _WRONG)
    text = f'{when}では不安、今回は不安と強い喜びを選んでいましたね。そのときより不安を{direction}記録しています。'
    observed = news.compare_worry(original, base, text)
    assert news.compare_worry(original, base, text.replace('不安と強い喜び','強い喜びと不安')) == observed
    assert observed.startswith(base) and '選んで' not in observed
    assert ('今はそのときより強く' in observed) == (direction == '強く')
    assert news.compare_worry(original, base, text.replace('では不安', 'では怒り')) is None


def test_generated_follow_is_preserved_when_both_intentions_are_visible():
    wish = 'ご自身のペースで進めたい'
    step = '先輩に相談したい'
    line = '先輩に相談したいという思いに、ご自身のペースで進めたいという気持ちも表れていますね。'
    assert news._written_follow('冒頭です。' + line, wish, step) == line
    for changed in ('先輩に相談した', '先輩に相談したくない', '先輩に相談したいはず', '今は断りたい'):
        assert not news._written_follow(line.replace(step, changed), wish, step)


@pytest.mark.parametrize('topic,phrase', [('仕事','お仕事'),('学習','勉強'),('趣味','趣味')])
def test_place_and_intent_do_not_imply_a_successful_outcome(topic, phrase):
    from cocolon_meaning_experience_engine.spoken_words import receive
    item = dict(memo="一人で集中したくて、",memo_action="自宅で原稿を書きました。",category=[topic],
                emotions=['平穏'],emotion_details=[_details('平穏','weak')])
    draft = '一人で集中できて、心から満足したんですね。'
    body = receive({'current':item},draft)
    assert '一人で集中したくて' in body and '自宅' in body and phrase in body
    assert '少し穏やか' in body and 'できた' not in body and '満足' not in body
    assert not receive({'current':dict(item,memo_action="自宅で原稿を書く予定です。")},draft)
    assert not receive({'current':item,'interpretation_corrections':['訂正']},draft)


@pytest.mark.parametrize('memo,event,reply,next_detail', [
    ('うれしいけれど緊張しています。','同僚からスピーチを頼まれました。','初めてなのでうまくできるか不安です。','初めて'),
    ('楽しみだけどちょっと緊張してる。','友達に同窓会に誘われた。','知っている人がいないからです。','参加'),
    ('嬉しい。でも、少し不安です。','先輩に幹事を頼まれた。','当日の持ち物がわからないからです。','持ち物'),
    ('楽しみだけど、少し心配もあります。','友人からライブに誘われた。','帰りの電車です。','大切'),
    ('うれしいけど、少し不安もある。','上司から司会を頼まれた。','まだよくわかりません。',None),
])
def test_follow_up_only_when_answer_tells_us_something(memo,event,reply,next_detail):
    from cocolon_meaning_experience_engine import spoken_words as words
    fields = _fields(memo,event)
    scene = news.experience(memo[:-1],event[:-1])
    matched = words.rows(scene,[reply])
    assert matched
    prompt = words.prompt(scene,matched)
    if next_detail:
        assert next_detail in prompt[1]
    else:
        assert not prompt
    received = news.receive({'current':fields,'current_answers':[dict(ai_question_context=scene.prompt,text=reply)]},_WRONG)
    assert '嫌われた' not in received
    assert ('はっきりしない' in received) == (next_detail is None)
