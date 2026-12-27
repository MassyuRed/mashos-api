"""Match polite event forms without changing the record's voice or its links."""
import pytest

from piece_v2_contract import PieceContractError
from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize("tier", ("free", "plus", "premium"))
@pytest.mark.parametrize("memo,action", [
    ("今朝はおなかがすいて、", "駅前でおにぎりを買いました。"),
    ("昨日はすごく疲れて、", "早めにお風呂に入りました。"),
    ("今日は暖かいので、", "庭で本を読みました。"),
    ("なんだか落ち着かないので、", "机を片付けました。"),
    ("今日は疲れたから、", "夕食を買って帰りました。"),
    ("今朝は少し肌寒いのに、", "冷たい麦茶を飲みました。"),
    ("週末が待ち遠しいので、", "旅行の計画を立てました。"),
    ("今日はちょっとそわそわするので、", "近所を歩きました。"),
    ("私は暑かったけれど、", "上着を持って出ました。"),
])
def test_keep_both_fields_and_the_polite_ending(tier, memo, action):
    request = _request(memo, action, tier)
    assert linked_diary_fields(request.source) == (memo, action)
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + action
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo))


@pytest.mark.parametrize("memo,action", [
    ("昨日は寒かった。", "マフラーを巻きました。"),
    ("少し疲れた", "昼寝しました"),
    ("なんだかそわそわする。", "時間を確認しました。"),
    ("今日はいい天気です。", "公園で本を読みました！"),
    ("昨日は寝すぎた。", "夕方に起きました。"),
    ("家が一番。", "家に帰ってきました。"),
    ("ここにいたい。", "電車を一本見送りました。"),
    ("ひと息", "家事を済ませました。"),
])
def test_separate_sentences_do_not_gain_a_reason(memo, action):
    request = _request(memo, action, "plus")
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + "\n\n" + action


@pytest.mark.parametrize("memo,action", [
    ("今日は暖かいので、", "庭で本を読みませんでした。"),
    ("今日は暖かいので、", "庭で本を読みました。訂正、読みませんでした。"),
    ("今日は暖かいので、", "妹が庭で本を読みました。"),
    ("今日は暖かいので、", "庭で本を読みました、と言われました。"),
    ("今日は暖かいので、", "「庭で本を読みました」"),
    ("昨日はすごく疲れて、", "早めにお風呂に入る予定でした。"),
    ("私は暑かったけれど、", "僕は上着を持って出ました。"),
    ("今日は疲れたから、", "明日の夕食を買って帰ります。"),
    ("私は暑かったけれど、", "薬を飲みました。"),
    ("今朝は少し肌寒いのに、", "夕食を買って帰りました。"),
    ("妹は疲れたから、", "夕食を買って帰りました。"),
    ("「今日は疲れた」と聞いて、", "夕食を買って帰りました。"),
    ("私は暑かったけれど、", "上着を持って出ましたか？"),
    ("今日は疲れたから、", "夕食を買って帰りましたが、"),
    ("今日は疲れたから、", "夕食を買って帰りました。妹の話でした。"),
])
def test_no_links_for_attributed_incomplete_or_unrelated_events(memo, action):
    request = _request(memo, action, "premium")
    assert linked_diary_fields(request.source) is None
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=action))


@pytest.mark.parametrize("changed_action", [
    "庭で本を読んだ。",
    "庭で本を読みませんでした。",
    "妹が庭で本を読みました。",
    "明日、庭で本を読みます。",
])
def test_matching_key_never_replaces_the_written_event(changed_action):
    memo = "今日は暖かいので、"
    request = _request(memo, "庭で本を読みました。", "plus")
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=changed_action))
