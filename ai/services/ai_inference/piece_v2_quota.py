"""Piece v2 body-free quota read/projection, NOT terminal save admission.

The atomic SQL owner re-reads profiles and the ledger under locks. This pure
projection consumes a server-read count and aware server time; it neither reads
old published rows nor writes quota. The HTTP owner supplies authenticated
identity and the existing guarded service-role RPC transport.
"""
from __future__ import annotations

from datetime import datetime
from types import MappingProxyType
from uuid import UUID
from zoneinfo import ZoneInfo

from piece_v2_contract import PieceContractError

SAVE_LIMITS = MappingProxyType({'free': 5, 'plus': 30, 'premium': None})
_JST = ZoneInfo('Asia/Tokyo')


def project_piece_quota(*, server_tier: str, saved_count: int, server_now: datetime) -> dict:
    if type(saved_count) is not int or saved_count < 0:
        raise PieceContractError('PIECE_REQUEST_INVALID', 'quota_count')
    if not isinstance(server_now, datetime) or server_now.utcoffset() is None:
        raise PieceContractError('PIECE_REQUEST_INVALID', 'server_time')
    tier = server_tier if isinstance(server_tier, str) and server_tier in SAVE_LIMITS else 'free'
    limit = SAVE_LIMITS[tier]
    return {
        'contract_version': 'piece.quota_consumption.v1',
        'subscription_tier': tier,
        'month_key': server_now.astimezone(_JST).strftime('%Y-%m'),
        'save_limit': limit,
        'saved_count': saved_count,
        'remaining_count': None if limit is None else max(0, limit - saved_count),
        'can_save': limit is None or saved_count < limit,
    }


async def read_piece_quota(*, authenticated_user_id: str, post_rpc) -> dict:
    """Read a body-free DB snapshot, without reserving or admitting a save.

    The service-only function reads the plan and immutable usage with one DB
    timestamp/snapshot. A concurrent save, plan change or month rollover may
    supersede this display; terminal SQL remains authoritative.
    """
    try:
        owner = str(UUID(authenticated_user_id))
        if not UUID(owner).int:
            raise ValueError
        response = await post_rpc('piece_read_quota_v2',
            {'p_owner_user_id': owner}, timeout=8.0)
        if response.status_code != 200:
            raise ValueError
        value = response.json()
        if (type(value) is not dict
                or set(value) != {'subscription_tier', 'saved_count', 'server_now'}
                or type(value['subscription_tier']) is not str
                or value['subscription_tier'] not in SAVE_LIMITS
                or type(value['saved_count']) is not int
                or not 0 <= value['saved_count'] <= 9223372036854775807
                or type(value['server_now']) is not str
                or len(value['server_now']) > 64):
            raise ValueError
        server_now = datetime.fromisoformat(value['server_now'].replace('Z', '+00:00'))
        return project_piece_quota(server_tier=value['subscription_tier'],
            saved_count=value['saved_count'], server_now=server_now)
    except Exception:
        # Missing RPC, denied read and malformed ACK never become free/zero.
        # The request guard retains OFF through this closed error mapping.
        # BaseException (including task cancellation) deliberately propagates.
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


def project_piece_plan_capabilities(*, server_tier: str, expanded_palette: bool = False,
                                    subscriber_customization: bool = False,
                                    visual_editor: bool = False, visual_alignment: bool = False,
                                    visual_text_size: bool = False, visual_background_style: bool = False,
                                    visual_decorations: bool = False, visual_custom_colors: bool = False,
                                    visual_body_layout: bool = False, visual_plus_editor: bool = False,
                                    fixed_image_format: bool = False,
                                    format_type: str | None = None) -> dict:
    """PCE-6 plan display only; eligible formats remain the artifact's list.

    The new client negotiates subscriber customization separately from the
    earlier expanded palette. Older clients keep their exact metadata shape
    and choices; server-read tier still authorizes every new recipe.
    Neither this table nor quota.can_save authorizes a feature or a mutation.
    Return fresh lists so the response cannot mutate the plan definition.
    """
    if type(server_tier) is not str or server_tier not in SAVE_LIMITS:
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE')
    from piece_v2_visual import (ACCENT_STYLES, BACKGROUND_STYLES, BODY_LAYOUT_OPTIONS, CURRENT_ASPECT_RATIO,
                                CURRENT_PLUS_TEXT_SIZES, CURRENT_TEXT_SIZES, DECORATED_BACKGROUND_STYLES,
                                EDITOR_THEME_IDS, FONT_STYLE_IDS, FRAME_STYLES, LEGACY_THEME_IDS,
                                PLUS_BACKGROUND_STYLES, PLUS_TEXT_ALIGNMENTS, PLUS_TEXT_SIZES, PLUS_THEME_IDS,
                                TEXT_ALIGNMENTS, TEXT_COLOR_IDS, TEXT_SIZES, THEME_IDS)
    plus_editor = visual_editor and visual_plus_editor and server_tier == 'plus'
    available_themes = (PLUS_THEME_IDS if plus_editor else EDITOR_THEME_IDS if visual_editor
                        else THEME_IDS if expanded_palette else LEGACY_THEME_IDS)
    capabilities = {
        'format_selection': {'free': 'fixed', 'plus': 'automatic',
                             'premium': 'eligible_choice'}[server_tier],
        'theme_ids': ((list(LEGACY_THEME_IDS) if subscriber_customization else ['soft_paper'])
                     if server_tier == 'free' else list(available_themes)),
        'aspect_ratios': (['4:5', '9:16'] if server_tier == 'premium' or
                          subscriber_customization and server_tier == 'plus' else ['4:5']),
        'branding_modes': (['required_small'] if server_tier == 'free' else
                           ['required_subtle', 'off'] if server_tier == 'premium' or
                           subscriber_customization else ['required_subtle']),
    }
    if visual_editor:
        capabilities['font_style_ids'] = list(FONT_STYLE_IDS) if plus_editor or server_tier == 'premium' else []
        capabilities['text_color_ids'] = list(TEXT_COLOR_IDS) if server_tier == 'premium' else []
    if visual_alignment:
        capabilities['text_alignments'] = [] if server_tier == 'free' else list(
            PLUS_TEXT_ALIGNMENTS if plus_editor else TEXT_ALIGNMENTS)
    if visual_text_size:
        sizes = PLUS_TEXT_SIZES if plus_editor else TEXT_SIZES
        if fixed_image_format:
            sizes = CURRENT_PLUS_TEXT_SIZES if plus_editor else CURRENT_TEXT_SIZES
        capabilities['text_sizes'] = [] if server_tier == 'free' else list(sizes)
    if fixed_image_format:
        capabilities['aspect_ratios'] = [CURRENT_ASPECT_RATIO]
    if visual_background_style or visual_decorations:
        backgrounds = (*BACKGROUND_STYLES, *DECORATED_BACKGROUND_STYLES) if visual_decorations else BACKGROUND_STYLES
        capabilities['background_styles'] = (list(PLUS_BACKGROUND_STYLES) if plus_editor else
                                             list(backgrounds) if server_tier == 'premium' else [])
    if visual_decorations:
        capabilities['frame_styles'] = list(FRAME_STYLES) if server_tier == 'premium' else []
        capabilities['accent_styles'] = list(ACCENT_STYLES) if server_tier == 'premium' else []
    if visual_custom_colors:
        capabilities['custom_colors'] = server_tier == 'premium'
    if visual_body_layout:
        for key, choices in BODY_LAYOUT_OPTIONS.items():
            available = server_tier == 'premium' and (key != 'paragraph_spacing' or format_type == 'short_essay')
            capabilities[f'{key}_ids'] = list(choices) if available else []
    return capabilities
