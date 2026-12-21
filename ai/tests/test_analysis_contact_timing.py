"""A person's reason for choosing when or how to contact someone stays with that action."""
from copy import deepcopy

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.contact_reasons import (
    METHOD_EDGE, REASON, TIME_EDGE, comparison, read, verified_contact,
)
from test_analysis_consultation_turns import _save


SLEEP = '妹はまだ寝ていると思ったので、私は昼に妹に電話をかけた。'
WORK = '僕が夕方に兄にメールを送ったのは、兄が仕事中だったからだ。'
BREAK = '父の休憩時間に合わせたかったので、私は昼休みに父に電話をかけた。'
MEETING = '姉が会議中だったので、私は姉にメッセージを送った。'
FINISHED = '姉の仕事が終わったので、私は姉に電話をかけた。'
MORNING = '母がもう起きていると思ったので、私は朝に母に電話した。'
NIGHT = '母が帰宅したので、私は夜に母に電話した。'


@pytest.mark.parametrize('fields,reason,action,polite', [
    ((SLEEP, ''), '妹はまだ寝ていると思った', '昼に妹へ電話をかけた', '昼に妹へ電話をかけました'),
    ((WORK, ''), '兄が仕事中だった', '夕方に兄へメールを送った', '夕方に兄へメールを送りました'),
    ((BREAK, ''), '父の休憩時間に合わせたかった', '昼休みに父へ電話をかけた', '昼休みに父へ電話をかけました'),
    (('母がもう帰宅していると思ったので、', '夜に私は母に電話をかけた。'),
     '母がもう帰宅していると思った', '夜に母へ電話をかけた', '夜に母へ電話をかけました'),
    (('僕が今夜、兄にメッセージを送ったのは、兄が日中忙しかったからだ。', ''),
     '兄が日中忙しかった', '今夜、兄にメッセージを送った', '今夜、兄にメッセージを送りました'),
    (('姉の授業が終わったので、', '私は午後４時３０分に姉へメールを送った。'),
     '姉の授業が終わった', '午後4時30分に姉へメールを送った', '午後4時30分に姉へメールを送りました'),
])
def test_recorded_circumstances_and_personal_impressions_are_kept_intact(fields, reason, action, polite):
    saved = _save([fields], reading='contact_reasons')
    before = deepcopy(saved)
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, tier)
        node, = graph['nodes']
        section, = graph['overview']['primary_structures']
        assert section['node_refs'] == [node['node_ref']] and not graph['edges']
        assert node['explanation'] == ''.join(fields) and node['evidence_badge_count'] == 1
        assert node['title'] == f'{reason}ので、{action}'
        if tier == 'premium':
            assert node['context'] == [REASON, reason]
            assert node['summary'] == f'{action}のは、{reason}からです。' and body.endswith(node['summary'])
        else:
            assert not node['context'] and body.endswith(f'{polite}。{reason}からです。')
        for invented in ('寝ていたから', '起こさずに済んだ', '電話に出た', '話せた', 'つながった', '返事が来た'):
            assert invented not in str(graph) + body
    assert saved == before


@pytest.mark.parametrize('notes,expected', [
    ((MEETING, FINISHED), METHOD_EDGE), ((FINISHED, MEETING), METHOD_EDGE),
    ((MORNING, NIGHT), TIME_EDGE), ((NIGHT, MORNING), TIME_EDGE),
])
def test_the_figure_explains_the_difference_without_swapping_time_or_channel(notes, expected):
    saved = _save([(n, '') for n in notes], reading='contact_reasons')
    before = deepcopy(saved)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    edge, = plus['edges']
    assert plus['edges'] == premium['edges'] and edge['label'] == expected
    assert [edge['from_ref'], edge['to_ref']] == plus['accessibility_linear_order']
    if expected == TIME_EDGE:
        assert '朝に連絡したのは、母がもう起きていると思ったからです。' in brief
        assert '夜に連絡したのは、母が帰宅したからです。' in brief
        assert '朝に母へ電話したのは、母がもう起きていると思ったからです。' in detail
        assert '夜に母へ電話したのは、母が帰宅したからです。' in detail
        assert '連絡方法' not in brief + detail
    else:
        assert '姉が会議中だったので、メッセージを送りました。' in brief
        assert '姉の仕事が終わったので、電話をかけました。' in brief
        assert '姉にメッセージを送ったのは、姉が会議中だったからです。' in detail
        assert '姉に電話をかけたのは、姉の仕事が終わったからです。' in detail
    for graph in (plus, premium):
        for note, node in zip(notes, graph['nodes'], strict=True):
            reason = note.split('ので、')[0]
            assert node['explanation'] == note and node['evidence_badge_count'] == 1
            assert node['context'] == ([REASON, reason] if graph is premium else [])
    assert saved == before
    saved['edges'][0]['label'] = METHOD_EDGE if expected == TIME_EDGE else TIME_EDGE
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


def _calls(*times):
    return [f'声を聞きたかったので、私は{time}に母に電話した。' for time in times]


@pytest.mark.parametrize('first,second', [
    ('朝', '夜'), ('昼休み', '夕方'), ('午前7時', '午後7時'), ('8時', '21時'),
    ('午後2時', '午後8時'), ('午後７時３０分', '19時45分'),
])
def test_two_calls_for_the_same_reason_can_differ_in_time(first, second):
    notes = _calls(first, second)
    saved = _save([(n, '') for n in notes], reading='contact_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        edge, = graph['edges']
        assert edge['label'] == TIME_EDGE and '声を聞きたかった' in body
        assert [n['explanation'] for n in graph['nodes']] == notes
        assert '声を聞けた' not in str(graph) + body


@pytest.mark.parametrize('first,second', [
    ('8時', '午前8時'), ('8時', '20時'), ('午後7時', '19時'), ('午後７時半', '19時30分'),
    ('午前中', '朝'), ('夜', '今夜'), ('昨夜', '今夜'), ('19時ごろ', '19時'), ('朝', '朝'),
])
def test_overlapping_clock_expressions_do_not_prove_two_different_calls(first, second):
    notes = _calls(first, second)
    assert all(read(n) for n in notes) and not comparison(notes)


@pytest.mark.parametrize('text', [
    SLEEP.replace('私は', '兄が'), SLEEP.replace('私は', ''), SLEEP.replace('妹に', '兄に'),
    WORK.replace('送った', '送るつもりだった'), BREAK.replace('かけた', 'かけなかった'),
    MEETING.replace('送った', '送ったそうです'), FINISHED.replace('かけた', 'かけようとした'),
    MORNING.replace('電話した', '電話したかもしれない'), NIGHT.replace('電話した', '電話するはずだった'),
    NIGHT.replace('夜に', '25時に'), NIGHT.replace('夜に', '午後18時に'), NIGHT.replace('夜に', '18時60分に'),
    NIGHT.replace('夜に', '夜に弟が'), NIGHT + '訂正。電話はしていません。', '「' + NIGHT + '」と姉が話した。',
])
def test_uncertain_actor_unfinished_or_invalid_clock_is_not_a_recorded_call(text):
    assert read(text) is None


def test_saved_clock_and_reason_are_rechecked_before_showing_a_premium_summary():
    saved = _save([(SLEEP, '')], reading='contact_reasons')
    node, = saved['nodes']
    axis, = saved['overview']['primary_structures']
    assert verified_contact(axis, node)
    assert not verified_contact(axis, dict(node, explanation=SLEEP.replace('昼に', '朝に')))
    assert not verified_contact(axis, dict(node, explanation=SLEEP.replace('と思った', 'と考えた')))
    assert not verified_contact(axis, dict(node, unknowns=['誰に掛けたか']))


def test_a_third_distinct_time_is_not_dropped_or_joined_to_an_arbitrary_pair():
    notes = _calls('朝', '昼', '夜')
    saved = _save([(n, '') for n in notes], reading='contact_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert len(graph['overview']['primary_structures']) == 3 and not graph['edges']
        assert [n['explanation'] for n in graph['nodes']] == notes
        for time, node in zip(('朝', '昼', '夜'), graph['nodes'], strict=True):
            assert f'{time}に母へ電話した' in node['title'] and f'{time}に母へ電話した理由' in body


def test_a_failed_call_does_not_mean_the_recipient_was_unavailable():
    note = '父が帰宅したので、私は午後9時半に父に電話したが、つながらなかった。'
    saved = _save([(note, '')], reading='contact_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        node, = graph['nodes']
        assert node['explanation'] == note and '午後9時半に父へ電話したが、つながらなかった' in node['title']
        assert 'つながらなかった' in body and '父が帰宅した' in body
        assert '留守' not in body and '父が出られなかった' not in body
