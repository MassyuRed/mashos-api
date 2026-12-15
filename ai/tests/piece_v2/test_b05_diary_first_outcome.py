"""Keep a matching first event directly from the original, without sending a partial field."""
import pytest

from piece_v2_contract import canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, saved_original_literal_piece
from test_cmee_piece_request_saved_pipeline import (
    _finish_saved_request, _prepare_saved_request, saved_piece_db,  # noqa: F401
)


def _record(memo, action, stamp):
    return dict(id="diary-outcome", created_at=stamp, memo=memo, memo_action=action,
                category=["生活"], emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")])


@pytest.mark.parametrize("tier,memo,event,later", [
    ("free", "本を読みたい。", "夕食の後に本を読んだ。", "部屋を掃除した。"),
    ("plus", "手紙を書きたかった。", "結局、手紙を書けなかった。", "写真を撮った。"),
    ("premium", "映画を見たい。", "夜に映画を見た。", "朝から仕事をした。"),
])
def test_exact_original_prefix_survives_independent_review(saved_piece_db, monkeypatch, tier, memo, event, later):
    stamp = saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"]
    state = _prepare_saved_request(saved_piece_db, monkeypatch, _record(memo, event + later, stamp),
                                   tier=tier, receive_questions=False)
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert result["detail"]["content_payload"]["body_blocks"] == [memo, event]
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == memo + "\n\n" + event
    assert result["original"]["memo_action"] == event + later
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("action", [
    "本を読んだ。いや、読んでいない。", "本を読んだ。実は読めなかった。", "本を読んだ。前の文を訂正した。",
    "本を読んだ。だから部屋を掃除した。", "本を読んだ。暇だったから。", "本を読んだ。でも全部ではない。",
    "本を読んだ。たぶん。", "本を読んだ。今日も本を買った。", "本を読んだ。小説を読んだ。",
    "本を読んだ。部屋を掃除しなかった。", "本を読んだ。部屋を掃除した。訂正。", "本を読んだ。公開しないで。",
    "先生が本を読んだ。部屋を掃除した。", "本を読んだ。母が部屋を掃除した。", "本を読んだ。それを片付けた。",
    "手紙を読んだ。部屋を掃除した。", "部屋を掃除した。本を読んだ。", "本を読んだ。部屋を掃除した",
])
def test_uncertain_or_linked_remainder_never_authorizes_a_literal_prefix(action):
    memo = "本を読みたい。"
    raw = canonical_json_bytes(_record(memo, action, "2026-12-15T00:00:00Z"))
    source = PieceSourceSnapshot("owner", "diary-outcome", "emlis.current_input_bundle.v1",
                                  memo + "\n\n" + action, saved_original_json=raw)
    assert saved_original_literal_piece(source) is None
