import json

import pytest
from test_analysis_reply_anchors import core, prepared, reader

A = '浜田さんに準備室の片付けを頼まれた。私は引き受けた。'
B = '浜田さんに工作室の片付けを頼まれた。私は断った。'


@pytest.mark.parametrize('prefix', ['', '昨日の昼、'])
def test_same_requester_does_not_make_two_jobs_identical(prefix):
    item = prepared(prefix + A, prefix + B)
    messages = core.semantic_node_local_v4_wire_messages(item, 'PLAN')
    instruction = messages[0]['content']
    assert '依頼の文言が異なります' in instruction
    nodes = json.loads(instruction.split('nodesは次の通りです。')[-1])
    assert len(nodes) == 2
    for index, node in enumerate(nodes, 1):
        cues = [c for unit in node['units'] for c in unit['evidence']]
        assert {c['field'] for c in cues} == {index}
        assert len(cues) >= 2
        assert '片付け' in cues[0]['quote']
    assert not reader.initial_pair(item)


@pytest.mark.parametrize('other', [
    B.replace('工作室', '準備室'), B.replace('浜田', '前田'), B.replace('私は', '兄が'),
    B + '断ったのは母の方だった。', B.replace('断った', '断ろうか迷っている')])
def test_do_not_impersonate_another_reader_or_override_a_correction(other):
    item = prepared(A, other)
    messages = core.semantic_node_local_v4_wire_messages(item, 'PLAN')
    assert '依頼の文言が異なります' not in messages[0]['content']


def test_three_replies_with_an_exception_bind_all_original_reasons_separately():
    request = '担当者に駅の案内を頼まれた。'
    one = request + '私は夜勤なので断った。'
    two = request + '私は休みなので引き受けた。'
    three = request + '今回は夜勤でも昼に時間があるので私は引き受けた。'
    p = prepared(one, two, three)
    prompt = core.semantic_node_local_v4_wire_messages(p, 'PLAN')[0]['content']
    assert '三つの記録をそれぞれ独立' in prompt
    nodes = json.loads(prompt.split('nodesは次の通りです。')[-1])
    assert len(nodes) == 3
    for i, node in enumerate(nodes, 1):
        assert len(node['units']) == 1
        assert [e['field'] for e in node['units'][0]['evidence']] == [i, i]
    for changed in (three.replace('駅の案内', '車の運転'), three.replace('私は', '父は'), three + '訂正した。'):
        msg = core.semantic_node_local_v4_wire_messages(prepared(one, two, changed), 'PLAN')
        assert '三つの記録をそれぞれ独立' not in msg[0]['content']
