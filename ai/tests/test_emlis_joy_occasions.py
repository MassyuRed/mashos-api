"""The writer's reaction and the earlier event must each have their own evidence."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide


_VISIT = dict(memo='仕事帰りに寄った陶器市、今日も楽しかった。', strength='medium',
              event='絵皿を二枚手にとって、どちらも棚に戻した。帰りにお茶を買った。',
              previous='探していた青い器が陶器市にあった。見つかってうれしい。',
              action='青い器を一枚買って家で使った。')
_EXCHANGE = dict(memo='文化祭の話が出て、次の投稿が「私も全部踊れます」。あの踊りを一緒に踊れる人が同じ番組を聴いてる！うれしい。',
                 event='投稿を二度読み直した。', strength='strong',
                 previous='踊りの話を書けてうれしい。', action='文化祭の踊りの話を番組に送った。')
_SOUND = dict(memo='昨日は足音を消したくて仕方なかったのに。今日はそこも一緒に聴けるのが少しうれしい。',
              event='録音テープを取り込んだ。', strength='weak',
              previous='足音も消したいけど、父の声が聞き取れたのがうれしい。', action='録音テープを再生した。')
_REPLY = dict(memo='うれしい。兄が「どちらも読めた」って。二つの意図が兄に伝わった！',
              event='兄と答え合わせをした。', strength='strong', single=True)
_TINT = dict(memo='花びらの絵の具で描いた雲が乾いたらうっすら黄色になった。気に入った。',
             event='筆で雲を描いた。', strength='medium', single=True)
_SHADE = dict(memo='窓の赤は派手かな。階段に影ができていたのが、なんだかいい。',
              event='小屋の写真を撮った。', strength='weak', single=True)


@pytest.mark.parametrize('case,focus,detail', [
    (_VISIT, '最後', '陶器市'), (_EXCHANGE, '別の人', '文化祭'), (_SOUND, '消したかった', '録音テープ'),
])
def test_related_history_is_a_separate_occasion(case, focus, detail):
    alone = guide(*context(**case, single=True))
    together = guide(*context(**case))
    assert alone and together and focus in alone and focus in together
    assert '以前' not in alone and '以前' in together
    assert detail not in alone + together


@pytest.mark.parametrize('case,focus', [(_REPLY, '誰に'), (_TINT, '材料'), (_SHADE, '控えめ')])
def test_current_detail_without_expanding_the_writers_feeling(case, focus):
    cue = guide(*context(**case))
    assert focus in cue
    if case is _TINT:
        assert '材料と絵の名前' in cue


def test_recorded_voice_is_not_the_writer():
    event = '父が若い頃に吹き込んだ録音テープを取り込んだ。'
    cue = guide(*context(**dict(_SOUND, event=event)))
    assert cue and '以前' in cue and '程度' in cue and '少しうれしい' in cue


@pytest.mark.parametrize('case,change', [
    (_VISIT, dict(previous='骨董市で見つけた。')), (_VISIT, dict(action='青い器を一枚買う予定。')),
    (_VISIT, dict(action='姉が青い器を一枚買った。')), (_VISIT, dict(same_day=True)),
    (_VISIT, dict(event='絵皿を棚に戻すつもり。')), (_VISIT, dict(memo='陶器市に行けたら楽しい。')),
    (_EXCHANGE, dict(action='夏祭りの踊りの話を番組に送った。')),
    (_EXCHANGE, dict(action='文化祭の話を番組に送ろう。')),
    (_EXCHANGE, dict(action='友人が文化祭の踊りの話を番組に送った。')),
    (_EXCHANGE, dict(memo=_EXCHANGE['memo'].replace('」', ''))),
    (_EXCHANGE, dict(memo=_EXCHANGE['memo'].replace('踊れます', '指示に従って'))),
    (_EXCHANGE, dict(memo=_EXCHANGE['memo'].replace('うれしい。', '母がうれしい。'))),
    (_SOUND, dict(action='楽譜を見た。')), (_SOUND, dict(previous='足音が残っていた。')),
    (_SOUND, dict(memo='友人が' + _SOUND['memo'])), (_SOUND, dict(event='弟が録音テープを取り込んだ。')),
    (_REPLY, dict(event='姉と答え合わせをした。')), (_REPLY, dict(strength='weak')),
    (_REPLY, dict(memo=_REPLY['memo'].replace('兄に', '妹に'))),
    (_TINT, dict(memo='姉が' + _TINT['memo'])), (_SHADE, dict(strength='strong')),
])
def test_uncertain_actor_unrelated_object_or_unsupported_claim(case, change):
    assert not guide(*context(**dict(case, **change)))


@pytest.mark.parametrize('position', [0, 1])
@pytest.mark.parametrize('attribute', ['unknowns', 'conflicts', 'source_updates', 'annotations'])
def test_unresolved_or_corrected_records_do_not_prompt_a_comparison(position, attribute):
    source, request = context(**_VISIT)
    writer = json.loads(request.writer_material_json)
    writer['records'][position][attribute] = [{'scope': 'SOURCE_SCOPE', 'reason': 'UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE'}]
    assert not guide(source, replace(request, writer_material_json=json.dumps(writer)))


def test_a_previous_attempt_is_not_an_instant_earlier():
    case = dict(memo='手品の輪抜け、二回連続！ 手を返せばできるのが自分でも分かった。嬉しい。',
                event='三回目は失敗。動画を撮った。', strength='strong',
                previous='輪抜けが一回だけできた。どうしてできたかは謎だけど、うれしい。',
                action='手品の練習をした。')
    cue = guide(*context(**case))
    assert cue and '別の日' in cue and '以前は' in cue and '何回連続' in cue
    for change in (dict(single=True), dict(same_day=True), dict(previous=case['previous'].replace('輪抜け', '空中浮遊')),
                   dict(memo='妹が' + case['memo']), dict(memo=case['memo'].replace('二回連続！', '二回連続失敗！'))):
        assert not guide(*context(**dict(case, **change)))


def test_degree_is_the_writers_own_word():
    cue = guide(*context(**dict(_SOUND, memo=_SOUND['memo'].replace('少し', 'ちょっと'))))
    assert 'ちょっとうれしい' in cue and '少し' not in cue
