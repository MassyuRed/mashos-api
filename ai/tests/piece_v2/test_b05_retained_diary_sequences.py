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


@pytest.mark.parametrize("tier,memo,expected", [
    ("plus", "少し迷った。\n\nでも、自分で決めた。\nすっきりした。\n\nこれでよかった。",
     "少し迷った。\n\nでも、自分で決めた。すっきりした。\n\nこれでよかった。"),
    ("free", "朝は怖かった。\nそれでも電車に乗った。\n\n無事に着いた。\nほっとした。",
     "朝は怖かった。それでも電車に乗った。\n\n無事に着いた。ほっとした。"),
    ("plus", "楽しかった\r\n嬉しかった\r\n　\r\nもっと話したかった\r\nまた会いたい",
     "楽しかった。嬉しかった\n\nもっと話したかった。また会いたい"),
    ("premium", "緊張した。\nうまく話せなかった。\n\nでも、最後まで話せた。\n嬉しかった。",
     "緊張した。うまく話せなかった。\n\nでも、最後まで話せた。嬉しかった。"),
    ("plus", "少し不安だった。\n\nそれでも行ってみた。\n\n行ってよかった。\n\nまた行きたい。",
     "少し不安だった。それでも行ってみた。\n\n行ってよかった。\n\nまた行きたい。"),
    ("premium", "おはよう。\n今日は早起きできた。\n\n外はまだ暗い。\n散歩に行こうかな。",
     "おはよう。今日は早起きできた。\n\n外はまだ暗い。散歩に行こうかな。"),
    ("free", "久しぶりに実家に帰った。\n母と話した。\n\n少し安心した。\n\nまた帰りたい。",
     "久しぶりに実家に帰った。母と話した。\n\n少し安心した。\n\nまた帰りたい。"),
])
def test_blank_lines_separate_complete_thoughts(saved_piece_db, monkeypatch, tier, memo, expected):
    record = dict(id="diary-paragraphs",
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"],
        memo=memo, memo_action="", category=["生活"], emotions=["平穏"],
        emotion_details=[dict(type="平穏", strength="medium")])
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == expected
    assert result["source_unchanged"] and result["emlis_unchanged"]
    assert result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,action", [
    ("少し迷った。\n\n家に帰った。\nすっきりした。\n\nこれでよかった。", ""),
    ("怖かった。\n\nそれでも妹が電車に乗った。\n無事に着いた。\nほっとした。", ""),
    ("不安だった。\n\nでも、\n今日は早く帰った。\n疲れた。", ""),
    ("嫌だった。\n\nそれでもそれをした。\n帰った。\n疲れた。", ""),
    ("でも、最後まで話せた。\nうれしかった。\n\n頑張った。\n少し疲れた。", ""),
    ("昨日は休んだ。\n今日は仕事に行った。\n\n少し緊張した。\n寂しかった。", "早めに帰った。"),
    ("今日は眠かった。\n\n早く起きた。\nパンを焼いた。\n本を読んだ。\n仕事に行った。\n疲れた。\n帰った。", ""),
])
def test_blank_lines_do_not_waive_source_checks(memo, action):
    from piece_v2_contract import canonical_json_bytes
    from piece_v2_generation import PieceSourceSnapshot, saved_original_literal_piece

    record = dict(id="diary", created_at="2026-12-13T00:00:00Z", memo=memo, memo_action=action,
                  category=["生活"], emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")])
    source = PieceSourceSnapshot("owner", record["id"], "emlis.current_input_bundle.v1",
        "\n\n".join(filter(None, (memo, action))), saved_original_json=canonical_json_bytes(record))
    assert saved_original_literal_piece(source) is None


@pytest.mark.parametrize("tier,memo,action,altered", [
    ("premium", "明日は少し遅く家を出る予定。", "駅で飲み物を買った。", "少し遅く家を出た。"),
    ("free", "明日は傘を持っていこうかな。", "", "明日は傘を持っていこう。"),
    ("plus", "来週は上着を着て行こうかな。", "", "来週は上着を着て行きます。"),
    ("plus", "休みなのに、もうこんな時間。", "", "休みなのに、もう夜だった。"),
])
@pytest.mark.parametrize("unchanged", [True, False])
def test_elapsed_time_and_intent_keep_their_qualification(
        saved_piece_db, monkeypatch, tier, memo, action, altered, unchanged):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action,
                               None if unchanged else [altered], unchanged, receive_questions=False)
