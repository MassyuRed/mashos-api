"""Keep changes of transport and cancellations tied to the original journey."""
import pytest
import test_emlis_two_preparations as questions
import test_piece_model_long_memo as saved
from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request

consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('自転車で行くつもりだったけど、', '雨が降ってきたので、バスで行った。'),
    ('今日は電車で帰る予定だったけど、', '電車が止まっていたので、タクシーで帰った。'),
    ('駅まで歩くつもりだったけど、', '荷物が重かったので、バスで駅まで行った。'),
    ('バスで行く予定だったのに、', '乗り遅れたので、歩いて行った。'),
    ('会社まで自転車で行くつもりでしたが、', '雨が降っていたので、電車で会社まで行きました。'),
    ('歩いて帰りたかったけど、', '暗くなったので、地下鉄で帰った。'),
    ('バスで図書館に行く予定だったけど、', '雪が降ってきたので、図書館には行かなかった。'),
    ('電車で行くつもりだったけど、', '運休だったので、行けなかった。'),
    ('駅までバスで行く予定でしたが、', '渋滞していたので、駅まで歩きました。'),
    ('今朝は自転車で学校に行くつもりだったけれど、', 'パンクしていたから、学校まで歩いて行った。'),
    ('バスで帰るつもりだったのに、', '最終バスに乗り遅れたので、歩いて帰った。'),
    ('タクシーで帰りたかったけど、', 'つかまらなかったので、電車で帰りました。'),
    ('車で買い物に行こうと思っていたけど、', '道が混んでいたので、自転車で買い物に行った。'),
    ('昨日はバスで帰るつもりでしたが、', '終バスを逃したので、家まで歩きました。'),
    ('今日も自転車で行こうと思っていたけど、', 'パンクしていたので、歩いて行った。'),
    ('電車で帰る予定だったけど、', '運休だったので、帰れなかった。'),
    ('会社まで自転車で行く予定でしたが、', '雪が降っていたので、会社には行きませんでした。'),
    ('駅まで歩こうと思っていたけど、', '荷物が多かったので、駅までタクシーで行った。'),
    ('電車で帰ろうと思っていたけど、', '電車が遅れていたので、バスで帰った。'),
])
def test_changed_trip_keeps_both_fields(saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = saved._finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', memo), ('memo_action', action)]
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == [memo + action]
    assert detail['piece_text'] == result['preview']['piece_text'] == memo + action
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action', [
    ('バスで行くつもりだったけど、', '電車が止まっていたので、徒歩で行った。'),
    ('バスで行くつもりだったけど、', '雨が降っていたので、歩いて帰った。'),
    ('バスで行く予定だったけど、', '暗くなったので、姉がタクシーで行った。'),
    ('駅まで歩くつもりだったけど、', '荷物が重かったので、空港までバスで行った。'),
    ('駅まで歩くつもりだったけど、', '荷物が重かったので、バスに乗り換えた。'),
    ('駅までバスで行くつもりだったけど、', '乗り遅れたので、歩いて行った。'),
    ('自転車で行きたかったけど、', '雨が降ってきたので、バスで行くつもりだった。'),
    ('自転車で行きたかったけど、', '雨が降ってきたので、バスで行ったらしい。'),
    ('歩いて帰る予定だったけど、', '雨が降っていたので、徒歩で帰った。'),
    ('弟は歩いて帰るつもりだったけど、', '暗くなったので、バスで帰った。'),
    ('電車で図書館に行くつもりだったけど、', '運休だったので、公園には行かなかった。'),
    ('電車で図書館に行くつもりだったけど、', '雨が降っていたので、図書館には帰らなかった。'),
    ('電車で行くつもりだったけど、', '運休だったので、行かなかった。住所を送った。'),
    ('駅まで電車で会社に行くつもりだったけど、', '運休だったので、会社まで歩いた。'),
    ('バスで帰るつもりだったけど、', '運休だったので、電車で帰ったと聞いた。'),
    ('バスで帰るつもりだったけど、', '運休だったので、電車で帰るかもしれない。'),
    ('バスで帰るつもりだったけど、', 'つかまらなかったので、電車で帰った。'),
    ('電車で帰るつもりだったけど、', '終バスを逃したので、徒歩で帰った。'),
    ('タクシーで行く予定だったのに、', '乗り遅れたので、徒歩で行った。'),
    ('徒歩で行く予定だったのに、', 'パンクしていたので、電車で行った。'),
    ('電車で行くつもりだった。', '運休だったので、バスで行った。'),
    ('電車で行くつもりだったけど、', '『運休だったので、バスで行った。』'),
])
def test_reject_unmatched_trip(memo, action):
    assert not linked_diary_fields(_request(memo, action, 'free').source)


@pytest.mark.parametrize('memo,action,substitute', [
    ('自転車で行くつもりだったけど、', '雨が降ってきたので、バスで行った。', '雨が降ってきたので、電車で行った。'),
    ('駅まで歩くつもりだったけど、', '荷物が重かったので、バスで駅まで行った。', '荷物が重かったので、バスで会社まで行った。'),
    ('バスで図書館に行く予定だったけど、', '雪が降ってきたので、図書館には行かなかった。', '雪が降ってきたので、図書館には行けなかった。'),
    ('電車で行くつもりだったけど、', '運休だったので、行けなかった。', '運休だったので、行かなかった。'),
])
def test_model_cannot_change_the_journey(memo, action, substitute):
    request = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=substitute))
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))
