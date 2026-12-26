"""A duration, distance or sequence must remain part of the same recorded event."""
import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _request
from test_piece_model_long_memo import _finish_saved_request, saved_piece_db, saved_piece_visual_db  # noqa: F401


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action', [
    ('友達に相談したいんですが、まだ切り出せません。', '話したいことをメモした。'),
    ('同僚の力になりたいけれど、声をかけられないんです。', '作業の様子を見た。'),
    ('気力が十分に残っていたので、', '近所を散歩した。'),
    ('昨日は時間の余裕があったので、', '晩ごはんを自分で作った。'),
    ('夕飯は自分で作るか外で食べるか、まだ決められない。', '冷蔵庫の中を確認した。まだ決めていない。'),
    ('新しいカメラを買うかどうか少し迷っています。', '値段を調べたけど、まだ決めていない。'),
    ('会社まで歩こうか、電車で行こうか悩んでいます。', '電車の時刻表を確認しました。'),
    ('気分転換したくて', '近所を約20分歩いた。'),
    ('時間が取れた。', '本を 15 ページだけ読んだ。'),
    ('体を動かしたくて', '公園を30分くらい散歩した。'),
    ('達成感があった。', '5キロ走った。'),
    ('気分転換したい。', '帰りに2駅分歩いた。'),
    ('やっと一息つけた。', 'ベンチに座って10分休んだ。'),
    ('なんだか疲れた。', 'お風呂に入って早めに寝た。'),
])
def test_measured_diary_and_consecutive_actions(saved_piece_visual_db, monkeypatch, tier, memo, action):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    expected = memo + ('' if memo.endswith(('て','、')) else '\n\n') + action
    assert len(seen) == 1
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == expected
    assert result['detail']['visual_recipe']['aspect_ratio'] == '9:16'
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('action', [
    '母が電車の時刻表を確認した。', '冷蔵庫の中を確認するつもりだった。',
    '約5分後に歩いた。', '本を約5キロ読んだ。', '家で2駅分休んだ。', '約20分しか歩いた。',
    '妹が公園を約20分散歩した。', '父は5キロ走った。', '5キロ走るつもりだった。',
    'お風呂に入って早めに寝たそうだ。', '公園を30分歩いた。訂正、歩いていない。',
])
def test_do_not_infer_amount_or_actor(action):
    assert linked_diary_fields(_request('疲れた。', action, 'free').source) is None


@pytest.mark.parametrize('memo,action', [
    ('友達が相談したいんですが、まだ切り出せません。', '話したいことをメモした。'),
    ('同僚の力になりたいけれど、声をかけられないんです。', '先生が作業の様子を見た。'),
    ('友達に相談したいんですが、まだ切り出せません。', '話したいことをメモしたそうだ。'),
    ('同僚の力になりたいけれど、声をかけられないんです。', '作業の様子を見ていない。'),
])
def test_recipient_cannot_supply_the_writers_own_action(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None
