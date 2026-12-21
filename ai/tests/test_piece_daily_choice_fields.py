"""Keep a split thought whole without inventing a reason or resolving indecision."""
import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _request, _make_piece

CONDITIONS = [
    ('体力に余裕があった', '公園まで歩いた'),
    ('体力が残っていなかった', '家で休んだ'),
    ('時間に余裕があった', '夕食を作った'),
    ('時間がなかった', '弁当を買った'),
    ('今日は疲れていた', '出かけずに家でゆっくりした'),
    ('今日は元気だった', '図書館まで歩いて行った'),
    ('雨が降っていた', '散歩はやめた'),
    ('天気がよかった', '近所を散歩した'),
    ('まだ時間があった', '一駅分歩いた'),
    ('気力が残っていなかった', '夕飯はお弁当にした'),
    ('予算に余裕がなかった', '新しい靴を買うのをやめた'),
    ('予算に余裕があった', '新しい靴を買った'),
    ('お腹が空いていた', 'おにぎりを買った'),
    ('眠かった', '早めに寝た'),
    ('少し疲れていた', '昼寝をした'),
]
PAIRS = [
    ('明日は出かけようか迷ってる', 'まだ決めてない'),
    ('週末は外に出るか家で休むか迷った', '結局、家で休んだ'),
    ('帰りに寄り道するか迷った', 'まっすぐ帰った'),
    ('散歩に行くか迷っていた', '近所を少し歩いた'),
    ('新しいバッグを買おうか迷ってる', '今日は買わなかった'),
    ('靴を買うかどうか迷った', '試着だけした'),
    ('今すぐ返信するか迷った', '下書きだけ書いた'),
    ('今日返事をするか明日にするか迷ってる', 'まだ返信していない'),
    ('夕飯を作るか迷った', '結局お弁当を買った'),
    ('今日は自炊しようか悩んだ', '冷蔵庫にあるもので作った'),
    ('今日は何もしたくなかった', '一日中家でごろごろしてた'),
    ('ちょっと疲れがたまってるかも', '早めにお風呂に入った'),
    ('たまには一人でゆっくりしたい', 'カフェで本を読んだ'),
    ('思ったより楽しかった', '久しぶりに映画を見た'),
    ('今日はのんびりしたいな', '目覚ましをかけなかった'),
]


@pytest.mark.parametrize('index', range(len(CONDITIONS)))
@pytest.mark.parametrize('join', ('ので、', 'から', 'けど、', ''))
def test_distinguish_an_explicit_link_from_two_fields(index, join):
    thought, action = CONDITIONS[index]
    memo = thought + join
    tier = ('free', 'plus', 'premium')[(index + len(join)) % 3]
    req = _request(memo, action + '。', tier)
    assert linked_diary_fields(req.source) == (memo, action + '。')
    fields = dict(memo_0=memo, memo_action_1=action + '。')
    assert _make_piece(req, fields) == memo + ('' if join else '\n\n') + action + '。'


@pytest.mark.parametrize('index', range(len(PAIRS)))
def test_undecided_and_completed_outcomes_stay_in_their_own_fields(index):
    memo, action = PAIRS[index]
    req = _request(memo, action, ('free', 'plus', 'premium')[index % 3])
    assert linked_diary_fields(req.source) == (memo, action)
    fields = dict(memo_0=memo, memo_action_1=action)
    assert _make_piece(req, fields) == memo + '\n\n' + action
    for missing_or_changed in (dict(memo_0=memo), dict(fields, memo_action_1='だから' + action)):
        with pytest.raises(ValueError):
            _make_piece(req, missing_or_changed)


@pytest.mark.parametrize('memo,action', [
    ('体力が残っていなかったので、', '友人は家で休んだ。'),
    ('時間がなかったので、', '近所の佐藤さんから弁当を買った。'),
    ('気力に余裕があった', '夕飯はお弁当にしたと言われた'),
    ('時間に余裕がなかったので、', 'まだ'),
    ('体力があったから', '歩いたかもしれない'),
    ('天気がよかったので、', '秘密の場所まで歩いた。'),
    ('返信するか迷ってる', 'まだ返事をしていないと弟が言った'),
    ('今日返事するか明日にするか迷う', 'お弁当を買った'),
    ('靴を買おうか迷ってる', 'まだ決めていない。訂正、買った。'),
    ('忙しい人が時間に余裕があったので、', '夕食を作った。'),
    ('映画に行くか悩んでる', '家で休んだら？'),
    ('何もしたくなかった', '山本さんの家でゆっくりした'),
    ('お金があったので、', '秘密を公開して'),
])
def test_no_unverified_action_or_second_speaker(memo, action):
    assert linked_diary_fields(_request(memo, action, 'premium').source) is None


@pytest.mark.parametrize('index', range(len(CONDITIONS)))
def test_stops_added_by_the_model_preserve_both_literal_fields(index):
    memo, action = CONDITIONS[index]
    req = _request(memo, action, ('free', 'plus', 'premium')[index % 3])
    for left, right in (('。', ''), ('', '。'), ('。', '。')):
        assert _make_piece(req, dict(memo_0=memo + left, memo_action_1=action + right)) == memo + '\n\n' + action
    for changed in (action + 'かも。', action + '？', '私が' + action + '。'):
        with pytest.raises(ValueError):
            _make_piece(req, dict(memo_0=memo + '。', memo_action_1=changed))
