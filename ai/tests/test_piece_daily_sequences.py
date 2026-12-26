"""Do not drop later actions, invent a cause or change who carried them out."""
import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('朝から雨が降っていたので、', '傘をさして駅まで歩いた。'),
    ('今日は雨が降っていて、', '傘を持って駅まで歩いた。'),
    ('雨が強かったので、', '駅まで歩いて、電車で帰った。'),
    ('荷物が重くて、', '駅までバスで行って、そこから電車で帰った。'),
    ('電車が遅れていたので、', '途中で電車を降りて、家まで歩いた。'),
    ('朝から雪が降っていたので、', 'バスで駅まで行った。'),
    ('バスが遅れていたので、', '駅まで歩いて、電車に乗った。'),
    ('夕方になっても雨がやまなかったので、', '駅までバスで行き、電車に乗った。'),
    ('仕事が長引いたので、', '帰りにコンビニに寄って、お弁当を買った。'),
    ('帰りが遅くなって、', 'スーパーに寄って、お惣菜を買って帰った。'),
    ('仕事が早く終わって、', 'スーパーに寄って、食材を買って帰った。'),
    ('会議が長引いたので、', 'コンビニでおにぎりを買って、家で食べた。'),
    ('少しでも交通費を節約したくて、', '一駅手前で降りて、家まで歩いた。'),
    ('運動不足が気になっていたので、', '一駅前で電車を降りて、歩いて帰った。'),
    ('今日は気分を変えたくて、', '公園を一周して、ベンチで休んだ。'),
    ('今朝は時間がなくて、', '朝食を抜いて家を出た。'),
    ('雨が降っていた。', '傘を持って家を出て、駅まで歩いた。'),
    ('今日は時間に余裕があった。', '駅まで歩いて、電車で帰った。'),
    ('仕事が早く終わった。', '帰りにスーパーに寄って、家で夕食を作った。'),
    ('雨が降ってきたので、', '傘を買って駅まで歩いた。'),
    ('昨夜は疲れていたので、', 'コンビニに寄ってお弁当を買いました。'),
    ('雪が降っていて', '駅までバスで行き、そこから電車に乗りました。'),
    ('今日は時間に余裕があった。', '一駅手前で降りてそこから家まで歩きました。'),
    ('気持ちを落ち着かせたくて、', '深呼吸して、少し休んだ。'),
    ('今日は疲れていて、', '夕飯を作らずに寝た。'),
    ('今日は久しぶりに気分がよくて、', '外に出て、少し散歩した。'),
    ('朝から体調が悪くて、', '早めに仕事を切り上げて帰った。'),
    ('明日のことを考えると不安で、', 'なかなか眠れなかった。'),
    ('今日は緊張していた。', '深呼吸をして、しばらく休みました。'),
    ('緊張して', '深呼吸してちょっと休憩した'),
    ('仕事で疲れて、', '晩ご飯を作らないで、そのまま寝ました。'),
    ('気分転換をしたかったので、', '外に出て公園をゆっくり歩きました。'),
    ('体調が悪かった。', '作業を早めに切り上げて、家に帰りました。'),
    ('学校のことを考えると心配で', 'ほとんど寝つけなかった'),
    ('落ち着きたかった。', '深呼吸して横になった。'),
])
def test_keep_each_step_in_order(tier, memo, action):
    request = _request(memo, action, tier)
    fields = dict(memo_0=memo, memo_action_1=action)
    expected = memo + ('\n\n' if memo.endswith('。') else '') + action
    assert _make_piece(request, fields) == expected
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))
    if '、' in action:
        with pytest.raises(ValueError):
            _make_piece(request, dict(fields, memo_action_1=action.split('、')[-1]))


@pytest.mark.parametrize('memo,action', [
    ('今日は雨が降っていて、', '友達が傘を持って駅まで歩いた。'),
    ('今日は雨が降っていて、', '傘を持って駅まで歩いたのは同僚だった。'),
    ('雨が強かったので、', '駅まで歩いて、弟は電車で帰った。'),
    ('運動不足が気になっていたので、', '一駅前で電車を降りて、歩いて帰る予定だった。'),
    ('雨が強かったので、', '駅まで歩いて、電車で帰ったらしい。'),
    ('荷物が重くて、', '駅までバスで行って、そこから電車で帰った。訂正、違った。'),
    ('会議が長引いたので、', 'コンビニでおにぎりを買って、家で食べたと聞いた。'),
    ('仕事が長引いたので、', '帰りにコンビニに寄って、お弁当を買わなかった。'),
    ('仕事が長引いたので、', '帰りにコンビニに寄って、'),
    ('食費を節約したくて、', '一駅手前で降りて、家まで歩いた。'),
    ('少しでも交通費を節約したくて、', 'スーパーに寄って、お惣菜を買って帰った。'),
    ('同僚は仕事が長引いたので、', '帰りにコンビニに寄って、お弁当を買った。'),
    ('気持ちを落ち着かせたくて、', '深呼吸して、'),
    ('気持ちを落ち着かせたくて、', '母が深呼吸して、少し休んだ。'),
    ('気持ちを落ち着かせたくて、', '深呼吸して、少し休むつもりだった。'),
    ('今日は疲れていて、', '夕飯を作らずに寝たらしい。'),
    ('今日は疲れていて、', '夕飯を作らずに寝た。訂正、友達の話だ。'),
    ('今日は久しぶりに気分がよくて、', '外に出て、妹は少し散歩した。'),
    ('朝から体調が悪くて、', '早めに仕事を切り上げて帰ったと聞いた。'),
    ('明日のことを考えると不安で、', '姉がなかなか眠れなかった。'),
    ('姉は緊張していた。', '深呼吸して少し休んだ。'),
    ('食費を節約したくて、', '深呼吸して、少し休んだ。'),
])
def test_only_recognise_complete_related_actions(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('part', ('頭', 'お腹', '腰', '足'))
def test_early_return_never_exposes_a_specific_symptom(tier, part):
    memo, action = f'朝から{part}が痛くて、', '早めに仕事を切り上げて帰った。'
    request = _request(memo, action, tier)
    assert linked_diary_fields(request.source) is None
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=action))


@pytest.mark.parametrize('memo,action,changed', [
    ('今日は疲れていて、', '夕飯を作らずに寝た。', '夕飯を作って寝た。'),
    ('今日は疲れていて、', '夕飯を作らずに寝た。', '夕飯を食べずに寝た。'),
    ('明日のことを考えると不安で、', 'なかなか眠れなかった。', 'すぐに眠れた。'),
    ('気持ちを落ち着かせたくて、', '深呼吸して、少し休んだ。', '深呼吸して、落ち着いた。'),
    ('今日は緊張していた。', '深呼吸して少し休んだ。', 'だから深呼吸して少し休んだ。'),
])
def test_do_not_invent_a_result_or_reverse_a_negative(memo, action, changed):
    with pytest.raises(ValueError):
        _make_piece(_request(memo, action, 'plus'), dict(memo_0=memo, memo_action_1=changed))
