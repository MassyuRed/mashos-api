"""Check generated success schemas against Piece v2 public wire examples."""
from datetime import UTC, datetime

import pytest
from api_contract_registry import iter_public_api_contracts
from jsonschema import Draft202012Validator, FormatChecker
from piece_v2_export_receipt_service import FIXED
from piece_v2_quota import project_piece_plan_capabilities, project_piece_quota
from piece_v2_runtime_control import create_piece_preview_application
from piece_v2_visual import build_visual_recipe

ID = '10000000-0000-4000-8000-000000000001'
STAMP = '2026-11-04T01:00:00.000Z'
HASH = 'c' * 64
BASE = '/emotion/piece/'


def _schemas(app):
    paths = app.openapi()['paths']
    return {(entry.method, entry.path[len(BASE):]):
            paths[entry.path][entry.method.lower()]['responses']['200']['content']['application/json']['schema']
            for entry in iter_public_api_contracts(piece_preview=True) if entry.path.startswith(BASE)}


@pytest.fixture(scope='module')
def schemas():
    return _schemas(create_piece_preview_application())


def test_candidate_documents_only_and_shared_composition(schemas):
    from app import create_application

    standalone = create_piece_preview_application()
    assert standalone.openapi_url is standalone.docs_url is standalone.redoc_url is None
    assert len(schemas) == 13
    assert _schemas(create_application(piece_preview_configuration={})) == schemas
    for route in standalone.routes:
        if route.path.startswith(BASE) and (next(iter(route.methods)), route.path[len(BASE):]) in schemas:
            assert route.response_model is None
            assert not route.response_fields
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)
        for branch in schema.get('oneOf', [schema]) if 'properties' not in schema else [schema]:
            assert branch['additionalProperties'] is False
            assert branch['required'] and set(branch['required']) <= set(branch['properties'])


def _validator(schema):
    return Draft202012Validator(schema, format_checker=FormatChecker())


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_all_success_bodies_and_no_private_additions(schemas, tier):
    quota = project_piece_quota(server_tier=tier, saved_count=1, server_now=datetime.now(UTC))
    content = {
        'schema_version': 'piece.content_payload.v1', 'title': None, 'language': 'ja',
        'meaning_contract_version': 'piece.content_meaning.v1',
        'safety_contract_version': 'piece.public_safety_transformation.v1',
        'format_type': 'quote', 'body_blocks': ['今日は、よく歩いた。'],
    }
    artifact = {
        'api_contract_version': 'piece.api.v2', 'piece_contract_version': 'piece.record.v2',
        'row_version': 1, 'visibility_scope': 'private', 'content_status': 'ready',
        'format_type': 'quote', 'content_payload': content, 'content_payload_hash': HASH,
        'piece_text': content['body_blocks'][0], 'piece_text_hash': HASH,
        'visual_recipe': build_visual_recipe('quote', tier=tier), 'visual_recipe_hash': HASH,
        'renderer_version': 'piece.rn_bitmap_renderer.ios.v2',
    }
    draft = {'preview_id': ID, 'preview_revision': 1, 'row_version': 1}
    preview = {
        **artifact, **draft, 'eligible_formats': ['quote'], 'expires_at': STAMP, 'quota': quota,
        'plan_capabilities': project_piece_plan_capabilities(
            server_tier=tier, visual_editor=True, visual_plus_editor=True, visual_alignment=True,
            visual_text_size=True, visual_decorations=True, visual_custom_colors=True, visual_body_layout=True),
    }
    visible = {'piece_id': ID, 'visibility_scope': 'private', 'row_version': 1}
    saved = {**visible, 'lifecycle_status': 'saved', 'saved_at': STAMP}
    detail = {
        **artifact, **saved, 'public_id': 'piece:' + ID,
        'export_contract_version': 'piece.export_contract.v1',
        'render_interface_version': 'piece.render_interface.v1',
        'render_reproducibility_version': 'piece.render_reproducibility.v1',
    }
    receipt = {
        **FIXED, 'piece_id': detail['public_id'], 'export_id': ID, 'piece_text_hash': HASH,
        'visual_recipe_hash': HASH, 'renderer_version': artifact['renderer_version'],
        'output_profile': 'png_1080x1350_srgb_v1', 'width': 1080, 'height': 1350,
        'asset_sha256': HASH, 'generated_at': STAMP,
    }
    examples = {
        ('GET', 'source-ref/{saved_input_id}'): {
            'source_kind': 'deep_insight_record_answer', 'source_input_id': ID,
            'deep_insight_question_id': ID, 'source_commitment': 'sha256:' + HASH},
        ('GET', 'quota'): quota,
        ('POST', 'preview'): preview,
        ('PATCH', 'preview/{preview_id}'): dict(preview, layout_fit_supported=True),
        ('DELETE', 'preview/{preview_id}'): dict(draft, lifecycle_status='cancelled', idempotency_replayed=True),
        ('POST', 'save'): dict(saved, idempotency_replayed=False, consumption_id=None),
        ('GET', 'history'): {'api_contract_version': 'piece.api.v2', 'items': [detail], 'next_cursor': None},
        ('GET', '{piece_id}'): detail,
        ('GET', '{piece_id}/export'): detail,
        ('POST', '{piece_id}/export-receipt'): receipt,
        ('POST', '{piece_id}/image-use'): {'piece_id': ID, 'consumption_id': ID, 'idempotency_replayed': True},
        ('PATCH', '{piece_id}/visibility'): visible,
        ('DELETE', '{piece_id}'): {
            'piece_id': ID, 'receipt_id': ID, 'outcome': 'succeeded', 'idempotency_replayed': False},
    }
    assert schemas.keys() == examples.keys()
    for key, data in examples.items():
        validator = _validator(schemas[key])
        validator.validate(data)
        assert not validator.is_valid(dict(data, owner_user_id=ID))
        assert not validator.is_valid({})
    assert not _validator(schemas['POST', '{piece_id}/export-receipt']).is_valid(dict(receipt, height=1920))
    assert not _validator(schemas['POST', 'preview']).is_valid(
        dict(preview, content_payload=dict(content, body_blocks=['a', 'b'])))
    assert not _validator(schemas['GET', 'history']).is_valid(
        dict(examples['GET', 'history'], items=[dict(detail, source_lineage={})]))


def test_observation_ref_stage_binding_and_legacy_quota(schemas):
    ref = _validator(schemas['GET', 'source-ref/{saved_input_id}'])
    original = {
        'source_input_id': ID, 'source_input_version': 'emlis.current_input_bundle.v1',
        'source_input_bundle_commitment': 'sha256:' + HASH,
        'emlis_observation_stage': 'normal_observation', 'emlis_observation_result_identity': 'synthetic',
        'question_need_decision_identity': None, 'supplemental_answer_identity': None,
    }
    ref.validate(original)
    assert not ref.is_valid(dict(original, supplemental_answer_identity=ID))
    question = dict(original, emlis_observation_stage='pre_question_observation', question_need_decision_identity='q')
    ref.validate(question)
    for stage in ('corrected_observation', 'refined_observation'):
        ref.validate(dict(question, emlis_observation_stage=stage, supplemental_answer_identity=ID))
    ref.validate(dict(original, emlis_observation_stage='corrected_observation'))
    quota = _validator(schemas['GET', 'quota'])
    for tier, limit in [('free', 5), ('plus', 30)]:
        quota.validate({'contract_version': 'piece.quota_consumption.v1', 'month_key': '2026-12',
                        'subscription_tier': tier, 'save_limit': limit, 'saved_count': limit,
                        'remaining_count': 0, 'can_save': False})
