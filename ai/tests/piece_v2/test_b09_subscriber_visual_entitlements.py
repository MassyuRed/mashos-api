"""Subscriber settings and old-client negotiation; no live account or DB IO."""
from copy import deepcopy

import pytest

from piece_v2_contract import PieceContractError, canonical_sha256_hex
from piece_v2_quota import project_piece_plan_capabilities
from piece_v2_visual import LEGACY_THEME_IDS, THEME_IDS, build_visual_recipe, validate_visual_recipe


@pytest.mark.parametrize('theme', THEME_IDS)
@pytest.mark.parametrize('ratio', ['4:5', '9:16'])
@pytest.mark.parametrize('branding', ['required_small', 'off'])
def test_free_allows_only_two_original_colors_fixed_ratio_and_logo(theme, ratio, branding):
    permitted = theme in LEGACY_THEME_IDS and ratio == '4:5' and branding == 'required_small'
    if not permitted:
        with pytest.raises(PieceContractError):
            build_visual_recipe('short_essay', tier='free', theme=theme,
                                aspect_ratio=ratio, branding=branding)
        return
    recipe = build_visual_recipe('short_essay', tier='free', theme=theme,
                                 aspect_ratio=ratio, branding=branding)
    saved = deepcopy(recipe)
    assert validate_visual_recipe(recipe, format_type='short_essay', language='ja',
                                  expected_hash=canonical_sha256_hex(saved)) == saved


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('theme', THEME_IDS)
@pytest.mark.parametrize('ratio', ['4:5', '9:16'])
@pytest.mark.parametrize('branding', ['required_subtle', 'off'])
def test_each_subscriber_can_choose_catalog_ratio_and_logo_without_saved_rewrite(tier, theme, ratio, branding):
    recipe = build_visual_recipe('short_essay', tier=tier, theme=theme,
                                 aspect_ratio=ratio, branding=branding)
    saved = deepcopy(recipe)
    assert validate_visual_recipe(recipe, format_type='short_essay', language='ja',
                                  expected_hash=canonical_sha256_hex(saved)) == saved


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('expanded', [False, True])
def test_old_client_capability_lists_stay_exact(tier, expanded):
    from piece_v2_visual import THEME_IDS
    assert project_piece_plan_capabilities(server_tier=tier, expanded_palette=expanded) == {
        'format_selection': {'free': 'fixed', 'plus': 'automatic', 'premium': 'eligible_choice'}[tier],
        'theme_ids': ['soft_paper'] if tier == 'free' else list(THEME_IDS if expanded else LEGACY_THEME_IDS),
        'aspect_ratios': ['4:5', '9:16'] if tier == 'premium' else ['4:5'],
        'branding_modes': ['required_small'] if tier == 'free' else
                          ['required_subtle', 'off'] if tier == 'premium' else ['required_subtle'],
    }


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_new_client_choices_match_server_tier_and_keep_format_policy(tier):
    caps = project_piece_plan_capabilities(server_tier=tier, expanded_palette=True,
                                           subscriber_customization=True)
    assert caps['theme_ids'] == list(LEGACY_THEME_IDS if tier == 'free' else THEME_IDS)
    assert caps['aspect_ratios'] == (['4:5'] if tier == 'free' else ['4:5', '9:16'])
    assert caps['branding_modes'] == (['required_small'] if tier == 'free' else ['required_subtle', 'off'])
    assert caps['format_selection'] == {'free': 'fixed', 'plus': 'automatic', 'premium': 'eligible_choice'}[tier]
    # Mutating a response never changes a later user's capabilities.
    caps['theme_ids'].clear()
    assert project_piece_plan_capabilities(server_tier=tier, expanded_palette=True,
        subscriber_customization=True)['theme_ids']


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_editor_capabilities_add_only_paid_backgrounds_and_premium_typography(tier):
    from piece_v2_visual import EDITOR_THEME_IDS

    caps = project_piece_plan_capabilities(server_tier=tier, expanded_palette=True,
        subscriber_customization=True, visual_editor=True)
    assert caps['theme_ids'] == list(LEGACY_THEME_IDS if tier == 'free' else EDITOR_THEME_IDS)
    assert caps['font_style_ids'] == (['system_readable', 'serif_readable'] if tier == 'premium' else [])
    assert caps['text_color_ids'] == (['neutral_ink'] if tier == 'premium' else [])


@pytest.mark.parametrize(('tier', 'plus_editor', 'sizes'), [
    ('free', False, []),
    ('plus', False, ['small', 'standard']),
    ('plus', True, ['small_expanded', 'standard']),
    ('premium', False, ['small', 'standard']),
])
def test_fixed_image_format_allows_only_tall_and_supported_sizes(tier, plus_editor, sizes):
    caps = project_piece_plan_capabilities(server_tier=tier, visual_editor=True,
        visual_text_size=True, visual_plus_editor=plus_editor, fixed_image_format=True)
    assert caps['aspect_ratios'] == ['9:16']
    assert caps['text_sizes'] == sizes
    options = dict(tier=tier, visual_plus_editor=plus_editor, fixed_image_format=True)
    recipe = build_visual_recipe('short_essay', **options)
    assert recipe['aspect_ratio'] == '9:16'
    assert 'text_size' not in recipe['font_style']
    assert validate_visual_recipe(recipe, format_type='short_essay', language='ja',
                                  expected_hash=canonical_sha256_hex(recipe)) == recipe
    with pytest.raises(PieceContractError):
        build_visual_recipe('short_essay', aspect_ratio='4:5', **options)
    for text_size in ('small', 'standard', 'large', 'small_expanded', 'large_expanded'):
        if text_size in sizes:
            build_visual_recipe('short_essay', text_size=text_size, **options)
        else:
            with pytest.raises(PieceContractError):
                build_visual_recipe('short_essay', text_size=text_size, **options)
