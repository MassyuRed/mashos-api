"""Only an explicit written link can join a daily state and a related action."""
import pytest

from piece_v2_contract import PieceContractError
from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize("tier", ("free", "plus", "premium"))
@pytest.mark.parametrize("memo,action", [
    ("寒かったので、", "上着を着た。"),
    ("暑くて、", "窓を開けた。"),
    ("肌寒かったから、", "コートを持って出た。"),
    ("疲れたので、", "湯船に浸かった。"),
    ("お腹が空いたので、", "パン屋に寄った。"),
    ("ほっとしたけど、", "もう一度確認した。"),
    ("すごく緊張して、", "深呼吸した。"),
    ("今日はそわそわしていて、", "時刻表を確認した。"),
    ("今朝は寒かったけれど、", "窓を開けた。"),
    ("すごく寒くて", "上着を着た！"),
    ("私は暑かったのに、", "窓を閉めた。"),
    ("ほっとしたのですが、", "もう一度確認した。"),
    ("暑いので", "水を飲んだ"),
])
def test_keep_the_written_connection_and_whole_event(tier, memo, action):
    request = _request(memo, action, tier)
    assert linked_diary_fields(request.source) == (memo, action)
    fields = dict(memo_0=memo, memo_action_1=action)
    assert _make_piece(request, fields) == memo + action
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=memo))


@pytest.mark.parametrize("memo,action", [
    ("寒かった。", "上着を着た。"),
    ("寒い", "上着を着た"),
    ("今朝は寒かった。", "窓を開けた。"),
])
def test_independent_statements_remain_separate(memo, action):
    request = _request(memo, action, "plus")
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + "\n\n" + action


@pytest.mark.parametrize("memo,action", [
    ("私は寒くて、", "僕は上着を着た。"),
    ("寒くて、", "母が窓を閉めた。"),
    ("寒くて、", "窓を閉めたのは母だった。"),
    ("暑かったので、", "夕飯を買った。"),
    ("ほっとしたけど、", "もう一度確認した。訂正、姉の話だ。"),
    ("寒かった。ので、", "上着を着た。"),
    ("暑かった！から、", "水を飲んだ。"),
    ("「暑かった」ので、", "水を飲んだ。"),
    ("暑いって、", "窓を開けた。"),
    ("暑くて、", "水を飲んだそうだ。"),
    ("暑くて、", "水を飲むつもりだった。"),
    ("暑くて、", "薬を飲んだ。"),
    ("寒かったので、", "窓を閉めた。住所は秘密。"),
    ("暑くて、", "窓を開けた。訂正、閉めた。"),
    ("暑くて、", "窓を開けようとして"),
])
def test_do_not_join_unrelated_attributed_or_unfinished_events(memo, action):
    assert linked_diary_fields(_request(memo, action, "premium").source) is None


@pytest.mark.parametrize("changed_memo,changed_action", [
    ("今朝は寒かったから、", "窓を開けた。"),
    ("今朝は寒かったけれど、", "窓を閉めた。"),
    ("今朝は寒かったけれど、", "窓を開けなかった。"),
    ("今朝は寒かったけれど、", "母が窓を開けた。"),
])
def test_preserve_contrast_actor_and_result(changed_memo, changed_action):
    request = _request("今朝は寒かったけれど、", "窓を開けた。", "free")
    with pytest.raises(PieceContractError):
        _make_piece(request, dict(memo_0=changed_memo, memo_action_1=changed_action))
