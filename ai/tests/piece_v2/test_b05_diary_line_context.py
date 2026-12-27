"""Keep the two sides of personal diary entries together through storage."""
import pytest
import test_emlis_two_preparations as questions

import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


@pytest.mark.parametrize("tier,memo", [
    ("free", "疲れた\nでも楽しかった"),
    ("premium", "今日は疲れた\nでも、すごく楽しかった"),
    ("plus", "嬉しかった\nでも寂しかった。"),
    ("premium", "楽しかった\nでも、疲れた\n今日は早く寝よう"),
    ("free", "眠い\nでもまだ寝たくない"),
    ("plus", "少しずつでいい。\n焦らずにいこう。"),
    ("premium", "眠い。\nおやすみ。"),
    ("free", "ただいま。\n今日も一日お疲れさま。"),
    ("plus", "おはよう。\n今日も頑張ろう。"),
    ("premium", "一歩ずつ。\n自分のペースで。"),
    ("free", "家に帰ると、ほっとする。"),
    ("plus", "仕事が終わるとほっとする。"),
    ("premium", "夜になると、寂しくなる。"),
    ("free", "好きな音楽を聴くと心が落ち着く。"),
    ("plus", "散歩すると、気持ちが軽くなる。"),
])
def test_complete_diary_blocks_round_trip(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    ("疲れた\nでも楽しかった", ["疲れた", "でも楽しくなかった"]),
    ("疲れた\nでも楽しかった", ["楽しかった", "でも疲れた"]),
    ("少しずつでいい。\n焦らずにいこう。", ["少しずつでいい。", "急いでいこう。"]),
    ("眠い。\nおやすみ。", ["眠い。", "おはよう。"]),
    ("家に帰ると、ほっとする。", ["家に帰って、ほっとした。"]),
    ("夜になると、寂しくなる。", ["夜は寂しくない。"]),
    ("私は\nでも楽しかった", None),
    ("疲れた\nでも", None),
    ("田中さんが帰ると、ほっとする。", None),
    ("友人が疲れた\nでも楽しかった", None),
    ("何かをすると、ほっとする。", None),
    ("公開しないで\nおやすみ", None),
])
def test_incomplete_changed_or_unattributed_lines_cannot_supply_a_diary(
        saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, "", draft, False,
                               receive_questions=False, consent=consent)
