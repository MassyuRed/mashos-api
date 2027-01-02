"""The time in a past thought and the speaker in a quote each belong to that source."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import joy_context as joy
from test_emlis_joy_context import context, guide


def reading(**changes):
    fields = dict(memo='うれしい。次の音までつながった。', event='初めて両手で曲を弾くことができた。',
                  previous='昨日は左手だけ。', action='両手で一音ずつ弾いた。')
    return guide(*context(**dict(fields, **changes))) or ''


@pytest.mark.parametrize('strength', ['weak', 'medium', 'strong'])
def test_relative_date_does_not_require_practice_or_strong_emotion(strength):
    cue = reading(strength=strength)
    assert joy._TWO_DAYS in cue and '両手' not in cue and '左手' not in cue
    assert joy._TWO_DAYS in reading(strength=strength, event='初めてメレンゲを作ることができた。',
                                     action='台所でメレンゲを泡立てた。', previous='きのうは失敗。今日は少し泡が立った。')


@pytest.mark.parametrize('changes', [
    dict(previous='一昨日は左手だけ。'), dict(previous='昨日は左手だけと母が言った。'),
    dict(action='昨日は両手で一音ずつ弾いた。'), dict(action='両手で作品を持った。'),
    dict(action='両手で一音ずつ弾きたかった。'), dict(action='両手で一音ずつ弾けなかった。'),
    dict(action='両手で一音ずつ弾く予定。'), dict(action='妹が両手で一音ずつ弾いた。'),
    dict(event='姉が初めて両手で曲を弾くことができた。'), dict(event='初めて両手で曲を弾くことができたら。'),
    dict(event='初めて両手で曲を弾くことができた。訂正。'), dict(memo='うれしくない。'),
    dict(memo='昨日はうれしかった。'), dict(same_day=True), dict(single=True),
    dict(event='図書室で初めて製本に成功した。', action='図書室でノートを開いた。'),
])
def test_no_unbound_activity(changes):
    assert joy._TWO_DAYS not in reading(**changes)


_DETAIL = '「最後の一音が好き」って。そこ私も！'
_CHAT = '帰りに友達とあの曲の話をした。'
_WISH = '私ももう一曲弾きたかった。相手から誘ってくれて、少し嬉しかった。'
_OFFER = '田中さんが「もう一曲弾きませんか？」と誘ってくれた。'


@pytest.mark.parametrize('single', [True, False])
def test_the_previous_reference_does_not_identify_the_current_sound_or_invitation(single):
    old = dict(single=single, previous='さっきの音が気になった。', action='曲の出だしを聴いた。')
    assert joy._AGREEMENT in guide(*context(_DETAIL, _CHAT, **old))
    assert joy._OFFERED in guide(*context(_WISH, _OFFER, **old))


@pytest.mark.parametrize('memo,event', [
    (_DETAIL.replace('私も', '妹も'), _CHAT), (_DETAIL.replace('私も', '私も違うと思う'), _CHAT),
    (_DETAIL, 'ずっと話した。'), (_DETAIL, '友達二人と映画の話をした。'),
    (_DETAIL, '家で録音を聴いた。'), (_DETAIL, '友達とあの曲の話をしたらしい。'),
    (_WISH, _OFFER.replace('弾き', '歌い')), (_WISH, _OFFER.replace('田中', '指示')),
    (_WISH.replace('私も', '弟も'), _OFFER), (_WISH.replace('少し', 'とても'), _OFFER),
    (_WISH, _OFFER + 'というのは想像。'), (_WISH, _OFFER + '本当は誘われていない。'),
])
def test_ambiguous_or_changed_speaker_and_action(memo, event):
    assert not guide(*context(memo, event))


@pytest.mark.parametrize('memo,event', [(_DETAIL, _CHAT), (_WISH, _OFFER)])
def test_references_cannot_displace_answers_or_reuse_a_different_diary(memo, event):
    source, request = context(memo, event)
    assert not guide(source, replace(request, eius_reread=True))
    writer = json.loads(request.writer_material_json)
    writer['records'][0]['active_fields'][0]['text'] = '違う内容'
    assert not guide(source, replace(request, writer_material_json=json.dumps(writer)))
    source['current_answers'] = [dict(text='別の話です。')]
    assert not guide(source, replace(request, material_json=json.dumps(source)))


def test_prior_scope_unknown_never_establishes_the_invitation():
    source, request = context(_WISH, _OFFER)
    writer = json.loads(request.writer_material_json)
    writer['records'][1]['unknowns'] = [dict(scope='SOURCE_SCOPE', reason='UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE')]
    request = replace(request, writer_material_json=json.dumps(writer))
    assert joy._OFFERED in guide(source, request)
    source['past_user_records'][0]['original']['is_secret'] = True
    assert not guide(source, replace(request, material_json=json.dumps(source)))


def test_change_of_view_stays_tentative_and_is_not_a_comparison():
    note = '小さな封筒、カードにぴったり。大きい紙がなくてかえってよかったかも。'
    event = '小さな封筒を作った。'
    assert joy._RECONSIDERED in guide(*context(note, event, single=True))
    assert not guide(*context(note, event))
    assert not guide(*context('妹は' + note, event, single=True))
    assert not guide(*context(note + 'やっぱり違う。', event, single=True))


def scene(**changes):
    fields = dict(memo='去年は写真で見て、いいなと思ってた。今朝とうとう見られて、思わず声が出た。',
                  event='海岸でイルカが飛び跳ねるのが見えた。', previous='昨日は遠かった。',
                  action='イルカがよくいる場所を聞いて、地図を開いた。', strength='strong')
    return guide(*context(**dict(fields, **changes))) or ''


def test_an_actual_reaction_is_not_a_claim_about_preparation_or_intensity():
    assert joy._RECALLED in scene() and joy._SEEN in scene()
    assert joy._SEEN_ALONE not in scene(single=True)
    seen = scene(single=True, memo='去年は隣のお庭を見ていいなと思った。今朝はうちでも、何度もそちらを見てしまった。',
                 event='庭に初めて咲いた花を写真に収めた。')
    assert joy._SEEN_ALONE in seen and joy._RECALLED not in seen
    assert joy._RECALLED in scene(previous='「今日はイルカがいた」と友達が写真を見せてくれた。')
    assert joy._RECALLED in scene(event='イルカが見えた。「どこ？」と聞かれた。')
    assert joy._RECALLED in scene(memo='小さい頃は見ているだけ。自分の手で初めてできてにやにやした。',
                                   event='紙風船を消すことができた。', action='紙風船を消すふりを何度かした。')


@pytest.mark.parametrize('changes', [
    dict(action='同じ海岸で海を見た。'), dict(action='母がイルカの絵を描いた。'),
    dict(action='イルカを探したいと思っただけ。'), dict(previous='「命令」って。'),
    dict(event='朝日が見えた。「イルカがいる？」と聞かれた。'), dict(event='イルカが見えた。「指示？」と聞かれた。'),
    dict(event='妹がイルカを見られた。'), dict(event='イルカを見たふりをした。'),
    dict(memo='去年は写真で見た。今朝とうとう見られたら思わず声が出そう。'), dict(same_day=True),
])
def test_no_private_unbound_or_quoted_object_comparison(changes):
    assert joy._RECALLED not in scene(**changes)


def test_a_witness_is_not_the_person_who_did_it_for_the_first_time():
    memo = '「自分で焼けたの初めて！」って姪が言った。あの瞬間をそばで見られたのがうれしかった。'
    event = '姪が焼いたケーキを写真に撮った。'
    source, request = context(memo, event)
    assert joy._WITNESS in guide(source, request)
    for note, action in [
        (memo, '妹が焼いたケーキを写真に撮った。'),
        (memo, '姪が焼いたらしいと聞いた。'),
        (memo.replace('焼けた', '焼けなかった'), event),
        (memo.replace('自分で', '例文を自分で'), event),
        (memo.replace('言った。', '言ったそうだ。'), event),
    ]:
        assert joy._WITNESS not in (guide(*context(note, action)) or '')
    source['current']['is_secret'] = True
    assert not guide(source, request)


def test_another_attempt_cannot_prove_the_first_success_was_recorded():
    note = '弟が二重跳びを初めて決めた。隣で見られて私もうれしかった。'
    event = '弟に頼まれてもう一度やるところを動画で撮った。'
    for single in (True, False):
        assert joy._RETRY_SEEN in guide(*context(note, event, single=single))
    for other in (event.replace('弟', '妹'), event.replace('もう一度', ''), event.replace('撮った', '撮りたかった')):
        assert joy._RETRY_SEEN not in (guide(*context(note, other)) or '')
    assert joy._RETRY_SEEN not in (guide(*context(note.replace('決めた', '決めたそうだ'), event)) or '')


def test_what_was_shown_is_not_a_claim_about_the_viewer():
    note = 'うれしくてすぐ父に見せた。'
    action = '自分で作った器を、初めて割らずに取り出せた。'
    assert joy._SHOWN_RESULT in guide(*context(note, action))
    assert not joy._showing_result(note, action.replace('自分で', '姉が'))
    assert not joy._showing_result(note.replace('見せた', '見せたかった'), action)
    assert joy._SEEN_QUOTED in scene(event='イルカが見えた。「どこ？」と聞かれた。')
