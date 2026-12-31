"""The author supplies the degree and the reason for an emotion."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_offer import invitation_response
from cocolon_meaning_experience_engine.diary_resonance import _unstated_degree, receive
from test_emlis_diary_possibility import entry


def current(memo, event='', mood='喜び', strength='medium'):
    return dict(memo=memo, memo_action=event, emotions=[mood],
                emotion_details=[dict(type=mood, strength=strength)])


@pytest.mark.parametrize('memo, mood, degree, phrase', [
    ('最後までできた。', '喜び', 'とても', '嬉しかったのですね。'),
    ('初めて頼られた。', '喜び', 'すごく', 'うれしかったんですね。'),
    ('人に頼れるかな。', '不安', '少し', '不安な気持ちがあることが伝わってきます。'),
    ('鍵が見つからない。', '不安', 'ちょっと', '心配だったのですね。'),
    ('部屋が静かだった。', '悲しみ', 'かなり', '悲しい気持ちが伝わってきました。'),
])
def test_unstated_degree_only(memo, mood, degree, phrase):
    first = '今日のこと、'
    assert _unstated_degree(current(memo, mood=mood), first + degree + phrase) == first + phrase


_HAPPY = '頼ってもらえたことがとてもうれしかったのですね。'


@pytest.mark.parametrize('memo', [
    'すごくうれしかった。', 'ちょっと嬉しかった。', '本当にうれしかった。',
    '胸がいっぱいになった。', '昨日はとても嬉しかった。', '最高だった！',
    'もし明日誘われたらうれしい。', '本当はうれしくない。', '「嬉しい」と言われた。', '妹が喜んだ。', 'そういうふりをした。',
])
def test_do_not_erase_spoken_or_qualified_emotion(memo):
    assert not _unstated_degree(current(memo), _HAPPY)


@pytest.mark.parametrize('draft', [
    '先生がとても嬉しかったのですね。', 'Emlisもとても嬉しかったのですね。',
    '「とても嬉しかったのですね。」', 'とても嬉しいとは言えないのですね。',
    'とても嬉しかったら、というお話ですね。', 'とても嬉しくはなかったのですね。',
    'すごく楽しくて、とても嬉しかったのですね。', 'とても嬉しいプレゼントでしたね。',
    '少し悲しかったのですね。', 'もう少し嬉しかったのですね。',
])
def test_only_one_affirmation_about_the_selected_emotion(draft):
    assert not _unstated_degree(current('頼ってもらえた。'), draft)


def test_other_strengths_and_mixed_emotions():
    for strength in ('weak', 'strong'):
        assert not _unstated_degree(current('頼られた。', strength=strength), _HAPPY)
    assert not _unstated_degree(dict(current('頼られた。'), emotions=['喜び', '不安']), _HAPPY)
    assert not _unstated_degree(current('頼られた。', '上司がとても喜んでいた。'), _HAPPY)


@pytest.mark.parametrize('event, memo', [
    ('兄から食事の誘いを受けた。', '嬉しかったけど断った。'),
    ('友人から観劇に誘われました。', 'うれしかったけれど、お断りした。'),
    ('', '散歩に誘われた。嬉しかったが断りました。'),
])
@pytest.mark.parametrize('draft', [
    'お断りしたことによる悲しみが伝わりました。', '断ってしまったのですね。',
    'お断りしたので悲しかったのですね。',
])
def test_declining_does_not_establish_a_cause(event, memo, draft):
    answer = invitation_response(current(memo, event, '悲しみ'), draft)
    assert 'うれしかった' in answer and 'お断りした' in answer and '悲しい' in answer
    assert not any(term in answer for term in ('しまった', '後悔', 'による', 'ので'))


@pytest.mark.parametrize('event, memo', [
    ('兄から食事の誘いを受けた。', '嬉しかった。'),
    ('兄から食事に誘われた。', '嬉しかったけど断った。やっぱり行った。'),
    ('兄から食事に誘われた。', '嬉しかったけど断ったら悲しかった。'),
    ('兄から食事に誘われた。', '嬉しかったけど断った。断ったから悲しい。'),
    ('妹が兄から食事に誘われた。', '嬉しかったけど断った。'),
    ('兄から食事に誘われたら。', '嬉しかったけど断った。'),
    ('友人に夕食に誘われた。', '「嬉しかったけど断った」と言われた。'),
    ('「会食に誘われた」', '嬉しかったけど断った。'),
])
def test_do_not_replace_another_decision_or_explanation(event, memo):
    assert not invitation_response(current(memo, event, '悲しみ'), 'お断りしたことによる悲しみですね。')


@pytest.mark.parametrize('when', ['来週', '今夜', '明後日'])
def test_date_is_not_agreement(when):
    record = current(f'発表会に誘われた。返事は{when}する。', mood='平穏')
    text = invitation_response(record, '参加することになったのですね。')
    assert when in text and 'お返事' in text and '参加' not in text
    assert not invitation_response(record, 'お返事は明後日になさるんですね。')
    assert not invitation_response(dict(record, memo=record['memo']+'行く。'), '参加することになったのですね。')


@pytest.mark.parametrize('field', [
    'current_answers', 'prior_answers', 'past_user_records', 'interpretation_corrections',
    'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison',
])
def test_only_on_a_single_authorized_entry(field):
    request = entry('嬉しかったけど断った。', '兄から食事の誘いを受けた。', '悲しみ')
    draft = 'お断りしたことによる悲しみですね。'
    assert 'お兄さん' in receive(request, draft)
    material = dict(json.loads(request.material_json), **{field: [{}]})
    assert not receive(replace(request, material_json=json.dumps(material)), draft)
    assert not receive(replace(request, eius_reread=True), draft)
    assert not receive(replace(request, recipient_display_name_call='見本さん'), draft)
