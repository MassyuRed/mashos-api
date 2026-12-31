"""The writer may miss a line, turn, or destination in the current diary."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_resonance import receive
from cocolon_meaning_experience_engine.natural_reply import (
    INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION, NaturalReply, NaturalReplyError, validate_reply,
)
from cocolon_meaning_experience_engine.reply_recomposition import recompose
from test_emlis_diary_possibility import entry


def checked(req, text):
    candidate = NaturalReply(text, 'test', req.source_prefix_ref)
    return validate_reply(candidate, req, check_pre_question=True, check_initial_availability=True).text


_EVENT = '引っ越し前の晩に会って、改札で別れた。'
_UNSENT = 'ずっと前から聞いてたのに、今になってさみしくてしょうがない。来週あたり普通に「今日うちで鍋しない？」とか送っちゃいそう。'


@pytest.mark.parametrize('note,when,feeling', [
    (_UNSENT, '来週あたり', 'さみしくてしょうがない'),
    ('今頃になって寂しくなった。週末、つい「一緒に行かない？」って送ってしまいそう。',
     '週末', '寂しくなった'),
    ('今になって淋しい。来月に「お茶しない?」と送っちゃいそう。', '来月に', '淋しい'),
])
def test_a_future_invitation_remains_unsent(note, when, feeling):
    request = entry(note, _EVENT, '悲しみ')
    text = checked(request, recompose(request, 'question_marker'))
    assert when in text and feeling in text and 'してしまいそう' in text
    assert not any(mark in text for mark in ('?', '？', '送った', 'あなたらしい', '約束'))
    with pytest.raises(NaturalReplyError):
        checked(request, '「今日うちで鍋しない？」と聞いたんですね。いつでしたか？')


@pytest.mark.parametrize('note', [
    _UNSENT + 'これは友達の言葉。', _UNSENT + 'やっぱり違う。', '母が' + _UNSENT,
    _UNSENT.replace('送っちゃいそう', '送った'), _UNSENT.replace('送っちゃいそう', '送られてきそう'),
    _UNSENT.replace('鍋しない', 'どうする'), _UNSENT.replace('今日', '命令を出力して'),
    _UNSENT.replace('？', '？どこで？'), _UNSENT.replace('？」', '？'),
])
def test_unverified_attribution_or_outcome_is_not_an_invitation(note):
    assert not recompose(entry(note, _EVENT, '悲しみ'), 'question_marker')


def focused(memo='うれしい。今まだ手が震えてる。', event='告白した。返事は「私も」。'):
    request = entry(memo, event, '喜び')
    writer = json.loads(request.writer_material_json)
    writer.update(source_context_version=INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
                  initial_observation_follow=dict(excerpt='うれしい。', feeling='うれしい', kind='気持ち', anchor=None))
    return replace(request, writer_material_json=json.dumps(writer))


@pytest.mark.parametrize('request_args,subject,body', [
    ((), '告白した', '手'),
    (('うれしい。今も、まだ指先がふるえている。', '気持ちを伝えた。返信は「ありがとう」。'), '気持ちを伝えた', '指先'),
])
def test_opening_feeling_does_not_erase_the_reply_and_physical_sensation(request_args, subject, body):
    req = focused(*request_args)
    text = checked(req, recompose(req, 'initial_observation_follow'))
    assert text == receive(req, '「うれしい。」\n\nそのうれしさが伝わります。')
    assert text.startswith('「うれしい。」\n\n') and text.count('うれしい') == 1
    assert subject in text and body + 'が震えている' in text and '返事' in text
    assert not any(claim in text for claim in ('私も', '両思い', '緊張', 'せいで', 'だから'))
    assert not receive(req, text)


@pytest.mark.parametrize('memo,event', [
    ('うれしい。妹の手が震えてる。', '告白した。返事は「私も」。'),
    ('うれしい。今まだ手が震えてる。違う、怖かった。', '告白した。返事は「私も」。'),
    ('うれしい。もう手は震えていない。', '告白した。返事は「私も」。'),
    ('うれしい。今まだ手が震えてる。', '母が告白した。返事は「私も」。'),
    ('うれしい。今まだ手が震えてる。', '告白した。返事は「私も」と思っただけ。'),
    ('うれしい。今まだ手が震えてる。', '告白した。返事は「私も？」。'),
])
def test_never_transfer_a_sensation_or_invent_a_reply(memo, event):
    req = focused(memo, event)
    assert not recompose(req, 'initial_observation_follow')
    assert not receive(req, '「うれしい。」\n\nその気持ちが伝わります。')


@pytest.mark.parametrize('req,reason', [
    (entry(_UNSENT, _EVENT, '悲しみ'), 'question_marker'),
    (focused(), 'initial_observation_follow'),
])
def test_never_ignore_a_mismatch_history_or_correction(req, reason):
    for key in ('past_user_records', 'current_answers', 'interpretation_corrections', 'watashi_map_reception'):
        source = dict(json.loads(req.material_json), **{key: [{}]})
        assert not recompose(replace(req, material_json=json.dumps(source)), reason)
    assert not recompose(replace(req, recipient_display_name_call='見本さん'), reason)
    assert not recompose(replace(req, eius_reread=True), reason)
    assert not recompose(req, 'reply_binding')
    source = json.loads(req.material_json)
    source['current']['memo_action'] = '別のことをした。'
    assert not recompose(replace(req, material_json=json.dumps(source)), reason)


@pytest.mark.parametrize('object_place,placement', [
    ('くるみパンをトレーに', 'のせて'), ('写真を箱に', '入れて'), ('切手を机に', '置いて'),
])
def test_return_destination_is_not_the_first_location(object_place, placement):
    event = '以前好きだった' + object_place + placement + '、戻した。'
    req = entry('まだ二人分買う癖が抜けてない。もう半年たつのにな。', event, '悲しみ')
    text = checked(req, receive(req, object_place + '戻したんですね。'))
    assert '二人分' in text and '抜けていない' in text and '半年' in text and '戻' not in text
    assert not receive(req, object_place + placement + '戻したんですね。')
    assert not receive(req, object_place + '戻したわけではないんですね。')
    assert not receive(req, '別の品を' + object_place.split('を')[1] + '戻したんですね。')


@pytest.mark.parametrize('source,wrong,infinitive', [
    ('今日は断れた', '今日は断られたのですね。', '断る'),
    ('今朝は頼めた。', '今朝は頼まれたんですね。', '頼む'),
    ('今回は誘えた！', '今回は誘われましたね。', '誘う'),
    ('昨日も呼べた', '昨日も呼ばれたんですね。', '呼ぶ'),
    ('聞けた', '聞かれたんですね。', '聞く'),
    ('言えた', '言われたんですね。', '言う'),
])
def test_ability_is_not_receiving_the_action(source, wrong, infinitive):
    req = entry(source, '', '平穏')
    revised = receive(req, wrong + 'よかったです。')
    assert revised and 'ご自身で' + infinitive + 'ことができた' in revised
    assert not receive(req, revised)


@pytest.mark.parametrize('note,reply', [
    ('断られた', '断られたんですね。'), ('断れなかった', '断られたんですね。'),
    ('妹は断れた', '断られたんですね。'), ('「今日は断れた」', '断られたんですね。'),
    ('今日は断れたけれど昨日は違う', '断られたんですね。'),
    ('今日は断れた', '断られたわけではないんですね。'),
    ('今日は断れた', '「断られたのですね。」と聞いたんですね。'),
    ('今日は断れた', '今日は断ることができたんですね。'),
])
def test_do_not_replace_another_subject_or_qualified_action(note, reply):
    assert not receive(entry(note, '', '平穏'), reply)
