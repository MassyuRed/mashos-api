"""A focused PLAN can lead only on a new, independently witnessed pair."""
import asyncio
from dataclasses import replace
import json
from unittest.mock import AsyncMock

from fastapi import HTTPException
import httpx
import pytest

import analysis_cumulative_service as service
import analysis_job_progress as progress
import analysis_model_source as source
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_analysis_reply_anchors import (NO, YES, _prepare, _synthetic_provider_consent,
                                         answer, core, prepared, reader, receipt)

ASK = '西山さんに映画祭の案内係を頼まれた。'
ACCEPT = ASK + '私は休日なので引き受けた。'
DECLINE = ASK + '私は当直なので断った。'


def _model(calls, reply=200):
    def handler(request):
        body = json.loads(request.content)
        messages = body['messages']
        calls.append(messages)
        if type(reply) is int and reply != 200:
            return httpx.Response(reply)
        if reply == 'timeout':
            raise httpx.ReadTimeout('simulated')
        content = {'bad-plan': '{}', 'malformed': '{'}.get(reply)
        if reply == 'fallback':
            if len(calls) == 1:
                return httpx.Response(503)
            if json.loads(messages[1]['content'])['author_phase'] != 'PLAN':
                from test_analysis_v24_direct_capacity_recovery import bind_reply
                _, phase, packet = bind_reply(messages)
                if phase == 'RELATIONS':
                    packet.setdefault('primary_structures', [])
                content = json.dumps(packet)
        if not content:
            content = answer(messages, 0 if reply == 'request' else -1)
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=170),
            choices=[dict(index=0, finish_reason='length' if reply == 'truncated' else 'stop',
                          message=dict(role='assistant', content=content))]))

    return source.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/chat/completions',
        model=source.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic', transport=httpx.MockTransport(handler),
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)


def _read(monkeypatch, parent, calls, *, reply=200, prior=None, **options):
    model = _model(calls, reply)
    saved = dict(subscription_tier='plus', items=[])
    saved.update(prior or {})
    monkeypatch.setattr(service, 'read_maps', AsyncMock(return_value=saved))
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    args = dict(per_phase=False, current_row=None, monthly=False, tier='plus')
    args.update(options)
    with _synthetic_provider_consent(parent.frozen.owner_scope, monkeypatch):
        return asyncio.run(service._read_current_history_map(model, parent, **args))


@pytest.mark.parametrize('first,second', [(ACCEPT, DECLINE), (DECLINE, ACCEPT)])
def test_one_initial_plan_selects_both_answers_and_keeps_provider_text_private(monkeypatch, first, second):
    p = prepared(first, second)
    calls = []
    artifact, coverage = _read(monkeypatch, p, calls)
    assert calls == [reader.selection_messages(p, core.semantic_node_local_v4_wire_messages(p, 'PLAN'))]
    service.read_maps.assert_awaited_once_with(p.frozen.owner_scope, retained=True, retained_latest_only=True)
    assert coverage['mapped_count'] == coverage['processed_count'] == 2
    review = artifact.private_evidence()['graph']['meaning_review']
    assert review['original_history']['provider_phase'] == 'DIRECT_REPLY_PLAN'
    assert review['reply_selection']['phase']['raw'] == answer(calls[0])
    assert review['reply_selection']['phase']['messages_sha256'] == core.semantic_map_hash(calls[0])
    projection = artifact.safe_projection(authenticated_owner_scope=p.frozen.owner_scope)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(projection, tier)
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert '休日' in text and '当直' in text
        assert all(key not in str(graph) + text for key in ('reply_selection', 'provider_phase', 'source_choices_sha256'))


@pytest.mark.parametrize('reply', ['request', 'bad-plan', 'malformed', 'truncated', 'timeout', 503])
def test_unverified_or_failed_plan_yields_to_general_reader(monkeypatch, reply):
    p = prepared(ACCEPT, DECLINE)
    calls = []
    general = AsyncMock(return_value=(None, {'original': True}))
    monkeypatch.setattr(service, '_semantic_history_map', general)
    assert _read(monkeypatch, p, calls, reply=reply) == general.return_value
    assert len(calls) == 1
    general.assert_awaited_once()
    assert general.await_args.args[1] is p


def test_wrong_source_or_message_cannot_be_published(monkeypatch):
    p = prepared(ACCEPT, DECLINE)
    general = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', general)
    for rejected in (receipt(prepared(DECLINE, ACCEPT)), dict(receipt(p), messages_sha256='f'*64)):
        monkeypatch.setattr(service, '_model_response', AsyncMock(return_value=rejected))
        assert _read(monkeypatch, p, []) == general.return_value
    assert general.await_count == 2


@pytest.mark.parametrize('status,expected', [(401, 503), (403, 503), (429, 429)])
def test_auth_or_rate_limit_is_not_retried(monkeypatch, status, expected):
    calls = []
    with pytest.raises(HTTPException) as failure:
        _read(monkeypatch, prepared(ACCEPT, DECLINE), calls, reply=status)
    assert failure.value.status_code == expected and len(calls) == 1


def test_double_failure_preserves_the_general_error_without_a_third_plan(monkeypatch):
    p = prepared(ACCEPT, DECLINE)
    calls = []
    with pytest.raises(HTTPException) as failure:
        _read(monkeypatch, p, calls, reply=503)
    assert failure.value.status_code == 503
    general = core.semantic_node_local_v4_wire_messages(p, 'PLAN')
    assert calls == [reader.selection_messages(p, general), general]


@pytest.mark.parametrize('options', [
    dict(prior={'items': [{'id': 'previous'}]}), dict(prior={'withheld': True}),
    dict(prior={'prior_disproven': True}), dict(current_row={'id': 'current'}), dict(monthly=True),
    dict(tier='free'), dict(per_phase=True), dict(split_fitting_parent=True),
])
def test_do_not_displace_prior_map_or_other_routes(monkeypatch, options):
    general = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', general)
    calls = []
    assert _read(monkeypatch, prepared(ACCEPT, DECLINE), calls, **options) == general.return_value
    general.assert_awaited_once()
    assert not calls


def test_never_preempt_an_admitted_phase(monkeypatch):
    general = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', general)
    monkeypatch.setattr(progress, 'map_direct_phase_responses', lambda *_: {'PLAN': object()})
    calls = []
    assert _read(monkeypatch, prepared(ACCEPT, DECLINE), calls) == general.return_value
    assert not calls
    service.read_maps.assert_not_awaited()


@pytest.mark.parametrize('reply', [200, 503])
def test_lost_claim_after_plan_aborts_without_saving_or_retrying(monkeypatch, reply):
    calls = []
    general = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', general)
    monkeypatch.setattr(progress, 'check_map_job_owner',
                        AsyncMock(side_effect=[None, None, HTTPException(409, 'claim_lost')]))
    with pytest.raises(HTTPException) as failure:
        _read(monkeypatch, prepared(ACCEPT, DECLINE), calls, reply=reply)
    assert failure.value.status_code == 409 and len(calls) == 1
    general.assert_not_awaited()


def test_changed_plan_stops_before_disclosure(monkeypatch):
    calls = []
    with pytest.raises(HTTPException) as failure:
        _read(monkeypatch, prepared(ACCEPT, DECLINE), calls, prior=dict(subscription_tier='free'))
    assert failure.value.status_code == 409 and not calls


def test_focus_excludes_uncertain_authorship_revisions_and_other_readings():
    parent = prepared(ACCEPT, DECLINE)
    assert reader.initial_pair(parent)
    assert reader.initial_pair(_prepare([('私は断った。', ASK), ('私は引き受けた。', ASK)]))
    for edit in (dict(active_source_updates=True), dict(map_correction_sources_json='{}')):
        assert not reader.initial_pair(replace(parent, **edit))
    assert not reader.initial_pair(prepared(YES, NO))
    assert not reader.initial_pair(prepared(ACCEPT, DECLINE, '明日は晴れる。'))
    assert not reader.initial_pair(_prepare([(ACCEPT, '妹の話だった。'), (DECLINE, '')]))
    for other in (ACCEPT.replace('私は', '弟は'), ACCEPT.replace('映画祭', '演奏会'),
                  ACCEPT.replace('西山さん', '児玉さん'), ASK + '私は返事を保留した。',
                  ACCEPT + '後で取り消した。', ACCEPT + 'と書いたのは妻。', ACCEPT + 'これは例文。',
                  ACCEPT + '翌日は川に行った。', ASK + '私は忙しいので断った。',
                  ASK + 'まだ返答はしていない。私は引き受けた。', '公園で本を読んだ。' + ACCEPT):
        assert not reader.initial_pair(prepared(other, DECLINE))


@pytest.mark.parametrize('other', ['姉の言葉。' + ACCEPT, ASK + '妹の話だった。私は引き受けた。',
                                  ASK + '友達の話を聞いた。私は引き受けた。'])
def test_another_speakers_account_is_not_evidence_even_on_a_later_plan(other):
    p = prepared(other, DECLINE)
    assert not reader.initial_pair(p)
    assert not reader.eligible(p)
    assert not reader.verified(p, receipt(p), {})


def test_one_plan_survives_storage_reread_and_plan_change(choice_sql_source, monkeypatch):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    for i, (member, memo) in enumerate(zip(source_snapshot(2)['members'], (DECLINE, ACCEPT), strict=True)):
        row = member['original']
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [row['id'], OWNER, f'2026-11-{11+i}T01:00:00', memo, '', row['category'], row['emotions'], '[]'])

    calls = []

    model = _model(calls)

    async def check():
        saved = await service.ensure_map(OWNER, model_source=model, paid_only=True)
        assert saved['refreshed'] and saved['report_id']
        reviews = db.query("select private_evidence->'graph'->'meaning_review' as review "
                           "from public.analysis_observed_artifacts where user_id=$1", [OWNER])['rows']
        assert len(reviews) == 1
        assert reviews[0]['review']['original_history']['provider_phase'] == 'DIRECT_REPLY_PLAN'
        for tier in ('plus', 'premium'):
            assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [OWNER, tier])
            current = await service.ensure_map(OWNER, model_source=model, ensure=False, paid_only=True)
            rendered = service.map_response_for_renderer(current, 'semantic.v3')
            assert rendered['report_id'] == saved['report_id']
            assert len(rendered['meta']['nodes']) == 2 and len(rendered['meta']['edges']) == 1
            assert '休日' in rendered['content_text'] and '当直' in rendered['content_text']
            assert 'reply_selection' not in str(rendered)
        assert len(calls) == 1

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())


@pytest.mark.parametrize('task,positive,negative', [
    ('袋を縫って', '縫うよ', '縫えない'),
    ('坂で箱を持って', '持つよ', '持てない'),
    ('ポスターを貼って', '貼るよ', '貼れません'),
    ('切符を買って', '買うね', '買えない'),
])
def test_repeated_action_needs_the_same_stem_and_compatible_inflections(task, positive, negative):
    request = f'岡部さんに「{task}くれる？」と聞かれた。'
    yes = request + f'私は「{positive}」と答えた。岡部さんはほっとした。'
    no = request + f'私は「今月は{negative}」と返した。'
    for pair in ((yes, no), (no, yes)):
        p = prepared(*pair)
        assert reader.initial_pair(p)
        reading = reader.verified(p, receipt(p, 1), {})
        assert reading and reading['comparison']
        detail = reading['visible']['description']
        assert task in detail and positive in detail and negative in detail
        assert 'ほっとした' not in detail
        assert not reader.verified(p, receipt(p), {})
    for invalid in ('遊べない', '縫れない', '買てない', '持れない', '貼えない', '書けない'):
        assert not reader.eligible(prepared(yes, no.replace(negative, invalid)))
    assert not reader.eligible(prepared(yes, no.replace('私は', '姉は')))
    assert not reader.eligible(prepared(yes.replace('と答えた', 'と書いたが送らなかった'), no))


def test_unavailable_initial_plan_still_runs_all_original_phases(monkeypatch):
    p, calls = prepared(ACCEPT, DECLINE), []
    artifact, coverage = _read(monkeypatch, p, calls, reply='fallback')
    assert [json.loads(m[1]['content'])['author_phase'] for m in calls] == ['PLAN', 'PLAN', 'NODES', 'RELATIONS']
    general = core.semantic_node_local_v4_wire_messages(p, 'PLAN')
    assert calls[:2] == [reader.selection_messages(p, general), general]
    assert coverage['mapped_count'] == 2
    review = artifact.private_evidence()['graph']['meaning_review']
    assert 'node_local_plan' in review and 'reply_selection' not in review
