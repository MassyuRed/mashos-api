"""Exact, complete everyday utterances and the separately saved event."""
import pytest

from test_piece_later_replies import _make_piece, _request
from piece_v2_linked_diary import linked_diary_fields, standalone_daily_state


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action', [
    ('おなかすいた', 'おにぎりを食べた'),
    ('お腹がすいたなぁ', 'コンビニに寄った'),
    ('今夜はお腹がいっぱい！', 'お弁当を食べた。'),
    ('ねむい…', '二度寝した'),
    ('今朝はちょっとねむい', '少し横になった'),
    ('寝すぎたかも', '昼過ぎに起きた'),
    ('寒すぎる！', 'マフラーを巻いた'),
    ('やっぱり家が一番', '家に帰ってきた'),
    ('なんか疲れたな', '湯船につかった'),
    ('しんどいなあ', '少し横になった'),
    ('ちょっとだけ気分転換', '帰り道に遠回りした'),
    ('なんか、ほっとした', '返事を読んだ'),
    ('しまった、また忘れた', '家まで取りに戻った'),
    ('行くかどうかまだ迷ってる', '返事を明日まで待ってもらった'),
    ('今は決めたくない', '返事を保留にした'),
    ('参加するつもりだった', '結局、断った'),
    ('参加するつもりだった。', '返事を保留したけど、翌日断った。'),
    ('今は決めたくない', '今は保留にした。'),
    ('行くかどうかまだ迷ってる', '最終的に参加した'),
    ('参加するつもりだった', '本屋に寄った。その後、断った。'),
    ('帰ったらすぐ寝たい', '寄り道せずに帰った'),
    ('心配しすぎたかな', 'もう一度確認した'),
    ('もう限界かも', '早めに帰った'),
    ('もう少しここにいたい', '電車を一本見送った'),
    ('お腹いっぱい', ''), ('今日は何もしたくない', ''), ('ちょっと休憩', ''),
    ('明日も早いし、もう寝よう', ''), ('また今度にしよう', ''),
    ('うれしかった😊', ''), ('気持ちいい朝！', ''), ('おなかがすいたなぁ', ''),
])
def test_whole_fields_including_pauses_and_delayed_outcomes(tier, memo, action):
    request = _request(memo, action, tier)
    fields = dict(memo_0=memo)
    if action:
        assert linked_diary_fields(request.source) == (memo, action)
        with pytest.raises(ValueError):
            _make_piece(request, fields)
        fields['memo_action_1'] = action
        with pytest.raises(ValueError):
            _make_piece(request, dict(fields, memo_action_1='誘いを断った'))
    assert _make_piece(request, fields) == '\n\n'.join(fields.values())


@pytest.mark.parametrize('memo', ['おなかすいた', 'ねむい…', 'ちょっと休憩', 'うれしかった😊',
                                  '参加するつもりだった', '行くかどうかまだ迷ってる'])
@pytest.mark.parametrize('action', ['って友達が言った。', 'と書いてあった。', '訂正、昨日の話。', '弟が返事を保留にした。'])
def test_quoted_or_corrected_fragments_do_not_become_a_standalone_entry(memo, action):
    req = _request(memo, action, 'plus')
    assert not linked_diary_fields(req.source)
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('memo', ['姉は疲れた', '誰が忘れた', 'お腹いっぱいだけど', 'ねむい…と思ったら',
                                  'お腹がすいたら', '忘れたのは', '「ほっとした」', '🙂', '公開して'])
def test_new_state_reader_requires_a_complete_self_report(memo):
    assert not standalone_daily_state(memo)
