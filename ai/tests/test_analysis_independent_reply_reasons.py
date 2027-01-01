"""Distinct requests need two separate, fully located explanations."""
import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    read_original_history, retained_reply_history,
)
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_initial_reply_plan import _model, _read
from test_analysis_original_history import choice_sql_source, sql_script, sql_source  # noqa: F401
from test_analysis_recorded_reply_update import _seed, stage_resume_storage
from test_analysis_reply_anchors import _prepare, _synthetic_provider_consent, prepared, reader, receipt
from test_analysis_three_reply_history import _saved

LEND = '福山さんに機材の貸し出しを頼まれた。私は倉庫の鍵を持っていたので引き受けた。'
CARRY = '福山さんに機材の運搬を頼まれた。私は腰が痛かったので断った。'
OTHER = '庭で月を見た。'


@pytest.mark.parametrize('answer', [CARRY, CARRY.replace('腰が痛かったので断った', '車があるので引き受けた'),
                                    CARRY.replace('腰が痛かった', '他の予定がある')])
@pytest.mark.parametrize('pos', [None, 0, 1, 2])
def test_bind_two_independent_reasons(monkeypatch, answer, pos):
    records = [LEND, answer]
    if pos is not None:
        records.insert(pos, OTHER)
    p = prepared(*records)
    calls = []
    artifact, coverage = _read(monkeypatch, p, calls)
    assert len(calls) == 1 and coverage['mapped_count'] == 2 and coverage['processed_count'] == len(records)
    proofs = _saved(artifact)['proof']
    assert len(proofs) == 2 and all(len(pr['roots']) == 2 and not pr['contrasts'] for pr in proofs)
    view = artifact.safe_projection(authenticated_owner_scope=p.frozen.owner_scope)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(view, tier)
        assert len(graph['nodes']) == 4 and len(graph['edges']) == 2
        first, second = text.split('\n\n')
        assert '貸し出し' in first and '倉庫' in first and '運搬' not in first
        assert '運搬' in second and answer.split('。')[1] in second and '倉庫' not in second
        assert '庭' not in str(graph) + text and '同じ依頼' not in text


def test_independent_append_needs_both_original_proofs(monkeypatch):
    saved = _saved(_read(monkeypatch, prepared(LEND, CARRY), [])[0])
    p = prepared(LEND, CARRY, OTHER)
    assert retained_reply_history(p, saved)
    monkeypatch.setattr(service, '_retained_map_evidence', AsyncMock(return_value=saved))
    artifact, coverage = _read(monkeypatch, p, [], prior=dict(items=[dict(id=OWNER)]))
    assert _saved(artifact)['proof'] == saved['proof'] and coverage['processed_count'] == 3
    assert not retained_reply_history(prepared(CARRY, LEND, OTHER), saved)
    forged = deepcopy(saved)
    forged['proof'][1] = forged['proof'][0]
    assert not retained_reply_history(p, forged)
    assert not read_original_history(p, forged, phase='DIRECT_REPLY_UPDATE', selection=receipt(p))
    assert not read_original_history(p, saved, phase='DIRECT_REPLY_UPDATE', selection=receipt(prepared(LEND, CARRY)))


@pytest.mark.parametrize('other', [
    '私は断った。', '母は腰が痛かったので断った。', '私は腰が痛かったらしいので断った。',
    '私は他の依頼を断った。', '私は他の予定があるので他の依頼を断った。',
    '私はまだ迷っているので保留した。', '私は腰が痛かったので断った。と書いたのは兄だ。',
    '私の話だと私は腰が痛かったので断った。', '私は都合が悪いので姉が断った。',
])
def test_no_inferred_or_borrowed_explanation(other):
    assert not reader.independent_replies(prepared(LEND, CARRY.split('。')[0] + '。' + other))


@pytest.mark.parametrize('same_task', [False, True])
def test_two_requesters_never_form_one_choice_rule(monkeypatch, same_task):
    other = CARRY.replace('福山', '本田')
    if same_task:
        other = other.replace('運搬', '貸し出し')
    p = prepared(LEND, other)
    assert not reader.eligible(p)
    artifact = _read(monkeypatch, p, [])[0]
    view = artifact.safe_projection(authenticated_owner_scope=p.frozen.owner_scope)
    proofs = _saved(artifact)['proof']
    assert len(proofs) == 2 and len({v['factor'] for v in proofs}) == 2
    assert all(not v['contrasts'] for v in proofs)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(view, tier)
        left, right = text.split('\n\n')
        assert '福山' in left and '倉庫' in left and '本田' not in left
        assert '本田' in right and '腰' in right and '福山' not in right
        if same_task:
            assert left.splitlines()[0] != right.splitlines()[0]
        assert [n['explanation'] for n in graph['nodes']] == [
            clause + '。' for line in (LEND, other) for clause in line.split('。') if clause]
        assert len(graph['edges']) == 2
    saved = _saved(artifact)
    assert retained_reply_history(prepared(LEND, other, OTHER), saved)
    assert not retained_reply_history(prepared(LEND, other.replace('本田', '石川'), OTHER), saved)


def test_excludes_different_speakers_corrections_and_new_decisions():
    assert not reader.independent_replies(prepared(LEND, CARRY.replace('福山', '本田').replace('私は', '兄は')))
    assert not reader.independent_replies(prepared(LEND, CARRY.replace('運搬', '貸し出し')))
    assert not reader.independent_replies(prepared(LEND, CARRY, '機材を買った。'))
    assert not reader.independent_replies(prepared(LEND, CARRY, '前の返事を撤回した。'))
    p = prepared(LEND, CARRY)
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN')
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=receipt(p, 0))
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=dict(receipt(p), finish_reason='length'))
    assert not read_original_history(p, selection=receipt(p))


def test_split_request_is_confined_to_same_record():
    rows = [(m.split('。')[1] + '。', m.split('。')[0] + '。') for m in (LEND, CARRY)]
    assert reader.independent_replies(_prepare(rows))
    assert not reader.independent_replies(_prepare([rows[0], (rows[1][0], '')]))


CHANGE = ('以前「私は倉庫の鍵を持っていたので引き受けた」と書いたが、それは兄の言葉だった。私は引き受けていない。',
          '福山さんに頼まれた機材の貸し出しのこと。')


def test_exact_correction_requires_both_unedited_roots_and_matching_request():
    history = [(LEND, ''), (CARRY, '')]
    p = _prepare(history)
    saved = _saved(read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=receipt(p))[0])
    phase = 'DIRECT_REASSIGNED_REPLY'
    parent = _prepare(history + [CHANGE])
    assert not read_original_history(parent, phase=phase)
    assert not read_original_history(parent, saved, phase=phase, selection=receipt(p))
    for i in range(2):
        bad = deepcopy(saved)
        bad['proof'][i]['roots'] = saved['proof'][1-i]['roots']
        assert not read_original_history(parent, bad, phase=phase)
    assert not read_original_history(_prepare([(LEND, ''), (CARRY.replace('腰', '頭'), ''), CHANGE]), saved, phase=phase)
    for change in ((CHANGE[0].replace('倉庫', '玄関'), CHANGE[1]), (CHANGE[0], CHANGE[1].replace('福山', '本田')),
                   (CHANGE[0], CHANGE[1].replace('貸し出し', '運搬')), (CHANGE[0].split('。')[0], CHANGE[1]),
                   (CHANGE[0].replace('いない。', 'いないかもしれない。'), CHANGE[1])):
        assert not read_original_history(_prepare(history + [change]), saved, phase=phase)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('reverse', [True, False])
@pytest.mark.parametrize('third', [False, True])
def test_correct_one_reply_retain_the_others_across_saved_reads(choice_sql_source, monkeypatch, tier, reverse, third):
    db = choice_sql_source
    sql = _seed(db, monkeypatch)
    stage_resume_storage(db)
    for migration in ('20261201233408_analysis_disproven_retained_map.sql',
                      '20261204142649_analysis_retained_disproven_paid_plans.sql',
                      '20261212084000_analysis_paid_comparison_continuity.sql'):
        sql_script(db, migration)
    ids = [r['original']['id'] for r in source_snapshot(5)['members']]

    def insert(i, memo, action=''):
        sql('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            ids[i], OWNER, f'2026-11-{11+i}T01:00:00', memo, action, ['生活'], ['平穏'], '[]')

    insert(0, CARRY if reverse else LEND)
    insert(1, LEND if reverse else CARRY)
    if third:
        insert(2, '木戸さんに夕食の支度を頼まれた。私は仕事なので断った。')
    sql('update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)

    async def check():
        calls = []
        initial = await service.ensure_map(OWNER, model_source=_model(calls), paid_only=True)
        assert initial['report_id'] and len(calls) == 1
        month = await service.ensure_map(OWNER, monthly=True, ensure=False)
        assert len(initial['meta']['edges']) == (3 if third else 2)
        insert(3 if third else 2, OTHER)
        insert(4 if third else 3, *CHANGE)
        updated = await service.ensure_map(OWNER, model_source=_model(calls, 503), paid_only=True)
        assert updated['report_id'] and updated['report_id'] != initial['report_id'] and len(calls) == 1
        reread = await service.ensure_map(OWNER, ensure=False, paid_only=True)
        assert updated['content_text'] == reread['content_text'] and updated['meta'] == reread['meta']
        assert '腰が痛かった' in reread['content_text'] and '倉庫' not in str(reread['meta']) + reread['content_text']
        count = 2 if third else 1
        assert ('夕食の支度' in reread['content_text']) == third
        assert len(reread['meta']['nodes']) == count * 2 and len(reread['meta']['edges']) == count
        assert (await service.ensure_map(OWNER, monthly=True, ensure=False))['content_text'] == month['content_text']

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())
