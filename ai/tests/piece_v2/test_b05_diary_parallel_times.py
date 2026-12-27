"""Fit a genuine list of times without removing a single event or caveat."""
import re

import pytest
import test_emlis_two_preparations as questions

from piece_v2_content_policy import ENVELOPES
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, saved_original_short_memo_piece
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_DAY = "朝は仕事。昼は会議。夜は読書。"
_LIST = "朝は仕事、昼は会議、夜は読書。"
_READING = "あの頃は本を読めなかった。今なら少し読めそう。まだ不安。でも、ちょっと楽しみ。"
_FEELINGS = "今日は疲れた。明日のことを考えると少し不安。でも、ちょっと楽しみ。あの時はうまく言えなかった。今なら少し言えそう。"
_ROUTINE = "朝から掃除をした。午後は公園を歩いた。少し疲れた。少し眠い。今日は早く寝たい。"


def _verify_saved(result, memo, expected):
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    text = result["detail"]["piece_text"]
    assert text == result["preview"]["piece_text"] == "\n\n".join(expected)
    assert len(expected) <= 3 and text.count("。") <= ENVELOPES["short_essay"][2]
    assert re.sub(r"[。、\r\n]", "", memo) == re.sub(r"[。、\r\n]", "", text)
    assert result["original"]["memo"] == memo
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("tier,memo,expected", [
    ("free", "今日は休み。午前中は掃除。午後は買い物。夕方は散歩。少し疲れた。ちょっと嬉しい。明日はゆっくり休みたい。",
     ["今日は休み。午前中は掃除、午後は買い物、夕方は散歩。少し疲れた。ちょっと嬉しい。明日はゆっくり休みたい。"]),
    ("plus", _DAY + "\n" + _READING, [_LIST, _READING]),
    ("free", _DAY + "\n" + _READING[:-1], [_LIST, _READING[:-1]]),
    ("plus", "月曜は勤務。火曜は夜勤。水曜は休み\n" + _READING, ["月曜は勤務、火曜は夜勤、水曜は休み", _READING]),
    ("premium", "午前中は授業。午後は練習。夜は勉強。\n" + _FEELINGS,
     ["午前中は授業、午後は練習、夜は勉強。", _FEELINGS]),
    ("free", "昨日は仕事。今日は休み。" + _ROUTINE, ["昨日は仕事、今日は休み。" + _ROUTINE]),
    ("premium", "昨日は夜勤。今日は休み。明日は仕事。\r\n朝は掃除。昼は洗濯。夜は読書。\r\n"
                "あの時はうまく言えなかった。今なら少し言えそう。まだ不安。",
     ["昨日は夜勤、今日は休み、明日は仕事。", "朝は掃除、昼は洗濯、夜は読書。",
      "あの時はうまく言えなかった。今なら少し言えそう。まだ不安。"]),
    ("plus", "月曜日は研修。水曜日は出勤。金曜日は休暇。" + _READING,
     ["月曜日は研修、水曜日は出勤、金曜日は休暇。" + _READING]),
    ("free", _READING + "朝は雨。昼は曇り。夜は晴れ。", [_READING + "朝は雨、昼は曇り、夜は晴れ。"]),
])
def test_retains_model_input_and_dates_through_owner_read(saved_piece_db, monkeypatch, consent, tier, memo, expected):
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", memo.splitlines())
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert [s["literal"] for s in seen[0]["prepared"]["control"]["field_slots"].values()] == memo.splitlines()
    _verify_saved(result, memo, expected)


@pytest.mark.parametrize("memo,expected", [
    ("朝は仕事。\n昼は会議。\n夜は読書。\nあの頃は本を読めなかった。\n今なら少し読めそう。\nまだ不安。\nでも、ちょっと楽しみ。",
     [_LIST, "あの頃は本を読めなかった。今なら少し読めそう。", "まだ不安。でも、ちょっと楽しみ。"]),
    ("朝は掃除。昼は料理。夜は勉強。\n昨日は疲れて絵を描けなかった。\n今なら少し描けそう。\nでも、まだ怖い。\nちょっと嬉しい。",
     ["朝は掃除、昼は料理、夜は勉強。", "昨日は疲れて絵を描けなかった。今なら少し描けそう。", "でも、まだ怖い。ちょっと嬉しい。"]),
    ("朝は仕事\n昼は会議\n夜は読書\nあの頃は本を読めなかった\n今なら少し読めそう\nまだ不安\nでも、ちょっと楽しみ",
     [_LIST.removesuffix("。"), "あの頃は本を読めなかった。今なら少し読めそう", "まだ不安。でも、ちょっと楽しみ"]),
])
def test_grouped_lines_use_the_whole_memo(saved_piece_db, monkeypatch, consent, memo, expected):
    seen, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, "", expected)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert not seen
    _verify_saved(result, memo, expected)


@pytest.mark.parametrize("memo,action,draft", [
    (_DAY + _READING, "", "朝は仕事、夜は読書。" + _READING),
    (_DAY + _READING, "", "朝は会議、昼は仕事、夜は読書。" + _READING),
    (_DAY + _READING, "", _LIST + _READING.replace("読めなかった", "読まなかった")),
    (_DAY + _READING, "", _LIST + _READING.replace("読めそう", "読めた")),
    (_DAY + _READING, "", _LIST + _READING.removesuffix("でも、ちょっと楽しみ。")),
    (_DAY + _READING, "寝る前に本を読んだ。", None),
    (_DAY + _READING, "公開しないで。", None),
    (_DAY + "昼に母が本を読んだ。" + _READING, "", None),
    (_DAY + "家族には言わないで。" + _READING, "", None),
    (_DAY + "これは公開しないで。" + _READING, "", None),
    (_DAY + "あの頃は本を読めなかった。今なら手紙を読めそう。まだ不安。でも、少し嬉しい。", "", None),
    ("朝は仕事。朝は掃除。夜は読書。" + _READING, "", None),
    ("午前は仕事。午前中は掃除。夜は読書。" + _READING, "", None),
    ("夜は仕事。昼は散歩。朝は読書。" + _READING, "", None),
    ("朝は仕事。今日は掃除。金曜日は読書。" + _READING, "", None),
    ("朝は仕事。昼は不安。夜は読書。" + _READING, "", None),
    ("朝は仕事。昼は休まない。夜は読書。" + _READING, "", None),
    ("朝は仕事。\n\n昼は掃除。\n\n夜は読書。\n\n" + _READING, "", None),
    ("朝は仕事。昼は会議。" + _FEELINGS + "少し嬉しい。", "", None),
    ("朝は仕事\n昼は会議\n今日は疲れた\nまだ不安\n少し嬉しい\nでも、少し怖い\nちょっと眠い\nまだ眠い", "", None),
    ("午前中は掃除をした。午後は勉強した。" + _ROUTINE, "", None),
])
def test_no_compression_of_unrelated_sentences_or_partial_accounts(saved_piece_db, monkeypatch, consent, memo, action, draft):
    proposal = [draft] if draft else [s for s in memo.splitlines() if s]
    _, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, action,
                        proposal if not action else {"memo_0": memo, "memo_action_1": action})
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


def test_independent_check_rebuilds_only_the_proved_list():
    memo = _DAY + _READING
    record = dict(id="schedule", memo=memo, memo_action="", category=["生活"], created_at="2026-12-16T00:00:00Z",
                  emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")])
    source = PieceSourceSnapshot("owner", "schedule", "emlis.current_input_bundle.v1", memo,
                                 saved_original_json=canonical_json_bytes(record))
    approved = saved_original_short_memo_piece(source, verbatim_blocks=(_LIST + _READING,))
    assert approved.piece_text == _LIST + _READING
    for forged in (_DAY + _READING, _LIST, _LIST + _READING.replace("不安。", "不安、")):
        assert saved_original_short_memo_piece(source, verbatim_blocks=(forged,)) is None
