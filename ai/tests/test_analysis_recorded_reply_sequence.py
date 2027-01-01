"""Bind an incoming request, a pause and a later decision to both records."""

import asyncio

from fastapi import HTTPException
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as service
import analysis_model_source as model_source
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
from test_analysis_merge_scoped_commitments import _map_owner_consent  # noqa: F401
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401




YES = '同僚から展示の受付を頼まれた。予定を確認したくて、返事を保留した。翌日、時間が取れたので引き受けた。'
NO = '同僚から展示の受付を頼まれた。少し迷って、即答できなかった。翌日、先約があったので断った。'


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_first_map_and_reentry_preserve_both_answers(choice_sql_source, monkeypatch, tier):
    db = choice_sql_source
    sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    inputs = ((YES, ''), (NO, ''))
    for i, (member, (thought, action)) in enumerate(zip(source_snapshot(2)['members'], inputs, strict=True)):
        original = member['original']
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [original['id'], OWNER, f'2026-11-{11 + i:02d}T01:00:00', thought, action,
             original['category'], original['emotions'], '[]'])

    async def previous_proof(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        saved = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof, "
                         "private_evidence->'graph'->'meaning_review'->'original_scoped_commitment_roots' as scoped, "
                         "private_evidence->'source_members' as members "
                         'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                         [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=saved['rows'])

    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setattr(model_source, 'is_semantic_analysis_model_source', lambda source: source is not None)
    monkeypatch.setattr(model_source, 'analysis_model_prompt_version', lambda _: core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    monkeypatch.setattr(model_source, 'analysis_model_primary_structure_reading', lambda _: 'karen.v3')
    monkeypatch.setattr(model_source, 'require_current_analysis_model_source', lambda _: None)
    monkeypatch.setattr(service, '_v24_history_uses_per_phase', AsyncMock(return_value=False))
    monkeypatch.setattr('supabase_client.sb_get', previous_proof)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())


    async def unavailable(*args, **kwargs):
        try:
            raise model_source.MapAcquisitionFailure('DIRECT', 'PLAN', 'http_status', 503)
        except RuntimeError:
            raise HTTPException(503, 'analysis_model_source_unavailable') from None

    monkeypatch.setattr(service, '_semantic_history_map', unavailable)

    async def check():
        source = object()
        prior = None
        for i in range(3):
            if i:
                if i == 1:
                    db.query("update public.profiles set subscription_tier='free' where id=$1", [OWNER])
                row = source_snapshot(4)['members'][i + 1]['original']
                assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
                    [row['id'], OWNER, f'2026-11-{12+i:02d}T01:00:00', '外を歩いた。', '',
                     row['category'], row['emotions'], '[]'])
                db.query('update public.profiles set subscription_tier=$2 where id=$1', [OWNER, tier])
            current = await service.ensure_map(OWNER, model_source=source)
            assert current['refreshed'] and current['report_id'] != prior
            assert current['map_context']['source_count'] == i + 2
            assert len(current['meta']['edges']) == 1 and len(current['meta']['nodes']) == 2
            assert '引き受けた' in current['content_text'] and '断った' in current['content_text']
            saved = await service.ensure_map(OWNER, ensure=False)
            assert saved['report_id'] == current['report_id'] and saved['meta'] == current['meta']
            assert saved['content_text'] == current['content_text']
            prior = saved['report_id']

    asyncio.run(check())


@pytest.mark.parametrize('old,new', [
    ('同僚', '姉'), ('展示', '講演'), ('翌日、', '翌週、'), ('断った', '引き受けた'),
    ('断った', '断りたい'), ('断った', '姉が断った'), ('先約が', '弟が先約が'),
    ('断った', '断ったそうだ'), ('断った', '断った。訂正、引き受けた'),
    ('即答できなかった', '兄は即答できなかった'), ('先約があったので', '別の頼みを'),
])
def test_never_complete_a_contrast_on_behalf_of_the_writer(old, new):
    from test_analysis_named_contacts import _prepare
    from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history

    parent = _prepare([(YES, ''), (NO.replace(old, new), '')])
    assert read_original_history(parent) is None


def test_full_request_can_be_quoted_but_another_person_cannot_supply_the_answer():
    from cocolon_meaning_experience_engine.cores.analysis.recorded_reply_sequence import _read

    ask = '昨日、同僚から「月曜に展示の受付をしてくれない？」と電話があった。'
    source = ask + '時間が気になって、返事はあとにした。今日、予定を確認して引き受けた。'
    assert _read(source)[0] == _read(NO.replace('展示', '月曜の展示'))[0]
    for value in (source.replace('昨日、', ''), source.replace('引き受けた', '引き受けたと言われた'),
                  source.replace('予定を', '友人が予定を'), source + 'でも本当は断った。'):
        assert _read(value) is None


def test_past_denial_and_qualified_actions_stay_out_of_comparisons():
    from cocolon_meaning_experience_engine.cores.analysis.recorded_reply_sequence import _read

    for suffix in ('断ったわけではない', '断るつもりだった', '断ったかもしれない', '断ったそうです'):
        assert _read(NO.replace('断った', suffix)) is None


def test_requested_action_must_also_match_for_a_delivered_refusal():
    from cocolon_meaning_experience_engine.cores.analysis.recorded_reply_sequence import _read

    given = ('委員長から次の会報の表紙を描いてほしいとのこと。少し迷って、返事を保留した。'
             '翌日、都合がつくとわかって引き受けた。')
    sent = ('また委員長から会報の表紙を描いてほしいと連絡があった。返事を一日待ってもらった。'
            '翌朝、予定と重なったので、断りのメールを送った。')
    assert _read(sent)[0] == _read(given)[0] and not _read(sent)[1]
    assert _read(sent.replace('描いて', '撮って'))[0] != _read(given)[0]
    assert _read(sent.replace('送った', '送ろうかと思った')) is None


def test_complete_pair_precedes_an_isolated_scene_but_not_an_existing_link(monkeypatch):
    from test_analysis_named_contacts import _prepare

    parent = _prepare([(YES, ''), (NO, '')])
    view = dict(wire_kind='watashi.map.v3', edges=[], overview=dict(primary_structures=[
        dict(scope='in_this_record', criterion='断ったときの事情。', title='断った理由',
             description='断ったときの事情。先約がありました。')]))
    from unittest.mock import Mock
    original = (Mock(safe_projection=Mock(return_value=view)), {})
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    monkeypatch.setattr(service, '_semantic_history_map', AsyncMock(return_value=original))
    monkeypatch.setattr(service, 'read_maps', AsyncMock(return_value={'subscription_tier':'plus','items':[]}))

    def acquire():
        return asyncio.run(service._read_current_history_map(object(), parent, per_phase=False,
            current_row=None, monthly=False, tier='plus'))

    result, coverage = acquire()
    assert coverage['mapped_count'] == 2
    assert result.private_evidence()['graph']['meaning_review']['original_history']['provider_phase'] == 'DIRECT_SINGLE_REPLY'
    view['edges'].append({'edge_ref':'e1'})
    assert acquire() is original
    view['edges'].clear()
    parent = _prepare([(YES, ''), (NO.replace('同僚', '先生'), '')])
    assert acquire() is original
