"""A corrected reason belongs only to the named task and recorded answer."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from analysis_plan_source_choices import prepare
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.paired_requests import (
    REQUESTS_EDGE, comparison, paired_choice,
)
from test_analysis_consultation_turns import _save
from test_analysis_named_contacts import _prepare
from test_analysis_ordinary_structures import _recorded_pairs


_REQUEST = '私は先輩から音響と照明を頼まれた。'
_FIRST = _REQUEST + '音響は経験があったので引き受けた。照明は時間がなかったので断った。'
_SECOND = _REQUEST + '音響は体力がなかったので断った。照明は時間があったので引き受けた。'
_LIGHT = '照明を断った理由を「時間がなかった」から「授業と重なった」に訂正した。'
_SOUND = '音響を断った理由を「体力がなかった」から「日程が合わなかった」に訂正した。'


def test_revising_the_first_or_last_reply_preserves_both_decisions_in_the_saved_map():
    originals = [_FIRST + _LIGHT, _SECOND + _SOUND]
    records = [(text, '') for text in originals]
    request = _prepare(records)
    instruction = core.semantic_node_local_v4_wire_messages(request, 'PLAN')[0]['content']
    _, choices, _ = prepare(json.loads(request.material_json))
    nodes = json.loads(instruction.split('nodesは次の通りです。')[1])
    for node, original in zip(nodes, originals, strict=True):
        assert ''.join(choices[e['field'], e['quote']] for unit in node['units']
                       for e in unit['evidence']) == original
    saved = _save(records, reading='paired_requests')
    titles = ['音響は経験があったので引き受けた／照明は授業と重なったので断った',
              '音響は日程が合わなかったので断った／照明は時間があったので引き受けた']
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert [n['explanation'] for n in graph['nodes']] == originals
        assert [n['title'] for n in graph['nodes']] == titles
        assert graph['edges'][0]['label'] == REQUESTS_EDGE
        assert '音響は経験があったので引き受けました。照明は授業と重なったので断りました。' in text
        assert '音響は日程が合わなかったので断りました。照明は時間があったので引き受けました。' in text
        visible = text + graph['edges'][0]['explanation'] + ''.join(
            n['title'] + n['summary'] + ''.join(n['context']) for n in graph['nodes'])
        assert not any(s in visible for s in ('時間がなかった', '体力がなかった', '返事を変えた'))
        if tier == 'premium':
            assert all(n['context'] == [REQUESTS_EDGE, n['summary']] for n in graph['nodes'])
        else:
            assert not any(n['context'] for n in graph['nodes'])
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, text)
    saved['nodes'][0]['explanation'] = _FIRST
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('revision', [
    '音響を引き受けた理由だけを「経験があった」から「一度やってみたかった」へ訂正しました。',
    '音響を引き受けた理由は、経験があったからではなく、一度やってみたかったからです。',
])
def test_a_shared_decision_can_have_its_own_revision_in_a_second_field(revision):
    right = _REQUEST + '照明は時間があったので引き受けた。音響は人手がなかったので引き受けた。'
    saved = _save([(_FIRST, revision), (right, '')], reading='paired_requests')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert '音響は二度とも引き受けました。' in text
        assert '音響は人手がなかったので引き受けました。' in text
        assert '音響は一度やってみたかったので引き受けました。照明は時間がなかったので断りました。' in text
        assert '経験があった' not in text
        # The short titles name both decisions. Check the corrected reasons
        # in the per-scene summaries and Premium's separate reason lines.
        first, second = graph['nodes']
        assert first['title'] == '先輩から頼まれた音響を引き受けた／照明を断った'
        assert second['title'] == '先輩から頼まれた照明を引き受けた／音響を引き受けた'
        assert '音響は一度やってみたかったので引き受けました。' in first['summary']
        assert '音響は人手がなかったので引き受けました。' in second['summary']
        assert '一度やってみたかった' not in second['summary'] + ''.join(second['context'])
        assert '経験があった' not in first['summary'] + ''.join(first['context'])
        if tier == 'premium':
            assert '音響を引き受けたのは、一度やってみたかったからです。' in first['context'][1]
            assert '音響を引き受けたのは、人手がなかったからです。' in second['context'][1]
        else:
            assert not first['context'] and not second['context']
        assert graph['nodes'][0]['explanation'] == _FIRST + revision


@pytest.mark.parametrize('revision', [
    _LIGHT.replace('照明を', ''), _LIGHT.replace('照明を', '音響を'), _LIGHT.replace('照明を', '受付を'),
    _LIGHT.replace('断った', '引き受けた'), _LIGHT.replace('時間がなかった', '経験があった'),
    _LIGHT.replace('授業と重なった', '妹の授業と重なった'), _LIGHT.replace('授業と重なった', '時間がなかった'),
    '妹が' + _LIGHT, _LIGHT + '実際には別の話だった。', _LIGHT + _SOUND,
])
def test_a_correction_needs_a_matching_task_answer_and_old_reason(revision):
    assert comparison([_FIRST + revision, _SECOND]) is None
    assert not _recorded_pairs([(_FIRST + revision, ''), (_SECOND, '')], 'paired_requests')


def test_a_selected_reply_does_not_stand_for_its_correction():
    text = _FIRST + _LIGHT
    field = dict(field=1, text=text, source_role='ORIGINAL_INPUT')
    initial = ('RECORDED', _FIRST)
    fields = {'memo': (field, text)}
    assert not paired_choice(1, fields, {1: [initial, initial]})
    assert not paired_choice(1, fields, {1: [initial, ('PERSON_WISH', _LIGHT)]})
    assert paired_choice(1, fields, {1: [initial, ('RECORDED', _LIGHT)]})


def test_repeated_judgments_after_a_complete_recorded_unit_do_not_erase_the_correction(monkeypatch):
    import test_analysis_consultation_turns as phases

    packet, bind = phases.packet, phases.bind_reply

    def repeated_quotes(prepared, nodes):
        # The second units repeat individual sentences as well as joined
        # spans. The recorded units independently cite all four sentences.
        (_, _, third, last), (_, first, second, end) = (node[0] for node in nodes)
        nodes[0].append([last, third, (1, third[1] + last[1])])
        nodes[1].append([end, (2, first[1] + second[1]), first, second])
        return packet(prepared, nodes)

    def repeated_judgments(messages):
        kind, phase, response = bind(messages)
        if phase == 'NODES':
            for node in response['nodes'].values():
                node['units']['u2']['source_mode'] = 'PERSON_JUDGMENT'
        return kind, phase, response

    monkeypatch.setattr(phases, 'packet', repeated_quotes)
    monkeypatch.setattr(phases, 'bind_reply', repeated_judgments)
    originals = [_FIRST + _LIGHT, _SECOND + _SOUND]
    saved = _save([(s, '') for s in originals], reading='paired_requests')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert [n['explanation'] for n in graph['nodes']] == originals
        assert '照明は授業と重なったので断りました。' in text
        assert '音響は日程が合わなかったので断りました。' in text
        assert '時間がなかった' not in text and '体力がなかった' not in text


@pytest.mark.parametrize('mode,quote', [
    ('PERSON_WISH', _LIGHT), ('DECIDED_PLAN', _LIGHT), (None, _LIGHT),
    ('PERSON_JUDGMENT', '授業と重なった'), ('PERSON_JUDGMENT', _SOUND),
])
def test_only_a_repeated_judgment_on_whole_recorded_sentences_is_redundant(mode, quote):
    text = _FIRST + _LIGHT
    fields = {'memo': (dict(field=1, text=text, source_role='ORIGINAL_INPUT'), text)}
    recorded = [('RECORDED', sentence) for sentence in core._semantic_qualification_spans(text)]
    assert not paired_choice(1, fields, {1: [*recorded, (mode, quote)]})
    assert not paired_choice(1, fields, {1: [*recorded[:-1], ('PERSON_JUDGMENT', _LIGHT)]})


def test_the_same_two_answers_support_a_comparison_of_two_explicit_reasons_only():
    left = _FIRST + _LIGHT
    right = _REQUEST + '照明は日程が合わなかったので断った。音響は経験があったので引き受けた。'
    records = [(left, ''), (right, '')]
    pair, = _recorded_pairs(records, 'paired_requests')
    assert pair['shared_action'] and not pair['comparison']
    saved = _save(records, reading='paired_requests')
    free, opening = map_projection_for_plan(saved, 'free')
    assert '授業' not in opening and '日程' not in opening
    assert not any('授業' in n['title'] or '日程' in n['title'] or n['context'] for n in free['nodes'])
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert 'どちらの記録でも、音響は引き受け、照明は断りました。' in text
        assert '返事が分かれ' not in text and '時間がなかった' not in text
        for node, why in zip(graph['nodes'], ('授業と重なった', '日程が合わなかった'), strict=True):
            assert '照明は' + why + 'ので断った' in node['title']
            assert '音響は経験があったので引き受けた' in node['title']
            assert why in text
    assert not comparison([left, right.replace('日程が合わなかった', '授業と重なった')])
    assert not comparison([left, right.replace('日程が合わなかったので', '')])
    assert not comparison([left.replace('経験があったので', ''), right.replace('日程が合わなかったので', '')])


def test_three_tasks_keep_the_third_decision_in_the_figure():
    def add_task(text):
        return text.replace('音響と照明', '受付と音響と照明').replace('頼まれた。', '頼まれた。受付は断った。')
    saved = _save([(add_task(text), '') for text in (_FIRST + _LIGHT, _SECOND + _SOUND)],
                  reading='paired_requests')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert '受付はどちらのときも断りました。' in text
        for node, reason in zip(graph['nodes'], ('照明は授業と重なった', '音響は日程が合わなかった'), strict=True):
            assert '受付は断りました。' in node['summary']
            assert reason in node['summary']
            assert '時間がなかった' not in node['summary'] and '体力がなかった' not in node['summary']
        if tier == 'premium':
            assert '音響は、経験があったので引き受けたときと、日程が合わなかったので断ったとき' in text
            assert '照明は、授業と重なったので断ったときと、時間があったので引き受けたとき' in text
        else:
            assert '照明は授業と重なったので断りました。' in text
            assert '音響は日程が合わなかったので断りました。' in text


def test_same_job_for_different_requesters_requires_the_requester_in_the_revision():
    left = ('私は先輩から音響を頼まれた。時間がなかったので断った。'
            '同僚からも音響を頼まれた。経験があったので引き受けた。')
    right = ('私は同僚から音響を頼まれた。時間がなかったので断った。'
             '先輩からも音響を頼まれた。時間があったので引き受けた。')
    assert not comparison([left + _LIGHT.replace('照明', '音響'), right])
    assert not comparison([left + _LIGHT.replace('照明', '同僚からの依頼'), right])
    revised = left + _LIGHT.replace('照明', '先輩からの依頼')
    pair = comparison([revised, right])
    assert '先輩からの依頼は授業と重なったので断りました。' in pair['choice_summaries'][0]
    assert '同僚からの依頼は経験があったので引き受けました。' in pair['choice_summaries'][0]
    assert '同僚からの依頼は時間がなかったので断りました。' in pair['choice_summaries'][1]


def test_a_single_request_accepts_only_its_own_named_revision_after_a_sentence_boundary():
    from cocolon_meaning_experience_engine.cores.analysis.reply_sequence import comparison as sequence

    first = '友人から司会を頼まれた。先約があったので一度断った。その後、時間が空いたので司会を引き受けた。'
    second = '友人から司会を頼まれた。時間がなかったので断った。その後、予定が空いたので引き受けた。'
    revision = '司会を引き受けた理由を「時間が空いた」から「午前中だけでよくなった」に訂正した。'
    pair = sequence([first + revision, second])
    assert '午前中だけでよくなった' in pair['detail'] and '時間が空いた' not in pair['detail']
    assert not sequence([first + revision.replace('司会', '音響'), second])
    assert not sequence([first.rstrip('。') + revision, second])
