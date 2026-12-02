import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import receive_piece_model_candidate
from piece_model_source import build_piece_model_messages
from piece_v2_contract import PieceContractError, PIECE_V2_CONTRACT_VERSIONS, canonical_json_bytes
from piece_v2_preview_service import PiecePreviewService, _preview_id_for_owner_key
from test_b05b_piece_visual_change import Adapter, OWNER, choice, request


ORIGINAL_KEY = 'preview-before-layout-fit'
FIT_KEY = 'layout-fit-for-measured-overflow'
RENDERER = 'synthetic-renderer.v1'
LONG_BODY = '私が大切にしたいのは、家族と落ち着いてゆっくり話す時間です。'
SHORT_BODY = '私は、家族と落ち着いてゆっくり話す時間を大切にしたい。'


class PreviewFixture:
    def __init__(self):
        self.adapter = Adapter(tier='premium')
        lineage = self.adapter.handoff.lineage_payload()
        lineage['source_input']['source_owner_user_id'] = OWNER
        self.adapter.handoff = replace(self.adapter.handoff, _lineage_json=canonical_json_bytes(lineage))
        self.request = request(self.adapter.handoff, 'short_essay')
        self.request['visual_selection'] = choice(ratio='9:16')
        self.service = PiecePreviewService(source_adapter=self.adapter, model_source=self.model)
        self.fitted_body = SHORT_BODY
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
        body = LONG_BODY if budget is None else self.fitted_body
        return receive_piece_model_candidate(prepared, raw_output=json.dumps({'body_blocks': [body]}),
                                             finish_reason='stop')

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
            ttl_seconds=300, renderer_version=RENDERER, load_record=self.load_record, rpc=self.rpc))

    def original(self):
        return self.issue(ORIGINAL_KEY, self.request)

    def fit_request(self, original):
        return dict(self.request, fit=dict(preview_id=original['preview_id'],
            expected_preview_revision=original['preview_revision'],
            expected_visual_recipe_hash=original['visual_recipe_hash'], max_characters=len(SHORT_BODY)))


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
    ('changed_meaning', 'PIECE_SOURCE_NOT_ELIGIBLE'),
])
def test_layout_fit_cannot_issue_on_stale_preview_or_unadmitted_text(problem, code):
    fixture = PreviewFixture()
    original = fixture.original()
    request_body = fixture.fit_request(original)
    row = fixture.rows[original['preview_id']]

    def advance_revision():
        row['preview_revision'] = 2

    if problem == 'prior_changed_before_model':
        advance_revision()
    elif problem == 'prior_changed_during_model':
        fixture.after_fit_model_call = advance_revision
    elif problem == 'insufficient_reduction':
        fixture.fitted_body = LONG_BODY
    else:
        fixture.fitted_body = SHORT_BODY.replace('大切にしたい', '捨てたい')
    with pytest.raises(PieceContractError, match=code):
        fixture.issue(FIT_KEY, request_body)
    assert len(fixture.writes) == 1
    assert len(fixture.model_calls) == (1 if problem == 'prior_changed_before_model' else 2)
