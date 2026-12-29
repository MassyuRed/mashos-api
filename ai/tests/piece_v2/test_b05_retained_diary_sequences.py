"""A closed diary keeps the writer's progression, including paragraph boundaries."""
import pytest
import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import (
    _check_saved_short_thought,
    _finish_saved_request,
    _prepare_saved_request,
)

consent = saved.consent
saved_piece_db = saved.saved_piece_db


def test_single_unchanged_title_keeps_the_existing_literal_route(saved_piece_db, monkeypatch, consent):
    memo = "明日から新しい職場。"
    record = {"id": "diary-heading",
        "created_at": saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"],
        "memo": memo, "memo_action": "", "category": ["生活"], "emotions": ["平穏"],
        "emotion_details": [{"type": "平穏", "strength": "medium"}]}
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier="premium", receive_questions=False)
    consent(state["owner"])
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
def test_diary_progression_is_kept(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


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
def test_diary_progression_rejects_missing_or_changed_context(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, "", draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo,expected", [
    ("plus", "少し迷った。\n\nでも、自分で決めた。\nすっきりした。\n\nこれでよかった。",
     "少し迷った。\n\nでも、自分で決めた。すっきりした。\n\nこれでよかった。"),
    ("free", "朝は怖かった。\nそれでも電車に乗った。\n\n無事に着いた。\nほっとした。",
     "朝は怖かった。それでも電車に乗った。\n\n無事に着いた。ほっとした。"),
    ("plus", "楽しかった\r\n嬉しかった\r\n　\r\nもっと話したかった\r\nまた会いたい",
     "楽しかった　嬉しかった\n\nもっと話したかった　また会いたい"),
    ("premium", "緊張した。\nうまく話せなかった。\n\nでも、最後まで話せた。\n嬉しかった。",
     "緊張した。うまく話せなかった。\n\nでも、最後まで話せた。嬉しかった。"),
    ("plus", "少し不安だった。\n\nそれでも行ってみた。\n\n行ってよかった。\n\nまた行きたい。",
     "少し不安だった。それでも行ってみた。\n\n行ってよかった。\n\nまた行きたい。"),
    ("premium", "おはよう。\n今日は早起きできた。\n\n外はまだ暗い。\n散歩に行こうかな。",
     "おはよう。今日は早起きできた。\n\n外はまだ暗い。散歩に行こうかな。"),
    ("free", "久しぶりに実家に帰った。\n母と話した。\n\n少し安心した。\n\nまた帰りたい。",
     "久しぶりに実家に帰った。母と話した。\n\n少し安心した。\n\nまた帰りたい。"),
])
def test_blank_lines_separate_complete_thoughts(saved_piece_db, monkeypatch, consent, tier, memo, expected):
    record = {"id": "diary-paragraphs",
        "created_at": saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"],
        "memo": memo, "memo_action": "", "category": ["生活"], "emotions": ["平穏"],
        "emotion_details": [{"type": "平穏", "strength": "medium"}]}
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    consent(state["owner"])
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

    record = {"id": "diary", "created_at": "2026-12-13T00:00:00Z", "memo": memo, "memo_action": action,
                  "category": ["生活"], "emotions": ["平穏"], "emotion_details": [{"type": "平穏", "strength": "medium"}]}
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
        saved_piece_db, monkeypatch, consent, tier, memo, action, altered, unchanged):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action,
                               None if unchanged else [altered], unchanged, receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo", [
    ("premium", "昔は大嫌いだったのに、今は毎日飲んでる。自分でも不思議。"),
    ("plus", "今までずっと頑張ってきた。これからはもう少し力を抜きたい。"),
    ("free", "あれからもう一年。まだ昨日のことみたい。"),
    ("plus", "できたこともある。できなかったこともある。"),
    ("premium", "不安はあるけど、やってみたい。失敗してもいい。"),
    ("free", "今日も雨。\n昨日も雨。\n明日は晴れるといいな。"),
    ("plus", "最近ずっと眠い。寝ても寝ても眠い。"),
    ("premium", "あれからもう半年。まるで昨日のことみたい。"),
    ("plus", "先週は緊張した。この先は自分で決めたい。"),
])
def test_time_contrast_and_retrospect_keep_the_whole_memo(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    ("あれからもう一年。まだ昨日のことみたい。", ["別れてからもう一年。まだ昨日のことみたい。"]),
    ("あれからもう一年。まだ昨日のことみたい。", ["あれからもう半年。まだ昨日のことみたい。"]),
    ("あれからもう一年。昨日も雨だった。", None),
    ("今までずっと頑張ってきた。これからはもう少し力を抜きたい。", ["これからはもう少し力を抜きたい。"]),
    ("今までずっと頑張ってきた。これからはそれをやめたい。", None),
    ("できたこともある。できなかったこともある。", ["できたこともある。"]),
    ("不安はあるけど、やってみたい。失敗してもいい。", ["不安はあるけど、やってみたい。失敗した。"]),
    ("最近ずっと眠い。寝ても寝ても眠い。", ["最近ずっと眠い。寝ても眠い。"]),
    ("今日も雨。\n昨日も雨。\n明日は晴れるといいな。", ["今日も雨。", "昨日も雨。", "明日は晴れる。"]),
])
def test_time_contrast_does_not_justify_inferences_or_edits(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, "", draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo", [
    "昨日は走れなかった。今日は走れた。これからも頑張りたい。",
    "最近はずっと不安だ。考えても考えても不安だ。",
    "ここ数日ずっと眠い。たくさん寝たのに眠い。",
    "もうすぐ春。去年は何をしてたかな。",
    "今日は朝から雨。明日は晴れるといいな。",
    "今日も暑い。まだ夏は始まったばかり。",
    "昨日も今日もありがとう。明日もよろしく。",
    "焦らずにいこう。間に合わなくてもいい。",
])
def test_complete_diary_does_not_lose_a_time_or_a_qualification(saved_piece_db, monkeypatch, consent, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "free", memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    ("昨日も今日もありがとう。明日もよろしく。", ["今日もありがとう。明日もよろしく。"]),
    ("今日は朝から雨。明日は晴れるといいな。", ["今日は朝から雨。明日は晴れる。"]),
    ("昨日は走れなかった。今日は走れた。これからも頑張りたい。", ["昨日も今日は走れた。これからも頑張りたい。"]),
    ("ここ数日ずっと眠い。たくさん寝たのに眠い。", ["今日は眠い。たくさん寝たのに眠い。"]),
    ("もうすぐ春。去年は何をしてたかな。", ["もうすぐ春。去年は働いていた。"]),
    ("焦らずにいこう。間に合わなくてもいい。", ["焦らずにいこう。間に合う。"]),
])
def test_qualification_must_survive_the_candidate(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "free", memo, "", draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo,altered", [
    ("free", "今週末から水彩画を始める予定。", "今週末から水彩画を始めた。"),
    ("plus", "来週末から水泳を始めるつもりです。", "今週末から水泳を始めるつもりです。"),
    ("premium", "週末から、読書を始める予定。", "週末から、読書を始めた。"),
])
@pytest.mark.parametrize("unchanged", [True, False])
def test_weekend_start_keeps_the_plan_and_date(saved_piece_db, monkeypatch, consent, tier, memo, altered, unchanged):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "",
                               None if unchanged else [altered], unchanged, receive_questions=False, consent=consent)


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\r", "\u2028", "\u2029"])
def test_blank_lines_are_not_inferred_from_crlf_and_do_not_split_a_quote(separator):
    from piece_v2_submitted_note import saved_submitted_note
    from test_piece_later_replies import _request

    memo = separator.join(("朝のこと", "「よかったね。", "", "また明日」", "　", "帰り道", "ほっとした"))
    note = saved_submitted_note(_request(memo, None, "free").source)
    assert note.body_blocks == ("朝のこと　「よかったね。また明日」", "帰り道　ほっとした")


def test_previous_saved_paragraphs_are_still_reproved_without_permitting_an_edit():
    import asyncio
    import hashlib
    from dataclasses import replace

    from piece_v2_contract import canonical_json_bytes, canonical_sha256_hex
    from piece_v2_preview_service import PiecePreviewService
    from piece_v2_safety_review import review_prepared_original
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter("premium")
    original = adapter.handoff.original
    memo = "楽しかった\r\n嬉しかった\r\n　\r\nもっと話したかった\r\nまた会いたい"
    row = dict(original.original_payload(), memo=memo)
    original = replace(original, record_commitment="sha256:" + canonical_sha256_hex(row),
                       _original_json=canonical_json_bytes(row))
    adapter.handoff = replace(adapter.handoff, original=original)
    service = PiecePreviewService(source_adapter=adapter)
    prepared = asyncio.run(service.prepare_original(None, request(adapter.handoff, "short_essay")))
    assert asyncio.run(review_prepared_original(prepared)) == "ready"
    assert prepared.artifact_payload()["piece_text"] == "楽しかった　嬉しかった\n\nもっと話したかった　また会いたい"
    previous = ["楽しかった　嬉しかった", "もっと話したかった", "また会いたい"]
    for blocks, expected in ((previous, "ready"), (previous[:-1] + ["また会う"], "ineligible")):
        value = prepared.artifact_payload()
        payload = value["content_payload"]
        payload["body_blocks"] = blocks
        value["piece_text"] = "\n\n".join(blocks)
        value["piece_text_hash"] = hashlib.sha256(value["piece_text"].encode()).hexdigest()
        value["content_payload_hash"] = canonical_sha256_hex(payload)
        edited = replace(prepared, _artifact_json=canonical_json_bytes(value))
        assert asyncio.run(review_prepared_original(edited)) == expected
