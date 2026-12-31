"""OpenAPI 3.1 success bodies for the registered Piece v2 candidate operations.

These describe the HTTP projections, never the storage rows. Only pass them
as FastAPI response metadata. No model, validation or response filtering.
"""
from copy import deepcopy

import piece_v2_export_receipt_service as receipt
import piece_v2_visual as visual
from piece_v2_contract import DEEP_INSIGHT_PIECE_SOURCE_KIND, SELECTED_TEXTS_PIECE_SOURCE_KIND
from piece_v2_contract import PIECE_V2_CONTRACT_VERSIONS as VERSIONS


def success(schema):
    return {200: {'content': {'application/json': {'schema': deepcopy(schema)}}}}


def _object(required, optional=None):
    return {'type': 'object', 'additionalProperties': False, 'required': list(required),
            'properties': {**required, **(optional or {})}}


def _strings(values):
    return {'type': 'string', 'enum': list(dict.fromkeys(values))}


def _array(items):
    return {'type': 'array', 'items': items}


def _fixed(value):
    return {'type': {bool: 'boolean', str: 'string', int: 'integer'}[type(value)], 'const': value}


def _versions(*keys):
    return {k: _fixed(VERSIONS[k]) for k in keys}


_NULL = {'type': 'null'}
_UUID = {'type': 'string', 'format': 'uuid'}
_PUBLIC_ID = {'type': 'string', 'pattern': '^piece:[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'}
_TEXT = {'type': 'string', 'minLength': 1}
_TIME = {'type': 'string', 'format': 'date-time'}
_HASH = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}
_COMMITMENT = {'type': 'string', 'pattern': '^sha256:[0-9a-f]{64}$'}
_BOOL = {'type': 'boolean'}
_COUNT = {'type': 'integer', 'minimum': 0}
_REVISION = {'type': 'integer', 'minimum': 1}
_SCOPE = _strings(('private', 'public'))
_REFERENCE = {'type': 'string', 'pattern': r'^\S+$'}


def _observation(stages, question, answer):
    return _object({
        'source_input_id': _UUID, 'source_input_version': _fixed('emlis.current_input_bundle.v1'),
        'source_input_bundle_commitment': _COMMITMENT, 'emlis_observation_result_identity': _REFERENCE,
        'emlis_observation_stage': _strings(stages), 'question_need_decision_identity': question,
        'supplemental_answer_identity': answer,
    })


# Corrected observations can be original-only or bound to a selected answer.
SOURCE_REF = {'oneOf': [
    _observation(('normal_observation', 'corrected_observation'), _NULL, _NULL),
    _observation(('pre_question_observation',), _REFERENCE, _NULL),
    _observation(('refined_observation', 'corrected_observation'), _REFERENCE, _UUID),
    _object({'source_kind': _fixed(SELECTED_TEXTS_PIECE_SOURCE_KIND), 'source_input_id': _UUID,
             'source_commitment': _COMMITMENT}),
    _object({'source_kind': _fixed(DEEP_INSIGHT_PIECE_SOURCE_KIND), 'source_input_id': _UUID,
             'deep_insight_question_id': _UUID, 'source_commitment': _COMMITMENT}),
]}

QUOTA = _object({
    'contract_version': _fixed(VERSIONS['quota_contract_version']),
    'subscription_tier': _strings(('free', 'plus', 'premium')),
    'month_key': {'type': 'string', 'pattern': '^[0-9]{4}-(0[1-9]|1[0-2])$'},
    'save_limit': {'anyOf': [{'type': 'integer', 'enum': [5, 30]}, _NULL]},
    'saved_count': _COUNT, 'remaining_count': {'anyOf': [_COUNT, _NULL]}, 'can_save': _BOOL,
})

_FORMAT = _strings(visual.TEMPLATES)
_LANGUAGE = _strings(('ja', 'en', 'mixed'))
_THEME = _strings((*visual.EDITOR_THEME_IDS, *visual.PLUS_THEME_IDS))
_RATIO = _strings(visual.CANVASES)
_BRANDING = _strings(('required_small', 'required_subtle', 'off'))
_COLOR = {'type': 'string', 'pattern': '^#[0-9A-Fa-f]{6}$'}
_STYLES = {
    'background_style': _strings((*visual.BACKGROUND_STYLES, *visual.DECORATED_BACKGROUND_STYLES,
                                  *visual.PLUS_BACKGROUND_STYLES)),
    'frame_style': _strings(visual.FRAME_STYLES), 'accent_style': _strings(visual.ACCENT_STYLES),
}
_FONT = _strings(visual.FONT_STYLE_IDS)
_INK = _strings(visual.TEXT_COLOR_IDS)
_TYPESETTING = {
    'text_alignment': _strings(visual.PLUS_TEXT_ALIGNMENTS),
    'text_size': _strings((*visual.TEXT_SIZES, *visual.EXPANDED_TEXT_SIZES)),
}
_LAYOUT = {key: _strings(values) for key, values in visual.BODY_LAYOUT_OPTIONS.items()}

# Older clients do not negotiate all editor options. Empty choices are valid.
_CAPABILITIES = _object({
    'format_selection': _strings(('fixed', 'automatic', 'eligible_choice')),
    'theme_ids': _array(_THEME), 'aspect_ratios': _array(_RATIO), 'branding_modes': _array(_BRANDING),
}, {
    'font_style_ids': _array(_FONT), 'text_color_ids': _array(_INK), 'custom_colors': _BOOL,
    **{k + 's': _array(v) for k, v in {**_STYLES, **_TYPESETTING}.items()},
    **{k + '_ids': _array(v) for k, v in _LAYOUT.items()},
})

_RECIPE = _object({
    **_versions('visual_recipe_version', 'visual_catalog_version', 'layout_policy_version'),
    'format_type': _FORMAT, 'language': _LANGUAGE, 'aspect_ratio': _RATIO,
    'template': _object({'template_id': _strings(visual.TEMPLATES.values()), 'template_version': _fixed(1)}),
    'theme': _object({'theme_id': _THEME, 'theme_version': _fixed(1)}, {'background_color': _COLOR, **_STYLES}),
    'font_style': _object({'font_style_id': _FONT, 'font_style_version': _fixed(1)},
                          {'text_color_id': _INK, 'text_color': _COLOR, **_TYPESETTING, **_LAYOUT}),
    'branding': _object({'branding_mode': _BRANDING, 'branding_mark_id': _fixed('cocolon_text_mark'),
                         'branding_mark_version': _fixed(1)}),
})
_CONTENT = _object({
    'schema_version': _fixed(VERSIONS['content_payload_version']),
    'meaning_contract_version': _fixed(VERSIONS['content_meaning_version']),
    **_versions('safety_contract_version'),
    'title': _NULL, 'language': _LANGUAGE, 'format_type': _FORMAT,
    'body_blocks': {**_array(_TEXT), 'minItems': 1, 'maxItems': 3},
})
_CONTENT['allOf'] = [{'if': {'properties': {'format_type': _fixed('quote')}},
                      'then': {'properties': {'body_blocks': {'maxItems': 1}}}}]
_ARTIFACT = {
    **_versions('api_contract_version', 'piece_contract_version'),
    'piece_text': _TEXT, 'format_type': _FORMAT, 'content_status': _strings(('ready', 'adjusted')),
    'piece_text_hash': _HASH, 'content_payload': _CONTENT, 'content_payload_hash': _HASH,
    'visual_recipe': _RECIPE, 'visual_recipe_hash': _HASH, 'row_version': _REVISION,
    'renderer_version': {**_TEXT, 'maxLength': 128},
}
_DRAFT = {'preview_id': _UUID, 'preview_revision': _REVISION, 'row_version': _REVISION}
PREVIEW = _object({
    **_ARTIFACT, **_DRAFT, 'visibility_scope': _fixed('private'), 'expires_at': _TIME,
    'eligible_formats': {**_array(_FORMAT), 'minItems': 1, 'maxItems': 3, 'uniqueItems': True},
    'quota': QUOTA, 'plan_capabilities': _CAPABILITIES,
}, {'layout_fit_supported': _fixed(True)})
CANCEL = _object({**_DRAFT, 'lifecycle_status': _fixed('cancelled'), 'idempotency_replayed': _BOOL})
_SAVED = {'piece_id': _UUID, 'visibility_scope': _SCOPE, 'row_version': _REVISION,
          'saved_at': _TIME, 'lifecycle_status': _fixed('saved')}
SAVE = _object({**_SAVED, 'consumption_id': {'anyOf': [_UUID, _NULL]}, 'idempotency_replayed': _BOOL})
DETAIL = _object({
    **_ARTIFACT, **_SAVED, 'public_id': _PUBLIC_ID,
    **_versions('export_contract_version', 'render_interface_version', 'render_reproducibility_version'),
})
HISTORY = _object({**_versions('api_contract_version'), 'items': _array(DETAIL),
                   'next_cursor': {'anyOf': [_TEXT, _NULL]}})
IMAGE_USE = _object({'piece_id': _UUID, 'consumption_id': _UUID, 'idempotency_replayed': _BOOL})
VISIBILITY = _object({'piece_id': _UUID, 'visibility_scope': _SCOPE, 'row_version': _REVISION})
DELETE = _object({'piece_id': _UUID, 'receipt_id': _UUID, 'outcome': _fixed('succeeded'),
                  'idempotency_replayed': _BOOL})

EXPORT_RECEIPT = _object({
    **{key: _fixed(value) for key, value in receipt.FIXED.items()},
    'export_id': _UUID, 'piece_id': _PUBLIC_ID, 'piece_text_hash': _HASH,
    'visual_recipe_hash': _HASH, 'asset_sha256': _HASH, 'renderer_version': _strings(receipt.RENDERERS),
    'width': _fixed(1080), 'height': {'type': 'integer', 'enum': list(receipt.PROFILES.values())},
    'output_profile': _strings(receipt.PROFILES),
    'generated_at': {**_TIME, 'pattern': r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$'},
})
EXPORT_RECEIPT['oneOf'] = [
    {'properties': {'output_profile': _fixed(profile), 'height': _fixed(height)}}
    for profile, height in receipt.PROFILES.items()
]
