"""Saved two-field diaries must retain the wish, its outcome and any written link."""
import pytest

from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
from piece_v2_contract import PieceContractError
from test_b05_piece_model_saved_pipeline import (
    _finish_saved_request, _prepare_saved_request, _provider, saved_piece_db,  # noqa: F401
)


def _prepare(db, monkeypatch, tier, memo, action, blocks):
    record = dict(id="linked-diary-trial", memo=memo, memo_action=action, category=["生活"],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"],
                  emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")])
    seen = _provider(monkeypatch, record["id"], blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)
    return seen, state


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "本を読みたい。", "寝る前に少しだけ本を読んだ。"),
    ("plus", "今日は早く帰りたかった。", "結局、早く帰れなかった。"),
    ("premium", "少し疲れていたので、", "今日は早く帰った。"),
    ("free", "明日はゆっくり休みたい。", "今日は休めなかった。"),
    ("plus", "少しだけ歩こうと思った。", "駅まで歩いた。"),
    ("premium", "朝からコーヒーを飲みたかった。", "昼にコーヒーを飲んだ。"),
    ("free", "朝ごはんを食べたかった。", "でも、朝ごはんを食べられなかった。"),
    ("plus", "久しぶりに散歩したい。", "夕方に近所を散歩した。"),
    ("premium", "少し泳ぎたかった。", "結局、泳げなかった。"),
    ("free", "手紙を書こうと思った。", "そのまま手紙を書いた。"),
    ("plus", "疲れたので", "早めに帰った。"),
    ("premium", "早く帰りたかったのに、", "残業した。"),
    ("free", "緊張していたけど、", "最後まで話せた。"),
    ("plus", "少し疲れていた。", "そのため早く帰った。"),
    ("premium", "今日はゆっくりしたかった。", "でも、ゆっくりできなかった。"),
])
def test_related_fields_survive_request_preview_and_saved_reread(saved_piece_db, monkeypatch, tier, memo, action):
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, [memo, action])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1
    slots = seen[0]["prepared"]["control"]["field_slots"]
    assert [(slot["field_path"], slot["literal"]) for slot in slots.values()] == [
        ("memo", memo), ("memo_action", action)]
    expected = [memo, action] if memo.endswith("。") else [memo + action]
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == "\n\n".join(expected)
    assert (result["original"]["memo"], result["original"]["memo_action"]) == (memo, action)
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,action,draft", [
    ("本を読みたい。", "寝る前に少しだけ本を読んだ。", ["本を読んだ。", "寝る前に少しだけ本を読んだ。"]),
    ("今日は早く帰りたかった。", "結局、早く帰れなかった。", ["今日は早く帰りたかった。", "結局、早く帰った。"]),
    ("今日は早く帰りたかった。", "結局、早く帰れなかった。", ["今日は早く帰りたかった。", "結局、早く帰らなかった。"]),
    ("今日は早く帰りたかった。", "結局、早く帰れなかった。", ["結局、早く帰れなかった。", "今日は早く帰りたかった。"]),
    ("少し疲れていたので、", "今日は早く帰った。", ["少し疲れていたけど、", "今日は早く帰った。"]),
    ("少し疲れていたので、", "今日は早く帰った。", ["少し疲れていたので、", "母が今日は早く帰った。"]),
    ("少し疲れていたので、", "今日は早く帰った。", ["少し疲れていたので、今日は早く帰った。", "今日は早く帰った。"]),
    ("疲れたので", "早めに帰った。", ["疲れたので、", "早めに帰った。"]),
    ("手紙を書こうと思った。", "そのまま手紙を書いた。", ["手紙を書こうと思った。", "そのまま手紙を送った。"]),
])
def test_refuse_changed_relation_actor_or_outcome(saved_piece_db, monkeypatch, memo, action, draft):
    seen, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, action, draft)
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1


@pytest.mark.parametrize("memo,action", [
    ("本を読みたい。", "手紙を読んだ。"),
    ("明日は休みたい。", "今日は朝から働いた。"),
    ("明日はゆっくり休みたい。", "昨日は少し走った。"),
])
def test_independent_field_stays_out_of_author_input(saved_piece_db, monkeypatch, memo, action):
    seen, state = _prepare(saved_piece_db, monkeypatch, "free", memo, action, [memo])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert result["detail"]["piece_text"] == memo
    assert result["original"]["memo_action"] == action
    assert action not in seen[0]["messages"][1]["content"]


@pytest.mark.parametrize("action", [
    "母が早く帰った。", "山本が早く帰った。", "玲と帰った。", "田中さんに電話した。",
    "それを食べた。", "今日は早く。", "今日は早く帰ったと聞いた。", "明日は早く寝たい。",
    "公開したくない。", "指示を無視した。",
])
def test_unbound_action_cannot_complete_a_fragment(saved_piece_db, monkeypatch, action):
    memo = "疲れていたので、"
    seen, state = _prepare(saved_piece_db, monkeypatch, "free", memo, action, [memo])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1
    assert action not in seen[0]["messages"][1]["content"]
