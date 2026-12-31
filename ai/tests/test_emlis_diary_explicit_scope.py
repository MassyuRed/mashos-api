"""Scope of authored reactions vs. a model's proposed connections."""
import json
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.diary_attribution import review
from test_emlis_diary_attribution import _request


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
@pytest.mark.parametrize('phrase, mood, draft, keep', [
    ('皆と歌えたのがとてもうれしかった。', '喜び', '皆で歌えたことが本当にうれしい時間でしたね。', 'とてもうれしかった'),
    ('連絡が来て、ほんの少しだけほっとした。', '平穏', '連絡が来て少しほっとした気持ちで、片付けを済ませたのですね。', 'ほんの少しだけほっとした'),
    ('作品の感想をもらえてすごくうれしい。', '喜び', 'すごくうれしい気持ちで、片付けをしていたんですね。', '作品の感想をもらえてすごくうれしい'),
    ('先週は楽しかった。今日は久しぶりに話せて本当にうれしかった。', '喜び', '久しぶりに話せて、とてもうれしい時間でしたね。', '今日は久しぶりに話せて本当にうれしかった'),
    ('鍵が戻って、ちょっとだけ安心した。', '平穏', '鍵が戻り、心が穏やかになりましたね。', 'ちょっとだけ安心した'),
    ('式が終わって、すごく寂しかった。', '悲しみ', '式が終わって、とても寂しかったですね。', 'すごく寂しかった'),
])
def test_degree_bound_to_authored_feeling(level, phrase, mood, draft, keep):
    request = _request(phrase, '片付けをした。', mood, degree=level)
    result = review(request, draft)
    assert result and keep in result and '片付け' not in result
    assert not review(request, result)
    assert not review(replace(request, eius_reread=True), draft)
    assert not review(replace(request, recipient_display_name_call='ましゅさん'), draft)
    assert not review(_request(phrase, '', mood, past_user_records=[{}]), draft)


def test_emerging_interest_does_not_cancel_what_remains():
    request = _request('一度、手渡してみたい。値段のところはまだドキドキしてるけど、決めたら楽しみになってきた。')
    wrong = 'ドキドキが楽しみへと変わってきたのですね。'
    fixed = review(request, wrong)
    assert 'まだドキドキしている' in fixed and '楽しみになってきた' in fixed and '手渡してみたい' in fixed
    assert not review(request, 'まだドキドキしながら、楽しみも出てきたんですね。')
    assert not review(_request('一度、手渡してみたい。緊張が楽しみに変わった。'), wrong)


def test_until_the_end_describes_only_what_was_done_until_the_end():
    wrong = '最後まで聞き取れたんですね。'
    request = _request('自分で聞き取れた！　字幕消したの忘れて最後まで見てた！！')
    fixed = review(request, wrong)
    assert '最後まで見ていた' in fixed and '最後まで聞き取れた' not in fixed and '自分で聞き取れた！' in fixed
    assert not review(_request('自分で最後まで聞き取れた！'), wrong)
    assert not review(_request('自分で聞き取れた！　最後まで見てた。', mood='不安'), wrong)


@pytest.mark.parametrize('memo', ['少しだけ歩けて、うれしい。', '歌えて本当にうれしかったのかな。',
                                  '姉は歌えてすごく嬉しかった。', '「歌えてすごく嬉しかった」と聞いた。',
                                  '歌えてすごく嬉しかったわけではない。', '歌えたら本当に嬉しい。',
                                  '歌えて本当に嬉しかった。と思ったけど違う。'])
def test_no_new_degree_from_speaker_negation_or_other_predicate(memo):
    assert not review(_request(memo), '歌えて、とてもうれしい時間でしたね。')


def test_only_unresolved_action_may_be_left_out():
    req = _request('交番から連絡があって、少しだけ安心した。', '紛失届を書いた。', '平穏')
    writer = json.loads(req.writer_material_json)
    row = writer['records'][0]
    row['meaning_state'] = 'GENERATED'
    for i, item in enumerate(row['active_fields'], 1):
        item['field'] = i
    row['source_duties']['claims'] = [dict(field=2)]
    for fields in [[], [1], [2], [1, 2]]:
        row['unknowns'] = [dict(reason='NOT_ESTABLISHED_FROM_SOURCE', parts=[dict(field=i, span=[0, 2]) for i in fields])]
        result = review(replace(req, writer_material_json=json.dumps(writer)),
                        '交番から連絡が来て少し安心できましたね。紛失届も安らぎにつながりましたね。')
        assert bool(result) == (fields == [2])
        if result:
            assert '少しだけ安心' in result and '紛失届' not in result


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
def test_relative_intensity_survives_without_turning_unequal_feelings_into_a_tie(level):
    memo = '昨日まで楽しみが勝ってたのに、時間が近づくほど不安のほうが大きくなってきた。会いたいのは変わってないよ'
    req = _request(memo, 'あと一時間で待ち合わせ。', '不安', degree=level)
    tie = '楽しみな気持ちと同じくらい不安も大きくなっているのですね。'
    fixed = review(req, tie)
    assert '昨日まで楽しみが勝っていた' in fixed and '不安のほうが大きく' in fixed
    assert '会いたい' in fixed and '同じくらい' not in fixed
    assert not review(req, '楽しみよりも不安が大きくなってきたんですね。')
    assert not review(_request('母は楽しみよりも不安のほうが強い。', mood='不安'), tie)
    assert not review(_request('不安の方が強いとは思わない。', mood='不安'), tie)
    assert not review(_request('楽しみよりも不安のほうが強い。逆かもしれない。', mood='不安'), tie)
    assert not review(_request('不安よりも楽しみのほうが強い。', mood='喜び'),
                      '楽しみと不安が同じくらいではないんですね。')


def test_isolated_modifier_changes_only_the_feeling_word_it_belongs_to():
    req = _request('ちょっとだけ、うれしい', 'カップの縁が滑らかになった。')
    assert review(req, '少しだけ、うれしい気持ちになれたのですね。') == 'ちょっとだけ、うれしい気持ちになれたのですね。'
    for other in ('もう少しだけ嬉しいですね。', '少しだけ嬉しい知らせでしたね。', 'Emlisも少しだけ嬉しいですね。'):
        assert review(req, other) is None
