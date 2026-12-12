"""Keep another speaker's words separate from the writer's open concern."""

import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
)


_MEMO = '町内会の準備で、隣の人は「初めての会場だけど楽しみ」と言っていました。私は入口が分かるか不安です。'
_EXPECTED = ('町内会の準備で、隣の人は、初めての会場だけど楽しみと話していたのですね。'
             'ご自身は、入口が分かるか、とても不安なのですね。')
_CACHE_DRAFT = ('隣の人から「楽しみ」という言葉が伝わって、Emlis もその前向きな気持ちに少し安心しました。'
                'でも、入口が分かりにくいことへの不安は、あなたがとても気を使っている証拠だと思います。'
                'その不安をそのまま抱えながら、準備を進めているあなたの姿が伝わってきます。')


def _receive(memo, draft, *, action='', strength='strong'):
    current = {'memo': memo, 'memo_action': action, 'emotions': ['不安'],
               'emotion_details': [dict(type='不安', strength=strength)]}
    request = NaturalReplyInput('source', json.dumps({'current': current, 'past_user_records': []}))
    reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    return preserve_initial_request_and_time(reply, request, free_reception=True).text


def test_reported_location_uncertainty_is_recovered_from_the_source_even_with_a_partial_quote():
    assert _receive(_MEMO, _CACHE_DRAFT) == _EXPECTED


def test_asking_whether_one_can_find_the_entrance_does_not_make_one_responsible_for_guiding_people():
    draft = ('隣の人から「初めての会場だけど楽しみ」と言われたのですね。'
             '入口の案内について、あなたが「分かるか不安」と感じているのは、'
             '自分が役割を全うできるかという責任感からでしょう。')
    assert _receive(_MEMO, draft) == _EXPECTED
    assert _receive(_MEMO, _EXPECTED) == _EXPECTED
    for other in (draft.replace('入口', '改札'), draft.replace('分かるか不安', '間に合うか不安')):
        assert _receive(_MEMO, other) == other


@pytest.mark.parametrize('wish', [
    '入口が分かりやすいといいなと、Emlisは思いました。',
    'Emlisも、入口を見つけられるといいなと思いました。',
])
def test_correcting_the_fact_preserves_a_separate_grounded_emlis_wish(wish):
    assert _receive(_MEMO, _CACHE_DRAFT + wish) == _EXPECTED + wish


def test_reported_speech_does_not_need_a_literal_quote_for_a_different_locator():
    memo = '説明会で、先輩は「初めての会場でも楽しめそう」と話していました。私は受付がわかるかかなり不安です。'
    draft = '先輩は楽しそうでしたね。受付がわかりづらいという事実が、強い不安につながったのですね。'
    assert _receive(memo, draft) == (
        '説明会で、先輩は、初めての会場でも楽しめそうと話していたのですね。'
        'ご自身は、受付がわかるか、かなり不安なのですね。')


@pytest.mark.parametrize(('memo', 'draft'), [
    (_MEMO, '隣の人が「楽しみ」と話していたのですね。入口が分かりにくいか心配なのですね。'),
    (_MEMO, '隣の人が「楽しみ」と話していたのですね。出口が分かりにくいことへの不安ですね。'),
    (_MEMO, '隣の人が「入口が分かりにくいことへの不安」とは述べていませんね。'),
    (_MEMO.replace('初めての会場だけど楽しみ', '入口が分かりにくい'),
     '隣の人は入口が分かりにくいと話していたのですね。ご自身は入口が分かるか不安なのですね。'),
    (_MEMO.replace('隣の人は', 'わたし自身は'), _CACHE_DRAFT),
])
def test_locator_repair_requires_an_unwritten_fact_about_the_written_concern(memo, draft):
    assert _receive(memo, draft) == draft


def test_locator_repair_does_not_replace_an_independent_written_action():
    assert _receive(_MEMO, _CACHE_DRAFT, action='地図を鞄にしまいました。') == _CACHE_DRAFT
