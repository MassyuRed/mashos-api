"""A second time reference must stand on its own. A field is never partly disclosed."""
import pytest
import test_emlis_two_preparations as questions
from piece_v2_contract import PieceContractError
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


@pytest.mark.parametrize("tier,memo,action,include_action", [
    ("free", "あの時はうまく言えなかったけど、本当はうれしかった。あれから少しずつ前に進めている気がする。今もまだ不安。でも、少し嬉しい。", "帰りに牛乳を買った。", False),
    ("plus", "今日は少し疲れた。寝る前に本を読みたかった。", "でも、結局、本を読めなかった。", True),
    ("premium", "昨夜はあまり眠れなかった。今日は早く帰りたい。", "仕事が終わってから、早く帰った。", True),
    ("plus", "あれから、以前より眠れている気がする。まだ心配。あの頃は素直に話せなかったけど、本当は寂しかった。今は少し安心した。", "", False),
    ("free", "あのときは素直に話せなかったけど、実は寂しかった。今は少し安心した。今日はもう寝よう。", "昼休みに散歩した。", False),
    ("premium", "あれから少しずつ一人で歩けている気がする。今も不安。でも、ちょっとうれしい。明日はゆっくり休みたい。おやすみ。", "朝から仕事をした。", False),
    ("plus", "今日は疲れた。でも、本を読みたかった。", "寝る前に本を読んだ。", True),
])
def test_complete_context_keeps_the_wish_and_only_a_matching_outcome(
        saved_piece_db, monkeypatch, consent, tier, memo, action, include_action):
    expected = [memo, action] if include_action else [memo]
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, expected)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert [slot["literal"] for slot in seen[0]["prepared"]["control"]["field_slots"].values()] == expected
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == "\n\n".join(expected)
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,action,draft", [
    ("今日は疲れた。早く帰りたかった。", "結局、早く帰れなかった。", ["今日は疲れた。早く帰りたかった。", "結局、早く帰らなかった。"]),
    ("あの時は話せなかったけど、本当は悲しかった。それを伝えた。", "朝から仕事をした。", None),
    ("あれから少しずつ前に進めている気がする。今は少し安心した。今日はもう寝よう。", "会社を辞めた。", None),
])
def test_does_not_settle_a_reference_or_replace_inability_with_a_choice(
        saved_piece_db, monkeypatch, consent, memo, action, draft):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, action, draft or [memo])
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


@pytest.mark.parametrize("memo,action,linked", [
    ("明日はゆっくり休みたい。今は眠い。", "今日は休めなかった。", True),
    ("眠れない。今日は少し本を読みたい。", "寝る前に本を読んだ。", True),
    ("今日は疲れた。早く帰ろうと思った。", "結局、早く帰れなかった。", True),
    ("今日は疲れた。早く帰りたい。", "父が早く帰った。", False),
    ("今日は疲れた。早く帰りたい。", "仕事が終わってから、山本が帰った。", False),
    ("早く寝たい。帰りたい。", "早く寝た。", False),
    ("少し疲れた。本を読みたかった。", "手紙を読んだ。", False),
    ("少し疲れた。本を読みたかった。", "本を読んだ。部屋を掃除した。", False),
    ("少し疲れた。本を読みたかった。", "本を読んだ。共有したくない。", False),
])
def test_author_input_requires_one_matching_wish_and_a_complete_action(memo, action, linked):
    from piece_v2_contract import canonical_json_bytes
    from piece_v2_generation import PieceSourceSnapshot
    from piece_v2_linked_diary import linked_diary_fields

    raw = canonical_json_bytes(dict(
        id="trial", memo=memo, memo_action=action, category=["生活"], created_at="2026-12-14T00:00:00Z",
        emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")]))
    source = PieceSourceSnapshot("owner", "trial", "emlis.current_input_bundle.v1",
                                 memo + "\n\n" + action, saved_original_json=raw)
    assert linked_diary_fields(source) == ((memo, action) if linked else None)


@pytest.mark.parametrize("memo,replacement", [
    ("あの頃は素直に言えなかったけど、実は寂しかった。そんな自分も嫌いじゃない。", None),
    ("あの頃は素直に言えなかったけど、実は寂しかった。そんな自分も嫌いじゃない。", "そんな自分も嫌いじゃない。"),
    ("あの頃は素直に言えなかったけど、実は寂しかった。そんな自分も嫌いじゃない。", "あの頃は素直に言えなかったけど、実は寂しかった。そんな自分も好き。"),
])
def test_keep_a_closing_self_appraisal_with_its_own_context(saved_piece_db, monkeypatch, consent, memo, replacement):
    _, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, "", [replacement or memo])
    consent(state['owner'])
    if replacement is None:
        result = _finish_saved_request(saved_piece_db, monkeypatch, state)
        assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == memo
    else:
        with pytest.raises(PieceContractError):
            _finish_saved_request(saved_piece_db, monkeypatch, state)


def test_appraisal_does_not_borrow_another_person_or_field():
    from piece_v2_generation import _diary_thoughts_together

    ending = "そんな自分も嫌いじゃない"
    assert not _diary_thoughts_together(["あの頃は姉が話せなかったけど、実は寂しかった", ending])
    assert not _diary_thoughts_together(["あの頃は素直に言えなかったけど、実は寂しかった", ending], separate_action=True)
