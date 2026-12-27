"""A duration, distance or sequence must remain part of the same recorded event."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _request
import test_piece_model_long_memo as saved
from test_piece_model_long_memo import _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action', [
    ('今朝は時間がなくて、', '朝食を食べずに家を出た。'),
    ('雨が降っていて、', '駅までバスで行った。'),
    ('仕事が長引いて、', '帰りにコンビニで夕飯を買った。'),
    ('荷物が重くて、', 'タクシーで帰った。'),
    ('疲れていて、', '夕食は外で済ませた。'),
    ('昨日は時間が足りなくて', '朝ごはんを食べずに出勤した。'),
    ('電車が遅れていて', '駅から家まで歩いて帰った。'),
    ('今日は気力がなくて、', '家で夕食を作った。'),
    ('仕事が早く終わって、', '帰り道にスーパーに寄った。'),
    ('会議が長引いて', '夕食はコンビニでお弁当を買って済ませた。'),
    ('少しでも交通費を節約したくて、', '歩いて帰った。'),
    ('少しでも早く帰りたくて', 'タクシーで帰った。'),
    ('授業が早く終わって、', '駅まで歩いた。'),
    ('夕方になっても雨がやまなくて、', 'バスで帰った。'),
    ('今日は頭がいっぱいで、', '昼休みに外の空気を吸いに行った。'),
    ('月曜日は仕事が早く終わったので、','駅から家まで歩いて帰った。'),
    ('今日は定時で仕事が終わったので、','帰りにスーパーに寄った。'),
    ('仕事が長引いたので、','帰りにコンビニで夕飯を買った。'),
    ('疲れていたので、','夕食は外で済ませた。'),
    ('雨が降っていたので、','駅までバスで行った。'),
    ('荷物が多かったので、','駅までバスで行った。'),
    ('朝は時間がなかったから、','朝ごはんを食べずに家を出た。'),
    ('少しでも交通費を節約したかったので、','駅まで歩いて行った。'),
    ('運動不足が気になっていたので、','駅まで歩いて行った。'),
    ('明日も朝が早いので、','いつもより早く寝た。'),
    ('疲れが残っていたから、','昼休みに少し寝た。'),
    ('疲れていたけど、','帰りにスーパーに寄って、夕飯を作った。'),
    ('雨が降っていたけど、','傘をさして歩いて帰った。'),
    ('夕方になっても雨がやまなかったので、','バスで帰った。'),
    ('今日は少し時間に余裕があったので、','家から駅まで歩いた。'),
    ('気分を切り替えたかったから、','帰りに公園を一周した。'),
    ('一人でゆっくりしたかった。','帰りにカフェに寄って、コーヒーを飲んだ。'),
    ('今朝は時間に余裕がありました。','朝食を作って、ゆっくり食べました。'),
    ('寝坊してしまって、','朝ごはんを食べずに出かけた。'),
    ('残業で帰りが遅くなったので、','夕飯はコンビニでお弁当を買って済ませた。'),
    ('昨日は残業で帰りが遅くなった。','コンビニでお弁当を買った。'),
    ('雨が降っていたので、','傘を持って家を出た。'),
    ('昨日は雨が降っていた。今日は晴れていた。','昨日はバスで帰った。今日は歩いて帰った。'),
    ('昨日は雨が降っていたので、バスで帰った。今日は荷物が多かったので、','バスで帰った。'),
    ('明日は朝が早い。','早めにお風呂に入って寝た。'),
    ('節約したかったけど、','夕飯は外食した。'),
    ('朝から頭がいっぱいだったので、','昼休みに外の空気を吸いに行った。'),
    ('昨日は時間がなかったので、','駅まで走った。'),
    ('早く家に帰りたかったので、','タクシーで帰った。'),
    ('人混みを避けたかったので、','いつもより早い電車に乗った。'),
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
def test_measured_diary_and_consecutive_actions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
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


@pytest.mark.parametrize('memo,action', [
    ('雨が降っていたので、', '兄が駅までバスで行った。'),
    ('荷物が多かったから、', '駅までバスで行く予定だった。'),
    ('仕事が長引いたので、', 'スーパーへ行かなかった。'),
    ('寝坊してしまって、', '朝食を食べずに出かけたそうだ。'),
    ('昨日は雨が降っていた。今日は晴れていた。', '昨日はバスで帰った。明日は歩いて帰る。'),
    ('今日はお弁当を買わないつもり。', '帰りにコンビニでお弁当を買った。訂正、買っていない。'),
])
def test_do_not_invent_a_completed_routine(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('memo,action', [
    ('時間がなくて、', '母が駅まで歩いた。'), ('荷物が重くて、', 'タクシーで帰る予定だった。'),
    ('会議が長引いて、', 'コンビニでパンを買ったそうだ。'),
    ('雨が降っていて、', '駅まで歩いた。訂正、歩いていない。'),
    ('雨が降っていて、', '朝食を作った。'), ('同僚は時間がなくて、', '駅まで走った。'),
])
def test_connective_cannot_admit_an_unrelated_or_unconfirmed_action(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None
