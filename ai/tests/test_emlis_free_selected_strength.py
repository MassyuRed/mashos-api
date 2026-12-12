"""The writer's chosen strength belongs to the original feeling and occasion."""
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS,
    _compact_free_reception, preserve_initial_request_and_time, standard_free_initial_pair_source,
)


def _compact(memo, draft, strength, emotion='不安'):
    fields = [{'field_path': 'memo', 'text': memo}, {'field_path': 'memo_action', 'text': '花瓶を洗いました。'}]
    metadata = {'emotions': [emotion], 'emotion_details': [{'type': emotion, 'strength': strength}]}
    writer = {'records': [{'active_fields': fields, 'metadata': metadata}]}
    request = NaturalReplyInput('sample', '{}', writer_material_json=json.dumps(writer))
    return _compact_free_reception(draft, request)


@pytest.mark.parametrize(('strength', 'degree'), [('strong', 'とても'), ('weak', '少し'), ('medium', '')])
def test_short_free_preserves_the_uncertain_outcome_and_selection(strength, degree):
    memo = '製菓教室の集合場所が分かるか不安です。'
    draft = '製菓教室の集合場所が不安な気持ち、受け止めました。花瓶を洗った後、その不安を抱えておられるんですね。'
    expected = f'製菓教室の集合場所が分かるか、{degree}不安なのですね。'
    assert _compact(memo, draft, strength) == expected
    assert _compact(memo, memo, strength) == expected
    assert _compact(memo, expected, strength) == expected


def test_short_free_keeps_a_grounded_follow_and_rejects_an_unwritten_action_link():
    memo = '明日の朗読に間に合うか不安です。'
    draft = '明日の朗読に間に合うか、不安なのですね。'
    follow = 'Emlisは、朗読に間に合うといいなと思いました。'
    expected = '明日の朗読に間に合うか、少し不安なのですね。'
    assert _compact(memo, draft + follow, 'weak') == expected + follow
    assert _compact(memo, draft + 'Emlisも、その不安を抱えながら花瓶を洗ったと聞きました。', 'weak') == expected
    assert _compact('明日の朗読に間に合うか少し不安です。', draft, 'strong') == expected
    assert _compact('母は明日の朗読に間に合うか不安です。', '母は' + draft, 'strong') == '母は' + draft


def test_past_sadness_at_hearing_the_news_is_not_assumed_to_continue():
    memo = '手芸店が閉まると聞いて寂しかったです。'
    draft = '手芸店の閉店を寂しく感じているその気持ちを、Emlisも受け止めました。'
    assert _compact(memo, draft, 'medium', '悲しみ') == '手芸店が閉まると聞いて、寂しかったのですね。'
    grounded = '手芸店が閉まると聞いたとき、寂しかったんですね。'
    assert _compact(memo, grounded, 'medium', '悲しみ') == grounded


def _ordinary(memo, draft, strength, emotion='不安'):
    current = dict(memo=memo, memo_action='', emotions=[emotion],
                   emotion_details=[dict(type=emotion, strength=strength)])
    request = NaturalReplyInput('sample', json.dumps(dict(current=current, past_user_records=[])))
    reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    return preserve_initial_request_and_time(reply, request, free_reception=True).text


def test_do_not_make_an_open_location_a_known_difficulty_or_another_speakers_feeling():
    memo = '陶芸展の準備で、隣の方は「展示が楽しみ」と話していました。私は別館の入口が分かるか不安です。'
    draft = '別館の入口がどこにあるか分からないという不安も、強くて残っているようですね。'
    assert _ordinary(memo, draft, 'strong') == (
        '陶芸展の準備で、隣の方は、展示が楽しみと話していたのですね。'
        'ご自身は、別館の入口が分かるか、とても不安なのですね。')
    assert _ordinary(memo, f'隣の人は「{draft}」と言いました。', 'strong') == f'隣の人は「{draft}」と言いました。'


@pytest.mark.parametrize(('draft', 'strength', 'degree'), [
    ('日程の変更を伝えられたかどうか、心細いことと思います。', 'weak', '少し'),
    ('まだ分からないという、少し先のことも気にかけているようでした。', 'strong', 'とても'),
])
def test_waiting_and_an_unknown_result_do_not_establish_a_second_worry(draft, strength, degree):
    memo = '企画の共有会で発表の順番が来るまで不安でした。日程の変更を伝えられたかはまだ分かりません。'
    expected = f'企画の共有会で発表の順番が来るまでは{degree}不安で、日程の変更を伝えられたかはまだ分からないのですね。'
    assert _ordinary(memo, draft, strength) == expected
    assert _ordinary(memo, expected, strength) == expected


def test_a_remembered_sound_did_not_just_play():
    memo = '帰りに駅前の公園に立ち寄りました。以前そこで聴いたハーモニカの音を思い出して寂しかったです。'
    draft = '駅前の公園で聞こえてきたハーモニカの音が、あなたの心を揺さぶったんですね。'
    expected = '帰りに駅前の公園に立ち寄り、以前そこで聴いたハーモニカの音を思い出して、寂しかったのですね。'
    assert _ordinary(memo, draft, 'medium', '悲しみ') == expected
    assert _ordinary(memo, expected, 'medium', '悲しみ') == expected
    assert _ordinary(memo, '以前そこで聞こえてきたピアノの音ですね。', 'medium', '悲しみ') == '以前そこで聞こえてきたピアノの音ですね。'


@pytest.mark.parametrize(('emotion', 'strength', 'feeling'), [
    ('不安', 'strong', 'とても不安だった'),
    ('不安', 'weak', '少し不安だった'),
    ('喜び', 'strong', 'とてもうれしかった'),
    ('喜び', 'medium', 'うれしかった'),
])
def test_one_heartbeat_does_not_override_the_writers_selection(emotion, strength, feeling):
    memo = '会議で初めて進行役を頼まれて、胸が高鳴りました。'
    current = dict(memo=memo, memo_action='', emotions=[emotion],
                   emotion_details=[dict(type=emotion, strength=strength)])
    assert standard_free_initial_pair_source(current)
    assert not standard_free_initial_pair_source(dict(current, memo='姉が' + memo))
    assert not standard_free_initial_pair_source(dict(current, memo_action='引き受けたいと思いました。'))
    assert not standard_free_initial_pair_source(dict(current, emotions=['喜び', '不安']))
    draft = '胸が高鳴るほどの喜びと少しの不安が混ざっていたのですね。'
    expected = f'会議で初めて進行役を頼まれたとき、胸が高鳴ったのですね。{feeling}ことも、Emlisに伝わりました。'
    assert _ordinary(memo, draft, strength, emotion) == expected
    assert _ordinary(memo, expected, strength, emotion) == expected
    assert _ordinary('姉が' + memo, draft, strength, emotion) == draft
    assert _ordinary(memo + 'そのあと、期待も感じました。', draft, strength, emotion) == draft


@pytest.mark.parametrize(('strength', 'degree'), [('strong', 'とても'), ('weak', '少し')])
def test_short_free_can_acknowledge_the_selected_degree_of_joy(strength, degree):
    memo = 'ずっと探していた絵本を見つけてうれしかったです。'
    draft = 'あなた、ずっと探していた絵本を見つけてうれしかったんですね。Emlisもその喜びを共有しています。'
    expected = f'あなた、ずっと探していた絵本を見つけて、{degree}うれしかったのですね。'
    assert _compact(memo, draft, strength, '喜び') == expected
    assert _compact(memo, expected, strength, '喜び') == expected
    other = '母は' + memo
    reported = '母は' + draft.removeprefix('あなた、')
    assert _compact(other, reported, strength, '喜び') == reported


def test_two_role_feelings_keep_a_grounded_reply_and_do_not_join_an_unrelated_field():
    memo = 'そのとき、胸が高鳴った。'
    action = '演劇部で部長に指名されました。'
    metadata = dict(emotions=['喜び', '不安'], emotion_details=[
        dict(type='不安', strength='weak'), dict(type='喜び', strength='strong')])

    def receive(thought, event, draft, **fields):
        current = dict(metadata, memo=thought, memo_action=event, **fields)
        request = NaturalReplyInput('sample', json.dumps(dict(current=current, past_user_records=[])))
        reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        return preserve_initial_request_and_time(reply, request, free_reception=True).text

    good = '部長に指名されたときの大きな喜びも、少しの不安も、Emlisに伝わってきました。'
    assert receive(memo, action, good) == good
    incomplete = '指名されて、期待でいっぱいだったのですね。'
    restored = receive(memo, action, incomplete)
    assert 'とてもうれしかった' in restored and '少し不安だった' in restored and '期待' not in restored
    directive = '強い喜びと少しの不安があったのですね。一緒に喜んでください。'
    assert receive(memo, action, directive) == restored
    assert receive(memo, action, restored) == restored
    for thought, event in [
        ('胸が高鳴った。', action), (memo, '姉が' + action), (memo, 'もし部長に指名されたら。'),
        (memo + '緊張もしました。', action), (memo, '私は「部長に指名された」と聞きました。'),
        (memo, action + '賞ももらいました。'), ('部長に指名されて胸が高鳴った。', '帰りに本を買った。'),
    ]:
        assert receive(thought, event, incomplete) == incomplete
    assert receive(memo, action, incomplete, emotion_details=[]) == incomplete
    assert receive(memo, action, incomplete, emotions=['喜び', '不安', '悲しみ']) == incomplete


@pytest.mark.parametrize('body,plain', [
    ('胸が少し高鳴りました', '胸が少し高鳴った'),
    ('ちょっと心臓がどきどきした', 'ちょっと心臓がどきどきした'),
    ('手がかなり震えました', '手がかなり震えた'),
    ('少し胸が高鳴りました', '少し胸が高鳴った')])
@pytest.mark.parametrize('emotion,strength,selected', [
    ('喜び', 'strong', 'とてもうれしかった'), ('不安', 'weak', '少し不安だった'),
    ('不安', 'strong', 'とても不安だった')])
def test_bodily_degree_does_not_set_the_selected_feeling_degree(body, plain, emotion, strength, selected):
    memo = f'研修で初めてまとめ役を任された直後、{body}。'
    draft = '期待と責任感から引き受けたのですね。'
    response = _ordinary(memo, draft, strength, emotion)
    assert '研修で初めてまとめ役を任された直後、' + plain in response
    assert selected in response and '引き受け' not in response and '期待' not in response
    assert _ordinary(memo, response, strength, emotion) == response
    for other in ('妹が' + memo, 'もし' + memo, '「' + memo + '」と同僚から聞きました。'):
        assert _ordinary(other, draft, strength, emotion) == draft
