"""An unchanged diary may express a contrast, condition, or prospect."""
import pytest
import test_emlis_two_preparations as questions

import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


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
def test_complete_contrast_keeps_scope(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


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
def test_no_inferred_completion_or_changed_memo(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, "", draft, False,
                               receive_questions=False, consent=consent)


def test_condition_by_itself_cannot_supply_the_result():
    from piece_v2_generation import _intact_diary_thought

    for words in ("少し休んだら、", "考えれば考えるほど、", "昨日は眠れなかったけど、今日は"):
        assert not _intact_diary_thought(words)


@pytest.mark.parametrize("tier,memo", [
    ("free", "今日は眠い。明日はちゃんと起きられるかな。"),
    ("plus", "少し休んだら、また頑張れそう。今日はもう寝よう。"),
    ("premium", "考えれば考えるほど、分からなくなる。少し休もう。"),
    ("free", "無理して笑うの、もうやめよう。明日はゆっくり休みたい。"),
    ("plus", "昨日は眠れなかったけど、今日はぐっすり眠れそう。明日は早く起きたい。"),
    ("premium", "気にしないようにしても、やっぱり気になる。どうしてだろう。"),
    ("free", "少し休んだら、また頑張れそう。明日はちゃんと起きられるかな。"),
    ("plus", "今日は疲れた\n少し休んだら、また頑張れそう"),
    ("premium", "少し休んだら、また頑張れそう。\n今日はもう寝よう。"),
    ("free", "あのときはうまく言えなかったけど、本当はうれしかった。今でも嬉しい。"),
    ("plus", "今日はぐっすり眠れそう。明日はちゃんと起きられるかな。"),
    ("premium", "今日は疲れた。少し休んだら、また頑張れそう。今日はもう寝よう。"),
    # Existing paths can keep explicit third-person accounts unchanged.
    ("plus", "健太が疲れた。少し休んだら、また頑張れそう。"),
    ("plus", "少し休んだら、また頑張れそう。今日はもう寝ようと聞いた。"),
])
def test_complete_diary_with_another_thought_rereads_in_order(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    ("少し休んだら、また頑張れそう。今日はもう寝よう。", ["今日はもう寝よう。"]),
    ("少し休んだら、また頑張れそう。今日はもう寝よう。", ["少し休んだら、また頑張った。今日はもう寝よう。"]),
    ("今日は眠い。明日はちゃんと起きられるかな。", ["今日は眠い。明日はちゃんと起きられる。"]),
    ("今日は眠い。明日はちゃんと起きられるかな。", ["今日は眠いから、明日はちゃんと起きられるかな。"]),
    ("今日は疲れた\n少し休んだら、また頑張れそう", ["少し休んだら、また頑張れそう", "今日は疲れた"]),
    ("気にしないようにしても、やっぱり気になる。どうしてだろう。", ["気にしないようにしても、やっぱり気になる。心配だからだ。"]),
    ("あのときはうまく言えなかったけど、本当はうれしかった。今でも嬉しい。", ["今でも嬉しい。"]),
    ("あのときはうまく言えなかったけど、本当はうれしかった。それは今でも嬉しい。", None),
    ("少し休んだら、また頑張れそう。明日はちゃんと。", None),
    ("今日は眠い。母は明日ちゃんと起きられるかな。", None),
    ("健太が疲れた。少し休んだら、また頑張れそう。", ["私が疲れた。少し休んだら、また頑張れそう。"]),
    ("少し休んだら、また頑張れそう。共有しよう。", None),
    ("少し休んだら、また頑張れそう。今日はもう寝ようと聞いた。", ["少し休んだら、また頑張れそう。今日はもう寝よう。"]),
])
def test_diary_neighbors_do_not_authorize_omission_or_inference(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, "", draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo", [
    ("free", "あれから、少しずつ前に進めている気がする。"),
    ("plus", "あの日から、前よりも眠れていない気がします。"),
    ("premium", "あの頃から少しずつ一人で歩けてきたかもしれない。"),
    ("free", "あれから、私は以前より自分で決められてる気がする。"),
])
def test_ongoing_impression_does_not_name_the_unnamed_event(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("あれから、少しずつ前に進めている気がする。", "", ["あれから、少しずつ前に進めている。"]),
    ("あれから、少しずつ前に進めている気がする。", "", ["転職してから、少しずつ前に進めている気がする。"]),
    ("あの日から、前よりも眠れていない気がします。", "", ["あの日から、前よりも眠れている気がします。"]),
    ("あれから、少しずつ前に進めている気がする。", "会社を辞めた。", None),
    ("あれから、少しずつ前に。", "", None),
    ("あれから、妹は少しずつ歩けている気がする。", "", None),
    ("あれから、少しずつそれを読めている気がする。", "", None),
    ("あれから、少しずつ前に進めている気がする。", "", ["少しずつ前に進めている気がする。"]),
])
def test_since_then_does_not_supply_or_discard_context(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, action, draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo,action", [
    ("free", "よく眠れたのに、まだ眠い。今日はもう寝よう。", "朝からずっと働いた。"),
    ("plus", "少し休んだら、また頑張れそう。今日は早めに寝たいな。", "今日は買い物をした。"),
    ("premium", "今日は眠い。明日はちゃんと起きられるかな。", "帰りに牛乳を買った。"),
    ("free", "よく眠れたのに、まだ眠い。\n今日はもう寝よう。", "朝からずっと働いた。"),
    ("plus", "一人は好き。でも、たまには誰かと話したい。", "帰りに牛乳を買った。"),
    ("premium", "気にしないようにしても、やっぱり気になる。どうしてだろう。", "今日は家の掃除をした。"),
    ("free", "よく眠れたのに、まだ眠い。今日は早く寝よう。明日はちゃんと起きられるかな。", "昨日はたくさん歩いた。"),
    ("plus", "明日はちゃんと笑えるかな。今日はもう寝よう。おやすみなさい。", ""),
    ("premium", "あれから少しずつ前に進めている気がする。まだ不安。でも、ちょっとうれしい。", ""),
    ("free", "あれからちょっとずつ一人で歩けている気がします。今日は疲れた。まだ眠い。明日は休みたい。", ""),
    ("plus", "あれから、前よりも眠れていない気がする。ちょっと不安。でも、少し安心した。早く寝よう。", ""),
    ("premium", "今日はすごく楽しかった！いっぱい笑った。まだ帰りたくない。もう少しここにいたい。", ""),
    ("free", "少し休んだら、また頑張れそう。今日は早めに寝たいな。明日も頑張ろう。おやすみ。", ""),
    ("plus", "よく寝たはずなのに、まだ眠い。今日はちゃんと休みたいな。明日はちゃんと起きられるかな。おやすみ。", ""),
    ("premium", "少し休んだら、また頑張れそう。今夜は早く寝たいな。早く元気になりたい。明日はきっと大丈夫。", ""),
    ("free", "あれから、少しずつ前に進めている気がする。今もまだ不安だ。だけど、少し嬉しい。明日は休みたい。今日はもう寝よう。おやすみ。", ""),
])
def test_full_diary_keeps_its_own_order_and_modality(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("よく眠れたのに、まだ眠い。今日はもう寝よう。", "今夜はもう寝た。", None),
    ("明日はちゃんと笑えるかな。今日はもう寝よう。", "今日は笑った。", None),
    ("少し休んだら、また頑張れそう。今夜は早く寝よう。", "少し休んだ。", None),
    ("少し休んだら、また頑張れそう。今夜は早く寝よう。", "今日は家の掃除をした。明日は休んだ。", None),
    ("今日は眠い。明日はちゃんと起きられるかな。", "それを買った。", None),
    ("今日は眠い。明日はちゃんと起きられるかな。", "今日は投稿した。", None),
    ("今日は眠い。明日はちゃんと起きられるかな。", "母が掃除をした。", None),
    ("今日は眠い。明日はちゃんと起きられるかな。", "だから、早く寝た。",
     ["今日は眠い。明日はちゃんと起きられるかな。", "だから、早く寝なかった。"]),
    ("少し寝たら、また歩けそう。田中が帰りたいな。", "", None),
    ("あれから少しずつ前に進めている気がする。まだ不安。", "会社を辞めた。", None),
    ("あれから、少しずつ前に進めている気がする。まだ不安。それを決めたい。", "", None),
    ("あれから、少しずつ前に進めている気がする。まだ不安。でも、妹はうれしい。", "", None),
    ("あれから、少しずつ前に進めている気がする。まだ不安。でも、少し。", "", None),
    ("あれから、少しずつ前に進めている気がする。今日は共有しよう。", "", None),
    ("よく眠れたのに、まだ眠い。今日はもう寝よう。", "朝からずっと働いた。", ["今日はもう寝よう。"]),
    ("少し休んだら、また頑張れそう。\n今日は早めに寝たいな。", "今日は買い物をした。",
     ["今日は早めに寝たいな。", "少し休んだら、また頑張れそう。"]),
    ("今日は眠い。明日はちゃんと起きられるかな。", "帰りに牛乳を買った。",
     ["帰りに牛乳を買ったから、今日は眠い。明日はちゃんと起きられるかな。"]),
    ("一人は好き。でも、たまには誰かと話したい。", "帰りに牛乳を買った。", ["一人は好き。でも、誰かと話した。"]),
    ("今日はすごく楽しかった！いっぱい笑った。まだ帰りたくない。もう少しここにいたい。", "",
     ["今日はすごく楽しかった！いっぱい笑った。まだ帰りたくない。もう少し公園にいたい。"]),
    ("あれから、前よりも眠れていない気がする。ちょっと不安。でも、少し安心した。早く寝よう。", "",
     ["あれから、前よりも眠れている気がする。ちょっと不安。でも、少し安心した。早く寝よう。"]),
    ("少し休んだら、また頑張れそう。母に「きっと大丈夫」と言われた。", "",
     ["少し休んだら、また頑張れそう。明日はきっと大丈夫。"]),
    ("少し休んだら、また頑張れそう。明日はきっと大丈夫。", "", ["少し休んだら、また頑張れそう。明日は大丈夫。"]),
])
def test_full_diary_cannot_supply_missing_or_related_context(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, action, draft, False,
                               receive_questions=False, consent=consent)
