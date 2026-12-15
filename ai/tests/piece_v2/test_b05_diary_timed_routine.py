"""Keep a writer's time reference intact without attaching it to a separate event."""
import pytest

from test_b05_piece_model_saved_pipeline import _check_saved_short_thought, saved_piece_db  # noqa: F401


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "あの時は上手く伝えられなかったけど、本当は嬉しかった。今でもうれしい。", "朝からずっと働いた。"),
    ("plus", "あれから少しずつ前に進めている気がする。", "帰りに牛乳を買った。"),
    ("premium", "あれから少しずつ前に進めている気がする。まだ不安。でも、ちょっとうれしい。", "帰りにパンを買った。"),
    ("free", "あれから、私は以前より自分で決められてる気がする。", "今日の夕方に散歩した。"),
    ("plus", "あのときは素直に言えなかったけど、本当はうれしかった。今もうれしい。", "朝から仕事をした。"),
    ("premium", "あの日は素直に話せなかったけど、実は寂しかった。", "朝からずっと働いた。"),
    ("free", "あれから少しずつ前に進めている気がする。", "帰りにスーパーで買い物をした。"),
    ("plus", "まだ不安だけど、少しずつ前に進めそう。", ""),
    ("premium", "今日はもういいかな。明日また頑張ろう。", ""),
])
def test_memo_keeps_the_writers_own_time_and_modality(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize("action,draft", [
    ("会社を辞めた。", None),
    ("朝から会社を辞めた。", None),
    ("母と帰りに牛乳を買った。", None),
    ("帰りに牛乳を買った。妹に相談した。", None),
    ("あの時、帰りに牛乳を買った。", None),
    ("だから、帰りに牛乳を買った。", None),
    ("帰りにそれを買った。", None),
    ("帰りに牛乳を買った。", "牛乳を買ってから、少しずつ前に進めている気がする。"),
    ("帰りに牛乳を買った。", "あれから少しずつ前に進めている。"),
    ("帰りに牛乳を買った。", "少しずつ前に進めている気がする。"),
])
def test_does_not_change_or_guess_a_reference(saved_piece_db, monkeypatch, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", "あれから少しずつ前に進めている気がする。",
                               action, [draft] if draft else None, False, receive_questions=False)
