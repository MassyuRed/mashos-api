"""A fear about a message must never become a report of what happened."""

import pytest

from piece_v2_contract import PieceContractError
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _make_piece, _request
from test_piece_daily_sequence import _reject_resealed_edit

_SENT = 'すぐ転送したけど、先に向こうの上司から話がいってたらどうしよう。'
_WAIT = '返信が来るたびに件名を見てしまう。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    _SENT + _WAIT,
    'メールを送信したけど、間違っていたらどうしよう。通知が来るたびに画面を見てしまう。',
    '連絡が届いてなかったらどうしよう。そわそわする。',
    '先方の担当者に伝わっていたらどうしよう。',
    '資料を提出したけど、抜けていたらどうしよう。\n返事が届くたびに受信箱を確認してしまう。',
])
def test_the_conditional_and_the_reaction_are_kept_verbatim(tier, memo):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None
    assert note.body_blocks == tuple(memo.splitlines())


@pytest.mark.parametrize('memo', [
    _SENT + '投稿しないで。', _SENT + '母が手術を受けた。', _SENT + 'sample@example.invalid。',
    _SENT + 'だから。', _SENT + '返信が来るたびに。', _SENT + 'まだ決めていない。',
    '三角晴代に伝わったらどうしよう。', 'あの人に伝わったらどうしよう。',
    '友人が「伝わったらどうしよう」と言った。', '妹が手術を受けたらどうしよう。',
    '送信したくない。届いたらどうしよう。', '届いていたらどうしようとは思わない。',
])
def test_an_unrelated_clause_or_a_different_speaker_cannot_inherit_the_worry(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize('edited', [
    '先に向こうの上司から話がいっていた。' + _WAIT,
    _SENT, _WAIT, _SENT + '件名は見なかった。',
])
def test_model_and_resealed_preview_cannot_promote_or_drop_the_condition(edited):
    memo = _SENT + _WAIT
    _reject_resealed_edit(memo, '上司が説明した。', [edited])
    with pytest.raises(PieceContractError):
        _make_piece(_request(memo, None, 'premium'), {'memo_0': edited})
