"""B6 saved-preview admission; unregistered until the Piece clean cutover.

Only an already persisted, server-admitted preview is accepted. This module
neither issues previews nor grants safety approval to PreparedPiecePreview.
It never generates, repairs or replaces the preview's canonical text/recipe.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from piece_v2_content_policy import choose_format
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_source_adapter import PieceSavedSourceAdapter
from piece_v2_preview_service import (
    _HANDOFF_TYPES, _resolve_handoff, _source_ref_from_lineage, _canonical_handoff_lineage, _expected_source_state,
)
from piece_v2_store import _preview_content, save_piece, save_request_arguments
from piece_v2_visual import (EXPANDED_PALETTE_RENDERERS, build_selected_visual_recipe,
                            require_piece_visual_selection, visual_selection_from_recipe)

SAVE_STATUS = {
    'PIECE_REQUEST_INVALID': 400, 'PIECE_AUTH_REQUIRED': 401,
    'PIECE_NOT_FOUND': 404, 'PIECE_SOURCE_NOT_FOUND': 404,
    'PIECE_PREVIEW_STALE': 409, 'PIECE_PREVIEW_EXPIRED': 409,
    'PIECE_HASH_MISMATCH': 409, 'PIECE_QUOTA_EXHAUSTED': 409, 'PIECE_CONFLICT': 409,
    'PIECE_SOURCE_NOT_ELIGIBLE': 422, 'PIECE_FORMAT_NOT_ELIGIBLE': 422,
    'PIECE_VISUAL_SELECTION_NOT_ALLOWED': 422, 'PIECE_SAFETY_UNAVAILABLE': 422,
    'PIECE_TEMPORARILY_UNAVAILABLE': 503,
}
_COLUMNS = ('id', 'owner_user_id', 'piece_contract_version', 'lifecycle_status',
    'preview_revision', 'expires_at', 'visibility_scope', 'source_lineage',
    'format_type', 'preview_eligible_formats', 'content_payload', 'content_payload_hash',
    'piece_text', 'piece_text_hash', 'safety_state', 'visual_recipe',
    'visual_recipe_hash', 'renderer_version')


def _fail(code='PIECE_TEMPORARILY_UNAVAILABLE'):
    raise PieceContractError(code) from None


async def load_owned_preview(owner: str, preview_id: str) -> dict | None:
    """Service-only read, always constrained by the verified owner AND ID."""
    from supabase_client import sb_get
    response = await sb_get('/rest/v1/piece_records', params={
        'select': ','.join(_COLUMNS), 'id': 'eq.' + preview_id,
        'owner_user_id': 'eq.' + owner, 'limit': '2'}, timeout=8.0)
    if response.status_code != 200:
        _fail()
    rows = response.json()
    if type(rows) is not list or len(rows) > 1:
        _fail()
    return rows[0] if rows else None


async def save_rpc(name: str, args: dict) -> dict:
    """One terminal POST; transport uncertainty never starts another write."""
    if name not in ('piece_save_v2', 'piece_save_with_image_quota_v2', 'piece_record_image_use_v2'):
        _fail()
    from supabase_client import sb_post_rpc
    response = await sb_post_rpc(name, args, timeout=8.0)
    value = response.json()
    if response.status_code == 200 and type(value) is dict:
        return value
    if (response.status_code == 400 and type(value) is dict
            and value.get('code') == 'P0001' and type(value.get('message')) is str
            and value['message'] in SAVE_STATUS):
        _fail(value['message'])
    _fail()


class PieceSaveService:
    def __init__(self, *, load_record=load_owned_preview, rpc=save_rpc,
                 source_adapter=None):
        self._load_record, self._rpc = load_record, rpc
        self._source_adapter = source_adapter if source_adapter is not None else PieceSavedSourceAdapter()

    async def save(self, authorization: str, *, authenticated_user_id: str,
                   request: dict, idempotency_key: str,
                   allowed_renderers: tuple[str, ...] | None = None,
                   expanded_palette: bool = False, visual_editor: bool = False,
                   visual_alignment: bool = False, visual_text_size: bool = False,
                   visual_background_style: bool = False, visual_decorations: bool = False,
                   visual_custom_colors: bool = False, visual_body_layout: bool = False,
                   visual_plus_editor: bool = False) -> dict:
        """The HTTP owner authenticates every call, including committed replay.

        For a first save, B5 rechecks current source eligibility without calling
        the Piece author. SQL holds the exact original/profile/thread and
        consumed Q3 history/feedback through the atomic save, using the current
        Emlis writer lock protocol. Public-safety issuance and production
        registration remain separate acceptance work.
        """
        try:
            args = save_request_arguments(authenticated_user_id, request, idempotency_key)
            # Own all request fields before the first await.
            value = {k[2:]: v for k, v in args.items() if k not in
                     ('p_owner_user_id', 'p_idempotency_key_hash')}
            owner, pid = args['p_owner_user_id'], args['p_preview_id']
            raw = await self._load_record(owner, pid)
            if raw is None:
                _fail('PIECE_NOT_FOUND')
            row = json.loads(canonical_json_bytes(raw))
            if (type(row) is not dict or row.get('id') != pid
                    or row.get('owner_user_id') != owner
                    or row.get('piece_contract_version') != 'piece.record.v2'):
                _fail('PIECE_NOT_FOUND')
            if allowed_renderers is not None and row.get('renderer_version') not in allowed_renderers:
                _fail('PIECE_REQUEST_INVALID')
            if type(row.get('preview_revision')) is not int or row['preview_revision'] < 1:
                _fail()
            if row['preview_revision'] != value['expected_preview_revision']:
                _fail('PIECE_PREVIEW_STALE')
            if any(row.get(key) != value[key] for key in ('piece_text_hash', 'content_payload_hash')):
                _fail('PIECE_HASH_MISMATCH')
            if row.get('lifecycle_status') == 'saved':
                # SQL verifies the original save's visual hash and operation
                # key, even after a later appearance edit changes the recipe.
                return await save_piece(authenticated_user_id=owner, request=value,
                    idempotency_key=idempotency_key, rpc=self._rpc, replay_only=True)
            if row.get('lifecycle_status') != 'preview_draft':
                _fail('PIECE_CONFLICT')
            if row.get('visual_recipe_hash') != value['visual_recipe_hash']:
                _fail('PIECE_HASH_MISMATCH')
            if row.get('visibility_scope') != 'private':
                _fail()
            expiry = datetime.fromisoformat(row['expires_at'].replace('Z', '+00:00'))
            if expiry.utcoffset() is None:
                _fail()
            if expiry <= datetime.now(timezone.utc):
                _fail('PIECE_PREVIEW_EXPIRED')
            if row.get('safety_state') not in ('ready', 'adjusted'):
                _fail('PIECE_SAFETY_UNAVAILABLE')
            content = dict(row, eligible_formats=row.get('preview_eligible_formats'))
            try:
                _preview_content(content)
            except PieceContractError:
                _fail('PIECE_HASH_MISMATCH')
            # A private preview issued by an earlier release must pass
            # the current disclosure check before it becomes a saved piece.
            from piece_v2_submitted_note import private_piece_disclosure
            from piece_v2_inspection import inspect_text
            if private_piece_disclosure(row['piece_text']) or inspect_text(row['piece_text']) == 'protect':
                _fail('PIECE_SAFETY_UNAVAILABLE')
            selection = visual_selection_from_recipe(row['visual_recipe'])
            capable_renderer = row['renderer_version'] in EXPANDED_PALETTE_RENDERERS
            require_piece_visual_selection(selection, expanded_palette=expanded_palette and capable_renderer,
                                           visual_editor=visual_editor and capable_renderer,
                                           visual_alignment=visual_alignment and capable_renderer,
                                           visual_text_size=visual_text_size and capable_renderer,
                                           visual_background_style=visual_background_style and capable_renderer,
                                           visual_decorations=visual_decorations and capable_renderer,
                                           visual_custom_colors=visual_custom_colors and capable_renderer,
                                           visual_body_layout=visual_body_layout and capable_renderer,
                                           visual_plus_editor=visual_plus_editor and capable_renderer)
            lineage = row['source_lineage']
            current = await _resolve_handoff(self._source_adapter, authorization,
                _source_ref_from_lineage(lineage))
            if (type(current) not in _HANDOFF_TYPES
                    or current.original.authenticated_owner_id != owner):
                _fail('PIECE_SOURCE_NOT_FOUND')
            if canonical_json_bytes(_canonical_handoff_lineage(current)) != canonical_json_bytes(lineage):
                _fail('PIECE_CONFLICT')
            tier, fmt = current.original.subscription_tier, row['format_type']
            formats = tuple(row['preview_eligible_formats'])
            # The existing CMEE author recommends declaration, then quote,
            # then essay. Validate that decision only; never re-run its author.
            recommended = next((f for f in ('declaration', 'quote', 'short_essay') if f in formats), None)
            try:
                selected = choose_format(tier=tier, requested=fmt if tier == 'premium' else None,
                    eligible=formats, recommended=recommended)
                if selected != fmt:
                    _fail('PIECE_FORMAT_NOT_ELIGIBLE')
            except PieceContractError:
                _fail('PIECE_FORMAT_NOT_ELIGIBLE')
            recipe = row['visual_recipe']
            try:
                allowed = build_selected_visual_recipe(fmt, tier=tier, language=row['content_payload']['language'],
                    selection=selection, visual_plus_editor=visual_plus_editor and capable_renderer and tier == 'plus',
                    stored_aspect_ratio=recipe['aspect_ratio'])
                if allowed != recipe:
                    _fail('PIECE_VISUAL_SELECTION_NOT_ALLOWED')
            except PieceContractError:
                _fail('PIECE_VISUAL_SELECTION_NOT_ALLOWED')
            return await save_piece(authenticated_user_id=owner, request=value,
                idempotency_key=idempotency_key, rpc=self._rpc, expected_subscription_tier=tier,
                expected_source_state=_expected_source_state(current, lineage))
        except PieceContractError as exc:
            _fail(exc.code if exc.code in SAVE_STATUS else 'PIECE_TEMPORARILY_UNAVAILABLE')
        except Exception:
            _fail()
