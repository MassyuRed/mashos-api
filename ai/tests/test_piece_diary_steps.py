"""Keep a first step, a limited attempt and a decision separate from completion."""
import pytest

from piece_v2_contract import PieceContractError
from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('何から手をつけたらいいか分からなくて、', 'まず、やることを紙に書き出した。'),
    ('やることが多すぎて焦っていた。', '今日やることを三つに絞った。'),
    ('忘れそうだったので、', '明日の持ち物をメモしておいた。'),
    ('返事を急かしたくなかったので、', 'もう少し待つことにした。'),
    ('何と返したらいいか迷って、', '返信を書いては消した。'),
    ('言いたいことがうまくまとまらなかった。', '結局、下書きだけ残して送らなかった。'),
    ('久しぶりにピアノを弾きたくなって、', '好きな曲を一曲だけ弾いた。'),
    ('なかなか最後まで弾けなくて、', '苦手なところだけ繰り返し練習した。'),
    ('少しずつ弾けるようになってきた。', '今日は最後まで通して弾けた。'),
    ('読みかけの小説が気になって、', '寝る前に続きを読んだ。'),
    ('続きが気になって眠れなくて、', '結局、最後まで読んでしまった。'),
    ('途中で読むのをやめようか迷った。', 'あと一章だけ読むことにした。'),
    ('通知が気になって集中できなかったので、', 'スマホを別の部屋に置いた。'),
    ('ついスマホを見てしまう。', '作業中は通知を切った。'),
    ('寝る前にスマホを見る時間を減らしたくて、', 'ベッドから離れたところで充電した。'),
    ('いつもより早く目が覚めたので、', '朝のうちに散歩に出た。'),
    ('朝はなかなか起きられなかった。', '目覚ましを止めて二度寝した。'),
    ('明日は早起きしたいから、', 'いつもより早めに布団に入った。'),
    ('何から始めれば良いのか分かりませんでした。', 'まずは、やることに優先順位を付けました。'),
    ('今日はやることが多すぎて', 'ひとまずやることをふたつに絞った'),
    ('忘れたくなかったので、', '週末の予定を手帳に書き留めておきました。'),
    ('返信を催促したくなかった。', '明日まで待つことにしました。'),
    ('どう返せばいいか迷った。', '返信の下書きを保存して、まだ送っていません。'),
    ('もう一度ギターを弾きたくなりました。', 'お気に入りの曲を二曲弾きました。'),
    ('まだうまく弾けませんでした。', '難しい部分をもう一度練習しました。'),
    ('読んでいた漫画の続きが気になりました。', 'あと一話だけ読むことにしました。'),
    ('読むのをやめようか迷って、', '結局、最後まで読みました。'),
    ('ついスマートフォンを見てしまいます。', '仕事中は通知をオフにしました。'),
    ('少し早く起きられたので、', '近所を散歩しました。'),
    ('なかなか起きられませんでした。', 'アラームを止めて、そのまま二度寝してしまいました。'),
    ('明日は早く起きたかったので、', '早くベッドに入りました。'),
])
def test_both_fields_are_required_without_inventing_a_link(tier, memo, action):
    req = _request(memo, action, tier)
    fields = dict(memo_0=memo, memo_action_1=action)
    assert _make_piece(req, fields) == memo + ('\n\n' if memo.endswith('。') else '') + action
    with pytest.raises(PieceContractError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('memo,action,changed', [
    ('続きが気になって、', 'あと一章だけ読むことにした。', 'あと一章だけ読んだ。'),
    ('何と返したらいいか迷って、', '返信を書いては消した。', '返信を書いて送った。'),
    ('言いたいことがまとまらなかった。', '下書きを残して、送らなかった。', '下書きを残して、送れなかった。'),
    ('返信を急かしたくなかった。', 'もう少し待つことにした。', 'もう少し待った。'),
    ('なかなか弾けなくて、', '最後まで弾けなかった。', '最後まで弾けた。'),
    ('やることが多すぎた。', 'やることを二つに絞った。', 'やることを三つに絞った。'),
])
def test_do_not_switch_actor_progress_or_limit(memo, action, changed):
    req = _request(memo, action, 'plus')
    assert linked_diary_fields(req.source) == (memo, action)
    with pytest.raises(PieceContractError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=changed))


@pytest.mark.parametrize('memo,action', [
    ('何から手をつけたらいいか分からなくて、', '何を書いたか覚えていない。'),
    ('何から手をつけたらいいか分からなくて、', '住所を紙に書き出した。'),
    ('何と返したらいいか迷って、', 'やることを紙に書き出した。'),
    ('何と返したらいいか迷って、', '母が返信を書いては消した。'),
    ('何と返したらいいか迷って、', '返信を書いては消した。公開しないで。'),
    ('何と返したらいいか迷って、', '返信を書いては消したそうだ。'),
    ('何と返したらいいか迷って、', '返信を書いては消した。訂正、まだ書いていない。'),
    ('言いたいことがまとまらなくて、', '返信を田中さんに送った。'),
    ('忘れそうだったので、', '明日の診察予定をメモしておいた。'),
    ('通知が気になって、', 'スマホに住所を入力した。'),
    ('明日は早起きしたいから、', 'いつもより早めに病室に入った。'),
    ('返事を急かしたくなかったので、', '下書きを残して送らなかった。'),
    ('久しぶりにギターを弾きたくなって、', 'ピアノを一曲弾いた。'),
    ('なかなか弾けなくて、', 'あと二章だけ読むことにした。'),
    ('読んでいた漫画が気になって、', 'あと一曲だけ弾いた。'),
    ('朝は起きられなかった。', '妹が二度寝した。'),
])
def test_no_new_link_for_another_activity_unresolved_person_or_sensitive_detail(memo, action):
    assert linked_diary_fields(_request(memo, action, 'premium').source) is None


@pytest.mark.parametrize('memo,action,expected', [
    ('何から手をつけたらいいか分からなくて、 ', 'やることを紙に書き出した！',
     '何から手をつけたらいいか分からなくて、やることを紙に書き出した！'),
    ('何と返したらいいか迷って、', '　私は返信を書いては消した。',
     '何と返したらいいか迷って、私は返信を書いては消した。'),
    ('僕は途中で読むのをやめようか迷った。', 'あと一章だけ読むことにした。\n',
     '僕は途中で読むのをやめようか迷った。\n\nあと一章だけ読むことにした。'),
    ('少しずつ弾けるようになってきた！', '私は最後まで通して弾けた！',
     '少しずつ弾けるようになってきた！\n\n私は最後まで通して弾けた！'),
    ('今日はよく晴れていたから、 ', 'シーツを洗って外に干した。',
     '今日はよく晴れていたから、シーツを洗って外に干した。'),
    ('今朝は雨が降っていたので、', '　駅までバスで行った。', '今朝は雨が降っていたので、駅までバスで行った。'),
    ('家ではなかなか集中できなくて、', '私は図書館で課題を進めた！', '家ではなかなか集中できなくて、私は図書館で課題を進めた！'),
])
def test_ignore_only_outer_spacing_after_matching_the_actual_source_fields(memo, action, expected):
    request = _request(memo, action, 'premium')
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action.rstrip('\r\n'))) == expected
    if memo.endswith(' ') or action.startswith('　'):
        with pytest.raises(PieceContractError):
            _make_piece(request, dict(memo_0=memo.strip(), memo_action_1=action.strip()))


@pytest.mark.parametrize('memo,action', [
    ('私は何と返したらいいか迷って、', '　僕は返信を書いては消した。'),
    ('今朝は雨が降っていたので、', '　彼は駅までバスで行った。'),
    ('言いたいことがまとまらなくて、 ', '　私は返信を書いては消した。\n公開しないで。'),
    ('途中で読むのをやめようか迷って、 ', '　私は最後まで読んだ？'),
    ('朝はなかなか起きられなかった。', '　私の妹は二度寝した。'),
])
def test_spacing_cannot_hide_a_second_subject_or_unfinished_action(memo, action):
    assert linked_diary_fields(_request(memo, action, 'premium').source) is None
