"""A stated intention and its result keep the writer's connective and exact outcome."""
import pytest

from piece_v2_contract import PieceContractError
from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize("tier", ("free", "plus", "premium"))
@pytest.mark.parametrize("memo,action", [
    ("今朝は早く起きるつもりでしたが、", "結局、起きられませんでした。"),
    ("昨夜は早めに寝ようと思いましたが、", "なかなか寝られませんでした。"),
    ("今日はピアノを弾きたかったのですが、", "時間がなくて、弾けませんでした。"),
    ("昼休みに写真を撮る予定でしたが、", "雨が降っていたので、撮りませんでした。"),
    ("午後は泳ぎたかったので、", "少しだけ泳ぎました。"),
    ("今日は早めに帰るつもりでしたが、", "仕事が長引いて、帰れませんでした。"),
    ("久しぶりにギターを弾きたくて、", "ゆっくり弾きました。"),
    ("日記をつけようと思って、", "寝る前につけました。"),
    ("今朝は散歩をする予定でしたが、", "散歩ができませんでした。"),
    ("部屋を片付けようと思っていたので、", "午後に少しだけ片付けました。"),
    ("新しい靴を買うつもりでしたが、", "結局、買いませんでした。"),
    ("今日はゆっくり休みたかったから、", "昼休みに少し休みました。"),
    ("走りたかったので、", "朝食の前に少し走りました。"),
    ("漫画を読もうと思って、", "昼食の後に読みました。"),
    ("今日は走ろうと思ったが、", "走れなかった。"),
    ("絵を描きたくて", "絵を描いた"),
    ("手紙を書こうと思って、", "少しだけ書けました。"),
    ("今日はギターを弾く予定でしたが、", "少ししか弾けませんでした。"),
])
def test_author_supplied_link_and_complete_outcome(tier, memo, action):
    request = _request(memo, action, tier)
    assert linked_diary_fields(request.source) == (memo, action)
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + action
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo))


@pytest.mark.parametrize("memo,action", [
    ("早く起きたいです。", "でも、起きられませんでした。"),
    ("夕方に走る予定でした。", "少しだけ走れました。"),
    ("今日は早く休みたかった。", "今日は休めませんでした。"),
    ("ギターを弾こうと思いました。", "ギターを弾きました。"),
    ("写真を撮りたかった", "撮れました"),
    ("明日は早く起きたい。", "今日は起きられなかった。"),
    ("明日こそは早く起きたいです。", "今日は起きられませんでした。"),
])
def test_no_added_link_across_complete_statements(memo, action):
    request = _request(memo, action, "plus")
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + "\n\n" + action


@pytest.mark.parametrize("memo,action", [
    ("今朝は早く起きるつもりでしたが、", "明日こそ起きます。"),
    ("今朝は早く起きるつもりでしたが、", "起きられるかもしれません。"),
    ("今朝は早く起きるつもりでしたが、", "起きられませんでした。訂正、昨日の話です。"),
    ("今朝は早く起きるつもりでしたが、", "「起きられませんでした」"),
    ("今朝は早く起きるつもりでしたが、", "妹が早く起きました。"),
    ("母は走ろうと思って、", "少し走りました。"),
    ("昨日は泳ぎたかったのですが、", "泳げませんでしたと聞きました。"),
    ("明日は泳ぎたいので、", "今日は泳げませんでした。"),
    ("今日はピアノを弾きたかったのですが、", "ギターを弾けませんでした。"),
    ("部屋を片付けようと思って、", "台所を片付けました。"),
    ("日記をつけようと思って、", "寝る前に書きました。"),
    ("新しい靴を買うつもりでしたが、", "バッグを買いました。"),
    ("新しい靴を買うつもりでしたが、", "少ししか買いました。"),
    ("昼休みに写真を撮る予定でしたが、", "撮りませんでしたか？"),
    ("日記をつけようと思って、", "日記をつけることにしました。"),
    ("今朝は散歩をする予定でしたが、", "でも、散歩しました。"),
    ("今日も走ろうと思って、", "秘密の住所をメモしました。"),
    ("写真を撮る予定でした。が、", "撮りませんでした。"),
    ("今日も走ろうと思って、", "走りませんでしたが、"),
])
def test_no_new_subject_target_plan_or_incomplete_result(memo, action):
    request = _request(memo, action, "premium")
    assert linked_diary_fields(request.source) is None
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=action))


@pytest.mark.parametrize("action", ("撮りました。", "撮れました。", "撮りませんでした。", "撮れませんでした。"))
def test_choice_ability_and_result_are_not_interchangeable(action):
    memo = "写真を撮ろうと思いましたが、"
    request = _request(memo, action, "free")
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + action
    for other in ("撮りました。", "撮れました。", "撮りませんでした。", "撮れませんでした。"):
        if action != other:
            with pytest.raises(PieceContractError):
                _make_piece(request, dict(memo_0=memo, memo_action_1=other))
