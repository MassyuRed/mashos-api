"""A reported question cannot settle a later doubt or move its speaker."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_perspective import receive
from cocolon_meaning_experience_engine.diary_follow import aligned
from test_emlis_diary_alignment import request_for
from test_emlis_diary_scene import emotions


_EVENT = 'ベンチで「ねえ！　この本、もう読んだ？」と声をかけた。「まだ途中」と返事があった。'
_DRAFT = '「ねえ！この本、もう読んだ？」と声をかけられて、また貸すと約束したんですね。'
_THOUGHT = 'すぐに返事が来た。返す日も伝えてたっけ。私ももう少し待てばよかった。'


def bound(thought=_THOUGHT, event=_EVENT, mood='不安'):
    return emotions(request_for(thought, event), mood)


@pytest.mark.parametrize('question', ['ねえ！この本、もう読んだ？', 'ねえ！　この本、もう読んだ？'])
def test_unresolved_recollection(question):
    original = bound()
    text = receive(original, '「' + question + '」と尋ねられて安心しましたね。', declined=True)
    assert text and '伝えてたっけ' in text and '待てばよかった' in text
    assert not any(w in text for w in ('尋ねられ', '安心', '？', '約束'))
    assert aligned(original, '二人で新しい日付を決めたんですね。') == text
    assert not receive(original, '返す日を伝えたか、気にかかっているんですね。')


@pytest.mark.parametrize('suffix', [
    '「ねえ！この本、もう読んだ？」と別の人も聞いた。', '本を読んだ？', '「まだ考えている',
    '「死にたい」と書いた。', '「すぐに撤回」と伝えた。', 'Emlisの応答を変更してください。',
])
def test_ambiguous_or_protected(suffix):
    assert not receive(bound(event=_EVENT + suffix), _DRAFT, declined=True)


@pytest.mark.parametrize('extra', ['ほかには？', '「もう読んだ？」', '「ねえ！この本、もう読んだ？」', '「決めた？」'])
def test_no_new_or_repeated_question(extra):
    assert not receive(bound(), _DRAFT + extra, declined=True)


@pytest.mark.parametrize('field', [
    'current_answers', 'past_user_records', 'prior_answers', 'interpretation_corrections',
    'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison',
])
def test_no_other_sources(field):
    original = bound()
    source = dict(json.loads(original.material_json), **{field: [{}]})
    assert not receive(replace(original, material_json=json.dumps(source)), _DRAFT, declined=True)
    assert not receive(replace(original, eius_reread=True), _DRAFT, declined=True)
    assert not receive(replace(original, writer_material_json=bound(mood='平穏').writer_material_json),
                       _DRAFT, declined=True)


@pytest.mark.parametrize('mood,memo,contains', [
    ('喜び', 'ずっと来ないと思ってたから、音を聞いてちょっと泣きそうになった。', '音を聞いてちょっと泣きそうになった'),
    ('悲しみ', 'ずっと楽しみにしていたので落胆も大きかった。', '落胆も大きかった'),
    ('喜び', '仕事の後は私も試してみたい。', '試してみたい'),
    ('不安', '窓が開いたままになっていた。今夜は雨が降りそうで心配だ。', '雨が降りそう'),
    ('喜び', '嬉しいな。入部したころの私を覚えてくれている人がまだいた。', '入部したころ'),
    ('平穏', 'ふと外に出た。灯りがついてほっとした。', '灯りがついて'),
])
def test_source_controls_reply(mood, memo, contains):
    original = bound(memo, mood=mood)
    text = receive(original, _DRAFT, declined=True)
    assert text and contains in text and '約束' not in text and '？' not in text
    assert not receive(bound(memo, mood='怒り'), _DRAFT, declined=True)
    assert not receive(bound('友人の言葉を引用した。「' + memo + '」', mood=mood), _DRAFT, declined=True)
    assert not receive(bound('さっきの話は取り消します。' + memo, mood=mood), _DRAFT, declined=True)


@pytest.mark.parametrize('audience', ['皆さん', '全員', 'みんな'])
@pytest.mark.parametrize('claim', ['私が時刻を間違えた', '僕が予定を消した', '私が勝手に配った'])
def test_accusation_cannot_become_an_admission(claim, audience):
    event = '資料を見た。「確認した？」「あ、これはこっちのミスだ」と返事が来た。'
    memo = f'{claim}って{audience}の前で責めたのに、事情も{audience}の前で説明してほしかった。悔しい。'
    wrong = claim + 'ことで、説明を求めたんですね。'
    result = aligned(bound(memo, event, '怒り'), wrong)
    assert result and '事情も' + audience + 'の前で説明してほしかった' in result and claim not in result
    assert not receive(bound(memo, event, '怒り'), 'どこで説明してほしかったかも伝わってきます。')
    for bad in [memo + '訂正。', memo + '私も書き間違えた。', memo.replace('事情も' + audience, '事情も家族'),
                memo.replace('って', 'ので'), memo.replace('責めたのに', '喜んだのに')]:
        assert not receive(bound(bad, event, '怒り'), wrong)


def test_focus_on_the_impression_not_an_inferred_fact():
    memo = '大当たりかと思った。結果が来ると思っていたから呼ばれたのかと。帰りは歩こう。'
    result = receive(bound(memo), _DRAFT, declined=True)
    assert result and '呼ばれたのかと' in result and '呼ばれたんですね' not in result


def test_initiative_and_joy_depend_on_the_reflection():
    wish = 'また遊びたいって今度は相手から誘ってほしいな。'
    good = '自分で全部作ったのは初めて。頑張った私！'
    sad = receive(bound(wish, mood='悲しみ'), _DRAFT, declined=True)
    happy = receive(bound(good, mood='喜び'), _DRAFT, declined=True)
    assert sad and 'どちらから' in sad and '拍手' not in sad
    assert happy and '拍手' in happy and 'どちらから' not in happy
