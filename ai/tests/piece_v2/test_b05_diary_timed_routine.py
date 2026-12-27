"""Keep a writer's time reference intact without attaching it to a separate event."""
import pytest
import test_emlis_two_preparations as questions

import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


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
def test_memo_keeps_the_writers_own_time_and_modality(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False, consent=consent)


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
def test_does_not_change_or_guess_a_reference(saved_piece_db, monkeypatch, consent, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", "あれから少しずつ前に進めている気がする。",
                               action, [draft] if draft else None, False, receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "あの時は無理だと思った。今ならできるかもしれない。", ""),
    ("plus", "あの頃は自分にはできないと思っていた。でも、今ならできそうな気がする。", ""),
    ("premium", "あの日はうまく話せなかった。だけど、今なら少し話せるかもしれない。", ""),
    ("free", "あの時は一人では無理だと思った。今なら一人でもできる気がする。", ""),
    ("plus", "あの頃は無理だと思っていたけど、今なら少しできそうな気がする。", ""),
    ("premium", "あの頃はなかなか眠れなかった。けれど、今夜は少し眠れそうな気がする。", "朝から仕事をした。"),
    ("plus", "あの日は不安だった。今夜はぐっすり眠れそうな気がする。", ""),
    ("free", "あの時はできないと思った。今ならできるかもしれない。でも、まだ怖い。", ""),
    ("premium", "あの時はうまく伝えられなかった。でも、今なら伝えられる気がする。", "今朝は散歩した。"),
])
def test_retain_past_doubt_and_qualified_outlook(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("あの時は無理だと思った。今ならできるかもしれない。", "", "今ならできるかもしれない。"),
    ("あの時は無理だと思った。今ならできるかもしれない。", "", "あの時は無理だと思った。今ならできる。"),
    ("あの時は無理だと思った。今ならできるかもしれない。", "", "あの時は無理だと思った。今なら仕事ができるかもしれない。"),
    ("あの頃は自分にはできないと思っていた。でも、今ならできそうな気がする。", "", "前は無理だった。今はできた。"),
    ("あの時は無理だと思った。今ならそれができるかもしれない。", "", None),
    ("あの時は無理だと言われた。今ならできるかもしれない。", "", None),
    ("あの時は無理だと思った。今なら母にもできるかもしれない。", "", None),
    ("あの時は無理だと思った。今ならできるかもしれない。共有しないで。", "", None),
    ("あの時は無理だと思った。今ならできるかもしれない。", "朝から働いた。", None),
    ("あの日は言えなかった。今なら少し話せるかもしれない。", "", None),
    ("あの日はうまく話せなかった。今なら話せる気がする。", "母と話した。", None),
    ("あの頃は眠れなかった。今夜は眠れそうな気がする。", "帰りにそれを買った。", None),
])
def test_outlook_cannot_supply_an_object_speaker_or_success(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, action, [draft] if draft else None,
                               False, receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,eligible", [
    ("あの日は言えなかった。今なら素直に言えるかもしれない。", "帰宅後に掃除をした。", True),
    ("あの時はうまく話せないと思った。でも、今なら話せるかもしれない。", "夜に一人で散歩した。", True),
    ("あの時はうまく話せないと思った。でも、今なら話せるかもしれない。", "夜に母と散歩した。", False),
    ("あの日は言えなかった。今なら素直に言えるかもしれない。", "帰宅後にそれを伝えた。", False),
    ("あの頃は無理だと思った。今ならできる気がする。", "帰宅後に掃除をした。", False),
])
def test_dated_routine_stays_separate(saved_piece_db, monkeypatch, consent, memo, action, eligible):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "free", memo, action, None, eligible,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "あの時は緊張してうまく話せなかった。今なら少し話せる気がする。", ""),
    ("free", "あの時は緊張してうまく話せませんでした。今なら少し話せる気がします。", ""),
    ("plus", "あの頃は不安で眠れませんでしたが、今夜は眠れるかもしれません。", ""),
    ("free", "あの日は忙しくて日記を書けなかったけど、今日は書けるかもしれない。\n", ""),
    ("premium", "あの時は緊張して話せませんでした。\n今なら話せる気がします。\n", ""),
    ("premium", "あの日は忙しくて本を読む時間がありませんでした。今日は少し読めそうです。", ""),
    ("plus", "あの頃は不安でなかなか眠れなかった。でも、今夜は眠れるかもしれない。", ""),
    ("premium", "あの日は忙しくて本を読めなかった。今日は少し読めそうな気がする。", ""),
    ("free", "あの日は恥ずかしくて言えなかった。今なら素直に言えるかもしれない。", ""),
    ("plus", "あの時は怖くて一人では無理だと思った。でも、今なら一人でもできる気がする。", ""),
    ("premium", "あの頃は余裕がなくて心から笑えなかった。今なら笑える気がする。", "朝から働いた。"),
    ("plus", "あの日は疲れて、日記を書けなかった。今日は日記を書けそう。", "帰宅後に掃除をした。"),
    ("free", "あの日は忙しくて本を読む時間がなかった。今日は少し読めそうな気がする。", "帰りに牛乳を買った。"),
    ("premium", "あの時は緊張してうまく話せなかった。今なら少し話せる気がする。でも、まだ怖い。", "今朝は散歩した。"),
])
def test_outlook_keeps_the_written_circumstance(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None,
                               True, receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("あの時は緊張してうまく話せなかった。今なら少し話せる気がする。", "",
     "あの時はうまく話せなかった。今なら少し話せる気がする。"),
    ("あの頃は不安でなかなか眠れなかった。でも、今夜は眠れるかもしれない。", "朝から仕事をした。",
     "あの頃は不安でなかなか眠れなかった。でも、今夜は眠れる。"),
    ("あの日は忙しくて本を読めなかった。今日は少し読めそうな気がする。", "", "今日は少し読めそうな気がする。"),
    ("あの時は怖くて一人では無理だと思った。でも、今なら一人でもできる気がする。", "朝から働いた。", None),
    ("あの日は忙しくて日記を書けなかった。今日は手紙を書けそう。", "", None),
    ("あの日は忙しくて本を読めなかった。今日は少し読めそうな気がする。", "帰りに本を買った。", None),
    ("あの日は忙しくて本を読めなかった。今日は少し読めそうな気がする。", "帰りにそれを買った。", None),
    ("あの日は時間がなくて手紙を書けなかった。今日は少し読めそうな気がする。", "", None),
    ("あの日は忙しくて本を読めませんでした。今日は日記を書けそうです。", "", None),
    ("あの日は忙しくて日記を書けなかったけど、今日は書けるかもしれない。\n", "", "今日は書けます。"),
    ("あの頃は不安で眠れませんでしたが、今夜は眠れるかもしれません。", "", "今夜は眠れます。"),
    ("あの時は彼が緊張してうまく話せなかった。今なら少し話せる気がする。", "", None),
    ("あの時は怖くて一人では無理だと思った。今なら一人でも話せる気がする。", "", None),
])
def test_outlook_cannot_replace_the_circumstance(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, action, [draft] if draft else None,
                               False, receive_questions=False, consent=consent)
