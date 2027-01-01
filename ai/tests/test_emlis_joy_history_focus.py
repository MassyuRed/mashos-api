"""What was shared, what was merely considered, and what a prior joy can support."""
from dataclasses import replace
import json

import pytest

from test_emlis_ordinary_scene import diary, respectful_observation, with_history


@pytest.mark.parametrize('venue,activity', [
    ('公民館', '笛を吹けた'), ('作業場', '板を磨けた'), ('講堂', '詩を読めた'),
])
def test_a_short_object_keeps_both_joys_without_a_chart(venue, activity):
    lead = f'{venue}で声をかけるのを少しためらった'
    result = f'普段どおり二人で{activity}'
    memo = f'{lead}。{result}ことがうれしかった。'
    prior = f'{venue}で練習した。一人で{activity}ことがうれしかった。'
    draft = f'趣味の練習で、{venue}で声をかけることに少しためらいを感じながらも、{result}ことがうれしかったのですね。'
    req = with_history(memo, prior)
    body = respectful_observation(draft, req, initial=True)
    assert body.index('一人で' + activity) < body.index(lead) < body.index(result) < body.index('Emlis')
    assert 'うれし' in body.split('。')[0] and body.count('。') == 2
    assert not any(word in body for word in ('練習', '昨日', '声をかけた', '一段', 'からこそ'))
    assert respectful_observation(body, req, initial=True) == body
    assert '一人' not in respectful_observation(draft, diary(memo), initial=True)


@pytest.mark.parametrize('old', [
    '工房で練習した。一人で板を切れた', '工房で練習した。一人で看板を磨けた',
    '別室で練習した。一人で板を磨けた', '工房で練習した。父が一人で板を磨けた',
])
def test_a_substring_or_shared_setting_is_insufficient(old):
    memo = '工房で誘うのをためらった。いつも通りふたりで板を磨けたのが嬉しかった。'
    draft = 'いつも通りふたりで板を磨けたのが嬉しかったんですね。'
    req = with_history(memo, old + 'のが嬉しかった。')
    assert respectful_observation(draft, req, initial=True) == draft


@pytest.mark.parametrize('alter', ['brief', 'later', 'answer', 'mismatch', 'wrong_id', 'eius', 'secret'])
def test_verified_history_only(alter):
    memo = '工房で誘うのをためらった。いつも通りふたりで板を磨けたのが嬉しかった。'
    draft = 'いつも通りふたりで板を磨けたのが嬉しかったんですね。'
    req = with_history(memo, '工房で練習した。一人で板を磨けたのが嬉しかった。', alter)
    if alter == 'secret':
        source = json.loads(req.material_json)
        source['past_user_records'][0]['original']['is_secret'] = True
        req = replace(req, material_json=json.dumps(source))
    assert respectful_observation(draft, req, initial=True) == draft


@pytest.mark.parametrize('strength,degree', [('weak', '少し'), ('medium', ''), ('strong', 'とても')])
@pytest.mark.parametrize('draft', [
    '音楽室で誘うときに少し感じたためらいと、それとは別に、いつも通り二人でピアノを弾けたことへの喜びが、とても大切にされているように感じました。',
    '音楽室で誘う時にちょっと感じていたためらいもあり、いつも通り二人でピアノを弾けたのが嬉しかったのですね。',
    'いつも通り二人でピアノを弾けたことを大事にしているのですね。',
])
def test_a_shared_result_does_not_establish_an_invitation_or_a_value(draft, strength, degree):
    lead = '音楽室で誘うのを少しためらった'
    result = 'いつもどおり二人でピアノを弾けた'
    req = diary(f'{lead}。{result}ことがうれしかった。', strength=strength)
    body = respectful_observation(draft, req, initial=True)
    assert lead in body and result in body and 'Emlis' in body
    assert not any(word in body for word in ('誘うとき', '誘う時', '誘った', '大切', '大事', '別に'))
    if degree:
        assert degree + 'うれしかった' in body
    assert respectful_observation(body, req, initial=True) == body


def test_preserve_a_listeners_voice_and_any_explicit_action():
    memo = '講堂で誘うのを迷った。普段どおり二人で歌を歌えたのが嬉しかった。'
    current = '普段どおり二人で歌を歌えたのが嬉しかったのですね。'
    for draft in (current, current + 'Emlisもその喜びを大切にしています。'):
        assert respectful_observation(draft, diary(memo), initial=True) == draft
    explicit = diary(memo, 'そのあと私から誘った。')
    draft = '誘うときに少し感じたためらいがあったんですね。' + current
    assert respectful_observation(draft, explicit, initial=True) == draft


@pytest.mark.parametrize('label,venue', [('趣味', '集会所'), ('仕事', '講堂'), ('学習', '図書室')])
@pytest.mark.parametrize('past', [True, False])
def test_a_category_is_not_a_qualifier_of_a_place(label, venue, past):
    memo = f'{venue}で声をかけるのを少しためらった。いつもどおり二人で本を読めたことがうれしかった。'
    draft = f'{label}の{venue}で、声をかけることに少しためらいを感じながらも、いつも通り二人で本を読めたことがうれしかったのですね。'
    req = with_history(memo, f'{venue}で練習した。一人で本を運べたことがうれしかった。') if past else diary(memo)
    source, writer = json.loads(req.material_json), json.loads(req.writer_material_json)
    for record in writer['records']:
        record['metadata']['category'] = [label]
    source['current']['category'] = [label]
    if past:
        source['past_user_records'][0]['original']['category'] = [label]
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    body = respectful_observation(draft, req, initial=True)
    assert venue in body and '二人で本を読めた' in body and 'Emlis' in body
    assert not any(t in body for t in (label, '一人', '以前', '運べた', '誘った'))
    assert respectful_observation(body, req, initial=True) == body


def test_a_different_activity_is_not_the_cause_of_todays_joy():
    current = '和室で声をかけるのを少しためらった。普段どおりふたりで琴を弾けたことがうれしかった。'
    draft = ('和室でふたりで琴を弾けたんですね。昨日は一人で琴を運べたことがうれしかったとのことでしたので、'
             '今日は誰かと一緒に奏でられたことが、また違った喜びとして伝わってきます。')
    old = '和室で練習した。一人で琴を運べたことがうれしかった。'
    body = respectful_observation(draft, with_history(current, old), initial=True)
    assert '普段どおりふたりで琴を弾けた' in body and 'Emlis' in body
    assert not any(k in body for k in ('運べた', '昨日', '違った', '一人で', 'ので'))
    draft = '和室で声をかけるときに感じた少しのためらいと、ふたりで琴を弾けたことへのうれしさが伝わってきます。'
    body = respectful_observation(draft, diary(current), initial=True)
    assert '声をかけるのを少しためらった' in body and '声をかけるとき' not in body


def test_correcting_a_venue_does_not_cost_a_verified_undated_comparison():
    memo = '工房で声をかけるのを少しためらった。いつもどおり二人で器を作れたことがうれしかった。'
    req = with_history(memo, '工房で練習した。一人で器を作れたことがうれしかった。')
    label = json.loads(req.material_json)['current']['category'][0]
    draft = f'{label}の工房で、二人で器を作れたことがうれしかったんですね。'
    body = respectful_observation(draft, req, initial=True)
    assert '一人で器を作れた' in body and '二人で器を作れた' in body
    assert label + 'の工房' not in body and '昨日' not in body and 'Emlis' in body
