"""A saved choice contrast is optional. Separate requests cannot supply one."""
import asyncio
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
import emlis_watashi_map_context as context


_ACCEPT = '倉庫の鍵を持っていたので、私は機材の貸し出しを引き受けた。'
_DECLINE = '倉庫の鍵を持っていなかったので、私は機材の貸し出しを断った。'
_OTHER = '腰が痛かったので、私は機材の運搬を断った。'


@pytest.fixture
def request_map(monkeypatch):
    owner, first, second, rid, report_id = (str(UUID(int=i)) for i in range(1, 6))
    rows = {key: dict(id=key, memo='', memo_action=action, created_at=f'2026-12-{day}T09:00:00Z')
            for key, action, day in [(first, _ACCEPT, 10), (second, _DECLINE, 11), (rid, _ACCEPT, 13)]}
    original = dict(rows[rid])

    def point(ref, key):
        quote = rows[key]['memo_action']
        return dict(node_ref=ref, record_refs=[key], evidence_refs=[dict(
            field_path='memo_action', scalar_start=0, scalar_end=len(quote),
            literal_sha256=sha256(quote.encode()).hexdigest())])

    saved = AsyncMock(return_value=dict(nodes=[point('n1', first), point('n2', second)]))
    visible = AsyncMock(return_value=rows)
    report = dict(id=report_id, generated_at='2026-12-12T09:00:00Z', period_end='2026-12-11T10:00:00Z')
    projection = dict(wire_kind='watashi.map.v3', nodes=[], edges=[], overview=dict(primary_structures=[]))
    report['content_json'] = dict(watashiMap=projection)
    result = dict(subscription_tier='premium', items=[report])
    monkeypatch.setattr(maps, 'read_maps', AsyncMock(return_value=result))
    monkeypatch.setattr(maps, '_saved_branch_review', saved)
    monkeypatch.setattr(context, '_visible_records', visible)

    def receive(**options):
        return asyncio.run(context.read_emlis_watashi_map_context(owner, original, **options))

    def add_pair(task, refs, *, contrast):
        a, b = refs
        projection['nodes'].extend([
            dict(node_ref=a, perspective='SELF', node_kind='CHOICE_OUTPUT' if contrast else 'STATE_CONTEXT'),
            dict(node_ref=b, perspective='SELF', node_kind='CHOICE_OUTPUT')])
        projection['edges'].append(dict(from_ref=a, to_ref=b,
            relation_kind='CONTEXT_CONTRAST' if contrast else 'SHARED_MEANING'))
        projection['overview']['primary_structures'].append(dict(
            scope='across_records' if contrast else 'in_this_record', node_refs=refs,
            title=task + ('を引き受ける条件' if contrast else 'を頼まれたとき'),
            criterion='返事の理由を記録しています。'))

    return receive, original, add_pair, saved, visible, result


def test_independent_requests_never_become_a_choice_contrast(request_map):
    receive, original, add_pair, saved, visible, result = request_map
    report = result['items'].pop()
    assert receive() is None
    result['items'].append(report)
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=False)
    add_pair('機材の運搬', ['n3', 'n4'], contrast=False)
    for choice in (_ACCEPT, _OTHER):
        original['memo_action'] = choice
        assert context._current_choice(original)
        assert receive() is None
        assert receive(answers=[choice]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()


@pytest.mark.parametrize('changed', [
    dict(memo_action=_OTHER), dict(memo_action=_DECLINE),
    dict(memo='引き受けたのは私ではなく兄です。'), dict(created_at='2026-12-14T09:00:00Z'),
])
def test_saved_choice_binding_must_still_describe_this_input(request_map, changed):
    receive, original, add_pair, saved, _, result = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    add_pair('機材の運搬', ['n3', 'n4'], contrast=False)
    receipt = receive()
    assert '倉庫の鍵を持っていなかった' in receipt['text'] and '運搬' not in receipt['text']
    binding = receipt['binding']
    assert receive(binding=binding) == binding
    result['subscription_tier'] = 'plus'
    assert receive() is None
    # The previous Premium observation is still readable after a downgrade.
    original.update(memo=None, created_at='2026-12-13T18:00:00+09:00')
    assert receive(binding=binding) == binding
    # Leave the records returned by the second read intact. A changed
    # snapshot in the thread still makes this optional comparison stale.
    original.update(changed)
    assert receive(binding=binding) is None
    saved.assert_awaited_once()
