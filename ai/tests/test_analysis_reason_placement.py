"""Reasons attach to an actual selected reply, even in a following sentence."""
import asyncio
from copy import deepcopy

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    both_replies_withdrawn, read_original_history,
)
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_independent_reply_reasons import CHANGE, CARRY, LEND, OTHER
from test_analysis_initial_reply_plan import _model
from test_analysis_original_history import choice_sql_source, sql_script, sql_source  # noqa: F401
from test_analysis_recorded_reply_update import _seed, stage_resume_storage
from test_analysis_reply_anchors import _prepare, _synthetic_provider_consent, prepared, reader, receipt
from test_analysis_three_reply_history import _saved


SECOND = ('前に「私は腰が痛かったので断った」と書いたけど、あれは妹の言葉だった。私は断っていない。',
          '福山さんから頼まれた機材の運搬の話。')
FIXED = '奥田さんに資料の印刷を頼まれた。'
ASK = '奥田さんに机の運搬を頼まれた。'


@pytest.mark.parametrize('first,second,position', [
    ('私は昼が空いているから引き受けた。', '私は車がないから、断った。', -1),
    ('私は仕事のため断った。', '私は近くに住んでいるため引き受けた。', -1),
    ('休みなので、私は引き受けた。', '私は予定があるので、断った。', -1),
    ('私は引き受けた。自宅が近いからだ。', '私は断った。仕事のためだ。', -2),
    ('私は断った。出張があるからだ。', '私は引き受けた。時間があるからだ。', -2),
])
def test_both_clauses_are_visible_on_the_correct_link(first, second, position):
    parent = prepared(FIXED + first, ASK + second)
    phase = 'DIRECT_REPLY_PLAN'
    artifact, coverage = read_original_history(parent, phase=phase, selection=receipt(parent, position))
    assert coverage['mapped_count'] == coverage['processed_count'] == 2
    view = artifact.safe_projection(authenticated_owner_scope=parent.frozen.owner_scope)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(view, tier)
        assert [n['explanation'] for n in graph['nodes']] == [FIXED, first, ASK, second]
        assert len(graph['edges']) == 2 and all(e['relation_kind'] == 'SHARED_MEANING' for e in graph['edges'])
        assert all(t.removesuffix('。') in section for t, section in zip([first, second], text.split('\n\n'), strict=True))
    assert not read_original_history(parent, phase=phase, selection=receipt(parent, 0))
    if position == -2:
        # A pointer to the explanation alone cannot stand in for a decision.
        assert not read_original_history(parent, phase=phase, selection=receipt(parent, -1))


@pytest.mark.parametrize('line', [
    '私は明日から引き受けた。', '私は駅から引き受けた。', '私は朝から引き受けた。',
    '私は帰ってから断った。', '私は兄から引き受けた。', '私は断った。雨が降った。',
    '私は断った。母が出張するからだ。', '私は断った。行けないからだと聞いた。',
    '私は断った。仕事のためだ。と弟が言った。', '私は断った。仕事のためだ。後から引き受けた。',
    '私は断った。仮に予定があるからだ。', '私は母によれば予定があるから断った。',
    '私は引き受けた。明日からだ。', '私は暇らしいから引き受けた。', '兄は暇だから引き受けた。',
    '私は断った。理由は忘れた。', '私は断った。別の話だが明日は出張だからだ。',
])
def test_time_origin_hearsay_or_unspecified_sequence_is_not_a_reason(line):
    assert not reader.independent_replies(prepared(FIXED + '私は先約があるので断った。', ASK + line))


def test_an_action_and_an_answer_in_separate_fields_stay_with_their_record():
    rows = [('私は忙しいため、断った。', FIXED), ('私は引き受けた。会場が近いからだ。', ASK)]
    assert reader.independent_replies(_prepare(rows))
    assert not reader.independent_replies(_prepare([rows[0], ('私は引き受けた。', ASK)]))


@pytest.mark.parametrize('first,second', [(CHANGE, SECOND), (SECOND, CHANGE)])
def test_two_corrections_must_rebind_the_old_pair_or_the_exact_survivor(first, second):
    rows = [(LEND, ''), (CARRY, '')]
    old = _prepare(rows)
    saved = _saved(read_original_history(old, phase='DIRECT_REPLY_PLAN', selection=receipt(old))[0])
    one = _prepare(rows + [first])
    newer = _saved(read_original_history(one, saved, phase='DIRECT_REASSIGNED_REPLY')[0])
    new = _prepare(rows + [first, (OTHER, ''), second])
    pair = reader.reassigned_reply(new, both=True)
    for prior in [saved, newer]:
        assert both_replies_withdrawn(new, prior, pair)
        for fault in ['roots', 'factor']:
            damaged = deepcopy(prior)
            if fault == 'factor':
                damaged['proof'][0]['factor'] += '別'
            else:
                damaged['proof'][0]['roots'] = saved['proof'][1]['roots'] + ['bogus']
            assert not both_replies_withdrawn(new, damaged, pair)
    for bad in [first, (second[0], first[1]), (second[0].split('。')[0], second[1]),
                (second[0], second[1].replace('福山', '大町'))]:
        assert not reader.reassigned_reply(_prepare(rows + [first, bad]), both=True)
    assert not reader.reassigned_reply(_prepare(rows + [first, ('前の返事を変えた。', ''), second]), both=True)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('refresh_between', [False, True])
def test_never_show_another_persons_reply_after_the_second_correction(
        choice_sql_source, monkeypatch, tier, refresh_between):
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

    insert(0, LEND)
    insert(1, CARRY)
    sql('update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)

    async def check():
        calls = []
        first = await service.ensure_map(OWNER, model_source=_model(calls), paid_only=True)
        assert first['report_id'] and len(calls) == 1
        month = await service.ensure_map(OWNER, monthly=True, ensure=False)
        insert(2, *CHANGE)
        if refresh_between:
            one = await service.ensure_map(OWNER, model_source=_model(calls, 503), paid_only=True)
            assert '腰が痛かった' in one['content_text'] and '倉庫' not in one['content_text']
        insert(3, OTHER)
        insert(4, *SECOND)
        result = await service.ensure_map(OWNER, model_source=_model(calls, 503), paid_only=True)
        assert len(calls) == 1 and not result['report_id'] and result['reason'] == 'insufficient_input'
        for retained in (False, True, True):
            latest = await service.ensure_map(OWNER, ensure=False, paid_only=True, retained_read=retained)
            assert not latest['report_id'] and not latest['content_text'] and not latest['meta']
            # Legacy Premium clients may open an IF on a retained map.
            # They must receive no map and never receive a stale one.
            expected = ('analysis_saved_map_unavailable' if tier == 'premium' and not retained
                        else service.INSUFFICIENT_MAP_INPUT)
            assert latest['skip_reason'] == expected
        assert (await service.ensure_map(OWNER, monthly=True, ensure=False))['content_text'] == month['content_text']
        sql('update public.emotions set memo=$1 where id=$2', '別の話だった。', ids[4])
        assert not (await service.read_maps(OWNER, retained=True, retained_latest_only=True)).get('prior_disproven')

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())
