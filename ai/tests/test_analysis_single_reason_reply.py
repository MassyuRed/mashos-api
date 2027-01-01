"""One witnessed decision, with no explanation transferred from another record."""
import asyncio
from copy import deepcopy

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import (
    only_reply_withdrawn, read_original_history, retained_reply_history,
)
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_independent_reply_reasons import CHANGE, LEND, OTHER
from test_analysis_initial_reply_plan import _model, _read
from test_analysis_original_history import choice_sql_source, sql_script, sql_source  # noqa: F401
from test_analysis_recorded_reply_update import _seed, stage_resume_storage
from test_analysis_reply_anchors import _prepare, _synthetic_provider_consent, prepared, reader, receipt
from test_analysis_three_reply_history import _saved


ASK = '竹内さんから音響の調整を頼まれた。'
BARE = ASK + '私は断った。'
FAMILY = ASK + '姉は用事があるので断った。'


@pytest.mark.parametrize('other', [BARE, FAMILY, BARE + '雪が降った。', BARE + '本を買った。'])
@pytest.mark.parametrize('reverse', [False, True])
def test_only_own_connected_explanation_is_visible(monkeypatch, other, reverse):
    rows = [LEND, other]
    if reverse:
        rows.reverse()
    parent = prepared(*rows, OTHER)
    calls = []
    artifact, coverage = _read(monkeypatch, parent, calls)
    assert len(calls) == 1 and coverage['mapped_count'] == 1 and coverage['processed_count'] == 3
    proof, = _saved(artifact)['proof']
    assert proof['records'] == [parent.frozen.members[int(reverse)].saved_record_ref]
    assert not proof['contrasts'] and len(proof['roots']) == 2
    projection = artifact.safe_projection(authenticated_owner_scope=OWNER)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(projection, tier)
        assert '倉庫の鍵' in text and '貸し出し' in text
        assert not any(term in text + str(graph) for term in ('竹内', '音響', '用事', '断った', '雪', '庭'))
        assert ''.join(n['explanation'] for n in graph['nodes']) == LEND
        edge, = graph['edges']
        assert edge['relation_kind'] == 'SHARED_MEANING'
    assert not reader.independent_replies(parent)


@pytest.mark.parametrize('other', [
    ASK + '私は断った。前の貸し出しの件も本当は断った。', ASK + '私が断ったらしい。',
    ASK + '姉は私が断ったので引き受けた。', ASK + '私は断った。仕事があった。',
    ASK + '私は断りたい。', ASK + '妹が断ったと聞いた。', ASK + '「私は断った」と兄は言った。',
    ASK + '私は予定があるので断ったそうだ。', ASK + '私は断った。姉の話だ。',
    '福山さんに機材の貸し出しを頼まれた。私は断った。', '竹内さんから機材の貸し出しを頼まれた。私は断った。',
    OTHER,
])
def test_no_partial_read_on_unclear_or_overlapping_material(other):
    assert not reader.reasoned_replies(prepared(LEND, other))


def test_following_reason_stays_on_the_selected_answer():
    answer = '私は断った。先約があったからだ。'
    p = prepared(FAMILY, '小島さんに撮影を頼まれた。' + answer)
    for index in (0, -1):
        assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=receipt(p, index))
    artifact, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=receipt(p, -2))
    graph, _ = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert graph['nodes'][1]['explanation'] == answer


def test_recheck_each_saved_root_on_update_and_correction():
    p = prepared(BARE, LEND)
    saved = _saved(read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=receipt(p))[0])
    newer = prepared(BARE, LEND, OTHER)
    assert retained_reply_history(newer, saved)
    assert not retained_reply_history(prepared(LEND, BARE, OTHER), saved)
    updated = read_original_history(newer, saved, phase='DIRECT_REPLY_UPDATE', selection=receipt(newer))
    assert _saved(updated[0])['proof'] == saved['proof']
    assert not read_original_history(newer, saved, phase='DIRECT_REPLY_UPDATE', selection=receipt(p))
    rows = [(BARE, ''), (LEND, ''), (OTHER, '')]
    changed = _prepare(rows + [CHANGE])
    correction = reader.reassigned_reply(changed, single=True)
    assert only_reply_withdrawn(changed, saved, correction)
    for memo, action in ((CHANGE[0], CHANGE[1].replace('福山', '竹内')), (CHANGE[0].split('。')[0], CHANGE[1])):
        assert not reader.reassigned_reply(_prepare(rows + [(memo, action)]), single=True)
    for key in ('roots', 'factor'):
        bad = deepcopy(saved)
        if key == 'roots':
            bad['proof'][0][key][0] = 'other'
        else:
            bad['proof'][0][key] += '別'
        assert not only_reply_withdrawn(changed, bad, correction)
        assert not read_original_history(newer, bad, phase='DIRECT_REPLY_UPDATE', selection=receipt(newer))


@pytest.mark.parametrize('record,expected', [
    (FAMILY, True), (ASK + '妹は断った。', True), (ASK + '私は忙しいので断った。', False),
    (FAMILY + '本当は私の判断だった。', False), (ASK + '姉は私の代わりに断った。', False),
    (ASK + '私は断った。授業があったからだ。', False), (FAMILY.replace('音響の調整', '掃除'), False),
])
def test_family_reason_does_not_supply_a_personal_explanation(record, expected):
    bare = '堀さんに掃除を頼まれた。私は引き受けた。'
    for a, b in [(bare, record), (record, bare)]:
        assert reader.unreasoned_personal_reply(prepared(a, b)) is expected
        assert not reader.unreasoned_personal_reply(prepared(a, b, OTHER))
    assert not reader.unreasoned_personal_reply(prepared(LEND, record))


@pytest.mark.parametrize('after', [False, True])
@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_only_axis_withdrawn_after_free_correction(choice_sql_source, monkeypatch, tier, after):
    db = choice_sql_source
    sql = _seed(db, monkeypatch)
    stage_resume_storage(db)
    for migration in ('20261201233408_analysis_disproven_retained_map.sql',
                      '20261204142649_analysis_retained_disproven_paid_plans.sql',
                      '20261212084000_analysis_paid_comparison_continuity.sql'):
        sql_script(db, migration)
    ids = [r['original']['id'] for r in source_snapshot(4)['members']]

    def insert(i, memo, action=''):
        sql('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            ids[i], OWNER, f'2026-11-{11+i}T01:00:00', memo, action, ['生活'], ['平穏'], '[]')

    def plan(value):
        sql('update public.profiles set subscription_tier=$2 where id=$1', OWNER, value)

    async def check():
        calls = []
        insert(0, FAMILY)
        insert(1, LEND)
        plan(tier)
        first = await service.ensure_map(OWNER, model_source=_model(calls), paid_only=True)
        assert first['report_id'] and '倉庫' in first['content_text'] and '音響' not in first['content_text']
        plan('free')
        insert(2, *(CHANGE if after else (OTHER, '')))
        insert(3, *((OTHER, '') if after else CHANGE))
        plan(tier)
        result = await service.ensure_map(OWNER, model_source=_model(calls, 503), paid_only=True)
        assert len(calls) == 1 and not result['report_id'] and result['reason'] == 'insufficient_input'
        assert result.get('refresh_status') is None
        assert result['_shortfall_guard'] == (await service._rpc(
            'analysis_cumulative_source_snapshot', {'p_user_id': OWNER}))['guard']
        repeat = await service.ensure_map(OWNER, model_source=_model(calls, 503), paid_only=True)
        assert repeat['_shortfall_guard'] == result['_shortfall_guard'] and len(calls) == 1
        latest = await service.ensure_map(OWNER, ensure=False, paid_only=True, retained_read=True)
        assert not latest['report_id'] and not latest['content_text'] and not latest['meta']
        if after:
            sql('update public.emotions set memo=$1 where id=$2', '海を見た。', ids[3])
            assert (await service.read_maps(OWNER, retained=True, retained_latest_only=True))['prior_disproven']
            sql('update public.emotions set memo=$1 where id=$2', '話が違った。', ids[2])
            assert not (await service.read_maps(OWNER, retained=True, retained_latest_only=True)).get('prior_disproven')

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())
