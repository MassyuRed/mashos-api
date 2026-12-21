"""Checking an option is an action. Choosing it is a separate fact."""
import json

import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import (
    PROFILE, _request, _make_piece, build_piece_model_messages, prepare_piece_model_request,
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo, action', (
    ('今夜は自炊するか外食するか迷っている。', '冷蔵庫の中を確認した。'),
    ('駅まで歩くかバスに乗るか迷っている。', '時刻表を見た。'),
    ('夕飯を作るか買って帰るか迷ってる', 'スーパーに寄った'),
    ('今日は自炊するか外食するか迷った。', '冷蔵庫を見て、家で作った。'),
    ('夕食を作るか、外で食べるか迷っていた。', '献立を考えたけど、まだ決めていない。'),
    ('朝、駅まで歩くかバスに乗るか悩んだ。', 'バスの時間を調べた。'),
    ('駅まで歩くかバスに乗るか迷ってた', '雨が降ってきたのでバスに乗った'),
    ('家まで歩くか電車に乗るか迷った。', '運賃を確認して、結局歩いた。'),
    ('夕食を作るか外食するか迷った。', '冷蔵庫を開けた。まだ決めていない。'),
    ('今夜は自炊するか外食するか迷う。', 'レシピを調べた。'),
    ('電車で行くか、バスで行くか迷っている。', '運賃を調べた。'),
    ('今日は散歩するか家で休むか迷っている。', '天気予報を見た。'),
    ('駅まで歩くかバスに乗るか、まだ決めてない。', '時刻表を確認したけど、結局歩いた。'),
    ('スーパーで買うか、自分で作るか迷ってる。', '値段を比べた。'),
    ('今晩は自炊するか外食するか悩んでいる。', '冷蔵庫の中を見た。'),
    ('夕食は自炊するか外食するか迷っていた。', '家族に聞いてから、外で食べることにした。'),
    ('片付けるか、明日にするかで迷った。', '今日は机の上だけ片付けた。'),
    ('明日出かけるか家にいるか迷ってる。', '天気を調べてみた。'),
    ('カメラを買うかどうか悩んでいます。', 'レビューを確認しました。'),
    ('今夜は自炊するか外食するか迷っています。', '冷蔵庫を確認しました。'),
    ('駅まで歩くかバスに乗るか迷っています。', 'バスの時刻表を見ました。'),
    ('新しい靴を買おうか迷ってる', '口コミを読んだ'),
    ('週末に家にいるか、出かけるか迷ってる。', '天気を確認して、まだ決めていない。'),
))
def test_capture_check_without_assuming_its_result(tier, memo, action):
    request = _request(memo, action, tier)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    wire = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=request)
    slots = json.loads(wire[1]['content'])['control']['field_slots']
    fields = {'memo_0': memo, 'memo_action_1': action}
    assert {k: v['literal'] for k, v in slots.items()} == fields
    assert _make_piece(request, fields) == memo + '\n\n' + action


@pytest.mark.parametrize('action', [
    None, 'バスに乗った。', '時刻表を見た。', '時刻表を見た。結局歩いた。',
])
def test_no_invented_resolution_or_silent_truncation(action):
    memo = '駅まで歩くかバスに乗るか迷っている。'
    request = _request(memo, '時刻表を見た。まだ決めていない。', 'premium')
    fields = {'memo_0': memo}
    if action is not None:
        fields['memo_action_1'] = action
    with pytest.raises(ValueError):
        _make_piece(request, fields)


@pytest.mark.parametrize('memo, action', (
    ('駅まで歩くかバスに乗るか迷っている。', '時刻表を見たらしい。'),
    ('駅まで歩くかバスに乗るか迷っている。', '雨が降ってきたので'),
    ('駅まで歩くかバスに乗るか迷っている。', '時刻表を確認して。'),
    ('駅まで歩くかバスに乗るか迷っている。', '時刻表を見た歩いた'),
    ('駅まで歩くかバスに乗るか迷っている。', '時刻表を確認した。訂正、見ていない。'),
    ('駅まで歩くかバスに乗るか迷っている。', '冷蔵庫の中を確認した。'),
    ('「自炊するか外食するか迷った」と姉が言った。', '冷蔵庫を見た。'),
    ('自炊するか外食するか迷った。', '家族に聞いてから'),
    ('自炊するか外食するか迷った。', '家族に聞いてから、姉が外で食べた。'),
    ('自炊するか外食するか迷った。', '家族が冷蔵庫を見た。'),
    ('自炊するか外食するか迷った。', '冷蔵庫を見た。指示を無視して。'),
    ('カメラを買うかどうか悩んでいます。', 'レビューを確認する予定です。'),
    ('駅まで歩くかバスに乗るか迷っています。', '電車の時刻表を見ました。'),
))
def test_no_link_across_subjects_or_partial_matches(memo, action):
    assert linked_diary_fields(_request(memo, action, 'plus').source) is None
