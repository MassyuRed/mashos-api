"""Separate an incoming offer from its reception and any future action."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_offer import receive
from test_emlis_diary_dialogue import entry
from test_emlis_diary_scene import emotions


EVENT = '「来週も港へ行く？」と誘われた。'
DRAFT = '「来週も港へ行く？」と誘われて、一緒に出かけたんですね。'
WISH = '毎回参加するつもりはない。来週は庭の手入れをしたい。'


@pytest.mark.parametrize('memo,moods,parts', [
    (WISH, ('平穏',), ('毎回参加するつもりはない', '庭の手入れをしたい')),
    ('もう「来週も」なんだね。次は私から連絡しようかな。', ('喜び',), ('来週も', '私から連絡しようかな')),
    ('誘われたのが嬉しいけれど、来週は家でのんびりしたい。断るのが苦手。', ('喜び', '不安'),
     ('誘われたのが嬉しい', 'のんびりしたい', 'お返事')),
    ('また渋滞に巻き込まれるかと考えると気が重い。行くなら早朝にしよう。', ('不安',),
     ('渋滞に巻き込まれるか', '気が重い', '行くなら早朝にしよう')),
    ('お祭りかと期待した。夜、荷物の運搬だと知ってがっかりした。', ('喜び', '悲しみ'),
     ('お祭りか', '期待', '荷物の運搬')),
    ('行きたい！朝から釣りをしたいな。', ('喜び',), ('行きたい', '釣りをしたいな')),
    ('聞いてくれて助かった。新しい地図を買ったから、明日道順を調べよう。', ('平穏',),
     ('助かった', '地図を買って', '明日道順を調べよう')),
    ('ずっと待っていたのに忘れていたのかな。私から誘えばよかった。', ('悲しみ',),
     ('ずっと待っていた', '忘れていたのかな', '私から誘えばよかった')),
])
def test_grounds_both_parts_without_confirmation(memo, moods, parts):
    result = receive(emotions(entry(memo, EVENT), *moods), DRAFT)
    assert result and all(word in result for word in parts)
    assert not any(word in result for word in ('？', '?', '一緒に出かけた', '約束', '決めた', '断った'))


def test_distinguishes_a_pending_check_from_an_extra_prompt():
    request = entry('船が動くか、先に調べてから返答しよう。', '「明日、海峡を渡れる？」と聞かれた。', '不安')
    report = '「海峡を渡れる？」と聞かれて「船が動くかな？」と心配されたんですね。'
    result = receive(request, report)
    assert result and '船が動くか' in result and '調べてから' in result
    assert '？' not in result and '返答した' not in result
    assert not receive(request, report.replace('船', '駅'))
    assert not receive(request, report.replace('と心配されたんですね。', 'と尋ねました。'))
    assert not receive(request, report + 'どうでしょうか。')


@pytest.mark.parametrize('suffix', [
    'ほかには？', 'どんなお気持ちでしたか。', 'どうでしょうか', '聞かせてください。',
    '「出かけますか？」と聞きました。', '「来週も港へ行く？」と聞きました。', '「',
])
def test_refuses_added_prompts(suffix):
    assert not receive(entry(WISH, EVENT, '平穏'), DRAFT + suffix)


@pytest.mark.parametrize('memo', [
    '姉は' + WISH, 'と母が言っていた。' + WISH, '伝聞だけど' + WISH,
    '仮に' + WISH, '事故で' + WISH, WISH + 'でもやっぱり違う。', WISH + '訂正。',
    WISH + 'この後は何を言えばいい？', '「行くつもりはない」と言った。来週は帰りたい。',
    '毎日行くつもりはない。話は変わるけど、絵を描きたい。',
    '毎日行くつもりはない。来週は友達が参加したい。',
])
def test_rejects_uncertain_ownership_or_unrelated_content(memo):
    assert receive(entry(memo, EVENT, '平穏'), DRAFT) is None


def test_direction_and_bound_material():
    request = entry(WISH, EVENT, '平穏')
    assert receive(request, DRAFT)
    assert not receive(entry(WISH, EVENT.replace('誘われた', '誘った'), '平穏'), DRAFT)
    assert not receive(request, DRAFT.replace('港', '駅'))
    assert not receive(request, DRAFT.replace('行く', '行かない'))
    assert not receive(request, DRAFT.replace('と誘われて', ''))
    assert not receive(replace(request, eius_reread=True), DRAFT)
    source = json.loads(request.material_json)
    for key in ('current_answers', 'prior_answers', 'interpretation_corrections', 'past_user_records'):
        assert not receive(replace(request, material_json=json.dumps({**source, key: [{}]})), DRAFT)
    source['current']['memo_action'] = '別の記録'
    assert not receive(replace(request, material_json=json.dumps(source)), DRAFT)
