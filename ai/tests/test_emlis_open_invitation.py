"""An unmade choice is not worry, a prior activity, or an invitation already sent."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.observation_voice import respectful_observation
from test_emlis_ordinary_scene import diary


MEMO = 'また二人で将棋を指せたらうれしい。声をかけるかはまだ決めていない。'
DRAFT = '趣味で楽しんでいた将棋を、また二人で指せたら嬉しいのですね。揺れる思いも大切に受け止めました。'


@pytest.mark.parametrize('memo', [
    MEMO, MEMO.replace('を指', 'が指'), 'ふたりで公園に行けたら嬉しいです。誘うかどうかはまだ未定です。',
    '一緒に演奏できたらうれしい。まだ連絡するか決めていません。',
])
def test_wish_and_undecided_action_are_both_kept(memo):
    body = respectful_observation(DRAFT, diary(memo), initial=True)
    aim, _, choice = memo.partition('。')
    assert aim.removesuffix('です') in body
    assert choice.removeprefix('まだ').split('か')[0] in body
    assert ('未定' if '未定' in memo else 'まだ決めていない') in body
    assert '揺れ' not in body and '楽しんでいた' not in body


@pytest.mark.parametrize('memo', [
    '姉は' + MEMO, '「' + MEMO + '」と聞いた。', MEMO + 'と書いたけど、もう誘った。',
    MEMO.replace('決めていない', '決めた'), MEMO.replace('うれしい', 'うれしかったのに'),
])
def test_never_generalize_to_someone_else_or_a_resolved_choice(memo):
    assert respectful_observation(DRAFT, diary(memo), initial=True) == DRAFT


def test_preserve_faithful_text_and_keep_eius_and_other_fields_out():
    source = diary(MEMO)
    good = 'また二人で将棋を指せたらうれしいと思っているんですね。声をかけるかはまだ決めていないのですね。'
    assert respectful_observation(good, source, initial=True) == good
    for req in [replace(source, eius_reread=True), diary(MEMO, '今朝、誘った。'), diary(MEMO, history=True)]:
        assert respectful_observation(DRAFT, req, initial=True) == DRAFT


@pytest.mark.parametrize('level,degree', [('medium', ''), ('weak', '少し'), ('strong', 'とても')])
def test_wish_and_hearing_it_are_different_experiences(level, degree):
    memo = '兄が「また一緒に映画を観られたらうれしい」と言った。私はその言葉がうれしかった。'
    draft = 'お兄様が「また一緒に映画を観られたらうれしい」と言ってくださったことが、とてもうれしかったのですね。'
    result = respectful_observation(draft, diary(memo, strength=level), initial=True)
    assert 'お兄さん' in result and '「また一緒に映画を観られたらうれしい」' in result
    assert 'という言葉が、' + degree + 'うれしかった' in result
    assert 'くださ' not in result
    assert respectful_observation(draft, diary(memo.replace('私は', '姉は')), initial=True) == draft


def test_an_account_scope_flag_does_not_establish_authorship():
    memo = '父が「一緒に散歩できたらうれしい」と話した。私はその言葉がうれしかった。'
    draft = 'お父さんが望んでいたことをとてもうれしく感じたんですね。'
    req = replace(diary(memo), account_scope=True, diary_attention=False)
    assert respectful_observation(draft, req, initial=True) == draft
    invalid = replace(req, diary_attention=True, regenerate_initial=True)
    assert respectful_observation(draft, invalid, initial=True) == draft


def test_destination_keeps_kana_and_quote_does_not_supply_degree():
    memo = '父が「ふたりで釣りに行けたらうれしい」と言った。僕はその言葉がうれしかった。'
    draft = 'お父様が「ふたりで釣りに行けたらうれしい」とおっしゃったことが、とても嬉しかったのですね。'
    assert respectful_observation(draft, diary(memo), initial=True) == (
        'お父さんの「ふたりで釣りに行けたらうれしい」という言葉が、うれしかったんですね。')
