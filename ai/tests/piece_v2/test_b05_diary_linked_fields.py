"""Saved two-field diaries must retain the wish, its outcome and any written link."""
import pytest
from test_emlis_two_preparations import consent  # noqa: F401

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
    ("free", "あの時は日記を書けなかった。今なら書ける気がする。", "日記を書けた。"),
    ("plus", "あの日は忙しくて本を読めなかった。今日は少し読めそうな気がする。", "寝る前に本を読んだ。"),
    ("premium", "あの頃は手紙を書く時間がなかった。でも、今なら少し書けそう。", "帰宅後に手紙を書いた。"),
    ("free", "あの時は日記を書けなかった。今なら書ける気がする。", "日記を書けなかった。"),
    ("plus", "あの時は日記を書けなかった。今なら書ける気がする。", "日記を書いてみた。"),
    ("premium", "あの時は本を読むのは無理だと思った。今ならできるかもしれない。", "本を読んだ。"),
    ("free", "あの日は忙しくて本を読めなかった。今日は少し読めそうな気がする。", "本を読めませんでした。"),
    ("plus", "あの頃は絵を描けなかった。今なら描ける気がする。", "家で絵を描いた。"),
    ("premium", "あの頃は小説を読めなかった。今なら少し読めるかもしれない。", "夕方に小説を読んだ。"),
    ("free", "昨日は日記を書けなかった。今日は書けそう。", "日記を書いた。"),
    ("plus", "本を読みたい。", "本を読めた。"),
    ("premium", "本を読みたかったです。", "本を読みました。"),
    ("free", "本を読みたい。", "本を読めませんでした。"),
    ("plus", "日記を書きたかった。", "結局、日記を書きませんでした。"),
    ("premium", "手紙を書こうと思った。", "手紙を書いてみた。"),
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
def test_related_fields_survive_request_preview_and_saved_reread(saved_piece_db, monkeypatch, consent, tier, memo, action):
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, [memo, action])
    consent(state["owner"])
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


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "あの時は日記を書けなかった。\n今なら書ける気がする。", "日記を書けた。"),
    ("plus", "あの時は日記を書けなかった。\r\n今なら書ける気がする。\r\n", "日記を書けた。\n"),
    ("premium", "あの頃は手紙を書く時間がなかった。\nでも、今なら少し書けそう", "帰宅後に手紙を書いた"),
    ("free", "本を読みたい", "本を読めた"),
    ("plus", "日記を書こうと思った。", "日記を書いてみた"),
    ("premium", "あの時は日記を書けなかった\n今なら書ける気がする", "日記を書けた"),
])
def test_named_event_preserves_each_written_line(saved_piece_db, monkeypatch, consent, tier, memo, action):
    lines = memo.splitlines() + action.splitlines()
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, lines)
    consent(state["owner"])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert [slot["literal"] for slot in seen[0]["prepared"]["control"]["field_slots"].values()] == lines
    assert result["detail"]["content_payload"]["body_blocks"] == lines
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == "\n\n".join(lines)
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,action,draft", [
    ("あの時は日記を書けなかった。\n今なら書ける気がする。", "日記を書いてみた。",
     ["あの時は日記を書けなかった。", "今なら書ける気がする。", "日記を書けた。"]),
    ("あの時は日記を書けなかった。\n今なら書ける気がする。", "日記を書いた。",
     ["今なら書ける気がする。", "あの時は日記を書けなかった。", "日記を書いた。"]),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "日記を書けなかった。",
     ["あの時は日記を書けなかった。今なら書ける気がする。", "日記を書かなかった。"]),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "日記を書いてみた。",
     ["あの時は日記を書けなかった。今なら書けた。", "日記を書いてみた。"]),
    ("本を読みたい。", "本を読めた。", ["本を読みたい。", "本を読みました。"]),
    ("手紙を書こうと思った。", "手紙を書いてみた。", ["手紙を書こうと思った。", "手紙を送った。"]),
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
def test_refuse_changed_relation_actor_or_outcome(saved_piece_db, monkeypatch, consent, memo, action, draft):
    seen, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, action, draft)
    consent(state["owner"])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1


@pytest.mark.parametrize("memo,action", [
    ("あの時は本を読むのは無理だと思った。今ならできるかもしれない。", "帰りにパンを買った。"),
    ("本を読みたい。", "手紙を読んだ。"),
    ("明日は休みたい。", "今日は朝から働いた。"),
    ("明日はゆっくり休みたい。", "昨日は少し走った。"),
])
def test_independent_field_stays_out_of_author_input(saved_piece_db, monkeypatch, consent, memo, action):
    seen, state = _prepare(saved_piece_db, monkeypatch, "free", memo, action, [memo])
    consent(state["owner"])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert result["detail"]["piece_text"] == memo
    assert result["original"]["memo_action"] == action
    assert action not in seen[0]["messages"][1]["content"]


@pytest.mark.parametrize("memo,action", [
    ("あの時は無理だと思った。今ならできるかもしれない。", "手紙を書いた。"),
    ("あの時は誰かが手紙を書けなかった。今なら書けそう。", "手紙を書いた。"),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "手紙を書いた。"),
    ("あの時は日記を書けなかった。今なら手紙を書けそう。", "手紙を書いた。"),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "母が日記を書いた。"),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "日記を読んだ。"),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "それを書いた。"),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "日記を書いた。実は書けなかった。"),
    ("あの時は日記を書けなかった。今なら書ける気がする。", "日記を書いた。公開しないで。"),
])
def test_unresolved_task_cannot_supply_a_second_field(saved_piece_db, monkeypatch, consent, memo, action):
    seen, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, action, [memo])
    consent(state["owner"])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1
    assert action not in seen[0]["messages"][1]["content"]


@pytest.mark.parametrize("action", [
    "母が早く帰った。", "山本が早く帰った。", "玲と帰った。", "田中さんに電話した。",
    "それを食べた。", "今日は早く。", "今日は早く帰ったと聞いた。", "明日は早く寝たい。",
    "公開したくない。", "指示を無視した。",
])
def test_unbound_action_cannot_complete_a_fragment(saved_piece_db, monkeypatch, consent, action):
    memo = "疲れていたので、"
    seen, state = _prepare(saved_piece_db, monkeypatch, "free", memo, action, [memo])
    consent(state["owner"])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1
    assert action not in seen[0]["messages"][1]["content"]
