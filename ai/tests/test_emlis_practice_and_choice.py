"""Practice and purchase in two fields do not establish a personal timeline."""
import json

import pytest
from cocolon_meaning_experience_engine.natural_reply import (
    QWEN_9B_NATURAL_ALIAS,
    NaturalReply,
    NaturalReplyInput,
    preserve_initial_request_and_time,
)
from cocolon_meaning_experience_engine.observation_focus import (
    receive_practice_and_choice,
)

_DRAFT = ('手織りの練習を始めたばかりの頃、専用のシャトルが店頭で受け取れるようになったので、'
          '織り機を買って練習を続けたんですね。実際に手織りに取り組めたことへの喜び、Emlisも感じました。')


def _current(level='medium'):
    return {'memo': '手織りの練習をしました。', 'category': ['生活'],
            'memo_action': '専用のシャトルが店頭受取の対象だったので、私は織り機を買いました。',
            'emotions': ['喜び'], 'emotion_details': [{'type': '喜び', 'strength': level}]}


def _initial(current, **additional):
    request = NaturalReplyInput('source', json.dumps({'current': current, **additional}, ensure_ascii=False))
    raw = NaturalReply(_DRAFT, QWEN_9B_NATURAL_ALIAS, 'source')
    return preserve_initial_request_and_time(raw, request).text


@pytest.mark.parametrize('level,phrase', [('weak', '少しうれし'), ('medium', 'うれしいお気持ち'), ('strong', 'どれほどうれし')])
def test_purchase_reason_is_not_a_start_date_or_a_reason_for_joy(level, phrase):
    text = _initial(_current(level))
    assert '手織りの練習' in text and '専用のシャトルが店頭受取の対象だったので、織り機を買った' in text
    assert phrase in text and not any(v in text for v in (
        '始めた', '続けた', 'その後', 'その前', '新しい', '受け取れるようになった', '練習できた', 'ことへの喜び'))
    assert '練習' not in text.split('。')[-2] and '買' not in text.split('。')[-2]


def test_not_buying_is_preserved_as_a_separate_choice():
    current = _current()
    current['memo'] = '刺繍の練習をした。'
    current['memo_action'] = '交換用の針が店頭受取の対象ではなかったので、私はミシンを買いませんでした。'
    body = _initial(current)
    assert '刺繍の練習' in body and '交換用の針が店頭受取の対象ではなかったので、ミシンを買わなかった' in body


@pytest.mark.parametrize('changed', [
    {'memo': '妹が手織りの練習をしました。'},
    {'memo': '妹の手織りの練習をしました。'},
    {'memo': '手織りの練習を始めました。'},
    {'memo': '手織りの練習をしました。とても楽しかったです。'},
    {'memo_action': '専用のシャトルが店頭受取の対象だったので、姉は織り機を買いました。'},
    {'memo_action': '織り機を買おうと思いました。'},
    {'emotions': ['喜び', '不安']},
    {'emotion_details': [{'type': '不安', 'strength': 'weak'}]},
])
def test_ambiguous_actor_extra_facts_and_other_emotions_use_the_full_account(changed):
    assert not receive_practice_and_choice({**_current(), **changed}, _DRAFT)


@pytest.mark.parametrize('key', ['current_answers', 'interpretation_corrections', 'user_frame_feedback',
                                 'prior_answers', 'watashi_map_reception', 'kokoro_comparison'])
def test_do_not_replace_authorized_context_or_a_rereading(key):
    assert _initial(_current(), **{key: [{'text': '別の答えです。'}]}) == _DRAFT
