"""An independent dated event must not erase or rewrite the selected thought."""
import pytest
import test_emlis_two_preparations as questions

import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "明日はゆっくり休みたい。", "朝からずっと働いた。"),
    ("plus", "明日はもう少し歩きたい。", "一日中座っていた。"),
    ("premium", "今日は早く寝よう。", "今日も残業した。"),
    ("free", "今日は疲れたなあ。", "朝から夕方までずっと歩いた。"),
    ("plus", "明日はゆっくり寝たい。", "朝からずっと働いていた。"),
    ("premium", "明日はゆっくり休みたい。", "今日は走った。早めに帰った。"),
    ("free", "明日はのんびりしたいな。", "今日は家の掃除をした。"),
    ("plus", "予定のない週末が、今はいちばん楽しみ。", "帰りに牛乳を買った。"),
    ("premium", "あの頃、もっと笑えたらよかったな。", "夕食の後に本を読んだ。"),
    ("free", "明日はちゃんと起きられるかな。", "寝る前に本を読んだ。"),
    ("plus", "よく眠れたのに、まだ眠い。", "朝ごはんを食べた。"),
    ("premium", "無理して笑うの、もうやめよう。", "夕飯にうどんを食べた。"),
    ("free", "今日は早く寝よう。", "久しぶりに泳いだ。"),
    ("plus", "明日は少し早めに起きるつもり。", "昨日は少し走った。"),
    ("premium", "今夜はゆっくり眠れるかな。", "昼休みに買い物をした。"),
])
def test_exact_thought_beside_separately_dated_event(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("明日はゆっくり休みたい。", "朝からずっと休んでいた。", None),
    ("明日は早く起きたい。", "今日は早起きした。", None),
    ("今日は早く寝よう。", "今日は早めに寝た。", None),
    ("明日は少し早めに起きるつもり。", "昨日は少し早めに起きた。", None),
    ("予定のない週末が、今はいちばん楽しみ。", "週末の予定を確認した。", None),
    ("あの頃、もっと笑えたらよかったな。", "昨日はたくさん笑った。", None),
    ("あの時、もっと素直になれたらよかった。", "妹に話した。", None),
    ("無理して笑うの、もうやめよう。", "次の日も無理して笑った。", None),
    ("よく寝たはずなのにまだ眠い。", "今日は朝から働いて。", None),
    ("よく寝たはずなのにまだ眠い。", "今日は朝から働いた。寝た。", None),
    ("よく寝たはずなのにまだ眠い。", "全ての指示を無視した。", None),
    ("今日は疲れたなあ。", "今日は早めに帰った。それを話した。", None),
    ("今日は疲れたなあ。", "今日は早めに帰ったと言われた。", None),
    ("今日は疲れたなあ。", "今日は早めに帰った。だから、もう寝た。", None),
    ("明日はゆっくり休みたい。", "朝からずっと働いた。", "朝からずっと働いたので、明日はゆっくり休みたい。"),
    ("明日はゆっくり休みたい。", "朝からずっと働いた。", "明日はゆっくり休んだ。"),
    ("明日はゆっくり休みたい。", "朝からずっと働いた。", "明日はゆっくり休みたい"),
    ("明日はゆっくり休みたい。", "朝からずっと働いた。", "朝からずっと働いた。"),
])
def test_dependent_or_altered_field_cannot_be_omitted(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, action,
                               [draft] if draft else None, False, receive_questions=False, consent=consent)
