"""The writer revised one reason for accepting one task, not the other reason or the act."""

from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import (
    accepted_choice, comparison, single_acceptance,
)
from test_analysis_consultation_turns import _save

FIRST = ('近所の人と知り合いたかったし、星を見たかったので、私は星空観察会の受付を引き受けた。'
         '訂正、星を見たかったのではなく、地域の活動を支えたかった。')
OTHER = '私は星空観察会の受付を引き受けた。望遠鏡の使い方を知りたかったからだ。'
WHY = ('近所の人と知り合いたかった', '地域の活動を支えたかった')
FIRST_CHANGE = FIRST.replace('星を見たかったのではなく', '近所の人と知り合いたかったのではなく')
REVISED = FIRST + '再訂正、地域の活動を支えたかったのではなく、夜空の写真を撮りたかった。'
QUOTED = FIRST.partition('訂正')[0] + '訂正、「星を見たかった」ではなく「地域の活動を支えたかった」です。'
TARGETED = ('友人から朗読会の司会を頼まれた。人前で話したかったし、時間もあったので、私は引き受けた。'
            '朗読会の司会を引き受けた理由を「人前で話したかった」から「友人を応援したかった」に訂正した。')


@pytest.mark.parametrize('text, reasons, old', [
    (FIRST, WHY, ['星を見たかった']),
    (QUOTED, WHY, ['星を見たかった']),
    (FIRST.replace('訂正、', '訂正。'), WHY, ['星を見たかった']),
    (FIRST.replace('星を見たかったので', '時間もあったので')
          .replace('星を見たかったのではなく', '時間があったのではなく'), WHY, ['時間もあった']),
    (FIRST_CHANGE, (WHY[1], '星を見たかった'), [WHY[0]]),
    (REVISED, (WHY[0], '夜空の写真を撮りたかった'), ['星を見たかった', WHY[1]]),
    (TARGETED, ('友人を応援したかった', '時間もあった'), ['人前で話したかった']),
])
def test_one_record_keeps_both_current_reasons_and_no_invented_comparison(text, reasons, old):
    saved = _save(((text, ''),), reading='acceptance_reasons')
    before = deepcopy(saved)
    assert text == saved['nodes'][0]['explanation']
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(saved, tier)
        node, = graph['nodes']
        assert not graph['edges']
        assert node['title'] == '／'.join(reasons)
        assert all(why in body and why in node['explanation'] for why in reasons)
        assert all(why not in json.dumps(graph, ensure_ascii=False) for why in old)
        assert ('書き直しています' in body) is (tier == 'premium')
        assert graph['overview']['primary_structures'][0]['scope'] == 'in_this_record'
        assert graph['accessibility_linear_order'] == [node['node_ref']]
    assert before == saved


@pytest.mark.parametrize('notes', [(FIRST, OTHER), (OTHER, FIRST)])
def test_separate_records_do_not_exchange_reasons_or_reintroduce_the_previous_statement(notes):
    saved = _save(tuple((note, '') for note in notes), reading='acceptance_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert all(why in body for why in (*WHY, '望遠鏡の使い方を知りたかった'))
        assert '星を見たかった' not in json.dumps(graph, ensure_ascii=False)
        edge, = graph['edges']
        assert [edge['from_ref'], edge['to_ref']] == [n['node_ref'] for n in graph['nodes']]
        for node, note in zip(graph['nodes'], notes, strict=True):
            assert (WHY[0] in node['title'] and WHY[1] in node['title']) is (note == FIRST)
            assert ('望遠鏡' in node['explanation']) is (note == OTHER)
        if tier == 'premium':
            assert '「近所の人と知り合いたかった」という理由はそのままに' in body
            assert '「地域の活動を支えたかった」と書き直しています' in body


@pytest.mark.parametrize('invalid', [
    FIRST.replace('私は', '後輩は'),
    FIRST.replace('引き受けた', '引き受けたい'),
    FIRST.replace('星を見たかったのではなく', '外で食べたかったのではなく'),
    FIRST.replace(WHY[1], '後輩が地域の活動を支えたかった'),
    FIRST.replace(WHY[1], '多分地域の活動を支えたかった'),
    FIRST.replace(WHY[1], WHY[0]),
    FIRST.replace(WHY[0], '星を見たかった'),
    FIRST + '実際には断った。',
    FIRST.replace('訂正', '再訂正'),
    REVISED.replace('地域の活動を支えたかったのではなく', '星を見たかったのではなく'),
    TARGETED.replace('司会を引き受けた理由', '受付を引き受けた理由'),
])
def test_ambiguous_withdrawn_unfinished_or_other_peoples_choices_do_not_supply_a_reason(invalid):
    assert not single_acceptance(invalid)
    assert not comparison((invalid, OTHER))


def test_need_coverage_for_each_revision_and_independent_confirmation_of_the_actual_action():
    field = dict(field=2, source_role='ORIGINAL_INPUT', text=REVISED)
    action, old, correction = REVISED.removesuffix('。').split('。')
    def accepted(*quotes):
        return accepted_choice(1, {'memo': (field, REVISED)}, {2: quotes})
    assert accepted(('RECORDED', action), ('RECORDED', old), ('RECORDED', correction))
    assert not accepted(('RECORDED', action), ('RECORDED', old))
    assert not accepted(('PERSON_WISH', action), ('RECORDED', old), ('RECORDED', correction))
    assert not accepted(('RECORDED', action), ('RECORDED', correction))
    assert not accepted((None, REVISED))
    field['fragment_is_complete_field'] = False
    assert not accepted(('RECORDED', REVISED))
