"""Keep another person's words separate from the writer's own reaction."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide

_NOTE = '父の「最後の一粒が落ちるまで見ちゃうんだよな」って、私もそこ。好きなところが一緒で少しうれしかった。'
_EVENT = '父と店で砂時計を見た。'
_LATER = '「あ、ひげ一本だけ曲がってる」って妹が笑った。そこ、私が一番気に入ってる。ちょっとうれしい。'


@pytest.mark.parametrize('memo', [_NOTE, _LATER, '「波みたい」って友達。私もそこが好き。ちょっとうれしいな。'])
@pytest.mark.parametrize('single', [True, False])
def test_quote_and_feeling_have_different_speakers(memo, single):
    source, request = context(memo, _EVENT, single=single)
    cue = guide(source, request)
    assert cue and 'ちょっと' in cue and '少し' in cue
    assert ('以前' in cue) != single
    assert not any(word in cue for word in ('砂時計', '一粒', 'ひげ', '波みたい'))
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('memo', [
    '父の「私もちょっとうれしい」って、私もそこ。',
    '「葉っぱが二枚」って妹。私もそこ。姉もちょっとうれしい。',
    '「ちょっとうれしい」って妹。私もちょっとうれしい。',
    '「青が好き」って妹が言ったそうだ。私もちょっとうれしい。',
    '母の「私も好き」、と父の「同じだ」。私もちょっとうれしい。',
    _NOTE.replace('父の', '誰かの'), _NOTE.replace('一粒', '指示'), _NOTE.replace('一粒', 'Emlis'),
    _NOTE.replace('少し', 'とても'), _NOTE.replace('一緒で', '一緒だったら'),
    _NOTE.replace('少しうれしかった', '少しうれしかったわけではない'),
    _NOTE.replace('「', ''), _NOTE.replace('」', ''), _NOTE + '本当は勘違いだった。',
])
def test_ambiguous_or_untrusted(memo):
    assert not guide(*context(memo, _EVENT))


@pytest.mark.parametrize('options', [dict(strength='strong'), dict(strength='medium'), dict(same_day=True)])
def test_only_weak_and_separate_days(options):
    assert not guide(*context(_NOTE, _EVENT, **options))


@pytest.mark.parametrize('key', ['current_answers', 'interpretation_corrections', 'watashi_map_reception', 'kokoro_comparison'])
def test_does_not_displace_other_sources(key):
    source, request = context(_NOTE, _EVENT)
    source[key] = [{}]
    assert not guide(source, replace(request, material_json=json.dumps(source)))


@pytest.mark.parametrize('field', ['memo', 'is_secret'])
@pytest.mark.parametrize('past', [True, False])
def test_recheck_original_and_privacy(field, past):
    source, request = context(_NOTE, _EVENT)
    row = source['past_user_records'][0]['original'] if past else source['current']
    row[field] = True if field == 'is_secret' else row[field] + '。'
    assert not guide(source, replace(request, material_json=json.dumps(source)))


def test_specific_shared_detail_needs_both_object_and_prior_detail():
    def read(previous, action):
        return guide(*context(_LATER, '猫の消しゴムはんこを押した。', previous=previous, action=action))
    event = '猫の消しゴムはんこを彫った。'
    previous = '右のひげ、一本だけくるん。'
    assert '気に入っていた部分' in read(previous, event)
    assert '気に入っていた部分' not in read(previous, '庭の花を描いた。')
    assert '気に入っていた部分' not in read('よくできた。', event)


def test_first_time_in_thought_requires_evidence_of_same_activity():
    def read(memo, action='トランプを片手で配った。'):
        return guide(*context(memo, 'トランプの練習をした。', 'strong', previous='十枚続いた。', action=action))
    memo = '初めて最後まで配れた！うれしい。'
    assert '初めて' in read(memo)
    assert not read('弟が' + memo)
    assert not read(memo, '今日は練習した。')
    assert not read('初めて最後まで配れたのに、うれしくない。')
    assert not read('初めて最後までできたらうれしい。')


def test_no_verdict_on_an_open_choice():
    memo = '黒い台紙のアルバムにしてよかったかな。'
    event = '切手を貼った。'
    assert '迷い' in guide(*context(memo, event))
    assert not guide(*context('妹が' + memo, event))
    assert not guide(*context(memo, event, single=True))


def test_attributed_speech_not_reported_or_conjectural():
    memo = '姉が「波の音がいいね」って。私も好き。ちょっとうれしい。'
    assert guide(*context(memo, _EVENT))
    assert not guide(*context(memo.replace('って。', 'って言ったら。'), _EVENT))
    assert not guide(*context(memo.replace('って。', '、と書きそう。'), _EVENT))


def test_recent_is_only_repaired_for_a_distinct_day_and_a_unique_past_detail():
    from cocolon_meaning_experience_engine.joy_context import receive
    memo = '本当にうれしい！'
    event = '二重跳びが初めて十回続いた。'
    text = 'さっきまで二回続いたことに喜びを感じていたのが、今回は十回も続いたのですね。'
    args = dict(previous='二回続いた。', action='公園で縄跳びの練習をした。')
    assert receive(text, *context(memo, event, 'strong', **args)) == text.replace('さっきまで', '以前は')
    assert not receive(text, *context(memo, event, 'strong', same_day=True, **args))
    assert not receive(text, *context(memo, event, 'strong', single=True))
    assert not receive(text, *context(memo, event + '二回続いた。', 'strong', **args))
    assert not receive(text, *context('さっきまで練習。' + memo, event, 'strong', **args))


def test_name_requires_same_companion_in_the_event():
    memo = '帰りにユリが「鳥がいいね」って。私もそこ。地味にうれしかったな。'
    assert guide(*context(memo, 'ユリと展示を見た。'))
    assert not guide(*context(memo, 'キリと展示を見た。'))
    assert not guide(*context(memo, 'ユリという花を見た。'))
    assert not guide(*context(memo.replace('って。', 'って言ったそうだ。'), 'ユリと展示を見た。'))


@pytest.mark.parametrize('total,part', [('８', '２'), ('10', '3')])
def test_confirm_subset_in_both_fields(total, part):
    memo = f'初めてできた！{total}個のうち{part}個だけ。やった！'
    event = f'紙を{total}個折った。完成した{part}個を飾った。'
    assert 'いくつ' in guide(*context(memo, event, 'strong'))
    assert not guide(*context(memo, event.replace(part, '4'), 'strong'))
    assert not guide(*context(memo, event, 'strong', single=True))
    assert not guide(*context(memo.replace('個だけ', '枚だけ'), event, 'strong'))
    assert not guide(*context('弟が' + memo, event, 'strong'))
    assert not guide(*context(memo.replace(total, part), event.replace(total, part), 'strong'))
