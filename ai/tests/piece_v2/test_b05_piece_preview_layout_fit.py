import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from cocolon_meaning_experience_engine.piece_semantic_admission import (
    PIECE_FIELD_SLOTS_FORMAT, receive_piece_model_candidate,
)
from piece_model_source import CMEE_9B_SELECTOR, build_piece_model_messages
from piece_v2_contract import PieceContractError, PIECE_V2_CONTRACT_VERSIONS, canonical_json_bytes
from piece_v2_preview_service import PiecePreviewService, _preview_id_for_owner_key
from piece_v2_source_adapter import _saved_original
from test_b05b_piece_visual_change import Adapter, INPUT, OWNER, choice, request


ORIGINAL_KEY = 'preview-before-layout-fit'
FIT_KEY = 'layout-fit-for-measured-overflow'
RENDERER = 'synthetic-renderer.v1'
LONG_BODY = '私が大切にしたいのは、家族と落ち着いてゆっくり話す時間です。'
SHORT_BODY = '私は、家族と落ち着いてゆっくり話す時間を大切にしたい。'


class PreviewFixture:
    def __init__(self, *, tier='premium', record=None, original_body=LONG_BODY):
        self.adapter = Adapter(tier=tier)
        lineage = self.adapter.handoff.lineage_payload()
        original = self.adapter.handoff.original
        if record is not None:
            original = _saved_original(OWNER, INPUT, dict(original.original_payload(), **record), tier)
        lineage['source_input'].update(source_owner_user_id=OWNER,
                                      source_input_bundle_commitment=original.input_bundle_commitment)
        self.adapter.handoff = replace(self.adapter.handoff, original=original,
                                       _lineage_json=canonical_json_bytes(lineage))
        self.request = request(self.adapter.handoff, 'short_essay')
        self.request['visual_selection'] = choice(ratio='9:16')
        self.service = PiecePreviewService(source_adapter=self.adapter, model_source=self.model)
        self.original_body = original_body
        self.fitted_body = SHORT_BODY
        self.fit_finish_reason = 'stop'
        self.model_calls = []
        self.writes = []
        self.rows = {}
        self.after_fit_model_call = None

    async def model(self, prepared):
        control = prepared.payload()['control']
        budget = control.get('layout_fit_max_characters')
        if budget is not None:
            system = build_piece_model_messages(prepared)[0]['content']
            assert f'{budget}文字以内' in system
            if self.after_fit_model_call is not None:
                self.after_fit_model_call()
        self.model_calls.append(budget)
        body = self.original_body if budget is None else self.fitted_body
        finish_reason = 'stop' if budget is None else self.fit_finish_reason
        profile = control.get('realization_profile')
        if profile is not None:
            return receive_piece_model_candidate(prepared, raw_output=json.dumps({'field_blocks': {'memo_0': body}}),
                finish_reason=finish_reason, candidate_format=PIECE_FIELD_SLOTS_FORMAT, realization_profile=profile)
        return receive_piece_model_candidate(prepared, raw_output=json.dumps({'body_blocks': [body]}),
                                             finish_reason=finish_reason)

    async def load_record(self, owner, preview_id):
        assert owner == OWNER
        return self.rows.get(preview_id)

    async def rpc(self, name, args):
        assert name == 'piece_issue_preview_v2' and args['p_owner_user_id'] == OWNER
        self.writes.append(args)
        preview_id = _preview_id_for_owner_key(OWNER, args['p_idempotency_key_hash'])
        record = args['p_record']
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        result = {key: value for key, value in record.items() if key != 'source_lineage'}
        result.update(preview_id=preview_id, preview_revision=1, row_version=1,
                      visibility_scope='private', expires_at=expiry.isoformat(), idempotency_replayed=False)
        row = {key: value for key, value in result.items() if key not in (
            'preview_id', 'eligible_formats', 'idempotency_replayed')}
        row.update(id=preview_id, owner_user_id=OWNER, source_lineage=record['source_lineage'],
                   lifecycle_status='preview_draft', preview_request_hash=args['p_request_hash'],
                   piece_contract_version=PIECE_V2_CONTRACT_VERSIONS['piece_contract_version'],
                   preview_eligible_formats=result['eligible_formats'])
        self.rows[preview_id] = row
        return result

    def issue(self, key, request_body):
        return asyncio.run(self.service.issue_original(None, request_body, idempotency_key=key,
            ttl_seconds=300, renderer_version=RENDERER, load_record=self.load_record, rpc=self.rpc,
            fixed_image_format=True))

    def original(self):
        return self.issue(ORIGINAL_KEY, self.request)

    def fit_request(self, original, max_characters=len(SHORT_BODY)):
        return dict(self.request, fit=dict(preview_id=original['preview_id'],
            expected_preview_revision=original['preview_revision'],
            expected_visual_recipe_hash=original['visual_recipe_hash'], max_characters=max_characters))


@pytest.mark.parametrize('case', ['saved', 'missing', 'malformed_query', 'duplicate_query'])
@pytest.mark.parametrize('tier', ['free', 'plus'])
def test_http_replay_only_never_authors_a_replacement_draft(monkeypatch, case, tier):
    import api_piece_v2 as api
    import piece_v2_preview_service as previews
    from piece_v2_quota import project_piece_quota

    fixture = PreviewFixture(tier=tier)
    fixture.request['requested_format'] = None
    original = fixture.original() if case == 'saved' else None
    saved = fixture.rows.copy()
    issue = fixture.service.issue_original

    async def issue_with_saved_rows(authorization, request, **options):
        return await issue(authorization, request, load_record=fixture.load_record, **options)

    monkeypatch.setattr(fixture.service, 'issue_original', issue_with_saved_rows)
    monkeypatch.setattr(previews, 'PiecePreviewService', lambda: fixture.service)
    monkeypatch.setattr(api, '_verify_bearer', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(api, '_preview_rpc', fixture.rpc)
    monkeypatch.setattr('piece_v2_quota.read_piece_quota', AsyncMock(return_value=project_piece_quota(
        server_tier=tier, saved_count=0, server_now=datetime.now(timezone.utc))))
    app = FastAPI()
    app.state.piece_v2_runtime = {
        'requested': {'piece_v2_preview_enabled': True},
        'ready': {'piece_v2_preview_enabled': True},
    }
    app.state.piece_preview_runtime = {'ttl_seconds': 300, 'renderer_version': RENDERER}
    app.include_router(api.router)

    async def recover():
        headers = {'Authorization': 'Bearer synthetic', 'Idempotency-Key': ORIGINAL_KEY,
                   'X-Piece-Image-Policy': '2'}
        params = [('replay_only', 'true' if case == 'malformed_query' else '1')]
        if case == 'duplicate_query':
            params.append(params[0])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test.invalid') as client:
            return await client.post('/emotion/piece/preview', headers=headers, params=params, json=fixture.request)

    reply = asyncio.run(recover())
    assert reply.headers['cache-control'] == 'no-store'
    if original is not None:
        assert reply.status_code == 200, reply.text
        assert all(reply.json()[key] == original[key] for key in (
            'preview_id', 'preview_revision', 'row_version', 'piece_text', 'piece_text_hash',
            'content_payload_hash', 'visual_recipe_hash'))
    else:
        expected = (404, 'PIECE_NOT_FOUND') if case == 'missing' else (400, 'PIECE_REQUEST_INVALID')
        assert (reply.status_code, reply.json().get('code')) == expected
    assert fixture.rows == saved
    assert len(fixture.model_calls) == len(fixture.writes) == int(original is not None)


def test_measured_piece_fit_issues_reviewed_new_body_and_replays_without_rewriting_original():
    fixture = PreviewFixture()
    original = fixture.original()
    prior = fixture.rows[original['preview_id']].copy()
    fit_request = fixture.fit_request(original)

    fitted = fixture.issue(FIT_KEY, fit_request)

    assert fixture.rows[original['preview_id']] == prior
    assert fixture.model_calls == [None, len(SHORT_BODY)]
    assert fitted['preview_id'] != original['preview_id']
    assert fitted['visual_recipe_hash'] == original['visual_recipe_hash']
    assert fitted['format_type'] == original['format_type']
    assert fitted['piece_text'] == SHORT_BODY
    assert fitted['piece_text_hash'] != original['piece_text_hash']
    assert fitted['content_payload']['body_blocks'] == [SHORT_BODY]
    assert fixture.writes[0]['p_expected_source_state'] == fixture.writes[1]['p_expected_source_state']

    fixture.rows[original['preview_id']]['expires_at'] = '2000-01-01T00:00:00+00:00'
    assert fixture.issue(FIT_KEY, fit_request) == dict(fitted, idempotency_replayed=True)
    with pytest.raises(PieceContractError, match='PIECE_CONFLICT'):
        fixture.issue(FIT_KEY, dict(fit_request, fit=dict(fit_request['fit'], max_characters=1)))
    assert fixture.model_calls == [None, len(SHORT_BODY)]
    assert len(fixture.writes) == 2


@pytest.mark.parametrize(('problem', 'code'), [
    ('prior_changed_before_model', 'PIECE_CONFLICT'),
    ('prior_changed_during_model', 'PIECE_CONFLICT'),
    ('insufficient_reduction', 'PIECE_FORMAT_NOT_ELIGIBLE'),
    ('insufficient_reduction_and_prior_changed', 'PIECE_CONFLICT'),
    ('insufficient_reduction_and_source_gone', 'PIECE_SOURCE_NOT_FOUND'),
    ('changed_meaning', 'PIECE_FORMAT_NOT_ELIGIBLE'),
    ('changed_meaning_and_prior_changed', 'PIECE_CONFLICT'),
    ('changed_meaning_and_source_gone', 'PIECE_SOURCE_NOT_FOUND'),
    ('invalid_envelope', 'PIECE_FORMAT_NOT_ELIGIBLE'),
    ('invalid_envelope_and_prior_changed', 'PIECE_CONFLICT'),
    ('invalid_envelope_and_source_gone', 'PIECE_SOURCE_NOT_FOUND'),
    ('fit_timeout', 'PIECE_FORMAT_NOT_ELIGIBLE'),
    ('fit_timeout_and_prior_changed', 'PIECE_CONFLICT'),
    ('fit_timeout_and_source_gone', 'PIECE_SOURCE_NOT_FOUND'),
    ('fit_token_limit', 'PIECE_FORMAT_NOT_ELIGIBLE'),
])
def test_layout_fit_cannot_issue_on_stale_preview_or_unadmitted_text(problem, code):
    fixture = PreviewFixture()
    original = fixture.original()
    request_body = fixture.fit_request(original)
    row = fixture.rows[original['preview_id']]

    def advance_revision():
        row['preview_revision'] = 2

    def remove_source():
        def reject_current_source(_checks):
            raise PieceContractError('PIECE_SOURCE_NOT_FOUND')
        fixture.adapter.on_check = reject_current_source

    if problem == 'prior_changed_before_model':
        advance_revision()
    elif problem == 'prior_changed_during_model':
        fixture.after_fit_model_call = advance_revision
    elif problem.startswith('insufficient_reduction'):
        fixture.fitted_body = LONG_BODY
    elif problem.startswith('fit_timeout'):
        fixture.fit_finish_reason = 'timeout'
    elif problem == 'fit_token_limit':
        fixture.fit_finish_reason = 'length'
    else:
        fixture.fitted_body = ('家族と話す時間は大切です。。。。。。。'
            if problem.startswith('invalid_envelope') else SHORT_BODY.replace('大切にしたい', '捨てたい'))
    if problem.endswith('_and_prior_changed'):
        fixture.after_fit_model_call = advance_revision
    elif problem.endswith('_and_source_gone'):
        fixture.after_fit_model_call = remove_source
    with pytest.raises(PieceContractError, match=code):
        fixture.issue(FIT_KEY, request_body)
    assert len(fixture.writes) == 1
    assert row['piece_text'] == original['piece_text'] == LONG_BODY
    assert row['piece_text_hash'] == original['piece_text_hash']
    assert len(fixture.model_calls) == (1 if problem == 'prior_changed_before_model' else 2)
    if code == 'PIECE_FORMAT_NOT_ELIGIBLE':
        assert fixture.original() == dict(original, idempotency_replayed=True)


@pytest.mark.parametrize('tier', ['free', 'plus'])
def test_long_selected_thought_cannot_be_shortened_by_reversing_the_deciding_condition(monkeypatch, tier):
    monkeypatch.setenv('PIECE_MODEL_SOURCE', CMEE_9B_SELECTOR)
    focus = ('私が今日の記録に残したいのは、仕事の後に返してもらえる日を先に確かめてから本を貸したことです。'
             '前から知っている相手だから貸したわけではありません。')
    record = dict(memo='図書館の案内を紙に写しました。\n' * 195 + focus + '\n私は手書きの地図が好きです。',
                  memo_action='展示会の資料を並べました。\n' * 150,
                  emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    fixture = PreviewFixture(tier=tier, record=record, original_body=focus)
    fixture.request['requested_format'] = None
    original = fixture.original()
    assert original['piece_text'] == focus
    prior = fixture.rows[original['preview_id']].copy()
    fixture.fitted_body = focus.replace('返してもらえる日を先に確かめてから', '返却日は聞かずに')
    budget = len(fixture.fitted_body)
    assert budget < len(focus)

    with pytest.raises(PieceContractError, match='^PIECE_FORMAT_NOT_ELIGIBLE$'):
        fixture.issue(FIT_KEY, fixture.fit_request(original, budget))

    assert fixture.model_calls == [None, budget]
    assert fixture.rows == {original['preview_id']: prior}
    assert len(fixture.writes) == 1
