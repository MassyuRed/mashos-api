"""A pair of diary sentences can carry one thought. Both have to survive."""
import pytest
import test_emlis_two_preparations as questions

import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


@pytest.mark.parametrize("tier,memo", [
    ("free", "何年ぶりだろう。こんなに夢中になったのは。"),
    ("plus", "せっかくの休み。目覚ましをかけずに眠りたい。"),
    ("premium", "今日は何もかも面倒くさい。もう寝よう。"),
    ("free", "ひとりは好き。でも、たまには誰かと話したい。"),
    ("plus", "何ヶ月ぶりかな。こんなに笑ったのは。"),
    ("premium", "いつ以来だろう。こんなにゆっくり過ごしたのは。"),
    ("free", "何日ぶりだろう。こんなにぐっすり眠れたのは。"),
    ("plus", "久しぶりの休日。のんびり過ごしたいな。"),
    ("premium", "明日は休み。時間を気にせずに本を読みたい。"),
    ("free", "やっと週末。朝はゆっくり寝ていたい。"),
    ("premium", "一人の時間も大切。でも、誰かと笑いたい日もある。"),
    ("plus", "迷った。それでも行ってよかった。"),
])
def test_saved_diary_pair_keeps_both_sentences(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("いつ以来だろう。あの人が来たのは。", "", None),
    ("何年ぶりだろう。こんなに夢中になったのは。", "別に行きたくなかった。", None),
    ("今日も面倒くさい。もう寝よう。", "眠れなかった。", None),
    ("それでも行ってよかった。", "", None),
    ("妹は迷った。それでも行ってよかった。", "", None),
    ("迷った。それでも妹が行ってよかった。", "", None),
    ("久しぶりの休日。それを買いたい。", "", None),
    ("一人の時間も大切。でも、妹も誰かと話したい。", "", None),
    ("ひとりは好き。でも、たまには誰かと話したい。", "", ["ひとりは好き。"]),
    ("せっかくの休み。目覚ましをかけずに眠りたい。", "", ["せっかくの休み。目覚ましをかけずに眠った。"]),
    ("何年ぶりだろう。こんなに夢中になったのは。", "", ["何年ぶりだろう。夢中になった。"]),
    ("今日は何もかも面倒くさい。もう寝よう。", "", ["今日は何もかも面倒くさい。もう寝た。"]),
    ("迷った。それでも行ってよかった。", "", ["行ってよかった。"]),
])
def test_diary_pair_needs_both_halves_and_same_voice(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, action, draft, False,
                               receive_questions=False, consent=consent)
