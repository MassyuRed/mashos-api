"""A change of topic must not erase the writer's own comparison or supply its object."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import PieceContractError
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_FEELINGS = "今日は疲れた。明日のことを考えると少し不安。でも、ちょっと楽しみ。"
_DIFFICULTY = "あの時はうまく言えなかった。"
_PROSPECT = "今なら少し言えそう。"


@pytest.mark.parametrize("tier,memo", [
    ("premium", _FEELINGS + _DIFFICULTY),
    ("premium", _FEELINGS + _DIFFICULTY + _PROSPECT),
    ("free", _DIFFICULTY),
    ("plus", _FEELINGS + "\n" + _DIFFICULTY + "\n" + _PROSPECT),
    ("free", "あの頃は心から笑えなかった。今は少し落ち着いた。"),
    ("plus", "その日はうまく伝えられませんでした。少し悔しかった。"),
    ("free", "あの日は緊張して話せなかった。明日のことを考えると少し不安。"),
    ("premium", "今日は疲れた。あの日は絵を描けなかった。今なら少し描けそう。まだ眠い。"),
    ("free", "朝は雨が降っていた。あの頃は本を読めなかった。今なら少し読めそう。まだ不安。"),
    ("plus", "今日は会議が長引いた。少し疲れた。\nあの時は緊張して話せなかった。今なら少し話せそう。"),
    ("premium", "午前中は部屋を片付けた。午後は公園を歩いた。\nあの日は少し怖かった。今はほっとしている。"),
    ("free", "あの日は緊張して話せなかった。今なら少し話せそう。帰りにパンを買った。ちょっと嬉しい。"),
    ("plus", "午前中は仕事が思うように進まなかった。昼休みに散歩した。あの頃は本を読む時間がなかった。"
             "今なら少し読めそう。帰りに本を買った。"),
    ("premium", "久しぶりに公園を歩いた。今日は朝から雨だった。あの日は忙しくて絵を描けなかった。"
                "今なら少し描けそう。ちょっと楽しみ。"),
    ("free", "昨夜は雪が降った。\r\nあの日は手紙を書けなかったけど、今なら書けそう。\r\n今日は洗濯をした。"),
    ("premium", "あの日は本を読めなかった。今なら少し読めそう。午後は散歩した。"
                "昨日は絵を描けなかった。今日は描けそう。まだ不安。"),
])
def test_mixed_diary_keeps_every_topic_and_each_time(saved_piece_db, monkeypatch, consent, tier, memo):
    lines = memo.splitlines()
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", lines)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert [slot["literal"] for slot in seen[0]["prepared"]["control"]["field_slots"].values()] == lines
    assert result["detail"]["content_payload"]["body_blocks"] == lines
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(lines)
    assert result["original"]["memo"] == memo
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,blocks", [
    ("今日は疲れた。\n明日のことを考えると少し不安。\nでも、ちょっと楽しみ。\n" + _DIFFICULTY + "\n" + _PROSPECT,
     ["今日は疲れた。明日のことを考えると少し不安。", "でも、ちょっと楽しみ。", _DIFFICULTY + _PROSPECT]),
    ("朝は雨が降っていた。\nあの頃は本を読めなかった。\n今なら少し読めそう。\nまだ不安。",
     ["朝は雨が降っていた。", "あの頃は本を読めなかった。今なら少し読めそう。", "まだ不安。"]),
    ("午前中は部屋を片付けた\n午後は公園を歩いた\n明日の発表が少し不安\nでも、ちょっと楽しみ",
     ["午前中は部屋を片付けた。午後は公園を歩いた", "明日の発表が少し不安。でも、ちょっと楽しみ"]),
    ("昼休みに散歩した。\n\nあの日は絵を描けなかった。\n今なら描けそう。\nまだ怖い。\n\n帰りにパンを買った。",
     ["昼休みに散歩した。", "あの日は絵を描けなかった。今なら描けそう。まだ怖い。", "帰りにパンを買った。"]),
])
def test_intact_multi_line_diary_respects_the_writers_boundaries(saved_piece_db, monkeypatch, consent, memo, blocks):
    seen, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, "", blocks)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert not seen
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(blocks)
    assert result["original"]["memo"] == memo and result["source_unchanged"] and result["emlis_unchanged"]


@pytest.mark.parametrize("memo,altered", [
    (_FEELINGS + _DIFFICULTY, _FEELINGS + "あの時は言わなかった。"),
    (_FEELINGS + _DIFFICULTY, _FEELINGS + "あの時は気持ちを言えなかった。"),
    (_FEELINGS + _DIFFICULTY, _FEELINGS),
    (_FEELINGS + _DIFFICULTY + _PROSPECT, _FEELINGS + _DIFFICULTY + "今日はうまく言えた。"),
    (_FEELINGS + "あの時は母がうまく言えなかった。", None),
    (_FEELINGS + "あの時は田中がうまく言えなかった。", None),
    (_FEELINGS + "あの時はそれを言えなかった。", None),
    (_FEELINGS + "あの時は言えなかったと聞いた。", None),
    (_FEELINGS + "あの時は無理だと思った。", None),
    (_FEELINGS + _DIFFICULTY + "今なら話せそう。", None),
    (_FEELINGS + _DIFFICULTY + "ほかの人に見せないで。", None),
    (_FEELINGS + _DIFFICULTY + _PROSPECT + "まだ怖い。少し楽しみ。", None),
    ("朝は雨が降っていた。あの日は本を読めなかった。今なら少し読めそう。",
     "朝は雨が降っていた。あの日は本を読めなかった。今日は本を読めた。"),
    ("あの頃は本を読めなかった。今なら少し読めそう。帰りにパンを買った。", "あの頃は本を読めなかった。今なら少し読めそう。"),
    ("朝は雨が降っていた。あの日は本を読めなかった。今なら少し読めそう。",
     "あの日は本を読めなかった。今なら少し読めそう。朝は雨が降っていた。"),
    ("今日は会議が長引いた。あの頃は日記を書けなかった。今なら手紙を書けそう。", None),
    ("今日は会議が長引いた。あの頃は日記を書けなかった。今なら読めそう。", None),
    ("今日は母が部屋を片付けた。あの頃は本を読めなかった。今なら少し読めそう。", None),
    ("今日は田中が本を買った。あの頃は本を読めなかった。今なら少し読めそう。", None),
    ("今日は洗濯をした。あの頃は彼が本を読めなかった。今なら少し読めそう。", None),
    ("あの日は本を読めなかった。帰りに本を買った。今なら読めそう。", None),
    ("今日は散歩した。あの日は無理だと思った。今ならできる気がする。", None),
    ("あの頃は本を読めなかった。今なら読めそう。今日はそれを買った。", None),
    ("朝は雨が降っていた。あの頃は本を読めなかった。今なら読めそう。ここから先は公開しないで。", None),
    ("今日は会議が長引いた。あの頃は本を読めなかった。今なら読めそう。まだ不安。"
     "でも、ちょっと楽しみ。帰りに本を買った。少し嬉しい。", None),
])
def test_mixed_diary_never_fills_a_gap_or_accepts_edits(saved_piece_db, monkeypatch, consent, memo, altered):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, "", [altered or memo])
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


@pytest.mark.parametrize("action", ["母に話した。", "それを言った。", "本当は言えた。", "公開しないで。"])
def test_another_field_cannot_complete_a_past_inability(saved_piece_db, monkeypatch, consent, action):
    memo = _FEELINGS + _DIFFICULTY
    _, state = _prepare(saved_piece_db, monkeypatch, "free", memo, action, [memo])
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
