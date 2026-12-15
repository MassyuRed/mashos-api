"""A change of topic must not erase the writer's own comparison or supply its object."""
import pytest

from piece_v2_contract import PieceContractError
from test_b05_diary_linked_fields import _prepare, _finish_saved_request, saved_piece_db  # noqa: F401


@pytest.mark.parametrize("tier,memo", [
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
def test_mixed_diary_keeps_every_topic_and_each_time(saved_piece_db, monkeypatch, tier, memo):
    lines = memo.splitlines()
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", lines)
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert [slot["literal"] for slot in seen[0]["prepared"]["control"]["field_slots"].values()] == lines
    assert result["detail"]["content_payload"]["body_blocks"] == lines
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(lines)
    assert result["original"]["memo"] == memo
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,blocks", [
    ("朝は雨が降っていた。\nあの頃は本を読めなかった。\n今なら少し読めそう。\nまだ不安。",
     ["朝は雨が降っていた。", "あの頃は本を読めなかった。今なら少し読めそう。", "まだ不安。"]),
    ("午前中は部屋を片付けた\n午後は公園を歩いた\n明日の発表が少し不安\nでも、ちょっと楽しみ",
     ["午前中は部屋を片付けた。午後は公園を歩いた", "明日の発表が少し不安。でも、ちょっと楽しみ"]),
    ("昼休みに散歩した。\n\nあの日は絵を描けなかった。\n今なら描けそう。\nまだ怖い。\n\n帰りにパンを買った。",
     ["昼休みに散歩した。", "あの日は絵を描けなかった。今なら描けそう。まだ怖い。", "帰りにパンを買った。"]),
])
def test_intact_multi_line_diary_respects_the_writers_boundaries(saved_piece_db, monkeypatch, memo, blocks):
    seen, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, "", blocks)
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert not seen
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(blocks)
    assert result["original"]["memo"] == memo and result["source_unchanged"] and result["emlis_unchanged"]


@pytest.mark.parametrize("memo,altered", [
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
def test_mixed_diary_never_fills_a_gap_or_accepts_edits(saved_piece_db, monkeypatch, memo, altered):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, "", [altered or memo])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
