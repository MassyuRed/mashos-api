"""A third answer stays a separate decision through enrollment and later appends."""
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    read_original_history, retained_reply_history,
)
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
from test_analysis_cumulative import OWNER
from test_analysis_initial_reply_plan import ACCEPT, ASK, DECLINE, _read
from test_analysis_reply_anchors import prepared, reader, receipt

THIRD = ASK + '私は家族と出かけるので断った。'
FIRST = '花壇に水をやった。'
NEXT = '駅で新聞を買った。'


def _saved(artifact):
    evidence = artifact.private_evidence()
    return dict(proof=evidence['graph']['meaning_review'][REVIEW_KEY],
                members=evidence['source_members'])


@pytest.mark.parametrize('pos', range(4))
def test_initial_plan_keeps_each_reason_and_reads_incidental_record(monkeypatch, pos):
    records = [ACCEPT, DECLINE, THIRD]
    records.insert(pos, FIRST)
    p = prepared(*records)
    calls = []
    artifact, coverage = _read(monkeypatch, p, calls)
    assert len(calls) == 1
    assert coverage['mapped_count'] == 3 and coverage['processed_count'] == 4
    proofs = _saved(artifact)['proof']
    assert len(proofs) == 2 and len(proofs[0]['contrasts']) == 1 and not proofs[1]['contrasts']
    assert set(proofs[0]['records']).isdisjoint(proofs[1]['records'])
    view = artifact.safe_projection(authenticated_owner_scope=p.frozen.owner_scope)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(view, tier)
        assert len(graph['nodes']) == 4 and len(graph['edges']) == 2
        assert all(s in text for s in ('休日', '当直', '家族と出かける'))
        assert '花壇' not in text + str(graph)


def test_update_after_initial_three_preserves_exact_proof(monkeypatch):
    old = prepared(ACCEPT, DECLINE, THIRD)
    saved = _saved(_read(monkeypatch, old, [])[0])
    parent = prepared(ACCEPT, DECLINE, THIRD, FIRST, NEXT)
    assert retained_reply_history(parent, saved)
    monkeypatch.setattr(service, '_retained_map_evidence', AsyncMock(return_value=saved))
    calls = []
    artifact, coverage = _read(monkeypatch, parent, calls, prior=dict(items=[{'id': OWNER}]))
    assert len(calls) == 1 and coverage['processed_count'] == 5
    assert _saved(artifact)['proof'] == saved['proof']
    for field in ('proof', 'members'):
        incomplete = deepcopy(saved)
        incomplete[field].pop()
        assert not retained_reply_history(parent, incomplete)
    changed = prepared(ACCEPT, DECLINE, THIRD.replace('家族', '友達'), FIRST)
    assert not retained_reply_history(changed, saved)
    assert not read_original_history(parent, saved, phase='DIRECT_REPLY_UPDATE', selection=receipt(old))


@pytest.mark.parametrize('last', [ACCEPT, DECLINE, THIRD.replace('西山', '佐野'),
    THIRD.replace('映画祭', '音楽会'), THIRD.replace('私は', '父は'),
    THIRD.replace('断った', '断ったかもしれない'), THIRD.replace('断った', '断る予定だ'),
    THIRD + '後から取り消した。', THIRD.replace('私は', '母によると私は'),
    THIRD.replace('私は', '弟の話では私は'), THIRD.replace('私は', '先輩によれば私は'),
    ASK + '母の話だと私は病欠なので断った。', ASK + '噂では私は病欠なので断った。',
    ASK + '伝聞では私は病欠なので断った。', ASK + '妹に聞くと私は病欠なので断った。',
    ASK + '母の話だと病欠なので私は断った。', ASK + '姉に聞けば休みなので私は引き受けた。',
    ASK + '私は父の話だと病欠なので断った。', ASK + '兄の証言では病欠なので私は断った。'])
def test_ambiguous_or_unrelated_replies_do_not_supply_third_fact(last):
    assert not reader.three_replies(prepared(ACCEPT, DECLINE, FIRST, last))


@pytest.mark.parametrize('extra', [ASK + '私は当番なので断った。', '訂正した。', '返事を変えた。', '映画祭の案内係を辞退した。'])
def test_fourth_decision_or_unclear_update_returns_to_full_reader(extra):
    assert not reader.three_replies(prepared(ACCEPT, DECLINE, THIRD, extra))
