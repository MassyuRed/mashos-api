"""Read a written て or で across the diary fields, keeping the author's actual choice."""
import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('今日は時間に余裕があって、', '一駅分歩いた。'),
    ('気力が残っていなくて、', '夕飯はお弁当にした。'),
    ('天気がよくて、', '近所を散歩した。'),
    ('電車が遅れていて、', '別の路線で帰った。'),
    ('席に座りたくて、', '一本遅い電車に乗った。'),
    ('気持ちを整理したくて、', '日記を書いた。'),
    ('今日は疲れていて、', '出かけずに家でゆっくりした。'),
    ('今の気持ちを忘れたくなくて、', 'ノートに書き留めた。'),
    ('新しいバッグを買うか悩んで、', '結局、買わなかった。'),
    ('今すぐ返信するか迷って、', '下書きだけ書いた。'),
    ('朝の空気を吸いたくて、', '川沿いを散歩した。'),
    ('予算に余裕がなくて、', '新しい靴を買うのをやめた。'),
    ('新しい靴を買うか迷っていて', '試着だけした'),
    ('帰りに寄り道するか悩んで', 'まだ決めていない'),
    ('明日の出発が早くて', '夜のうちに荷物をまとめた'),
    ('今日は元気で、', '図書館まで歩いて行った。'),
])
def test_link_requires_both_whole_fields(memo, action, tier):
    request = _request(memo, action, tier)
    assert linked_diary_fields(request.source) == (memo, action)
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + action
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))


@pytest.mark.parametrize('memo,action,altered', [
    ('返信するか迷って、', '下書きだけ書いた。', '返信した。'),
    ('新しいバッグを買うか悩んで、', '結局、買わなかった。', '結局、買った。'),
    ('席に座りたくて、', '一本遅い電車に乗った。', '一本早い電車に乗った。'),
    ('気持ちを整理したくて、', '日記を書いた。', '日記を書いて気持ちが整理できた。'),
    ('靴を買うか迷っていて、', 'まだ決めていない。', '靴を買うのをやめた。'),
])
def test_matching_vocabulary_is_not_permission_to_rewrite(memo, action, altered):
    request = _request(memo, action, 'plus')
    assert linked_diary_fields(request.source) == (memo, action)
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=altered))


@pytest.mark.parametrize('memo,action', [
    ('今日は元気だって、', '図書館まで歩いて行った。'),
    ('天気がよくて、', '散歩したと聞いた。'),
    ('天気がよくて、', '近所の佐藤さんと散歩した。'),
    ('天気がよくて、', '母が近所を散歩した。'),
    ('気持ちを整理したくて、', '秘密の住所を手帳に書いた。'),
    ('気持ちを整理したくて、', '日記を書いたのは姉だった。'),
    ('席に座りたくて、', '日記を書いた。'),
    ('席に座りたくて、', '一本遅い電車に乗るつもりだった。'),
    ('今すぐ返信するか迷って、', '下書きだけ書いた。訂正、送信した。'),
    ('靴を買うか悩んで、', '結局、'),
    ('頭が痛くて、', '家で休んだ。'),
    ('今日は元気で、', '薬を飲んだ。'),
    ('明日の出発が早くて、', '母の病院の予約を確認した。'),
])
def test_no_detached_qualification_or_disclosure(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None
