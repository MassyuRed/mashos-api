"""Keep all three personal decisions, including on append and partial withdrawal."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from unittest.mock import AsyncMock

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    read_original_history, retained_reply_history,
)
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import CHANGE, LEND, CARRY, OTHER
from test_analysis_initial_reply_plan import _read
from test_analysis_reply_anchors import _prepare, prepared, reader, receipt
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


ADJACENT = [
    ('市川さんから例会の司会を頼まれた。', '進行手順を覚えているので引き受けた。'),
    ('長井さんに棚の移動を頼まれた。', '腕を痛めていて力を出せないので断った。'),
    ('小田さんから発表会の撮影を頼まれた。', '写真を撮るのが好きなので引き受けた。'),
]
SCHEDULE = [
    (ADJACENT[0][0], '午後に時間があるので引き受けた。'),
    (ADJACENT[1][0], '腰が痛かったので断った。'),
    (ADJACENT[2][0], '日曜は休みなので、引き受けた。'),
]


@pytest.mark.parametrize('split', [False, True])
@pytest.mark.parametrize('entries', [ADJACENT, SCHEDULE])
def test_direct_requests_keep_original_unmarked_answers_and_exact_corrections(split, entries):
    records = [(reply, request) if split else (request + reply, '') for request, reply in entries]
    parent = _prepare(records)
    plan = receipt(parent)
    if split:
        # Select one cue per record, in the memo that actually held the answer.
        packet = json.loads(plan['raw'])
        memo = {f['field'] for f in json.loads(parent.material_json)['fields'] if f['field_path'] == 'memo'}
        nodes = [n for n in packet['nodes'] if n['units'][0]['evidence'][0]['field'] in memo]
        packet['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(nodes, 1)]
        plan['raw'] = json.dumps(packet, ensure_ascii=False)
        plan['raw_sha256'] = hashlib.sha256(plan['raw'].encode()).hexdigest()
    result, coverage = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=plan)
    assert coverage['mapped_count'] == 3
    saved = _saved(result)
    for tier in ('plus', 'premium'):
        graph, body = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and '私は' not in body
        assert [n['explanation'] for n in graph['nodes']] == [s for pair in entries for s in pair]
    correction = (f'以前「{entries[1][1].removesuffix("。")}」と書いたが、それは兄の返事だった。私は断っていない。',
                  '長井さんに頼まれた棚の移動の話。')
    revised = _prepare(records + [correction])
    assert not reader.reasoned_replies(revised)
    new, _ = read_original_history(revised, saved, phase='DIRECT_REASSIGNED_REPLY')
    assert _saved(new)['proof'] == saved['proof'][::2]


@pytest.mark.parametrize('line', [
    '弟は忙しいので断った。', '同僚の優香が忙しいので断った。', 'ゆうきも忙しいので断った。',
    '日曜は父に時間があるので引き受けた。', '美帆は休みなので引き受けた。', '午後に太郎が休みなので断った。',
    'そこは腰が痛かったので断った。', '妹の予定があるので断った。', '弟は腰が痛かったので断った。',
    '忙しいと聞いたので断った。', '忙しいらしいので断った。', '忙しいので断ったそうだ。',
    'たぶん忙しいので断った。', '仮の話なので断った。', '忙しいと書いてあるので断った。',
    '忙しかったら断った。', '忙しいので断るつもりだ。', '忙しいので断ったわけではない。',
    '昼まで考えた。忙しいので断った。', '「忙しいので断った」と聞いた。', '忙しいので断った。先ほど撤回した。',
])
def test_interrupted_or_uncertain_voice_cannot_supply_an_unmarked_decision(line):
    request = ADJACENT[0][0]
    for row in [(line, request), (request + line, '')]:
        rows = reader.reasoned_replies(_prepare([(LEND, ''), row]))
        assert not rows or [r[0] for r in rows] == [1]


@pytest.mark.parametrize('incoming', [
    '市川さんから美帆に例会の司会を頼まれた。', '市川さんが妹に例会の司会を頼んだ。', '妹が市川さんから司会を頼まれた。',
])
def test_an_available_time_does_not_identify_the_recipient(incoming):
    reply = '午後に時間があるので引き受けた。'
    for row in [(reply, incoming), (incoming + reply, '')]:
        assert not reader.reasoned_replies(_prepare([(LEND, ''), row]))


def test_sparse_split_replies_use_original_record_and_field_numbers():
    entries = [('川で夕日を見た。', '')] * 72
    for i, (request, answer) in zip((0, 36, 71), ADJACENT):
        entries[i] = answer, request
    parent = _prepare(entries)
    view = reader.reply_view(parent)
    system, user = reader.selection_messages(parent, reader.core.semantic_node_local_v4_wire_messages(view, 'PLAN'))
    assert json.loads(user['content'])['history_stage']['records'] == [1, 37, 72]
    for i, (record, memo) in enumerate([(1, 1), (37, 38), (72, 74)], 1):
        assert f'n{i}はrecord {record}です。field {memo + 1}（依頼）とfield {memo}（理由と返事）' in system['content']
    assert all(reply not in system['content'] for _, reply in ADJACENT)


@pytest.mark.parametrize('line, supported', [
    ('昨年も担当してやり方を知っているので引き受けた。', True),
    ('次の週末までに準備が間に合わないので断った。', True),
    ('今朝は自転車を借りられたので引き受けた。', True),
    ('昨年も美穂が担当しているので断った。', False),
    ('今朝は姉が自転車を借りられたので引き受けた。', False),
    ('今年は父に頼まれたので引き受けた。', False),
    ('今年は美穂が間に合わないので断った。', False),
])
def test_time_never_overrides_a_change_of_actor(line, supported):
    request = ADJACENT[0][0]
    for row in [(line, request), (request + line, '')]:
        rows = reader.reasoned_replies(_prepare([(LEND, ''), row])) or []
        assert any(r[0] == 2 for r in rows) == supported
