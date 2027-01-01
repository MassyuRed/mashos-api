"""Keep all three personal decisions, including on append and partial withdrawal."""
from copy import deepcopy
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    read_original_history, retained_reply_history,
)
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import CHANGE, LEND, CARRY, OTHER
from test_analysis_initial_reply_plan import _read
from test_analysis_reply_anchors import _prepare, prepared, reader
from test_analysis_single_reason_reply import FAMILY
from test_analysis_three_reply_history import _saved

THIRD = '木戸さんに夕食の支度を頼まれた。私は仕事なので断った。'


@pytest.mark.parametrize('count', [3, 14, 96])
@pytest.mark.parametrize('middle', [CARRY, FAMILY])
def test_bind_every_decision_and_keep_only_survivors(monkeypatch, count, middle):
    data = [LEND] + [OTHER] * (count - 3) + [middle, THIRD]
    parent = prepared(*data)
    calls = []
    result, coverage = _read(monkeypatch, parent, calls, per_phase=count == 96)
    expected = 3 if middle == CARRY else 2
    saved = _saved(result)
    assert len(calls) == 1 and coverage['processed_count'] == count
    assert coverage['mapped_count'] == len(saved['proof']) == expected
    for tier in ('plus', 'premium'):
        g, body = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(g['edges']) == expected and len(g['nodes']) == expected * 2
        assert '倉庫' in body and '夕食' in body and '姉' not in body and ('腰' in body) == (middle == CARRY)
    prior = _prepare([(m, '') for m in data] + [CHANGE, (OTHER, '')])
    revision = 'DIRECT_REASSIGNED_REPLY'
    updated, _ = read_original_history(prior, saved, phase=revision)
    assert _saved(updated)['proof'] == saved['proof'][1:]
    for i in range(expected):
        broken = deepcopy(saved)
        broken['proof'][i]['roots'][0] = 'stale'
        assert not read_original_history(prior, broken, phase=revision)
    if count > 6:
        again = prepared(*data, OTHER)
        assert retained_reply_history(again, saved)
        same, _ = read_original_history(again, saved, phase='UNCHANGED_REPLIES')
        assert _saved(same)['proof'] == saved['proof']


def test_new_third_request_needs_a_new_selection(monkeypatch):
    data = [LEND, CARRY] + [OTHER]*6
    saved = _saved(_read(monkeypatch, prepared(*data), [])[0])
    appended = prepared(*data, THIRD)
    assert retained_reply_history(appended, saved)
    assert not read_original_history(appended, saved, phase='UNCHANGED_REPLIES')
    monkeypatch.setattr(service, '_retained_map_evidence', AsyncMock(return_value=saved))
    calls = []
    result, _ = _read(monkeypatch, appended, calls, prior={'items':[{'id':OWNER}]})
    assert len(calls) == 1 and len(_saved(result)['proof']) == 3
    assert _saved(result)['proof'][:2] == saved['proof']


def test_check_every_pair_and_do_not_trim_other_sources():
    for extra in [LEND, CARRY, THIRD.replace('断った', '保留した'), CARRY.replace('私は', '母は')]:
        assert not reader.reasoned_replies(prepared(LEND, CARRY, extra))
    assert not reader.reasoned_replies(prepared(LEND, CARRY, THIRD, FAMILY))
    parent = prepared(LEND, CARRY, THIRD, *[OTHER]*10)
    for changed in [dict(active_source_updates=True), dict(map_correction_sources_json='[]'),
                    dict(complete_choice_source_json='[]')]:
        candidate = replace(parent, **changed)
        assert reader.reply_view(candidate) is candidate
    repeat = CARRY.replace('福山', '上原')
    rows = reader.reasoned_replies(prepared(LEND, CARRY, repeat))
    assert [bool(row[1].get('requester_heading')) for row in rows] == [False, True, True]


def test_the_same_noun_in_a_separate_event_cannot_hide_a_third_reply(monkeypatch):
    gardening = '山中さんから花壇の水やりを頼まれた。私は毎朝庭に出るので引き受けた。'
    data = [gardening, LEND, THIRD, OTHER, '庭で花を見た。']
    parent = prepared(*data)
    assert reader.reply_view(parent) is parent
    calls = []
    result, coverage = _read(monkeypatch, parent, calls)
    assert len(calls) == 1 and coverage['processed_count'] == 5 and coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, body = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and '毎朝庭に出る' in body and '花を見た' not in body + str(graph)
    assert not reader.reasoned_replies(prepared(*data, '水やりを断ったかもしれない。'))
