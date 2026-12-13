"""An unchanged diary may express a contrast, condition, or prospect."""
import pytest

from test_b05_piece_model_saved_pipeline import _check_saved_short_thought, saved_piece_db  # noqa: F401


@pytest.mark.parametrize("tier,memo", [
    ("free", "今日は早く帰るつもりだったのに、気づけばこんな時間。"),
    ("plus", "あのときはうまく言えなかったけど、本当はうれしかった。"),
    ("premium", "少し休んだら、また頑張れそう。"),
    ("free", "うれしいけど、なんだか泣きそう。"),
    ("plus", "なんでもないことでイライラしてしまう。"),
    ("premium", "気にしないようにしても、やっぱり気になる。"),
    ("free", "考えれば考えるほど、分からなくなる。"),
    ("plus", "何をやってもうまくいかない日ってあるよね。"),
    ("premium", "昨日は眠れなかったけど、今日はぐっすり眠れそう。"),
    ("free", "早く寝る予定だったけれど、気がついたらもう朝。"),
    ("plus", "あの日は素直に話せなかったけど、実は寂しかった。"),
    ("premium", "ちょっと寝たら、また歩けそう。"),
    ("free", "小さなことに動揺してしまった。"),
    ("plus", "何をしても集中できない日もある。"),
])
def test_complete_contrast_keeps_scope(saved_piece_db, monkeypatch, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False)


@pytest.mark.parametrize("memo,draft", [
    ("少し休んだら、また頑張れそう。", ["また頑張った。"]),
    ("昨日は眠れなかったけど、今日はぐっすり眠れそう。", ["今日はぐっすり眠れた。"]),
    ("昨日は眠れなかったけど、今日はぐっすり眠れそう。", ["昨日は眠れたけど、今日はぐっすり眠れそう。"]),
    ("考えれば考えるほど、分からなくなる。", ["考えれば考えるほど、分かる。"]),
    ("うれしいけど、なんだか泣きそう。", ["うれしいけど、泣きそう。"]),
    ("あのときはうまく言えなかったけど、本当はうれしかった。", ["本当はうれしかった。"]),
    ("あのときはそれを言えなかったけど、本当はうれしかった。", None),
    ("あの時は田中が話せなかったけど、私は嬉しかった。", None),
    ("彼が休んだら、また頑張れそう。", None),
    ("友人はうれしいけど、なんだか泣きそう。", None),
    ("何をしても、うまくいかない日って。", None),
    ("公開しないで、気づけばこんな時間。", None),
])
def test_no_inferred_completion_or_changed_memo(saved_piece_db, monkeypatch, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, "", draft, False,
                               receive_questions=False)


def test_condition_by_itself_cannot_supply_the_result():
    from piece_v2_generation import _intact_diary_thought

    for words in ("少し休んだら、", "考えれば考えるほど、", "昨日は眠れなかったけど、今日は"):
        assert not _intact_diary_thought(words)
