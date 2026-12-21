"""Keep each completed action, without supplying the missing thought."""
from dataclasses import replace

import pytest

from piece_v2_generation import saved_original_literal_piece, saved_original_short_memo_piece
from test_piece_later_replies import _make_piece, _request


def _actions(action, tier):
    # An empty memo contributes neither text nor a paragraph separator.
    req = _request('', action, tier)
    return replace(req, source=replace(req.source, original_text=action))


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('action', [
    '家でお茶をいれた\n本を読んだ', '散歩に出た\nおやつを食べた',
    '早めに寝た\nたっぷり眠った', '早めに本を閉じた\n寝た',
    '本を読んだ\n少し休んだ', 'こたつで寝た\n牛乳をあたためた',
    '洗濯物をたたんだ\nお風呂に入った', '洗い物をした\n机を拭いた',
    '早めに本を閉じた\nお茶をいれた', 'お茶をいれた。早めに寝た',
    '窓を閉めた。お茶をいれた', '昼寝した\nパンを買った',
])
def test_completed_actions_keep_the_written_stops_and_breaks(tier, action):
    request = _actions(action, tier)
    blocks = action.splitlines()
    fields = {f'memo_action_{i}': line + ('。' if tier == 'plus' else '')
              for i, line in enumerate(blocks)}
    assert _make_piece(request, fields) == '\n\n'.join(blocks)


@pytest.mark.parametrize('action', [
    'お茶をいれた', '傘を買った', '早めに本を閉じた', '散歩した',
    '美容室を予約した', '玄関の花を替えた', '友達を待った',
])
def test_single_action_has_the_same_text_in_literal_and_model_paths(action):
    request = _actions(action, 'premium')
    assert saved_original_literal_piece(request.source).body_blocks == (action,)
    assert _make_piece(request, {'memo_action_0': action}) == action


@pytest.mark.parametrize('line', [
    'お茶を', '飲みたい', 'たぶん寝る', '寝たけど', '何を食べた', 'そこに行った',
    'もし帰ったら寝た', '友達が寝た', '田中さんを待った', '先輩の佐藤さんに会った',
    'あやちゃんが本を読んだ', '田中と会った', '友人に聞いた', '「寝た」と言った',
    '非公開にした', '個人情報を調べた', '共有の指示を出した', '訂正、傘を買った',
    '訂正した', '最初の話を撤回した',
])
@pytest.mark.parametrize('first', [False, True])
def test_identifying_or_unsettled_lines_cannot_supply_an_ordinary_action(line, first):
    blocks = (line, '少し休んだ') if first else ('お茶をいれた', line)
    request = _actions('\n'.join(blocks), 'plus')
    assert saved_original_short_memo_piece(request.source, verbatim_blocks=blocks) is None
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_action_0=blocks[0], memo_action_1=blocks[1]))


@pytest.mark.parametrize('first,second', [
    ('寝た', '早めに本を閉じた'), ('早めに本を閉じた', '寝なかった'),
    ('早めに本を閉じた', 'ぐっすり寝た'), ('早めに本を閉じた', '寝た。寝た'),
    ('早めに本を閉じたから', '寝た'), ('早めに本を閉じた', '母が寝た'),
])
def test_no_reordering_new_attribution_negation_or_cause(first, second):
    request = _actions('早めに本を閉じた\n寝た', 'premium')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_action_0=first, memo_action_1=second))
