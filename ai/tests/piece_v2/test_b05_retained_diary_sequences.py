"""A closed diary keeps the writer's progression, including paragraph boundaries."""
import pytest

from test_b05_piece_model_saved_pipeline import (
    _check_saved_short_thought, _finish_saved_request, _prepare_saved_request, saved_piece_db,
)


def test_single_unchanged_title_keeps_the_existing_literal_route(saved_piece_db, monkeypatch):
    memo = "明日から新しい職場。"
    record = dict(id="diary-heading",
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"],
        memo=memo, memo_action="", category=["生活"], emotions=["平穏"],
        emotion_details=[dict(type="平穏", strength="medium")])
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier="premium", receive_questions=False)
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert result["detail"]["piece_text"] == memo
    assert result["source_unchanged"] and result["emlis_unchanged"]


@pytest.mark.parametrize("tier,memo", [
    ("free", "今日も一日お疲れさま。明日もぼちぼち頑張ろう。"),
    ("plus", "不安だった。\nそれでも一歩踏み出せた。\n嬉しかった。"),
    ("premium", "怖かった。それでも、会場に入った。少し安心した。"),
    ("plus", "昨日はあんなに不安だったのに、今はちょっと楽しみ。少しずつ変わってるのかな。"),
    ("free", "明日から新しい職場。楽しみだけど、不安もある。自分のペースで頑張りたい。"),
    ("premium", "来週は初めての発表会。楽しみだけれど、心配もある。"),
    ("plus", "今週もお疲れ様でした。来週はのんびり過ごそう。"),
    ("premium", "来月から初めての一人暮らし。楽しみだけど、ちょっと不安もある。"),
    ("plus", "このままでいいのかな。自分でもまだ分からない。"),
    ("free", "ゆっくりでいい。今は自分を大切にしたい。"),
    ("plus", "最近、なんでこんなに眠いんだろう。"),
])
def test_diary_progression_is_kept(saved_piece_db, monkeypatch, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False)


@pytest.mark.parametrize("memo,draft", [
    ("不安だった。\nそれでも一歩踏み出せた。\n嬉しかった。", ["不安だった。", "一歩踏み出せた。", "嬉しかった。"]),
    ("不安だった。それでも一歩踏み出せた。", ["不安だった。だから一歩踏み出せた。"]),
    ("それでも一歩踏み出せた。", None),
    ("不安だった。それでもそれを決めた。", None),
    ("このままでいいのかな。自分でもまだ分からない。", ["このままでいい。"]),
    ("不安だった。それでも妹が一歩踏み出せた。", ["不安だった。それでも一歩踏み出せた。"]),
    ("明日から新しい職場で。楽しみだけど、不安もある。", None),
    ("来週から新しい仕事。楽しみだけど、不安もある。", ["来週から新しい仕事。楽しみ。"]),
    ("今日も一日お疲れさま。明日もぼちぼち頑張ろう。", ["今日も一日お疲れさま。明日も頑張る。"]),
    ("昨日は不安だったのに、今はちょっと楽しみ。少しずつ変わってるのかな。", ["昨日は不安だったのに、今はちょっと楽しみ。少しずつ変わった。"]),
])
def test_diary_progression_rejects_missing_or_changed_context(saved_piece_db, monkeypatch, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, "", draft, False,
                               receive_questions=False)
