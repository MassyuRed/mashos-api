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


@pytest.mark.parametrize('wish', [
    'また二人でお弁当を作れたらうれしい', '一緒にご飯を食べられたら嬉しい',
    'ふたりで写真を撮りに行けたらうれしい', 'また一緒にお花を見に行けたら嬉しい',
    '一緒に夕焼けを撮りに行けたらうれしい',
])
def test_unmade_invitation_keeps_the_object_and_purpose(wish):
    memo = wish + '。誘うかはまだ決めていない。'
    draft = wish + 'んですね。誘うかはまだ決めていない、その揺れる気持ちも大切にしてくださいね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert f'「{wish}」' in body and '誘うかは、まだ決めていない' in body
    assert '揺れる' not in body and 'ください' not in body


@pytest.mark.parametrize('wish,feeling', [
    ('また二人で星を見に行けたらうれしい', '少しうれしかった'),
    ('ふたりでご飯を食べに行けたら嬉しい', 'ちょっと嬉しかった'),
    ('一緒にお茶を楽しめたら嬉しい', 'とてもうれしかった'),
])
def test_hearing_a_wish_keeps_the_writers_own_degree_and_spelling(wish, feeling):
    memo = f'妹が「{wish}」と言った。私はその言葉が{feeling}。'
    draft = f'妹さんが「{wish}」と言ってくれたことが、うれしかったのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert body == f'妹さんの「{wish}」という言葉が、{feeling}んですね。'


@pytest.mark.parametrize('memo', [
    'また二人でお弁当を作れたらうれしい。誘うかはまだ決めていない。正直迷っている。',
    'また二人でお弁当を作れたらうれしい。誘うと決めた。',
    'ふたりで星を見に行けたらうれしいわけではない。誘うかはまだ決めていない。',
    '二人で星を見に行けなかったらうれしい。誘うかはまだ決めていない。',
    '妹が「また二人で星を見に行けたらうれしい」と言った。兄はその言葉が少しうれしかった。',
    '妹が「また二人で星を見に行けたらうれしい」と言った。私はその言葉がうれしくなかった。',
    '一緒に兄が星を見に行けたら嬉しい。連絡するかはまだ決めていない。',
])
def test_uncertain_or_negated_readings_are_left_to_the_full_reader(memo):
    assert respectful_observation(DRAFT, diary(memo), initial=True) == DRAFT


@pytest.mark.parametrize('quote,word', [
    ('今度ふたりで海まで自転車で行けたらうれしい', '一言'),
    ('いつか一緒に違う街でも歌えたら嬉しい', 'ひと言'),
    ('また二人で気軽に話せればうれしいです', 'ひとこと'),
])
def test_whole_wish_is_evidence_for_the_listeners_degree(quote, word):
    memo = f'兄が「{quote}」と言った。私はその{word}がちょっとうれしかった。'
    draft = f'お兄様が「{quote}」と言ってくださったことが、とても嬉しかったのですね。'
    request = diary(memo, strength='weak')
    reply = respectful_observation(draft, request, initial=True)
    assert reply == f'お兄さんの「{quote}」という{word}が、ちょっとうれしかったんですね。'
    assert respectful_observation(reply, request, initial=True) == reply
    for changed in (memo.replace('私は', '母は'), memo.replace('うれしかった。', 'うれしくなかった。'),
                    memo + '今のは妹の話。', memo.replace('と言った', 'と言ったらしい')):
        assert respectful_observation(draft, diary(changed, strength='weak'), initial=True) == draft
    assert respectful_observation(draft, replace(request, eius_reread=True), initial=True) == draft


@pytest.mark.parametrize('words,rest', [('また二人で', '夜釣りに行きたいな'), ('次も一緒に', '歌いたい')])
def test_listener_selects_the_words_not_the_whole_outing(words, rest):
    memo = f'「{words}」って聞けたのが、ちょっとうれしかった。'
    action = f'帰りの車で弟が「{words}{rest}」と言った。'
    draft = f'弟さんが「{words}{rest}」と言ってくれたことが、うれしかったのですね。'
    request = diary(memo, action, strength='weak')
    result = respectful_observation(draft, request, initial=True)
    assert result == f'弟さんの「{words}」が聞けたこと、ちょっとうれしかったんですね。'
    assert respectful_observation(result, request, initial=True) == result
    for changed in (action.replace(words, 'いつか'), action.replace('言った', '言ったらしい'),
                    action.replace('言った', '言わなかった'), action + 'さっきのは冗談。'):
        assert respectful_observation(draft, diary(memo, changed, strength='weak'), initial=True) == draft
    assert respectful_observation(draft, replace(request, eius_reread=True), initial=True) == draft


def test_shared_reaction_precedes_a_standalone_feeling():
    from emlis_thread_service import _shared_reaction_before_feeling
    assert _shared_reaction_before_feeling('あの子が笑ったの、そこなんだ！　描いてるときにぼくも一番笑ったとこ。すごくうれしい。')
    assert _shared_reaction_before_feeling('妹が選んだのは青。私も青を選んだ。ちょっと嬉しい。')
    assert not _shared_reaction_before_feeling('妹が選んだのは青。私も青を見た。ちょっと嬉しい。')
    assert not _shared_reaction_before_feeling('すごくうれしい。')
