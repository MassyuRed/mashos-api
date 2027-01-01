"""Bound tone to the selected feeling and the author's actual words."""
from dataclasses import replace

import json

import pytest

from cocolon_meaning_experience_engine.diary_attribution import _intensity, review
from test_emlis_diary_attribution import _request


FEELING = '二人でこれだよ。明日みんなの前に立つの、考えただけで胃がきゅってなる。'
PRACTICE = '授業のあと、隣の席の子と英語の発表の練習。最初の一文でつっかえて、そのあと全部飛んだ。'
PAIN = '明日の発表を思うと胃が痛くなるほど、隣の席の子と練習を重ねてきた緊張が伝わってきます。'
WISH = 'いや、せめて連絡はくれよ。軽くあしらわれたのが地味に引っかかる。'
NOTICE = '会議の時間が変わったの、俺だけ聞いてなかった。席に戻ったらもう始まってて、しかも遅いよって言われた。'
EMPHASIS = '会議の時間の変更を知らされないまま、遅刻扱いのようなことを言われてしまうのは、とても納得がいかないですよね。'
INVITATION = '今日も同僚が食事に誘ってくれた。'
DECLINE = '病院の予約と重なったので、今日の誘いは断った。'
LABEL = '同僚の方からの誘いがあったのですね。病院の予約を優先して、今日は断るという穏やかな選択をされましたね。'


@pytest.mark.parametrize('memo,event,mood,degree,draft,parts,absent', [
    (FEELING, PRACTICE, '不安', 'strong', PAIN, ('英語の発表', '一文', '胃がきゅっと'), ('痛', '重ね')),
    ('来週の面接を想像するだけで胸がぎゅっとなる。', '', '不安', 'strong',
        '来週の面接を想像すると胸が痛くなるのですね。', ('来週の面接', '胸がぎゅっと'), ('痛',)),
    (WISH, NOTICE, '怒り', 'weak', EMPHASIS, ('自分にも', 'せめて', '少し引っかかって'), ('とても', '納得')),
    ('せめて一言ほしかったな。直前まで知らなかったことがちょっと気になる。', '集合場所が変更になったことを知らなかった。',
        '怒り', 'weak', '集合場所の変更を知らず、本当に困りましたね。', ('ひと言', '直前まで', 'ちょっと'), ('本当に',)),
    (DECLINE, INVITATION, '平穏', 'medium', LABEL, ('同僚', '食事', '病院の予約と重なったので', 'お断り'), ('穏やか', '優先')),
    ('先約と重なったから断った。', '友達から映画に誘われた。', '平穏', 'weak',
        '先約を優先して友達の誘いを断るという冷静な判断ですね。', ('映画', '先約', 'お断り'), ('冷静', '判断')),
])
def test_a_selection_is_not_a_symptom_frequency_or_quality_of_the_action(memo, event, mood, degree, draft, parts, absent):
    req = _request(memo, event, mood, degree=degree)
    final = review(req, draft)
    assert final and all(x in final for x in parts) and not any(x in final for x in absent)
    assert not review(req, final)
    assert not review(replace(req, eius_reread=True), draft)
    assert not review(_request(memo, event, mood, degree=degree, past_user_records=[{}]), draft)


@pytest.mark.parametrize('memo,event,mood,degree,draft', [
    (FEELING, PRACTICE, '不安', 'weak', PAIN),
    (FEELING.replace('胃がきゅってなる', '胃が痛い'), PRACTICE, '不安', 'strong', PAIN),
    (FEELING.replace('胃がきゅってなる', '胃がきゅってなると友達が言った'), PRACTICE, '不安', 'strong', PAIN),
    ('「' + FEELING + '」', PRACTICE, '不安', 'strong', PAIN),
    (FEELING, PRACTICE.replace('最初の', '先輩が最初の'), '不安', 'strong', PAIN),
    (FEELING, PRACTICE, '不安', 'strong', '明日のことを考えると胃がきゅっとなるのですね。'),
    (WISH, NOTICE, '怒り', 'strong', EMPHASIS),
    (WISH.replace('地味に', 'すごく'), NOTICE, '怒り', 'weak', EMPHASIS),
    (WISH, NOTICE, '怒り', 'weak', '会議で言われた「とても困りました」が引っかかっているのですね。'),
    (DECLINE, INVITATION.replace('同僚が', '友人が'), '平穏', 'medium', LABEL),
    (DECLINE.replace('断った', '断るつもり'), INVITATION, '平穏', 'medium', LABEL),
    (DECLINE.replace('断った', '断られた'), INVITATION, '平穏', 'medium', LABEL),
    (DECLINE.replace('断った', '断ったけれど、やっぱり行くことにした'), INVITATION, '平穏', 'medium', LABEL),
])
def test_avoid_assigning_another_person_or_a_different_emotion(memo, event, mood, degree, draft):
    assert not review(_request(memo, event, mood, degree=degree), draft)


@pytest.mark.parametrize('feeling,mood', [('嬉しい','喜び'),('不安','不安'),('寂しい','悲しみ'),('悲しい','悲しみ'),('安心した','平穏')])
@pytest.mark.parametrize('degree', ['少し', 'ちょっと'])
def test_the_writer_can_supply_their_own_modifier(feeling, mood, degree):
    draft = f'とても{feeling}んですね。' if feeling == '安心した' else f'とても{feeling}ですね。'
    def intensity(request, candidate):
        return _intensity(json.loads(request.material_json)['current'], candidate)
    memo = degree + feeling + '。'
    assert intensity(_request(memo, '', mood, degree='weak'), draft) == degree + draft[3:]
    assert not intensity(_request(memo, '', mood, degree='strong'), draft)
    assert not intensity(_request('妹は' + memo, '', mood, degree='weak'), draft)
    assert not intensity(_request('「' + memo + '」', '', mood, degree='weak'), draft)
    assert not intensity(_request(memo, '', mood, degree='weak'), '母も' + draft)
