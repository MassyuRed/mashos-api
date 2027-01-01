"""Keep the shared request legible even when it has no noun heading."""
import hashlib
import json
import pytest
from test_analysis_reply_anchors import answer, core, read_original_history, reader
from test_analysis_named_contacts import _prepare


def selected(rows):
    prepared = _prepare(rows)
    messages = reader.selection_messages(prepared, core.semantic_node_local_v4_wire_messages(prepared, 'PLAN'))
    fields = json.loads(messages[1]['content'])
    fields['fields'] = [f for f in fields['fields'] if f['field_path'] == 'memo']
    raw = answer([messages[0], dict(messages[1], content=json.dumps(fields))])
    proof = dict(phase='PLAN', raw=raw, messages_sha256=core.semantic_map_hash(messages),
                 raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop')
    return prepared, proof


@pytest.mark.parametrize('split', [False, True])
@pytest.mark.parametrize('ask', ['荷物の受け取りを頼まれた', '店の鍵の受け渡しを頼まれた', '閉店作業を代わってほしいと頼まれた'])
def test_shared_phrase_is_bound_to_both_original_requests(ask, split):
    line = '吉原さんから' + ask + '。'
    rows = [(reply, line) if split else (line + reply, '') for reply in
            ('私は授業があるので断った。', '私は授業が休みになったので引き受けた。')]
    parent, proof = selected(rows)
    item = reader.verified(parent, proof, {})
    assert item and item['comparison']
    assert item['visible']['criterion'].startswith(ask + 'とき、')
    assert '吉原さん' not in item['visible']['description']
    assert read_original_history(parent, selection=proof)
    different = [(s.replace(ask, '会議の準備を頼まれた'), e.replace(ask, '会議の準備を頼まれた')) for s, e in rows]
    changed = _prepare([rows[0], different[1]])
    assert not reader.verified(changed, proof, {})
