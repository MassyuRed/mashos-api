"""Keep explicit changes of venue and partial journeys in the author’s words."""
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
    ('今日は電車で職場に行くつもりだったんだけど、', '運休だったので、バスで職場に行った。'),
    ('家まで歩いて帰るつもりだったのですが、', '雨が降ってきたので、途中からバスで帰った。'),
    ('図書館で本を読む予定だったのですが、', '休館日だったので、家で本を読んだ。'),
    ('今日は公園に行く予定だったんですが、', '風が強かったので、代わりに図書館に行きました。'),
    ('バスで会場に行くつもりだったんだけれど、', '乗り遅れたので、会場には行けなかった。'),
    ('練習室でギターを弾くつもりだったんだけど、', '予約が取れなかったので、ギターを弾かなかった。'),
    ('電車で帰ろうと思っていたのですが、', '混んでいたので、一駅手前で降りて、そこから歩いて帰りました。'),
    ('今朝はカフェでレポートを書く予定だったんですが、', '満席だったので、図書館でレポートを書きました。'),
    ('電車で行くつもりだった。', 'でも、運休だったので、バスで行った。'),
    ('家まで歩いて帰るつもりだった。', 'でも、雨が降ってきたので、途中からバスで帰った。'),
    ('図書館で本を読む予定だった。', 'でも、休館日だったので、家で本を読んだ。'),
    ('今朝はカフェでレポートを書く予定でした。', 'けれども、満席だったので、図書館でレポートを書きました。'),
    ('自転車で図書館に行く予定だったけど、', '図書館が休館日だったので、代わりに自転車で公園に行った。'),
    ('バスでスーパーに行くつもりだったけど、', '閉まっていたので、代わりに歩いてコンビニに行った。'),
    ('今日は公園まで歩く予定だったけど、', '雨が降ってきたので、行き先を図書館に変えた。'),
    ('家まで歩いて帰るつもりだったけど、', '雨が降ってきたので、途中からバスで帰った。'),
    ('会社まで自転車で行く予定でしたが、', 'パンクしたので、途中から会社まで歩きました。'),
    ('電車で帰るつもりだったけど、', '混んでいたので、一駅手前で降りて、そこから歩いて帰った。'),
    ('地下鉄で帰る予定だったけれど、', '天気がよかったので、一駅分だけ歩いて帰りました。'),
    ('今日は駅までバスで行くつもりでしたが、', '道が混んでいたので、途中でバスを降りて、駅まで歩きました。'),
    ('図書館に行く予定だったけど、', '休館日だったので、代わりに近くのカフェに行った。'),
    ('駅まで歩くつもりだったけど、', '荷物が重かったので、途中からタクシーに乗った。'),
    ('電車で帰ろうと思っていたけど、', '電車が止まっていたので、途中からバスで帰った。'),
    ('電車で帰るつもりだったけど、', '運動したかったので、一駅前で降りて家まで歩いた。'),
    ('バスで学校に行くつもりだったのに、', '渋滞していたので、途中で降りて、残りは歩いて行った。'),
    ('バスで公園に行くつもりだったけど、', '雨が降ってきたので、代わりに図書館に行った。'),
])
def test_reroute_keeps_both_fields(saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = saved._finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', memo), ('memo_action', action)]
    detail = result['detail']
    expected = [memo, action] if memo.endswith('。') else [memo + action]
    assert detail['content_payload']['body_blocks'] == expected
    assert detail['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(expected)
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action', [
    ('自転車で図書館に行く予定だったけど、', '公園が休館日だったので、代わりに自転車で公園に行った。'),
    ('自転車で図書館に行く予定だったけど、', '休館日だったので、代わりに図書館に行った。'),
    ('自転車で図書館に行く予定だったけど、', '休館日だったので、公園に行った。'),
    ('自転車で図書館に行く予定だったけど、', '休館日だったので、妹が代わりに公園に行った。'),
    ('自転車で図書館に行く予定だったけど、', '休館日だったので、代わりに公園に行ったらしい。'),
    ('自転車で図書館に行く予定だったけど、', '休館日だったので、代わりに公園に行った。母にも連絡した。'),
    ('自転車で図書館に行く予定だったけど、', '休館日だったので、行き先を公園に変えるつもりだった。'),
    ('自転車で行く予定だったけど、', '図書館が休館日だったので、代わりに自転車で公園に行った。'),
    ('図書館に帰る予定だったけど、', '図書館が休館日だったので、代わりに自転車で公園に行った。'),
    ('今日は公園に行く予定だったんですが、', '風が強かったので、妹が代わりに図書館に行った。'),
    ('家まで歩いて帰るつもりだった。', 'でも、雨が降ってきたので、途中からバスで行った。'),
    ('図書館で本を読む予定だった。', 'しかし、休館日だったので、家で原稿を書いた。'),
    ('電車で行くつもりだった。', 'でも、運休だったので、バスで行ったらしい。'),
    ('今日は公園まで歩く予定でした。', '雨が降ってきたので、行き先を図書館に変えた。'),
    ('家まで歩いて帰るつもりだったけど、', '雨が降ってきたので、途中からバスで行った。'),
    ('家まで歩いて帰るつもりだったけど、', '雨が降ってきたので、途中から歩いて帰った。'),
    ('家まで歩いて帰るつもりだったけど、', '雨が降ってきたので、途中からバスで会社に帰った。'),
    ('家まで歩いて帰るつもりだったけど、', '混んでいたので、一駅手前で降りて、そこから歩いて帰った。'),
    ('家まで歩いて帰るつもりだったけど、', '天気がよかったので、一駅分だけ歩いて帰りました。'),
    ('家まで歩いて帰るつもりだったけど、', '電車が止まっていたので、途中からバスで帰った。'),
    ('会社まで自転車で行く予定でしたが、', 'パンクしたので、途中から駅まで歩きました。'),
    ('電車で帰るつもりだったけど、', '混んでいたので、途中でバスを降りて歩いて帰った。'),
    ('電車で帰るつもりだったけど、', 'パンクしたので、途中からバスで帰った。'),
    ('電車で帰るつもりだったけど、', '雨が降ってきたので、途中から電車に乗った。'),
    ('電車で帰るつもりだったけど、', '雨が降ってきたので、途中から弟がバスで帰った。'),
    ('電車で帰るつもりだったけど、', '混んでいたので、一駅手前で降りて、そこから歩いて帰ったそうだ。'),
    ('姉は電車で帰るつもりだったけど、', '混んでいたので、一駅手前で降りて、そこから歩いて帰った。'),
])
def test_reject_unmatched_reroute(memo, action):
    assert not linked_diary_fields(_request(memo, action, 'free').source)


@pytest.mark.parametrize('memo,action,substitute', [
    ('自転車で図書館に行く予定だったけど、', '図書館が休館日だったので、代わりに自転車で公園に行った。', '図書館が休館日だったので、代わりに自転車で会社に行った。'),
    ('今日は公園まで歩く予定だったけど、', '雨が降ってきたので、行き先を図書館に変えた。', '雨が降ってきたので、行き先を図書館に変えたかった。'),
    ('家まで歩いて帰るつもりだったけど、', '雨が降ってきたので、途中からバスで帰った。', '雨が降ってきたので、バスで帰った。'),
    ('電車で帰るつもりだったけど、', '混んでいたので、一駅手前で降りて、そこから歩いて帰った。', '混んでいたので、二駅手前で降りて、そこから歩いて帰った。'),
    ('駅まで歩くつもりだったけど、', '荷物が重かったので、途中からタクシーに乗った。', '荷物が重かったので、途中からタクシーに乗って駅に着いた。'),
])
def test_model_cannot_change_the_reroute(memo, action, substitute):
    request = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=substitute))
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))
