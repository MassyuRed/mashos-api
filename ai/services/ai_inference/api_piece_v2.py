"""Unregistered Piece v2 HTTP routes: cancellation, B6 save and B7 owner operations.

PCE-6 owns the wire shape; the existing B5 store/SQL owns cancellation and
revision locking. Mount this router only in a dedicated test application until
the separately approved B12-C clean cutover. Production app.py is unchanged.
No preview issuance, safety approval or source author is invented.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from piece_v2_contract import PieceContractError, normalize_visibility_scope
from piece_v2_store import cancel_piece_preview
from piece_v2_visual import (ANDROID_BITMAP_RENDERER_VERSION, EXPANDED_PALETTE_RENDERERS, LEGACY_THEME_IDS, THEME_IDS, build_selected_visual_recipe,
                            require_piece_visual_selection, visual_selection_from_recipe)
from piece_v2_runtime_control import (
    require_piece_feature_enabled, validate_piece_preview_runtime, wants_piece_publication,
)

router = APIRouter(prefix='/emotion/piece')
_CANCEL_STATUS = {
    'PIECE_REQUEST_INVALID': 400,
    'PIECE_AUTH_REQUIRED': 401,
    'PIECE_NOT_FOUND': 404,
    'PIECE_PREVIEW_STALE': 409,
    'PIECE_PREVIEW_EXPIRED': 409,
    'PIECE_CONFLICT': 409,
    'PIECE_TEMPORARILY_UNAVAILABLE': 503,
}


async def _verify_bearer(authorization: str) -> str:
    # Reuse the established verifier; never decode a caller's UUID/JWT claim
    # here or accept a service-role claim as the Piece's owner.
    from api_account_visibility import _require_user_id
    return await _require_user_id(authorization)


async def _authenticated_owner(request: Request) -> str:
    headers = request.headers.getlist('authorization')
    if len(headers) != 1:
        raise PieceContractError('PIECE_AUTH_REQUIRED')
    parts = headers[0].split()
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        raise PieceContractError('PIECE_AUTH_REQUIRED')
    try:
        verified = await _verify_bearer(headers[0])
        if type(verified) is not str:
            raise PieceContractError('PIECE_AUTH_REQUIRED')
        owner = UUID(verified)
        if owner.int == 0:
            raise PieceContractError('PIECE_AUTH_REQUIRED')
        return str(owner)
    except HTTPException as exc:
        raise PieceContractError('PIECE_AUTH_REQUIRED' if exc.status_code in (401, 403)
                                 else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
    except (ValueError, AttributeError):
        raise PieceContractError('PIECE_AUTH_REQUIRED') from None
    except PieceContractError:
        raise
    except Exception:
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


async def _cancel_rpc(name: str, args: dict) -> dict:
    """Use the existing service-only HTTP client once; do not retry a POST.

    PostgREST puts our SQL RAISE code in message and SQLSTATE in code. Accept
    only the exact P0001 + known-message pair, never details, hints, substrings
    or infrastructure 404/401 as an application's not-found/auth result.
    The store validates the successful response's closed field set and IDs.
    """
    if name != 'piece_cancel_preview_v2':
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
    try:
        from supabase_client import sb_post_rpc
        response = await sb_post_rpc(name, args, timeout=8.0)
        value = response.json()
        if response.status_code == 200 and type(value) is dict:
            return value
        code = 'PIECE_TEMPORARILY_UNAVAILABLE'
        if (response.status_code == 400 and type(value) is dict
                and value.get('code') == 'P0001'
                and type(value.get('message')) is str
                and value['message'] in _CANCEL_STATUS):
            code = value['message']
        raise PieceContractError(code)
    except PieceContractError:
        raise
    except Exception:
        # Timeout/invalid ACK may follow a committed cancellation. Keep the
        # outcome unknown; a caller can repeat the SAME ID/revision explicitly.
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


def _response(value: dict, status: int = 200) -> JSONResponse:
    headers = {'Cache-Control': 'no-store'}
    if status == 401:
        headers['WWW-Authenticate'] = 'Bearer'
    return JSONResponse(value, status_code=status, headers=headers)


def _piece_quota_display(request: Request, quota: dict) -> dict:
    """Render legacy counts only on the wire. They never authorize image use."""
    versions = request.headers.getlist('x-piece-image-quota')
    if versions == ['2']:
        return quota

    # Version 1 removed the Plus limit. Missing, unknown or repeated headers
    # retain the original client display, including its Plus limit.
    tier = quota['subscription_tier']
    if tier == 'free':
        limit = 5
    elif tier == 'plus' and versions != ['1']:
        limit = 30
    else:
        return quota
    count = quota['saved_count']
    return dict(quota, save_limit=limit, remaining_count=max(0, limit - count),
                can_save=count < limit)


class _OperationFeatures:
    """Request-local stop latch over the existing authoritative resolver.

    IO wrappers recheck before dispatch and after completion, including errors.
    A dispatched write may already have committed; no retry/undo is attempted.
    Task cancellation still propagates unchanged.
    """
    def __init__(self, request: Request, feature: str):
        self.app, self.names, self.disabled = request.app, [feature], False

    def require(self, *additional: str) -> None:
        self.names.extend(name for name in additional if name not in self.names)
        if self.disabled:
            raise PieceContractError('PIECE_FEATURE_DISABLED')
        try:
            for name in self.names:
                require_piece_feature_enabled(self.app, name)
        except PieceContractError:
            self.disabled = True
            raise

    def wrap(self, operation):
        async def guarded(*args, **kwargs):
            self.require()
            try:
                result = await operation(*args, **kwargs)
            except Exception:
                self.require()
                raise
            self.require()
            return result
        return guarded

    def failure(self, exc: Exception, statuses: dict) -> JSONResponse:
        if self.disabled:
            return _response({'code': 'PIECE_FEATURE_DISABLED'}, 503)
        code = exc.code if isinstance(exc, PieceContractError) else None
        code = code if code in statuses else 'PIECE_TEMPORARILY_UNAVAILABLE'
        response = _response({'code': code}, statuses[code])
        if statuses is _PREVIEW_STATUS and (code == 'PIECE_SAFETY_UNAVAILABLE'
                or (code == 'PIECE_FORMAT_NOT_ELIGIBLE' and exc.detail == 'length')):
            response.headers['Access-Control-Expose-Headers'] = 'X-Piece-Review, X-Piece-Range'
            response.headers['X-Piece-Review'] = ('length' if code == 'PIECE_FORMAT_NOT_ELIGIBLE'
                else 'context' if exc.detail == 'context' else 'protection')
            span = getattr(exc, 'review_range', None)
            if (type(span) is tuple and len(span) == 2 and all(type(n) is int for n in span)
                    and 0 <= span[0] < span[1] <= 2**31-1):
                response.headers['X-Piece-Range'] = f'{span[0]}-{span[1]}'
        return response


@router.delete('/preview/{preview_id}')
async def cancel_preview(preview_id: str, request: Request) -> JSONResponse:
    """Cancel only the authenticated owner's current preview revision.

    Parse the closed JSON request inside the route, so framework validation
    errors cannot echo a submitted token, source text or replacement payload.
    Every repeat is authenticated again; SQL decides its idempotent outcome.
    """
    try:
        owner = await _authenticated_owner(request)
        try:
            value = await request.json()
        except (ValueError, UnicodeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        if (type(value) is not dict or set(value) != {'expected_preview_revision'}
                or request.query_params):
            raise PieceContractError('PIECE_REQUEST_INVALID')
        result = await cancel_piece_preview(
            authenticated_user_id=owner, preview_id=preview_id,
            expected_preview_revision=value['expected_preview_revision'], rpc=_cancel_rpc)
        return _response(result)
    except PieceContractError as exc:
        code = exc.code if exc.code in _CANCEL_STATUS else 'PIECE_TEMPORARILY_UNAVAILABLE'
        return _response({'code': code}, _CANCEL_STATUS[code])
    except Exception:
        # Do not catch BaseException: task cancellation still propagates.
        return _response({'code': 'PIECE_TEMPORARILY_UNAVAILABLE'}, 503)


@router.post('/save')
async def save_preview(request: Request) -> JSONResponse:
    """Save only a persisted admitted preview; never accept replacement text."""
    from piece_v2_save_service import PieceSaveService, SAVE_STATUS, load_owned_preview, save_rpc
    from piece_v2_store import save_request_arguments
    features = _OperationFeatures(request, 'piece_v2_save_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        keys = request.headers.getlist('idempotency-key')
        if len(keys) != 1 or not keys[0].strip() or request.query_params:
            raise PieceContractError('PIECE_REQUEST_INVALID')
        try:
            value = await request.json()
        except (ValueError, UnicodeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        args = save_request_arguments(owner, value, keys[0])
        if args['p_visibility_scope'] == 'public':
            features.require('piece_v2_public_write_enabled')
            raise PieceContractError('PIECE_REQUEST_INVALID')
        features.require()
        result = await features.wrap(PieceSaveService(load_record=features.wrap(load_owned_preview),
            rpc=features.wrap(save_rpc)).save)(request.headers['authorization'],
            authenticated_user_id=owner, request=value, idempotency_key=keys[0],
            allowed_renderers=_renderer_preferences(request)[1],
            expanded_palette=_expanded_palette(request), visual_editor=_visual_editor(request),
            visual_alignment=_visual_alignment(request), visual_text_size=_visual_text_size(request),
            visual_background_style=_visual_background_style(request), visual_decorations=_visual_decorations(request),
            visual_custom_colors=_visual_custom_colors(request), visual_body_layout=_visual_body_layout(request),
            visual_plus_editor=_visual_plus_editor(request))
        features.require()
        return _response(result)
    except Exception as exc:
        return features.failure(exc, SAVE_STATUS)


# Static owner paths must precede /{piece_id}; production remains unregistered.
@router.get('/quota')
async def read_quota(request: Request) -> JSONResponse:
    """B5 preview quota display; can_save is quota-only, not save authority."""
    from piece_v2_quota import read_piece_quota
    from supabase_client import sb_post_rpc
    # PCE-8 assigns quota to B5's preview surface. Saving can be stopped while
    # its read-only preview quota remains visible; no new flag is invented.
    features = _OperationFeatures(request, 'piece_v2_preview_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        if request.query_params or await request.body():
            raise PieceContractError('PIECE_REQUEST_INVALID')
        result = await read_piece_quota(authenticated_user_id=owner,
            post_rpc=features.wrap(sb_post_rpc))
        features.require()
        return _response(_piece_quota_display(request, result))
    except Exception as exc:
        return features.failure(exc, _CANCEL_STATUS)


@router.get('/history')
async def owner_history(request: Request) -> JSONResponse:
    """Read only the authenticated owner's saved private/public artifacts."""
    from piece_v2_owner_service import PieceOwnerService, OWNER_READ_STATUS, load_saved_records
    features = _OperationFeatures(request, 'piece_v2_owner_read_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        pairs = list(request.query_params.multi_items())
        query = dict(pairs)
        if pairs == [('availability', '1')] and not await request.body():
            rows = await features.wrap(load_saved_records)({
                'select': 'owner_user_id,lifecycle_status,visibility_scope',
                'owner_user_id': 'eq.' + owner, 'lifecycle_status': 'eq.saved',
                'visibility_scope': 'eq.private', 'limit': '1',
            })
            if rows and rows != [dict(owner_user_id=owner, lifecycle_status='saved', visibility_scope='private')]:
                raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
            return _response({'has_saved_images': bool(rows)})
        posted_only = query.get('posted_only')
        if (len(query) != len(pairs) or set(query) - {'limit', 'cursor', 'posted_only'}
                or posted_only not in (None, '1', 'true')
                or await request.body()):
            raise PieceContractError('PIECE_REQUEST_INVALID')
        features.require()
        result = await PieceOwnerService(load_records=features.wrap(load_saved_records)).history(authenticated_user_id=owner,
            limit=query.get('limit', '20'), cursor=query.get('cursor'), posted_only=posted_only is not None,
            **_owner_visual_options(request))
        features.require()
        return _response(result)
    except Exception as exc:
        return features.failure(exc, OWNER_READ_STATUS)


def _require_releasable_text(text: str) -> None:
    """A saved private preview may predate the disclosure check."""
    from piece_v2_submitted_note import private_piece_disclosure
    if type(text) is not str or not text.strip():
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
    from piece_v2_inspection import inspect_text
    if private_piece_disclosure(text) or inspect_text(text) == 'protect':
        raise PieceContractError('PIECE_PUBLICATION_NOT_ALLOWED')


def _release_rpc(features, operation):
    """Check the saved text after store validation, before granting new exposure.

    The mutation still locks and checks the same owner, piece and row version.
    Neither a device's rendering capabilities nor a caller's text control this read.
    """
    async def checked(name, args):
        from piece_v2_owner_service import load_saved_records
        owner, pid = args['p_owner_user_id'], args['p_piece_id']
        rows = await features.wrap(load_saved_records)({
            'select': 'id,owner_user_id,lifecycle_status,row_version,piece_text',
            'id': 'eq.' + pid, 'owner_user_id': 'eq.' + owner,
            'lifecycle_status': 'eq.saved', 'limit': '2',
        })
        if not rows:
            raise PieceContractError('PIECE_NOT_FOUND')
        if len(rows) != 1 or type(rows[0]) is not dict:
            raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
        row = rows[0]
        if row.get('id') != pid or row.get('owner_user_id') != owner or row.get('lifecycle_status') != 'saved':
            raise PieceContractError('PIECE_NOT_FOUND')
        if type(row.get('row_version')) is not int:
            raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
        if row['row_version'] != args['p_expected_row_version']:
            raise PieceContractError('PIECE_CONFLICT')
        _require_releasable_text(row.get('piece_text'))
        return await features.wrap(operation)(name, args)
    return checked


async def _read_owner_artifact(piece_id: str, request: Request, *, exporting: bool = False) -> JSONResponse:
    from piece_v2_owner_service import PieceOwnerService, OWNER_READ_STATUS, load_saved_records
    features = _OperationFeatures(request, 'piece_v2_export_enabled' if exporting else 'piece_v2_owner_read_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        if request.query_params or await request.body():
            raise PieceContractError('PIECE_REQUEST_INVALID')
        features.require()
        result = await PieceOwnerService(load_records=features.wrap(load_saved_records)).detail(
            authenticated_user_id=owner, piece_id=piece_id,
            **_owner_visual_options(request))
        features.require()
        # Export the authenticated owner's older private image without
        # applying the retired publication filter to the owner's own words.
        if exporting and result.get('visibility_scope') != 'private':
            raise PieceContractError('PIECE_NOT_FOUND')
        response = _response(result)
        if exporting and getattr(request.app.state, 'piece_export_receipt_ready', False) is True:
            from piece_v2_export_receipt_service import ACK_HEADER, ACK_VALUE, RENDERERS
            if request.headers.getlist(ACK_HEADER) == [ACK_VALUE] and result.get('renderer_version') in RENDERERS:
                response.headers[ACK_HEADER] = ACK_VALUE
        return response
    except Exception as exc:
        return features.failure(exc, {**OWNER_READ_STATUS, 'PIECE_PUBLICATION_NOT_ALLOWED': 422})


@router.get('/{piece_id}/export')
async def owner_export(piece_id: str, request: Request) -> JSONResponse:
    """Reauthorize local export against the current owner and saved artifact.

    Ordinary detail remains available when export is stopped. No image,
    receipt, regeneration or quota consumption is introduced by this read.
    """
    return await _read_owner_artifact(piece_id, request, exporting=True)


@router.post('/{piece_id}/image-use')
async def owner_image_use(piece_id: str, request: Request) -> JSONResponse:
    """Record the first image use of the authenticated owner's saved version."""
    from piece_v2_save_service import SAVE_STATUS, save_rpc
    from piece_v2_store import record_piece_image_use
    features = _OperationFeatures(request, 'piece_v2_export_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        if request.query_params:
            raise PieceContractError('PIECE_REQUEST_INVALID')
        try:
            value = await request.json()
        except (ValueError, UnicodeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        result = await record_piece_image_use(authenticated_user_id=owner, piece_id=piece_id,
            request=value, rpc=features.wrap(save_rpc))
        features.require()
        return _response(result)
    except Exception as exc:
        return features.failure(exc, {**SAVE_STATUS, 'PIECE_PUBLICATION_NOT_ALLOWED': 422})


async def _export_receipt_rpc(name: str, args: dict) -> dict:
    from piece_v2_export_receipt_service import RPC, STATUSES
    if name != RPC:
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
    try:
        from supabase_client import sb_post_rpc
        response = await sb_post_rpc(name, args, timeout=8.0)
        value = response.json()
        if response.status_code == 200 and type(value) is dict:
            return value
        if (response.status_code == 400 and type(value) is dict and value.get('code') == 'P0001'
                and type(value.get('message')) is str and value['message'] in STATUSES):
            raise PieceContractError(value['message'])
    except PieceContractError:
        raise
    except Exception:
        pass
    raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


@router.post('/{piece_id}/export-receipt')
async def owner_export_receipt(piece_id: str, request: Request) -> JSONResponse:
    """Store render evidence only; no OS outcome, image, source or body."""
    from piece_v2_export_receipt_service import ACK_HEADER, ACK_VALUE, STATUSES, save_export_receipt
    features = _OperationFeatures(request, 'piece_v2_export_enabled')
    def require_receipt_ready():
        features.require()
        if getattr(request.app.state, 'piece_export_receipt_ready', False) is not True:
            raise PieceContractError('PIECE_FEATURE_DISABLED')

    try:
        owner = await _authenticated_owner(request)
        require_receipt_ready()
        keys = request.headers.getlist('idempotency-key')
        if request.query_params or len(keys) != 1 or request.headers.getlist(ACK_HEADER) != [ACK_VALUE]:
            raise PieceContractError('PIECE_REQUEST_INVALID')
        try:
            import json
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 2048:
                    raise ValueError
                raw.extend(chunk)
            def unique_object(pairs):
                result = dict(pairs)
                if len(result) != len(pairs):
                    raise ValueError
                return result
            value = json.loads(raw, object_pairs_hook=unique_object)
        except Exception:
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        from piece_v2_owner_service import PieceOwnerService, load_saved_records
        async def revalidate(name, args):
            current = await PieceOwnerService(load_records=features.wrap(load_saved_records)).detail(
                authenticated_user_id=owner, piece_id=piece_id,
                **_owner_visual_options(request))
            if (current['row_version'] != args['p_expected_row_version']
                    or current['piece_text_hash'] != args['p_piece_text_hash']
                    or current['visual_recipe_hash'] != args['p_visual_recipe_hash']):
                raise PieceContractError('PIECE_CONFLICT')
            require_receipt_ready()
            try:
                result = await features.wrap(_export_receipt_rpc)(name, args)
            except Exception:
                require_receipt_ready()
                raise
            require_receipt_ready()
            return result
        result = await save_export_receipt(rpc=revalidate,
            owner=owner, piece_id=piece_id, key=keys[0], value=value)
        require_receipt_ready()
        return _response(result)
    except Exception as exc:
        return features.failure(exc, STATUSES)


@router.get('/{piece_id}')
async def owner_detail(piece_id: str, request: Request) -> JSONResponse:
    """Return the exact saved body and recipe for subsequent owner display."""
    return await _read_owner_artifact(piece_id, request)


_OWNER_MUTATION_STATUS = {
    'PIECE_REQUEST_INVALID': 400,
    'PIECE_AUTH_REQUIRED': 401,
    'PIECE_NOT_FOUND': 404,
    'PIECE_CONFLICT': 409,
    'PIECE_PUBLICATION_NOT_ALLOWED': 422,
    'PIECE_VISUAL_SELECTION_NOT_ALLOWED': 422,
    'PIECE_FEATURE_DISABLED': 503,
    'PIECE_TEMPORARILY_UNAVAILABLE': 503,
}


async def _owner_mutation_rpc(name: str, args: dict) -> dict:
    """Call an owner mutation once, behind its SQL version and ownership check."""
    if name not in ('piece_set_visibility_v2', 'piece_delete_v2', 'piece_set_saved_appearance_v2'):
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
    try:
        from supabase_client import sb_post_rpc
        response = await sb_post_rpc(name, args, timeout=8.0)
        value = response.json()
        if response.status_code == 200 and type(value) is dict:
            return value
        code = 'PIECE_TEMPORARILY_UNAVAILABLE'
        if (response.status_code == 400 and type(value) is dict
                and value.get('code') == 'P0001'
                and type(value.get('message')) is str
                and value['message'] in _OWNER_MUTATION_STATUS):
            code = value['message']
        raise PieceContractError(code)
    except PieceContractError:
        raise
    except Exception:
        # No retry: a timeout/invalid ACK may follow a committed write.
        # BaseException, including task cancellation, must still propagate.
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


async def _mutate_saved_piece(piece_id: str, request: Request,
                              *, operation: str) -> JSONResponse:
    from piece_v2_store import delete_piece, set_piece_visibility
    features = _OperationFeatures(request, 'piece_v2_visibility_toggle_enabled'
        if operation == 'visibility' else 'piece_v2_delete_enabled')
    try:
        owner = await _authenticated_owner(request)
        if operation == 'visibility' and not wants_piece_publication(request):
            raise PieceContractError('PIECE_FEATURE_DISABLED')
        features.require()
        if request.query_params:
            raise PieceContractError('PIECE_REQUEST_INVALID')
        try:
            value = await request.json()
            raw = piece_id[6:] if piece_id.startswith('piece:') else piece_id
            pid = UUID(raw)
            if pid.int == 0 or type(value) is not dict:
                raise ValueError
        except (ValueError, UnicodeError, AttributeError):
            # Closed errors, not FastAPI's body-echoing validation response.
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        if operation == 'visibility':
            rpc = features.wrap(_owner_mutation_rpc)
            if normalize_visibility_scope(value.get('visibility_scope')) == 'public':
                features.require('piece_v2_public_write_enabled')
                rpc = _release_rpc(features, _owner_mutation_rpc)
            result = await set_piece_visibility(authenticated_user_id=owner,
                piece_id=str(pid), request=value, rpc=rpc)
            # Compare with the same canonical scope that the unchanged store sent.
            # Otherwise an accepted padded value reports failure after a write.
            if result['visibility_scope'] != normalize_visibility_scope(value['visibility_scope']):
                raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
        elif operation == 'delete':
            keys = request.headers.getlist('idempotency-key')
            if len(keys) != 1 or not keys[0].strip():
                raise PieceContractError('PIECE_REQUEST_INVALID')
            result = await delete_piece(authenticated_user_id=owner,
                piece_id=str(pid), request=value, idempotency_key=keys[0],
                rpc=features.wrap(_owner_mutation_rpc))
        else:
            raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
        features.require()
        return _response(result)
    except Exception as exc:
        return features.failure(exc, _OWNER_MUTATION_STATUS)


@router.patch('/{piece_id}/visibility')
async def owner_visibility(piece_id: str, request: Request) -> JSONResponse:
    """Change this owner's saved visibility without rewriting the artifact."""
    return await _mutate_saved_piece(piece_id, request, operation='visibility')


@router.delete('/{piece_id}')
async def owner_delete(piece_id: str, request: Request) -> JSONResponse:
    """Delete through the existing owner/version/key-bound purge terminal."""
    return await _mutate_saved_piece(piece_id, request, operation='delete')


_PREVIEW_STATUS = {
    **_CANCEL_STATUS,
    'PIECE_FEATURE_DISABLED': 503,
    'PIECE_SOURCE_NOT_FOUND': 404,
    'PIECE_HASH_MISMATCH': 409,
    'PIECE_SOURCE_NOT_ELIGIBLE': 422,
    'PIECE_FORMAT_NOT_ELIGIBLE': 422,
    'PIECE_VISUAL_SELECTION_NOT_ALLOWED': 422,
    'PIECE_SAFETY_UNAVAILABLE': 422,
}


async def _preview_rpc(name: str, args: dict) -> dict:
    """One call to an allowed fenced preview terminal, with closed SQL errors."""
    if name not in ('piece_issue_preview_v2', 'piece_mutate_preview_visual_v2'):
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
    try:
        from supabase_client import sb_post_rpc
        response = await sb_post_rpc(name, args, timeout=8.0)
        value = response.json()
        if response.status_code == 200 and type(value) is dict:
            return value
        code = 'PIECE_TEMPORARILY_UNAVAILABLE'
        if (response.status_code == 400 and type(value) is dict
                and value.get('code') == 'P0001'
                and type(value.get('message')) is str
                and value['message'] in _PREVIEW_STATUS):
            code = value['message']
        raise PieceContractError(code)
    except PieceContractError:
        raise
    except Exception:
        # A missing ACK is not an absent row. Only a later explicit request
        # with the same key may recover through issue_original's read path.
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


def _preview_runtime(request: Request) -> tuple[int, str]:
    """Explicit server configuration; no env/defaults or client authority.

    Dedicated test applications supply app.state.piece_preview_runtime with
    ttl_seconds and renderer_version. Production admission of those values,
    router registration and live readiness remain separate.
    Missing or malformed server configuration must never issue a preview.
    """
    return validate_piece_preview_runtime(
        getattr(request.app.state, 'piece_preview_runtime', None))


def _renderer_preferences(request: Request) -> tuple[str | None, tuple[str, ...] | None]:
    """Negotiate explicitly supported production bitmap renderers.

    Missing/older clients retain the configured renderer. The client cannot
    select an arbitrary renderer, renew an artifact, or rewrite a saved row.
    """
    configuration = getattr(request.app.state, 'piece_preview_runtime', None)
    configured = _preview_runtime(request)[1] if configuration is not None else None
    values = request.headers.getlist('x-piece-renderer')
    if len(values) > 1:
        raise PieceContractError('PIECE_REQUEST_INVALID')
    android = ANDROID_BITMAP_RENDERER_VERSION
    if configured in ('piece.rn_bitmap_renderer.ios.v1', 'piece.rn_bitmap_renderer.ios.v2') and values == [android]:
        return android, (android,)
    if (configured in (None, 'piece.rn_bitmap_renderer.ios.v1')
            and values == ['piece.rn_bitmap_renderer.ios.v2']):
        return 'piece.rn_bitmap_renderer.ios.v2', (
            'piece.rn_bitmap_renderer.ios.v1', 'piece.rn_bitmap_renderer.ios.v2')
    return configured, (configured,) if configured is not None else None


def _palette_version(request: Request) -> int:
    values = request.headers.getlist('x-piece-palette')
    decorations = request.headers.getlist('x-piece-decoration-palette')
    colors = request.headers.getlist('x-piece-color-palette')
    layout = request.headers.getlist('x-piece-layout-edit')
    plus = request.headers.getlist('x-piece-plus-editor')
    if any(len(header) > 1 for header in (values, decorations, colors, layout, plus)):
        raise PieceContractError('PIECE_REQUEST_INVALID')
    # Older deployments can still recognize the complete base v7 contract.
    if values == ['7'] and decorations == ['8']:
        if colors == ['9']:
            if layout == ['10']:
                return 11 if plus == ['11'] else 10
            return 9
        return 8
    return int(values[0]) if values and values[0] in ('2', '3', '4', '5', '6', '7') else 1


def _expanded_palette(request: Request) -> bool:
    return _palette_version(request) >= 2


def _subscriber_customization(request: Request) -> bool:
    """Client capability negotiation only; never a subscription assertion."""
    return _palette_version(request) >= 3


def _visual_editor(request: Request) -> bool:
    return _palette_version(request) >= 4


def _visual_alignment(request: Request) -> bool:
    return _palette_version(request) >= 5


def _visual_text_size(request: Request) -> bool:
    return _palette_version(request) >= 6


def _visual_background_style(request: Request) -> bool:
    return _palette_version(request) >= 7


def _visual_decorations(request: Request) -> bool:
    return _palette_version(request) >= 8


def _visual_custom_colors(request: Request) -> bool:
    return _palette_version(request) >= 9


def _visual_body_layout(request: Request) -> bool:
    return _palette_version(request) >= 10


def _visual_plus_editor(request: Request) -> bool:
    return _palette_version(request) >= 11


def _fixed_image_format(request: Request) -> bool:
    return request.headers.getlist('x-piece-image-policy') == ['2']


def _owner_visual_options(request: Request) -> dict:
    version = _palette_version(request)
    return {'theme_ids': None if version >= 4 else THEME_IDS if version >= 2 else LEGACY_THEME_IDS,
            'subscriber_customization': version >= 3, 'visual_editor': version >= 4,
            'visual_alignment': version >= 5, 'visual_text_size': version >= 6,
            'visual_background_style': version >= 7, 'visual_decorations': version >= 8,
            'visual_custom_colors': version >= 9, 'visual_body_layout': version >= 10,
            'visual_plus_editor': version >= 11, 'fixed_image_format': _fixed_image_format(request)}


@router.get('/{piece_id}/appearance')
@router.patch('/{piece_id}/appearance')
async def owner_saved_appearance(piece_id: str, request: Request) -> JSONResponse:
    """Edit the saved artifact's image recipe while keeping its text and post."""
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_owner_service import PieceOwnerService, load_saved_records
    from piece_v2_preview_service import _validate_visual_selection
    from piece_v2_quota import project_piece_plan_capabilities, read_piece_quota
    from piece_v2_store import _positive
    from supabase_client import sb_post_rpc

    features = _OperationFeatures(request, 'piece_v2_export_enabled')
    editing = request.method == 'PATCH'
    try:
        owner = await _authenticated_owner(request)
        features.require()
        if request.query_params or request.headers.getlist('idempotency-key'):
            raise PieceContractError('PIECE_REQUEST_INVALID')
        if editing:
            try:
                value = await request.json()
                if type(value) is not dict or set(value) != {'expected_row_version', 'visual_selection'}:
                    raise ValueError
            except (ValueError, UnicodeError):
                raise PieceContractError('PIECE_REQUEST_INVALID') from None
            expected_version = _positive(value['expected_row_version'])
            selection = value['visual_selection']
            _validate_visual_selection(selection)
        elif await request.body():
            raise PieceContractError('PIECE_REQUEST_INVALID')

        options = _owner_visual_options(request)
        item = await PieceOwnerService(load_records=features.wrap(load_saved_records)).detail(
            authenticated_user_id=owner, piece_id=piece_id, **options)
        allowed_renderers = _renderer_preferences(request)[1]
        if allowed_renderers is not None and item['renderer_version'] not in allowed_renderers:
            raise PieceContractError('PIECE_REQUEST_INVALID')
        if editing and item['row_version'] != expected_version:
            raise PieceContractError('PIECE_CONFLICT')

        tier = (await read_piece_quota(authenticated_user_id=owner,
            post_rpc=features.wrap(sb_post_rpc)))['subscription_tier']
        renderer_capable = item['renderer_version'] in EXPANDED_PALETTE_RENDERERS
        fixed_image_format = options['fixed_image_format']
        visual_options = {key: enabled and renderer_capable for key, enabled in options.items()
                          if key not in {'theme_ids', 'subscriber_customization', 'fixed_image_format'}}
        visual_options['expanded_palette'] = _expanded_palette(request) and renderer_capable
        if not editing:
            return _response({'piece_id': item['piece_id'], 'row_version': item['row_version'],
                'plan_capabilities': project_piece_plan_capabilities(server_tier=tier,
                    subscriber_customization=_subscriber_customization(request) and renderer_capable,
                    fixed_image_format=fixed_image_format,
                    format_type=item['format_type'], **visual_options)})

        require_piece_visual_selection(selection, **visual_options)
        try:
            recipe = build_selected_visual_recipe(item['format_type'], tier=tier,
                language=item['content_payload']['language'], selection=selection,
                visual_plus_editor=visual_options['visual_plus_editor'] and tier == 'plus',
                fixed_image_format=fixed_image_format)
        except PieceContractError:
            raise PieceContractError('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
        target_hash = canonical_sha256_hex(recipe)
        result = await features.wrap(_owner_mutation_rpc)('piece_set_saved_appearance_v2', {
            'p_owner_user_id': owner, 'p_piece_id': item['piece_id'],
            'p_expected_row_version': expected_version,
            'p_expected_visual_recipe_hash': item['visual_recipe_hash'],
            'p_expected_subscription_tier': tier, 'p_visual_recipe': recipe,
            'p_visual_recipe_hash': target_hash,
        })
        next_version = expected_version + int(recipe != item['visual_recipe'])
        if (result != {'piece_id': item['piece_id'], 'row_version': next_version,
                       'visual_recipe_hash': target_hash} or type(result.get('row_version')) is not int):
            raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
        return _response(result)
    except Exception as exc:
        return features.failure(exc, _OWNER_MUTATION_STATUS)


def _preview_public_response(result: object) -> dict:
    """Project the persisted artifact, not the source or internal review."""
    import json
    from datetime import datetime
    from piece_v2_contract import PIECE_V2_CONTRACT_VERSIONS, canonical_json_bytes
    from piece_v2_store import _PREVIEW_RESPONSE_FIELDS, _positive, _preview_content, _uuid
    try:
        if type(result) is not dict or set(result) != _PREVIEW_RESPONSE_FIELDS:
            raise ValueError
        value = json.loads(canonical_json_bytes(result))
        _preview_content(value)
        if (UUID(_uuid(value['preview_id'])).int == 0
                or value['visibility_scope'] != 'private'
                or type(value['idempotency_replayed']) is not bool
                or type(value['expires_at']) is not str
                or datetime.fromisoformat(value['expires_at']).utcoffset() is None):
            raise ValueError
        _positive(value['preview_revision'])
        _positive(value['row_version'])
        public = {k: value[k] for k in _PREVIEW_RESPONSE_FIELDS - {
            'safety_state', 'idempotency_replayed'}}
        public.update(
            api_contract_version=PIECE_V2_CONTRACT_VERSIONS['api_contract_version'],
            piece_contract_version=PIECE_V2_CONTRACT_VERSIONS['piece_contract_version'],
            content_status=value['safety_state'])
        return public
    except Exception:
        # Corruption is not a caller error and must not return a partial body.
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


def _layout_fit_enabled(request: Request) -> bool:
    from piece_model_source import application_piece_layout_fit_supported

    # Exact response readers in released clients have to opt in explicitly.
    return (request.headers.getlist('x-piece-layout-fit') == ['1']
            and request.headers.getlist('x-piece-image-policy') == ['2']
            and application_piece_layout_fit_supported())


@router.post('/preview')
async def create_preview(request: Request) -> JSONResponse:
    """Issue or replay an owned draft, including a measured layout revision.

    Server feature state is checked after authentication, before the service,
    immediately before RPC dispatch, and before returning a candidate. A stop
    observed here survives B5's closed error mapping. An already dispatched
    RPC cannot be undone by a later stop; no rollback or retry is attempted.
    Production registration/readiness remain separate.
    """
    from piece_v2_quota import read_piece_quota, project_piece_plan_capabilities
    from supabase_client import sb_post_rpc
    features = _OperationFeatures(request, 'piece_v2_preview_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        from piece_v2_preview_service import PiecePreviewService, _request_snapshot
        keys = request.headers.getlist('idempotency-key')
        query = request.query_params.multi_items()
        if (len(keys) != 1 or not keys[0].strip()
                or query not in ([], [('replay_only', '1')])):
            raise PieceContractError('PIECE_REQUEST_INVALID')
        try:
            raw = await request.json()
        except (ValueError, UnicodeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        if type(raw) is dict and 'redaction' in raw:
            from piece_v2_redaction import bind_request
            if type(raw['redaction']) is dict and raw['redaction'].get('kind') == 'saved':
                features.require('piece_v2_owner_read_enabled')
            raw = await features.wrap(bind_request)(raw, owner)
        value = _request_snapshot(raw)
        layout_fit_enabled = _layout_fit_enabled(request)
        if 'fit' in value and not layout_fit_enabled:
            raise PieceContractError('PIECE_REQUEST_INVALID')
        ttl, runtime_renderer = _preview_runtime(request)
        renderer, allowed_renderers = _renderer_preferences(request)
        expanded_palette = _expanded_palette(request)
        editor = _visual_editor(request)
        alignment = _visual_alignment(request)
        text_size = _visual_text_size(request)
        background = _visual_background_style(request)
        decorations = _visual_decorations(request)
        colors = _visual_custom_colors(request)
        body_layout = _visual_body_layout(request)
        plus_editor = _visual_plus_editor(request)
        fixed_image_format = _fixed_image_format(request)
        def require_current_preview():
            features.require()
            if (_preview_runtime(request) != (ttl, runtime_renderer)
                    or _renderer_preferences(request) != (renderer, allowed_renderers)
                    or _expanded_palette(request) != expanded_palette
                    or _visual_editor(request) != editor or _visual_alignment(request) != alignment
                    or _visual_text_size(request) != text_size or _visual_background_style(request) != background
                    or _visual_decorations(request) != decorations or _visual_custom_colors(request) != colors
                    or _visual_body_layout(request) != body_layout or _visual_plus_editor(request) != plus_editor
                    or _fixed_image_format(request) != fixed_image_format):
                raise PieceContractError('PIECE_CONFLICT')
        capable_renderer = renderer in EXPANDED_PALETTE_RENDERERS
        selection = value['visual_selection']
        require_piece_visual_selection(selection, expanded_palette=expanded_palette and capable_renderer,
                                       visual_editor=editor and capable_renderer,
                                       visual_alignment=alignment and capable_renderer,
                                       visual_text_size=text_size and capable_renderer,
                                       visual_background_style=background and capable_renderer,
                                       visual_decorations=decorations and capable_renderer,
                                       visual_custom_colors=colors and capable_renderer,
                                       visual_body_layout=body_layout and capable_renderer,
                                       visual_plus_editor=plus_editor and capable_renderer)
        quota = None

        async def read_preview_tier():
            # This snapshot gates preview generation but does not admit a save.
            nonlocal quota
            quota = await read_piece_quota(authenticated_user_id=owner,
                post_rpc=features.wrap(sb_post_rpc))
            tier = quota['subscription_tier']
            if editor and capable_renderer and not fixed_image_format:
                try:
                    build_selected_visual_recipe('short_essay', tier=tier, language='ja', selection=selection,
                                                 visual_plus_editor=plus_editor and tier == 'plus')
                except PieceContractError:
                    raise PieceContractError('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
            return tier

        features.require()
        result = await features.wrap(PiecePreviewService().issue_original)(
            request.headers['authorization'], value, idempotency_key=keys[0],
            ttl_seconds=ttl, renderer_version=renderer, allowed_renderers=allowed_renderers,
            read_subscription_tier=read_preview_tier,
            authenticated_owner_id=owner,
            require_current=require_current_preview,
            visual_plus_editor=plus_editor and capable_renderer,
            fixed_image_format=fixed_image_format,
            **({'replay_only': True} if query else {}),
            rpc=features.wrap(_preview_rpc))
        features.require()
        public = _preview_public_response(result)
        capable_renderer = public['renderer_version'] in EXPANDED_PALETTE_RENDERERS
        expanded = expanded_palette and capable_renderer
        require_piece_visual_selection(visual_selection_from_recipe(public['visual_recipe']), expanded_palette=expanded,
                                       visual_editor=editor and capable_renderer,
                                       visual_alignment=alignment and capable_renderer,
                                       visual_text_size=text_size and capable_renderer,
                                       visual_background_style=background and capable_renderer,
                                       visual_decorations=decorations and capable_renderer,
                                       visual_custom_colors=colors and capable_renderer,
                                       visual_body_layout=body_layout and capable_renderer,
                                       visual_plus_editor=plus_editor and capable_renderer)
        public.update(quota=_piece_quota_display(request, quota), plan_capabilities=project_piece_plan_capabilities(
            server_tier=quota['subscription_tier'], expanded_palette=expanded,
            subscriber_customization=expanded and _subscriber_customization(request),
            visual_editor=editor and capable_renderer, visual_alignment=alignment and capable_renderer,
            visual_text_size=text_size and capable_renderer, visual_background_style=background and capable_renderer,
            visual_decorations=decorations and capable_renderer, visual_custom_colors=colors and capable_renderer,
            visual_body_layout=body_layout and capable_renderer, visual_plus_editor=plus_editor and capable_renderer,
            fixed_image_format=fixed_image_format,
            format_type=public['format_type']))
        if layout_fit_enabled and 'redaction' not in value and public['visual_recipe']['aspect_ratio'] == '9:16':
            public['layout_fit_supported'] = True
        return _response(public)
    except Exception as exc:
        # Cancellation (BaseException) deliberately propagates unchanged.
        return features.failure(exc, _PREVIEW_STATUS)


@router.patch('/preview/{preview_id}')
async def mutate_preview_visual(preview_id: str, request: Request) -> JSONResponse:
    """Visual-only revision CAS; not registered in the running composition.

    Expected revision is the mutation token. No Idempotency-Key, format, body,
    owner, caller tier, TTL or renderer replacement is accepted. An uncertain
    PATCH is not repeated automatically; original POST replay reads the current
    revision without reverting its image settings or regenerating text.
    """
    from piece_v2_quota import read_piece_quota, project_piece_plan_capabilities
    from piece_v2_store import _uuid
    from piece_v2_preview_service import (
        PiecePreviewService, _visual_mutation_snapshot, _load_owned_preview_for_replay,
    )
    from supabase_client import sb_post_rpc
    features = _OperationFeatures(request, 'piece_v2_preview_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        if (request.query_params or request.headers.getlist('idempotency-key')
                or _uuid(preview_id) != preview_id or UUID(preview_id).int == 0):
            raise PieceContractError('PIECE_REQUEST_INVALID')
        try:
            value = _visual_mutation_snapshot(await request.json())
        except (ValueError, UnicodeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        quota = await read_piece_quota(authenticated_user_id=owner,
            post_rpc=features.wrap(sb_post_rpc))
        expanded_palette = _expanded_palette(request)
        editor = _visual_editor(request)
        alignment = _visual_alignment(request)
        text_size = _visual_text_size(request)
        background = _visual_background_style(request)
        decorations = _visual_decorations(request)
        colors = _visual_custom_colors(request)
        body_layout = _visual_body_layout(request)
        plus_editor = _visual_plus_editor(request)
        fixed_image_format = _fixed_image_format(request)
        result = await features.wrap(PiecePreviewService().mutate_original_visual)(
            request.headers['authorization'], authenticated_user_id=owner,
            preview_id=preview_id, request=value, expanded_palette=expanded_palette, visual_editor=editor,
            visual_alignment=alignment, visual_text_size=text_size, visual_background_style=background,
            visual_decorations=decorations, visual_custom_colors=colors, visual_body_layout=body_layout,
            visual_plus_editor=plus_editor,
            fixed_image_format=fixed_image_format,
            allowed_renderers=_renderer_preferences(request)[1],
            expected_subscription_tier=quota['subscription_tier'],
            load_record=features.wrap(_load_owned_preview_for_replay),
            rpc=features.wrap(_preview_rpc))
        features.require()
        public = _preview_public_response(result)
        capable_renderer = public['renderer_version'] in EXPANDED_PALETTE_RENDERERS
        expanded = expanded_palette and capable_renderer
        require_piece_visual_selection(visual_selection_from_recipe(public['visual_recipe']), expanded_palette=expanded,
                                       visual_editor=editor and capable_renderer,
                                       visual_alignment=alignment and capable_renderer,
                                       visual_text_size=text_size and capable_renderer,
                                       visual_background_style=background and capable_renderer,
                                       visual_decorations=decorations and capable_renderer,
                                       visual_custom_colors=colors and capable_renderer,
                                       visual_body_layout=body_layout and capable_renderer,
                                       visual_plus_editor=plus_editor and capable_renderer)
        public.update(quota=_piece_quota_display(request, quota), plan_capabilities=project_piece_plan_capabilities(
            server_tier=quota['subscription_tier'], expanded_palette=expanded,
            subscriber_customization=expanded and _subscriber_customization(request),
            visual_editor=editor and capable_renderer, visual_alignment=alignment and capable_renderer,
            visual_text_size=text_size and capable_renderer, visual_background_style=background and capable_renderer,
            visual_decorations=decorations and capable_renderer, visual_custom_colors=colors and capable_renderer,
            visual_body_layout=body_layout and capable_renderer, visual_plus_editor=plus_editor and capable_renderer,
            fixed_image_format=fixed_image_format,
            format_type=public['format_type']))
        if _layout_fit_enabled(request) and public['visual_recipe']['aspect_ratio'] == '9:16':
            public['layout_fit_supported'] = True
        return _response(public)
    except Exception as exc:
        return features.failure(exc, _PREVIEW_STATUS)
