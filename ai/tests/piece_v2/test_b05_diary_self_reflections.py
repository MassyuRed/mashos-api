"""A self-question or evaluation stays in the writer's own voice through SQL."""
import pytest
import test_emlis_two_preparations as questions

import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


@pytest.mark.parametrize("tier,memo", [
    ("free", "去年の今頃は何をしていたんだろう。"),
    ("plus", "あの頃、何を考えていたんだろう。"),
    ("premium", "先週はどこにいたのかな。"),
    ("free", "なぜあの時、断れなかったんだろう。"),
    ("plus", "どうしてあんなことを言っちゃったんだろう。"),
    ("premium", "今、私は何を大事にしたいんだろう。"),
    ("free", "なんであんなに焦ってたんだろう。"),
    ("plus", "今日もよく頑張ったね、自分。"),
    ("premium", "おつかれ、私。"),
    ("free", "今の自分のこと、前より好きかも。"),
    ("plus", "好きなものを好きって言えるようになりたい。"),
    ("premium", "無理なことは無理って言いたい。"),
    ("free", "頑張らなくてもいい日もあるよね。"),
    ("plus", "友達と話すのが怖いときもある。"),
    ("premium", "仕事を頑張った自分に、ちょっとだけご褒美。"),
    ("free", "一人で過ごす時間も、誰かと過ごす時間も、どっちも好き。"),
    ("plus", "楽しいことも、苦しいことも、どちらも大事。"),
    ("premium", "やりたいことと、やらなきゃいけないこと。両方大事。"),
    ("free", "最近、朝起きるのがしんどい。もう少し早く寝ようかな。"),
    ("plus", "なんでだろう。今日はずっと眠い。"),
    ("premium", "なんであんなに迷ってたのかな。"),
    ("free", "なぜあんなに落ち込んでいたんだろう。"),
    ("plus", "一人で読むのも、みんなで読むのも、両方好き。"),
    ("premium", "出かけたかったけど、今日は家でゆっくりしよう。"),
    ("free", "嬉しくても涙が出ることってあるんだな。"),
])
def test_retained_self_reflection(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,action,draft", [
    ("去年の今頃は何をしていたんだろう。", "", ["去年の今頃は旅行をしていた。"]),
    ("あのとき、何を言いたかったんだろう。", "", ["謝りたかった。"]),
    ("あのとき、何を言いたかったんだろう。", "結局、何も言わなかった。", None),
    ("あの頃、妹は何を考えていたんだろう。", "", None),
    ("あの頃、何を考えていたんだろう？", "", None),
    ("なぜあの時、断れなかったんだろう。", "", ["なぜあの時、断ったんだろう。"]),
    ("どうしてあんなことを言ってしまったんだろう。", "", ["あんなことを言って後悔している。"]),
    ("今、私は何を大事にしたいんだろう。", "", ["今、私は家族を大事にしたい。"]),
    ("今の自分、けっこう好きかも。", "", ["今の自分、けっこう好き。"]),
    ("お疲れさま、自分。", "", ["お疲れさま。"]),
    ("今日もよく頑張ったね、自分。", "", ["今日もよく頑張ったね、妹。"]),
    ("好きなものを好きって言えるようになりたい。", "", ["好きなものを好きって言えた。"]),
    ("好きなものを好きって言えるようになりたい。", "結局、好きとは言えなかった。", None),
    ("姉が好きなものを好きって言えるようになりたい。", "", None),
    ("一人でいるのも、人といるのも、どちらも好き。", "", ["一人でいるのが好き。"]),
    ("それも、あれも、どちらも好き。", "", None),
    ("やりたいことと、やらなきゃいけないこと。両方大事。", "", ["やりたいこと。両方大事。"]),
    ("友達と話すのが怖いときもある。", "", ["友達と話すのが怖い。"]),
    ("頑張れない日だってあるよね。", "", ["頑張れない。"]),
    ("なんでだろう。今日はずっと眠い。", "", ["疲れたから今日はずっと眠い。"]),
    ("最近、朝起きるのがしんどい。もう少し早く寝ようかな。", "", ["もう少し早く寝る。"]),
    ("出かけたかったけど、今日は家でゆっくりしよう。", "", ["今日は家でゆっくりしよう。"]),
    ("嬉しくても涙が出ることってあるんだな。", "", ["悲しくて涙が出た。"]),
])
def test_retained_self_reflection_rejects_inference_and_omission(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, action, draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("tier,memo", [
    ("free", "あのとき笑ってごまかさなければよかった。"),
    ("premium", "あの時、言わなければよかったな。"),
    ("plus", "週末、久しぶりに実家に帰ろうかな。"),
    ("premium", "来週末、図書館に行こうかな。"),
    ("free", "眠れない夜は、いつも同じ曲を聴く。"),
    ("plus", "雨の日には、よく好きな本を読む。"),
    ("plus", "来年の今頃、どこで何をしてるんだろう。"),
    ("free", "来月の今ごろはどこで何をやっているのかな。"),
    ("plus", "行けばよかったかな。今さらだけど。"),
    ("premium", "たった一言の「ありがとう」が、こんなにうれしいなんて。"),
    ("free", "周りに合わせて笑うの、そろそろやめたいな。"),
])
def test_diary_keeps_timing_doubt_or_a_habit(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    ("あのとき笑ってごまかさなければよかった。", "あのとき笑ってごまかしてよかった。"),
    ("週末、久しぶりに実家に帰ろうかな。", "週末、久しぶりに実家に帰った。"),
    ("眠れない夜は、いつも同じ曲を聴く。", "眠れない夜は、いつも同じ曲を聴いた。"),
    ("来年の今頃、どこで何をしてるんだろう。", "来年の今頃、結婚しているだろう。"),
    ("行けばよかったかな。今さらだけど。", "行けばよかったかな。"),
    ("たった一言の「ありがとう」が、こんなにうれしいなんて。", "友達に感謝されてうれしい。"),
    ("周りに合わせて笑うの、そろそろやめたいな。", "周りに合わせて笑うのをやめた。"),
    ("あのときそれをしなければよかった。", None),
    ("あのとき妹が言わなければよかった。", None),
])
def test_diary_requires_the_same_whole_thought(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, "", [draft] if draft else None,
                               False, receive_questions=False, consent=consent)
