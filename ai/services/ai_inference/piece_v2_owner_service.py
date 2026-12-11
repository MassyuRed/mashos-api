"""B7 owner-only saved history/detail, disabled until Piece clean cutover.

Read the persisted canonical artifact without consulting its former source,
current plan, author or public feed. This grants no new safety approval and
never regenerates text, changes a recipe, writes metrics or consumes quota.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import json
import re
from uuid import UUID

from piece_v2_access import require_piece_access
from piece_v2_contract import (
    PIECE_V2_CONTRACT_VERSIONS, PieceContractError, canonical_json_bytes,
    canonical_sha256_hex, validate_piece_text_binding,
)
from piece_v2_visual import (
    BODY_LAYOUT_OPTIONS, EDITOR_THEME_IDS, EXPANDED_TEXT_SIZES, PLUS_NEW_THEME_IDS, THEME_IDS,
    validate_visual_recipe, visual_selection_from_recipe,
)

OWNER_READ_STATUS = {
    'PIECE_REQUEST_INVALID': 400, 'PIECE_AUTH_REQUIRED': 401,
    'PIECE_NOT_FOUND': 404, 'PIECE_TEMPORARILY_UNAVAILABLE': 503,
}
_VERSIONS = ('piece_contract_version', 'export_contract_version',
             'render_interface_version', 'render_reproducibility_version')
_ARTIFACT_FIELDS = ('format_type', 'piece_text', 'piece_text_hash',
    'content_payload', 'content_payload_hash', 'visual_recipe',
    'visual_recipe_hash', 'renderer_version')
_COLUMNS = ('id', 'public_id', 'owner_user_id', 'lifecycle_status',
    'visibility_scope', 'row_version', 'saved_at', 'safety_state',
    *_VERSIONS, *_ARTIFACT_FIELDS)


def _fail(code='PIECE_TEMPORARILY_UNAVAILABLE'):
    raise PieceContractError(code) from None


def _uuid(value: object, code: str) -> str:
    try:
        if type(value) is not str:
            raise ValueError
        parsed = UUID(value)
        if not parsed.int:
            raise ValueError
        return str(parsed)
    except (ValueError, AttributeError):
        _fail(code)


def _timestamp(value: object) -> datetime:
    if type(value) is not str or len(value) > 64:
        raise ValueError
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.utcoffset() is None:
        raise ValueError
    return parsed.astimezone(timezone.utc)


def _boundary(row: dict) -> tuple[datetime, str]:
    return _timestamp(row['saved_at']), row['id']


def _history_cursor_mode(posted_only: bool, oldest: bool) -> int:
    # Modes 1 and 2 retain the existing cursor format for native clients.
    return (3 if oldest else 1) + int(posted_only)


def _cursor(owner: str, row: dict, *, posted_only: bool = False, oldest: bool = False) -> str:
    # A continuation boundary, never an authorization token. Every read still
    # filters by the freshly authenticated owner. No signing secret is needed.
    value = [_history_cursor_mode(posted_only, oldest), owner, _timestamp(row['saved_at']).isoformat(), row['id']]
    return base64.urlsafe_b64encode(canonical_json_bytes(value)).decode('ascii').rstrip('=')


def _history_request(owner: str, limit: object, cursor: object, *,
                     posted_only: bool, oldest: bool) -> tuple[int, tuple | None]:
    if type(limit) is not str or not re.fullmatch(r'[1-9][0-9]{0,2}', limit) or int(limit) > 100:
        _fail('PIECE_REQUEST_INVALID')
    if cursor is None:
        return int(limit), None
    try:
        if type(cursor) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{1,512}', cursor):
            raise ValueError
        data = base64.b64decode(cursor + '=' * (-len(cursor) % 4), altchars=b'-_', validate=True)
        value = json.loads(data)
        if (type(value) is not list or len(value) != 4 or type(value[0]) is not int
                or value[0] != _history_cursor_mode(posted_only, oldest) or value[1] != owner):
            raise ValueError
        stamp = _timestamp(value[2])
        pid = _uuid(value[3], 'PIECE_REQUEST_INVALID')
        # Reject alternate encodings and normalize all filter values locally.
        if cursor != _cursor(owner, {'id': pid, 'saved_at': stamp.isoformat()},
                             posted_only=posted_only, oldest=oldest):
            raise ValueError
        return int(limit), (stamp, pid)
    except (ValueError, TypeError, UnicodeError, binascii.Error, OverflowError, RecursionError):
        _fail('PIECE_REQUEST_INVALID')


async def load_saved_records(params: dict) -> list:
    """Service-role transport; the service constructs all filters itself."""
    from supabase_client import sb_get
    response = await sb_get('/rest/v1/piece_records', params=params, timeout=8.0)
    if response.status_code != 200:
        _fail()
    value = response.json()
    if type(value) is not list:
        _fail()
    return value


def _project(row: dict, owner: str) -> dict:
    # Reuse B3's owner operation, not its public-detail relation exception.
    # Authorization precedes content validation, so another owner's private
    # row cannot become a corruption oracle if the upstream filter is broken.
    if (type(row) is not dict or row.get('lifecycle_status') != 'saved'
            or row.get('owner_user_id') != owner):
        _fail('PIECE_NOT_FOUND')
    try:
        require_piece_access(row, authenticated_user_id=owner, operation='owner_history')
        if row['id'] != _uuid(row['id'], 'PIECE_TEMPORARILY_UNAVAILABLE'):
            raise ValueError
        if (row['visibility_scope'] not in ('private', 'public')
                or row['row_version'] > 9223372036854775807
                or any(row[k] != PIECE_V2_CONTRACT_VERSIONS[k] for k in _VERSIONS)
                or row['safety_state'] not in ('ready', 'adjusted')
                or type(row['renderer_version']) is not str
                or not re.fullmatch(r'[A-Za-z0-9_.:\\-]{1,128}', row['renderer_version'])):
            raise ValueError
        _timestamp(row['saved_at'])
        payload = row['content_payload']
        validate_piece_text_binding(payload, row['piece_text'], row['piece_text_hash'])
        if (payload['format_type'] != row['format_type']
                or canonical_sha256_hex(payload) != row['content_payload_hash']):
            raise ValueError
        validate_visual_recipe(row['visual_recipe'], format_type=row['format_type'],
            language=payload['language'], expected_hash=row['visual_recipe_hash'])
        # Closed owner projection; never serialize a storage row wholesale.
        return {
            'api_contract_version': PIECE_V2_CONTRACT_VERSIONS['api_contract_version'],
            **{k: row[k] for k in _VERSIONS + _ARTIFACT_FIELDS},
            'piece_id': row['id'], 'public_id': row['public_id'],
            'lifecycle_status': 'saved', 'visibility_scope': row['visibility_scope'],
            'row_version': row['row_version'], 'saved_at': row['saved_at'],
            'content_status': row['safety_state'],
        }
    except (PieceContractError, KeyError, ValueError, TypeError, OverflowError):
        _fail()


_SUBSCRIBER_RECIPE_FILTER = (
    '(visual_recipe->theme->>theme_id.eq.quiet_night,'
    'visual_recipe->branding->>branding_mode.eq.required_small)')
_BACKGROUND_STYLE_KEY = 'visual_recipe->theme->>background_style'
_TEXT_ALIGNMENT_KEY = 'visual_recipe->font_style->>text_alignment'
_TEXT_SIZE_KEY = 'visual_recipe->font_style->>text_size'


def _visual_filter(theme_ids: tuple[str, ...] | None, *, subscriber_customization: bool,
                   visual_editor: bool, visual_alignment: bool, visual_text_size: bool,
                   visual_background_style: bool, visual_decorations: bool, visual_custom_colors: bool,
                   visual_body_layout: bool, visual_plus_editor: bool, fixed_image_format: bool) -> dict:
    filters = {} if theme_ids is None else {
        'visual_recipe->theme->>theme_id': 'in.(' + ','.join(theme_ids) + ')'}
    if not subscriber_customization:
        # Filter before LIMIT/keyset pagination. Old clients cannot validate
        # the new Free dark recipe; paid dark/expanded recipes stay readable.
        filters['not.and'] = _SUBSCRIBER_RECIPE_FILTER
    if not visual_editor:
        filters['visual_recipe->font_style->>font_style_id'] = 'eq.system_readable'
        filters['visual_recipe->font_style->>text_color_id'] = 'is.null'
    if not visual_alignment:
        filters[_TEXT_ALIGNMENT_KEY] = 'is.null'
    if not visual_text_size:
        filters[_TEXT_SIZE_KEY] = 'is.null'
    conditions = []
    if not fixed_image_format:
        conditions.append('or(visual_recipe->>aspect_ratio.eq.4:5,'
                          'visual_recipe->branding->>branding_mode.neq.required_small)')
    if not visual_background_style:
        filters[_BACKGROUND_STYLE_KEY] = 'is.null'
    elif not visual_decorations:
        # Keep the gradient filter independent of the history cursor's or.
        conditions.append(f'or({_BACKGROUND_STYLE_KEY}.is.null,{_BACKGROUND_STYLE_KEY}.eq.gradient)')
    if not visual_decorations:
        filters['visual_recipe->theme->>frame_style'] = 'is.null'
        filters['visual_recipe->theme->>accent_style'] = 'is.null'
    if not visual_custom_colors:
        filters['visual_recipe->theme->>background_color'] = 'is.null'
        filters['visual_recipe->font_style->>text_color'] = 'is.null'
    if not visual_body_layout:
        filters.update({f'visual_recipe->font_style->>{key}': 'is.null' for key in BODY_LAYOUT_OPTIONS})
    if not visual_plus_editor:
        if theme_ids is None:
            filters['visual_recipe->theme->>theme_id'] = 'in.(' + ','.join(EDITOR_THEME_IDS) + ')'
        if visual_background_style and visual_decorations:
            conditions.append(f'or({_BACKGROUND_STYLE_KEY}.is.null,{_BACKGROUND_STYLE_KEY}.neq.floral_pattern)')
        if visual_text_size:
            expanded_sizes = ','.join(EXPANDED_TEXT_SIZES)
            conditions.append(f'or({_TEXT_SIZE_KEY}.is.null,{_TEXT_SIZE_KEY}.not.in.({expanded_sizes}))')
        if visual_alignment:
            conditions.append(f'or({_TEXT_ALIGNMENT_KEY}.is.null,{_TEXT_ALIGNMENT_KEY}.neq.right)')
    if conditions:
        filters['and'] = '(' + ','.join(conditions) + ')'
    return filters


def _visual_compatible(recipe: dict, *, subscriber_customization: bool, visual_editor: bool,
                       visual_alignment: bool, visual_text_size: bool, visual_background_style: bool,
                       visual_decorations: bool, visual_custom_colors: bool,
                       visual_body_layout: bool, visual_plus_editor: bool, fixed_image_format: bool) -> bool:
    if (not fixed_image_format and recipe['aspect_ratio'] != '4:5'
            and recipe['branding']['branding_mode'] == 'required_small'):
        return False
    if not visual_editor:
        selection = visual_selection_from_recipe(recipe)
        if (selection['theme_id'] not in THEME_IDS or 'font_style_id' in selection
                or 'text_color_id' in selection):
            return False
    if not visual_alignment and 'text_alignment' in recipe['font_style']:
        return False
    if not visual_text_size and 'text_size' in recipe['font_style']:
        return False
    if not visual_background_style and 'background_style' in recipe['theme']:
        return False
    if not visual_decorations and (recipe['theme'].get('background_style') not in (None, 'gradient')
            or 'frame_style' in recipe['theme'] or 'accent_style' in recipe['theme']):
        return False
    if not visual_custom_colors and ('background_color' in recipe['theme'] or 'text_color' in recipe['font_style']):
        return False
    if not visual_body_layout and BODY_LAYOUT_OPTIONS.keys() & recipe['font_style'].keys():
        return False
    if not visual_plus_editor and (recipe['theme']['theme_id'] in PLUS_NEW_THEME_IDS
            or recipe['theme'].get('background_style') == 'floral_pattern'
            or recipe['font_style'].get('text_size') in EXPANDED_TEXT_SIZES
            or recipe['font_style'].get('text_alignment') == 'right'):
        return False
    return subscriber_customization or not (
        recipe['theme']['theme_id'] == 'quiet_night' and
        recipe['branding']['branding_mode'] == 'required_small')


class PieceOwnerService:
    def __init__(self, *, load_records=load_saved_records):
        self._load_records = load_records

    async def _read(self, params: dict) -> list:
        try:
            return json.loads(canonical_json_bytes(await self._load_records(params)))
        except Exception:
            # Reader/serialization failures are infrastructure failures, never
            # caller validation or a database provider's auth/not-found code.
            _fail()

    async def detail(self, *, authenticated_user_id: str, piece_id: str,
                     theme_ids: tuple[str, ...] | None = None,
                     subscriber_customization: bool = True, visual_editor: bool = True,
                     visual_alignment: bool = True, visual_text_size: bool = True,
                     visual_background_style: bool = True, visual_decorations: bool = True,
                     visual_custom_colors: bool = False, visual_body_layout: bool = False,
                     visual_plus_editor: bool = False, fixed_image_format: bool = True) -> dict:
        try:
            owner = _uuid(authenticated_user_id, 'PIECE_AUTH_REQUIRED')
            raw = piece_id[6:] if isinstance(piece_id, str) and piece_id.startswith('piece:') else piece_id
            pid = _uuid(raw, 'PIECE_NOT_FOUND')
            rows = await self._read({'select': ','.join(_COLUMNS),
                'owner_user_id': 'eq.' + owner, 'lifecycle_status': 'eq.saved',
                'id': 'eq.' + pid, 'limit': '2',
                **_visual_filter(theme_ids, subscriber_customization=subscriber_customization,
                                 visual_editor=visual_editor, visual_alignment=visual_alignment,
                                 visual_text_size=visual_text_size, visual_background_style=visual_background_style,
                                 visual_decorations=visual_decorations, visual_custom_colors=visual_custom_colors,
                                 visual_body_layout=visual_body_layout, visual_plus_editor=visual_plus_editor,
                                 fixed_image_format=fixed_image_format)})
            if type(rows) is not list or len(rows) > 1:
                _fail()
            if not rows or type(rows[0]) is not dict or rows[0].get('id') != pid:
                _fail('PIECE_NOT_FOUND')
            item = _project(rows[0], owner)
            if theme_ids is not None and item['visual_recipe']['theme']['theme_id'] not in theme_ids:
                _fail('PIECE_NOT_FOUND')
            if not _visual_compatible(item['visual_recipe'], subscriber_customization=subscriber_customization,
                                      visual_editor=visual_editor, visual_alignment=visual_alignment,
                                      visual_text_size=visual_text_size, visual_background_style=visual_background_style,
                                      visual_decorations=visual_decorations, visual_custom_colors=visual_custom_colors,
                                      visual_body_layout=visual_body_layout, visual_plus_editor=visual_plus_editor,
                                      fixed_image_format=fixed_image_format):
                _fail('PIECE_NOT_FOUND')
            return item
        except PieceContractError as exc:
            _fail(exc.code if exc.code in OWNER_READ_STATUS else 'PIECE_TEMPORARILY_UNAVAILABLE')
        except Exception:
            _fail()

    async def history(self, *, authenticated_user_id: str, limit: str = '20',
                      cursor: str | None = None, posted_only: bool = False, sort: str = 'latest',
                      theme_ids: tuple[str, ...] | None = None,
                      subscriber_customization: bool = True, visual_editor: bool = True,
                      visual_alignment: bool = True, visual_text_size: bool = True,
                      visual_background_style: bool = True, visual_decorations: bool = True,
                      visual_custom_colors: bool = False, visual_body_layout: bool = False,
                      visual_plus_editor: bool = False, fixed_image_format: bool = True) -> dict:
        try:
            owner = _uuid(authenticated_user_id, 'PIECE_AUTH_REQUIRED')
            if sort not in ('latest', 'oldest'):
                _fail('PIECE_REQUEST_INVALID')
            oldest = sort == 'oldest'
            size, boundary = _history_request(owner, limit, cursor, posted_only=posted_only, oldest=oldest)
            direction = 'asc' if oldest else 'desc'
            params = {'select': ','.join(_COLUMNS), 'owner_user_id': 'eq.' + owner,
                'lifecycle_status': 'eq.saved', 'order': f'saved_at.{direction},id.{direction}',
                'limit': str(size + 1),
                **_visual_filter(theme_ids, subscriber_customization=subscriber_customization,
                                 visual_editor=visual_editor, visual_alignment=visual_alignment,
                                 visual_text_size=visual_text_size, visual_background_style=visual_background_style,
                                 visual_decorations=visual_decorations, visual_custom_colors=visual_custom_colors,
                                 visual_body_layout=visual_body_layout, visual_plus_editor=visual_plus_editor,
                                 fixed_image_format=fixed_image_format)}
            if posted_only:
                params['visibility_scope'] = 'eq.public'
            if boundary is not None:
                stamp, pid = boundary[0].isoformat(), boundary[1]
                comparison = 'gt' if oldest else 'lt'
                params['or'] = f'(saved_at.{comparison}.{stamp},and(saved_at.eq.{stamp},id.{comparison}.{pid}))'
            rows = await self._read(params)
            if type(rows) is not list or len(rows) > size + 1:
                _fail()
            items, previous = [], boundary
            for row in rows:
                try:
                    item = _project(row, owner)
                    if posted_only and item['visibility_scope'] != 'public':
                        _fail()
                    if theme_ids is not None and item['visual_recipe']['theme']['theme_id'] not in theme_ids:
                        _fail()
                    if not _visual_compatible(item['visual_recipe'], subscriber_customization=subscriber_customization,
                                              visual_editor=visual_editor, visual_alignment=visual_alignment,
                                              visual_text_size=visual_text_size,
                                              visual_background_style=visual_background_style,
                                              visual_decorations=visual_decorations,
                                              visual_custom_colors=visual_custom_colors,
                                              visual_body_layout=visual_body_layout,
                                              visual_plus_editor=visual_plus_editor,
                                              fixed_image_format=fixed_image_format):
                        _fail()
                    current = _boundary(row)
                    if previous is not None:
                        advances = previous < current if oldest else current < previous
                        if not advances:
                            _fail()
                    previous = current
                    items.append(item)
                except PieceContractError:
                    # A bad page fails as a whole; do not leak partial bodies,
                    # silently skip a row, or hide an upstream filter failure.
                    _fail()
            return {
                'api_contract_version': PIECE_V2_CONTRACT_VERSIONS['api_contract_version'],
                'items': items[:size],
                'next_cursor': _cursor(owner, rows[size-1], posted_only=posted_only, oldest=oldest)
                    if len(rows) > size else None,
            }
        except PieceContractError as exc:
            _fail(exc.code if exc.code in OWNER_READ_STATUS else 'PIECE_TEMPORARILY_UNAVAILABLE')
        except Exception:
            _fail()
