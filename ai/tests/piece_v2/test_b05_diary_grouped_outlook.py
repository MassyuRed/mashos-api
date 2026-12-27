"""Keep complete tentative thoughts, mixed reactions and the writer's actual outcome."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import PieceContractError
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _finish_saved_request, _prepare

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


def _assert_saved(result, memo, action, expected):
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == "\n\n".join(expected)
    assert (result["original"]["memo"], result["original"]["memo_action"]) == (memo, action)
    assert result["source_unchanged"] and result["emlis_unchanged"]
    assert result["quota_consumptions"] == 1


@pytest.mark.parametrize("tier,memo,action,linked", [
    ("free", "あの日は忙しくて絵を描けなかった。今なら少し描けそう。まだ不安。でも、ちょっと楽しみ。", "", False),
    ("plus", "昨日は疲れて日記を書けなかった。今日は少し書けそう。まだ眠い。でも、少し楽しみ。",
     "寝る前に日記を書いた。", True),
    ("premium", "あの頃は本を読む時間がなかった。今なら少し読めそう。まだ不安。でも、少し嬉しい。",
     "帰宅後に本を読んでみた。", True),
    ("free", "あの頃は緊張して話せなかった。今なら少し話せる気がする。まだ怖い。でも、少し嬉しい。",
     "帰りに牛乳を買った。", False),
    ("plus", "昨日は日記を書けなかったけど、今なら書けそう。でも、まだ不安。少し楽しみ。",
     "日記を書けなかった。", True),
    ("free", "今日は疲れた。\n早く寝たい。", "早く寝た。", True),
])
def test_outlook_and_each_reaction_survive_the_model(saved_piece_db, monkeypatch, consent, tier, memo, action, linked):
    expected = memo.splitlines() + ([action] if linked else [])
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, expected)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    _assert_saved(result, memo, action, expected)
    slots = seen[0]["prepared"]["control"]["field_slots"]
    assert [slot["literal"] for slot in slots.values()] == expected
    if action and not linked:
        assert action not in seen[0]["messages"][1]["content"]


@pytest.mark.parametrize("tier,memo,action,expected", [
    ("free", "あの日は忙しくて絵を描けなかった。\n今なら少し描けそう。\nまだ不安。\nでも、ちょっと楽しみ。", "",
     ["あの日は忙しくて絵を描けなかった。今なら少し描けそう。", "まだ不安。でも、ちょっと楽しみ。"]),
    ("plus", "昨日は疲れて日記を書けなかった。\n今日は少し書けそう。\nまだ眠い。", "寝る前に日記を書いた。",
     ["昨日は疲れて日記を書けなかった。今日は少し書けそう。", "まだ眠い。", "寝る前に日記を書いた。"]),
    ("premium", "あの頃は本を読む時間がなかった。\r\n今なら少し読めそう。\r\n\r\nまだ不安。\r\nでも、少し嬉しい。",
     "帰宅後に本を読んでみた。", ["あの頃は本を読む時間がなかった。今なら少し読めそう。", "まだ不安。でも、少し嬉しい。",
                          "帰宅後に本を読んでみた。"]),
    ("free", "あの頃は手紙を書けなかった\n今なら少し書ける気がする\nでも、まだ怖い", "手紙を書けませんでした",
     ["あの頃は手紙を書けなかった。今なら少し書ける気がする", "でも、まだ怖い", "手紙を書けませんでした"]),
    ("plus", "あの時は不安で眠れなかった。\n今夜は少し眠れそう。\n少し安心した。\nでも、まだ不安。",
     "朝から仕事をした。", ["あの時は不安で眠れなかった。今夜は少し眠れそう。", "少し安心した。でも、まだ不安。"]),
    ("premium", "昨日は日記を書けなかった。\n今日は書けそう。\n少し嬉しい。\nまだ不安。\nでも、ちょっと楽しみ。",
     "日記を書けなかった。", ["昨日は日記を書けなかった。今日は書けそう。", "少し嬉しい。まだ不安。でも、ちょっと楽しみ。",
                     "日記を書けなかった。"]),
    ("plus", "昨夜はあまり眠れなかった。\nまだ眠い。\n今日は早く寝たい。", "早く寝られなかった。",
     ["昨夜はあまり眠れなかった。まだ眠い。", "今日は早く寝たい。", "早く寝られなかった。"]),
    ("premium", "少し疲れた。\nちょっと眠い。\nでも、本を読みたい。\n少し楽しみ。", "寝る前に本を読んだ。",
     ["少し疲れた。ちょっと眠い。", "でも、本を読みたい。少し楽しみ。", "寝る前に本を読んだ。"]),
])
def test_extra_lines_group_only_inside_thought(saved_piece_db, monkeypatch, consent, tier, memo, action, expected):
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, expected)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert not seen
    _assert_saved(result, memo, action, expected)


@pytest.mark.parametrize("memo,action", [
    ("あの時は日記を書けなかった。\n今なら日記を書ける気がする。\nでも、まだ不安。", "手紙を書けた。"),
    ("あの時は日記を書けなかった。\n今なら日記を書ける気がする。\nでも、まだ不安。", "母が日記を書けた。"),
    ("あの時は無理だと思った。\n今ならできるかもしれない。\n少し楽しみ。", "手紙を書けた。"),
    ("あの頃は本を読む時間がなかった。\n今なら少し読めそう。\nまだ不安。\nでも、少し嬉しい。",
     "帰宅後に本を読んでみた。\n他の人には言わないで。"),
    ("昨日は日記を書けなかった。\n今日は書けそう。\n少し嬉しい。\nここから先は公開しないで。", "日記を書けた。"),
    ("昨日は日記を書けなかった。\n今日は書けそう。\n少し嬉しい。\nまだ不安。\nでも、ちょっと楽しみ。\n少し眠い。",
     "日記を書けなかった。"),
    ("少し疲れた。\nちょっと眠い。\nでも、本を読みたい。\n少し楽しみ。", "寝る前に手紙を読んだ。"),
    ("少し疲れた。\nちょっと眠い。\nでも、本を読みたい。\n少し楽しみ。", "母が寝る前に本を読んだ。"),
    ("少し疲れた。\nちょっと眠い。\nでも、本を読みたい。\n手紙を書きたい。", "寝る前に本を読んだ。"),
])
def test_grouping_does_not_complete_or_truncate_an_unclear_record(saved_piece_db, monkeypatch, consent, memo, action):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, action, memo.splitlines())
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
