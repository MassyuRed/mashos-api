"""An overlapping object is context, not the reason for a later decision."""
import json

import pytest

from test_analysis_reply_anchors import _prepare, reader
from test_analysis_distant_requests import separated


@pytest.mark.parametrize('indices', [(0,), (5,), (5, 12)])
def test_retained_events_use_local_ids_without_losing_or_labelling_the_originals(indices):
    entries = [(s, '') for s in separated(15)]
    for index in indices:
        entries[index] = ('庭で機材を見た。', '')
    parent = _prepare(entries)
    view = reader.reply_view(parent)
    plan = reader.core.semantic_node_local_v4_wire_messages(view, 'PLAN')
    system, data = reader.selection_messages(parent, plan)
    assert data is plan[1]
    records = json.loads(data['content'])['history_stage']['records']
    assert records == sorted([2, 14] + [i + 1 for i in indices])
    assert '依頼のない記録では出来事を選びます。' in system['content']
    assert f'n1からn{len(records)}までの計{len(records)}ノードです。' in system['content']
    for record in records:
        assert f'n{records.index(record)+1}はrecord {record}のfield ' in system['content']
    assert '庭で機材を見た' not in system['content']
    assert [r[0] for r in reader.reasoned_replies(parent)] == [2, 14]


def test_a_reported_reply_cannot_be_described_as_an_event():
    entries = [(s, '') for s in separated(15)]
    entries[7] = ('庭で機材を見た。叔母が断ったと聞いた。', '')
    parent = _prepare(entries)
    assert reader.reply_view(parent) is parent
    assert not reader.reasoned_replies(parent)
