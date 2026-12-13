"""Exact, complete diary thoughts through preview, SQL save and re-read."""
import pytest

from test_b05_piece_model_saved_pipeline import _check_saved_short_thought, saved_piece_db  # noqa: F401


@pytest.mark.parametrize('tier,memo,action', [
    ('free', 'まあ、いっか。', ''),
    ('premium', '楽しかったー！', ''),
    ('plus', 'もうちょっとだけ、ここにいたい。', ''),
    ('free', '苦手だった朝の静けさが、最近はけっこう好き。', ''),
    ('premium', '一回くらい自分から誘ってもいいのかも。', ''),
    ('plus', 'この時間がずっと続けばいいのに。', ''),
    ('premium', '行きたい気持ちもあるし、家にいたい気持ちもある。', ''),
    ('plus', '知らない街を歩くのも、悪くなかったな。', '一駅手前で降りた。'),
    ('free', '自分のことを話すのって難しいね。', '面談で言いたかったことをノートに書いた。'),
    ('plus', '人の目を気にしすぎてるのかな。', '投稿を下書きに戻した。'),
    ('premium', '昔は苦手だったのに、今は楽しみ。', '日曜の朝市に申し込んだ。'),
    ('free', '朝から雨。今日はのんびりしよう。', 'コーヒーを淹れた。'),
    ('plus', '「気にしないで」って言われたけど、まだちょっと引っかかる。', ''),
    ('free', 'もう一回やってみようかな。', '道具を机に出した。'),
    ('plus', 'やっぱり、私は朝が好き。', ''),
    ('free', '新しい道を見つけるのって面白いね。', ''),
    ('plus', 'ここにもう少し居たい。', ''),
])
def test_complete_evaluation_keeps_its_entire_wording(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo,action,draft', [
    ('今はここにいたい。', '', ['家にいたい。']),
    ('この時間がずっと続けばいいのに。', '', ['この時間がずっと続く。']),
    ('この時間がずっと続けばいいのに。', '結局、帰ることにした。', None),
    ('行きたい気持ちもあるし、家にいたい気持ちもある。', '', ['家にいたい気持ちもある。']),
    ('「気にしないで」って言われたけど、まだちょっと引っかかる。', '',
     ['「気にしないで」って言ったけど、まだちょっと引っかかる。']),
    ('妹は「気にしないで」って言われたけど、まだちょっと引っかかる。', '', None),
    ('自分のことを話すのって難しいね。', '結局、全部話した。', None),
    ('それを話すのって難しいね。', '', None),
    ('もう一回やってみようかな。', '', ['もう一回やってみた。']),
    ('朝から雪。今日はのんびりしよう。', '', ['朝から雪。今日はのんびりした。']),
])
def test_incomplete_or_altered_diary_does_not_become_a_piece(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)
