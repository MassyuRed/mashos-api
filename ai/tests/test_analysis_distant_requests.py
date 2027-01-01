"""Classify every original, ask only about complete independent requests."""
import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

import analysis_cumulative_service as service
import analysis_model_source as source
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    read_original_history, only_reply_withdrawn, surviving_entry,
)
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import CHANGE, LEND, CARRY, OTHER
from test_analysis_initial_reply_plan import _read
from test_analysis_reply_anchors import _prepare, prepared, reader
from test_analysis_single_reason_reply import FAMILY
from test_analysis_three_reply_history import _saved


def separated(n, other=CARRY):
    return [OTHER, LEND] + ['喫茶店で紅茶を飲んだ。'] * (n - 4) + [other, OTHER]


@pytest.mark.parametrize('count', [7, 13, 128])
@pytest.mark.parametrize('other,expected', [(CARRY, 2), (FAMILY, 1)])
def test_split_only_after_reading_every_record(monkeypatch, count, other, expected):
    records = separated(count, other)
    parent = prepared(*records)
    split = not source.semantic_analysis_input_fits(parent)
    assert split == (count == 128)
    calls = []
    artifact, coverage = _read(monkeypatch, parent, calls, per_phase=split)
    (system, user), = calls
    assert f'n1はrecord 2のfieldだけ、n2はrecord {count-1}のfieldだけ' in system['content']
    assert json.loads(user['content'])['history_stage']['records'] == [2, count - 1]
    assert coverage['processed_count'] == count and coverage['mapped_count'] == expected
    saved = _saved(artifact)
    assert len(saved['members']) == count and len(saved['proof']) == expected
    assert [a['records'] for a in saved['proof']] == [
        [parent.frozen.members[i].saved_record_ref] for i in [1, count-2][:expected]]
    graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert len(graph['edges']) == expected and len(graph['nodes']) == 2 * expected
    assert '倉庫の鍵' in text and ('腰' in text) == (expected == 2)
    assert all(word not in text for word in ('喫茶店', '紅茶', '音響', '庭', '姉'))
    receipt = artifact.private_evidence()['graph']['meaning_review']['reply_selection']['phase']
    # Even a change to a simple event outside the leaf invalidates the receipt.
    altered = prepared('美術館で絵を見た。', *records[1:])
    assert not read_original_history(altered, phase='DIRECT_REPLY_PLAN', selection=receipt)


@pytest.mark.parametrize('extra', [
    '前の依頼への返事は撤回した。', '今日は機材の貸し出しを断った。',
    '返事を聞いた。', '返答を読んだ。', '機材を買うことにした。', '予定を見た。', '月を見た。あれは兄の話だ。',
    '川を見た。私は迷っていた。', '木戸さんに夕食の支度を頼まれた。私は仕事なので返事を保留した。',
])
def test_a_single_unresolved_record_disallows_focusing(extra):
    rows = separated(15)
    rows[6] = extra
    p = prepared(*rows)
    assert reader.reply_view(p) is p


def test_second_field_and_conversation_cannot_be_omitted():
    records = [(text, '') for text in separated(15)]
    records[5] = (OTHER, '私が断ったのは別の日だ。')
    assert not reader.reasoned_replies(_prepare(records))
    p = prepared(*separated(15))
    for change in [dict(active_source_updates=True), dict(map_correction_sources_json='[]'),
                   dict(complete_choice_source_json='[]'), dict(source_count=14)]:
        candidate = replace(p, **change)
        assert reader.reply_view(candidate) is candidate


@pytest.mark.parametrize('other', [FAMILY, CARRY])
@pytest.mark.parametrize('after', [[], [(OTHER, '')]])
def test_withdrawal_must_rebind_the_original_record(monkeypatch, other, after):
    rows = separated(16, other)
    artifact, _ = _read(monkeypatch, prepared(*rows), [])
    saved = _saved(artifact)
    current = _prepare([(memo, '') for memo in rows] + [CHANGE] + after)
    match = reader.reassigned_reply(current, single=other == FAMILY)
    assert match and match[2] == len(rows) + 1
    check = only_reply_withdrawn if other == FAMILY else surviving_entry
    assert check(current, saved, match)
    bad = deepcopy(saved)
    bad['proof'][0]['roots'][0] = 'different'
    assert not check(current, bad, match)


@pytest.mark.parametrize('other', [FAMILY, CARRY])
def test_no_new_inference_for_verified_events_only(monkeypatch, other):
    rows = separated(13, other)
    artifact, _ = _read(monkeypatch, prepared(*rows), [])
    saved = _saved(artifact)
    monkeypatch.setattr(service, '_retained_map_evidence', AsyncMock(return_value=saved))
    calls = []
    current = prepared(*rows, OTHER)
    updated, coverage = _read(monkeypatch, current, calls, prior=dict(items=[dict(id=OWNER)]))
    assert calls == [] and coverage['processed_count'] == 14
    assert _saved(updated)['proof'] == saved['proof']
    assert updated.artifact_id != artifact.artifact_id
    assert not read_original_history(current, phase='UNCHANGED_REPLIES')
    for key in ('roots', 'factor'):
        bad = deepcopy(saved)
        if key == 'roots':
            bad['proof'][0][key][0] = 'replaced'
        else:
            bad['proof'][0][key] += '違う'
        assert not read_original_history(current, bad, phase='UNCHANGED_REPLIES')
    edited = prepared('森で鳥を見た。', *rows[1:], OTHER)
    assert not read_original_history(edited, saved, phase='UNCHANGED_REPLIES')
    assert not read_original_history(prepared(*rows, '書いたのは私ではない。'), saved, phase='UNCHANGED_REPLIES')


def test_shared_noun_is_read_but_never_used_as_a_reason(monkeypatch):
    rows = separated(17)
    rows[7] = '機材を買った。'
    calls = []
    artifact, coverage = _read(monkeypatch, prepared(*rows), calls)
    assert len(calls) == 1
    assert json.loads(calls[0][1]['content'])['history_stage']['records'] == [2, 8, 16]
    assert coverage['processed_count'] == 17 and coverage['mapped_count'] == 2
    graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert '買った' not in text + str(graph)
    assert '倉庫' in text and '腰' in text
    rows[3:8] = ['機材を買った。'] * 5
    parent = prepared(*rows)
    assert reader.reply_view(parent) is parent
