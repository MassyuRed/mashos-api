"""B9 pure tests use declared synthetic metrics, not native device claims."""
from copy import deepcopy
import hashlib
import pytest
from piece_v2_contract import PieceContractError, canonical_sha256_hex
from piece_v2_generation import PieceSourceSnapshot, generate_piece_candidate
from piece_v2_visual import THEME_IDS, build_visual_recipe, validate_visual_recipe, resolve_visual
from piece_v2_layout import TextMeasurement, build_measured_layout, fit_summary


class Metrics:
    profile_id = 'synthetic-monospace-test-only'
    def graphemes(self, text):
        return list(text)
    def measure(self, text, font_px):
        width = len(text) * font_px
        return TextMeasurement(width, 0, -font_px * .8, width, font_px * .2)


def candidate(fmt='short_essay', text=None):
    if text is None:
        return generate_piece_candidate(PieceSourceSnapshot('test', 'saved', '1',
            '私が大切にしたいのは、自分で納得してから、自分の答えを選ぶことです。'),
            authenticated_owner_id='test', tier='premium', requested_format=fmt)
    payload = {'schema_version': 'piece.content_payload.v1', 'format_type': fmt,
        'body_blocks': [text], 'title': None, 'language': 'ja',
        'meaning_contract_version': 'piece.content_meaning.v1',
        'safety_contract_version': 'piece.public_safety_transformation.v1'}
    return {'content_payload': payload, 'piece_text': text,
            'piece_text_hash': hashlib.sha256(text.encode()).hexdigest()}


def render(c=None, r=None, metrics=None):
    c = c or candidate()
    r = r or build_visual_recipe(c['content_payload']['format_type'])
    return build_measured_layout(c, r, canonical_sha256_hex(r), metrics or Metrics())


@pytest.mark.parametrize('fmt', ['short_essay', 'quote', 'declaration'])
@pytest.mark.parametrize('ratio', ['4:5', '9:16'])
@pytest.mark.parametrize('theme', THEME_IDS)
def test_all_catalog_combinations(fmt, ratio, theme):
    c = candidate(fmt)
    r = build_visual_recipe(fmt, tier='premium', aspect_ratio=ratio, theme=theme)
    p = render(c, r)
    assert ''.join(l['text'] for l in p['lines']) == c['piece_text']
    assert p['font_px'] >= p['font_floor_px']
    assert p['width'] == 1080 and p['height'] == (1350 if ratio == '4:5' else 1920)
    for l in p['lines']:
        left, top, right, bottom = l['ink_box']
        assert left >= p['margin'] and right <= p['width'] - p['margin']
        assert top >= p['margin'] and bottom <= p['height'] - p['margin'] - p['branding_zone']
    assert not p['native_device_verified']
    assert 'lines' not in fit_summary(p)


@pytest.mark.parametrize('kw', [dict(tier='free', theme='rose_paper'),
    dict(tier='free', aspect_ratio='9:16'), dict(tier='free', branding='off'),
    dict(tier='plus', branding='required_small'), dict(tier='free', theme=''),
    dict(tier='premium', aspect_ratio='1:1')])
def test_choices_do_not_override_entitlements(kw):
    with pytest.raises(PieceContractError):
        build_visual_recipe('short_essay', **kw)


def test_saved_recipe_is_not_rewritten_on_later_downgrade():
    r = build_visual_recipe('short_essay', tier='premium', branding='off')
    assert validate_visual_recipe(r, format_type='short_essay', language='ja',
        expected_hash=canonical_sha256_hex(r)) == r
    visible = build_visual_recipe('short_essay', tier='premium')
    assert render(r=r)['lines'] == render(r=visible)['lines']


@pytest.mark.parametrize(('fmt', 'intrinsic', 'custom'), [
    ('short_essay', 'left', 'center'), ('quote', 'center', 'left'), ('declaration', 'left', 'center'),
])
def test_paid_alignment_changes_position_without_changing_text_or_old_recipe(fmt, intrinsic, custom):
    old = build_visual_recipe(fmt, tier='plus')
    assert old == build_visual_recipe(fmt, tier='plus', text_alignment=intrinsic)
    changed = build_visual_recipe(fmt, tier='plus', text_alignment=custom)
    assert resolve_visual(old)['alignment'] == intrinsic
    assert resolve_visual(changed)['alignment'] == custom
    assert validate_visual_recipe(changed, format_type=fmt, language='ja',
        expected_hash=canonical_sha256_hex(changed)) == changed
    c = candidate(fmt)
    before, after = render(c, old), render(c, changed)
    assert [line['text'] for line in before['lines']] == [line['text'] for line in after['lines']]
    assert [line['ink_box'][0] for line in before['lines']] != [line['ink_box'][0] for line in after['lines']]


@pytest.mark.parametrize('fmt', ['short_essay', 'quote', 'declaration'])
@pytest.mark.parametrize('ratio', ['4:5', '9:16'])
def test_paid_preferred_text_size_keeps_format_floor_and_old_recipe(fmt, ratio):
    options = {'tier': 'plus', 'aspect_ratio': ratio}
    original = build_visual_recipe(fmt, **options)
    assert original == build_visual_recipe(fmt, text_size='standard', **options)
    sizes = resolve_visual(original)['font_sizes']
    small = build_visual_recipe(fmt, text_size='small', **options)
    large = build_visual_recipe(fmt, text_size='large', **options)
    assert resolve_visual(small)['font_sizes'] == sizes[1:]
    assert resolve_visual(large)['font_sizes'] == [sizes[0] + (sizes[0]-sizes[1]), *sizes]
    c = candidate(fmt, text='ゆっくり考える時間が大切です。')
    plans = [render(c, recipe) for recipe in (small, original, large)]
    assert [p['font_px'] for p in plans] == [sizes[1], sizes[0], sizes[0]+(sizes[0]-sizes[1])]
    assert all(''.join(line['text'] for line in p['lines']) == c['piece_text'] for p in plans)


@pytest.mark.parametrize('fmt', ['short_essay', 'quote', 'declaration'])
@pytest.mark.parametrize('ratio', ['4:5', '9:16'])
def test_plus_size_steps_and_right_alignment_preserve_body_and_legacy_scale(fmt, ratio):
    options = {'tier': 'plus', 'aspect_ratio': ratio}
    old = build_visual_recipe(fmt, text_size='small', **options)
    standard = build_visual_recipe(fmt, **options)
    assert old == build_visual_recipe(fmt, text_size='small', visual_plus_editor=True, **options)
    source = candidate(fmt, text='ゆっくり考える時間が大切です。')
    small, large = [
        build_visual_recipe(fmt, text_size=size, text_alignment='right', visual_plus_editor=True, **options)
        for size in ('small_expanded', 'large_expanded')
    ]
    before = render(source, standard)
    assert render(source, small)['font_px'] < render(source, old)['font_px'] < before['font_px']
    rendered = render(source, large)
    assert before['font_px'] < rendered['font_px'] <= 100
    assert rendered['lines'][0]['ink_box'][0] > before['lines'][0]['ink_box'][0]
    assert ''.join(line['text'] for line in rendered['lines']) == source['piece_text']


def test_large_preference_downfits_without_losing_the_complete_body():
    class Constrained(Metrics):
        def measure(self, text, font_px):
            if font_px > 48:
                return TextMeasurement(10, 0, -1000, 10, 1000)
            return super().measure(text, font_px)

    c = candidate(text='書いた記録の内容は最初から最後まで残します。')
    recipe = build_visual_recipe('short_essay', tier='plus', text_size='large')
    result = render(c, recipe, Constrained())
    assert result['font_px'] == 48 and result['font_floor_px'] == 36
    assert ''.join(line['text'] for line in result['lines']) == c['piece_text']


def test_premium_gradient_keeps_legacy_recipe_and_uses_two_theme_colors():
    from piece_v2_visual import EDITOR_THEME_IDS

    expected_ends = {'sage_paper': '#F5F8F0', 'peach_paper': '#FFF2EC', 'slate_paper': '#F3F5FA'}
    for theme in EDITOR_THEME_IDS:
        options = {'tier': 'premium', 'theme': theme}
        original = build_visual_recipe('short_essay', **options)
        assert original == build_visual_recipe('short_essay', background_style='solid', **options)
        solid = resolve_visual(original)
        assert 'background_gradient' not in solid
        recipe = build_visual_recipe('short_essay', background_style='gradient', **options)
        view = resolve_visual(recipe)
        assert recipe['theme'] == dict(original['theme'], background_style='gradient')
        assert view['colors'] == solid['colors']
        assert view['background_gradient'] == {'start': solid['colors']['surface'],
            'end': expected_ends.get(theme, solid['colors']['vector_end'])}
        assert view['background_gradient']['start'] != view['background_gradient']['end']
        assert validate_visual_recipe(recipe, format_type='short_essay', language='ja',
            expected_hash=canonical_sha256_hex(recipe)) == recipe


@pytest.mark.parametrize('change', [lambda r: r.update(extra='hidden'),
    lambda r: r['theme'].update(theme_version=2),
    lambda r: r['theme'].update(theme_version=True),
    lambda r: r['template'].update(template_id='focus_frame'),
    lambda r: r['theme'].update(url='https://example.com'),
    lambda r: r.update(visual_catalog_version='latest')])
def test_unknown_or_inconsistent_recipe_rejected(change):
    r = build_visual_recipe('short_essay')
    change(r)
    with pytest.raises(PieceContractError):
        render(r=r)


def test_hash_and_text_binding():
    c = candidate()
    c['piece_text'] += '改変'
    with pytest.raises(PieceContractError):
        render(c)


def test_missing_glyph_not_deleted():
    class Missing(Metrics):
        def measure(self, text, font_px):
            return TextMeasurement(10, 0, -10, 10, 0, False)
    with pytest.raises(PieceContractError, match='missing_glyph'):
        render(metrics=Missing())


def test_bad_segmenter_rejected():
    class Bad(Metrics):
        def graphemes(self, text): return [text[:-1]]
    with pytest.raises(PieceContractError, match='partition'):
        render(metrics=Bad())


def test_nonfinite_measurement_rejected():
    class Bad(Metrics):
        def measure(self, text, font_px): return TextMeasurement(float('nan'), 0, 0, 10, 10)
    with pytest.raises(PieceContractError, match='invalid_metrics'):
        render(metrics=Bad())


def test_font_floor_overflow_has_no_partial_image():
    class Tall(Metrics):
        def measure(self, text, font_px):
            return TextMeasurement(10, 0, -1000, 10, 1000)
    with pytest.raises(PieceContractError, match='font_floor_overflow'):
        render(metrics=Tall())


def test_long_text_does_not_change_ratio_or_truncate():
    c = candidate(text='納得してから進みたい。' * 40)
    with pytest.raises(PieceContractError):  # sentence envelope is not erased to make it fit
        render(c)


def test_kinsoku_and_exact_reconstruction():
    c = candidate(text='自分の気持ちも置き去りにせず、相手の考えも丁寧に聞いていたいと思う。')
    p = render(c)
    assert all(l['text'][0] not in '、。）」』' for l in p['lines'])
    assert ''.join(l['text'] for l in p['lines']) == c['piece_text']


def test_profiles_and_catalog_not_mutated():
    r = build_visual_recipe('short_essay')
    a = resolve_visual(r)
    a['colors']['text'] = '#000000'
    assert resolve_visual(r)['colors']['text'] == '#111827'
    metrics = Metrics(); metrics.profile_id = ''
    with pytest.raises(PieceContractError, match='profile'):
        render(metrics=metrics)


def test_short_final_line_is_balanced_without_deletion():
    c = candidate(text='まだ迷っているので、今は答えを急がないと思っている。')
    p = render(c)
    assert len(p['lines'][-1]['text']) > 2
    assert ''.join(l['text'] for l in p['lines']) == c['piece_text']


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('channel', ['text_color', 'background_color'])
def test_arbitrary_piece_colors_are_premium_only(tier, channel):
    with pytest.raises(PieceContractError):
        build_visual_recipe('short_essay', tier=tier, **{channel: '#1080E0'})


def test_custom_background_automatic_ink_and_gradient_are_independent_of_text_override():
    options = {'tier': 'premium', 'background_color': '#204060', 'background_style': 'gradient',
               'text_color_id': 'neutral_ink'}
    automatic = resolve_visual(build_visual_recipe('short_essay', **options))
    assert automatic['colors']['text'] == '#F1F5F9'
    assert automatic['background_gradient'] == {'start': '#204060', 'end': '#1A344F'}
    manual = resolve_visual(build_visual_recipe('short_essay', text_color='#DDBB99', **options))
    assert manual == dict(automatic, colors=dict(automatic['colors'], text='#DDBB99'))
    text_only = resolve_visual(build_visual_recipe('short_essay', tier='premium', text_color='#2F2911'))
    legacy = resolve_visual(build_visual_recipe('short_essay', tier='premium'))
    assert text_only == dict(legacy, colors=dict(legacy['colors'], text='#2F2911'))


@pytest.mark.parametrize(('background', 'end'), [
    ('#000000', '#2E2E2E'), ('#070707', '#343434'),
    ('#FEFEFE', '#D0D0D0'), ('#FFFFFF', '#D1D1D1'),
])
def test_custom_near_extreme_background_keeps_distinct_native_gradient_stops(background, end):
    recipe = build_visual_recipe('short_essay', tier='premium', background_color=background,
                                 background_style='gradient')
    assert resolve_visual(recipe)['background_gradient'] == {'start': background, 'end': end}


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('selection', [
    {'line_spacing': 'relaxed'}, {'paragraph_spacing': 'compact'},
    {'content_margin': 'wide'}, {'text_position': 'bottom'},
])
def test_body_layout_is_premium_only(tier, selection):
    with pytest.raises(PieceContractError):
        build_visual_recipe('short_essay', tier=tier, **selection)


def test_body_layout_controls_preserve_legacy_default_and_track_independent_rhythm():
    baseline = build_visual_recipe('short_essay', tier='premium', aspect_ratio='9:16')
    defaults = build_visual_recipe('short_essay', tier='premium', aspect_ratio='9:16',
        line_spacing='default', paragraph_spacing='default', content_margin='default', text_position='center')
    assert defaults == baseline
    compact = build_visual_recipe('short_essay', tier='premium', aspect_ratio='9:16',
        line_spacing='compact', paragraph_spacing='relaxed', content_margin='wide', text_position='top')
    settings = resolve_visual(compact)
    assert (settings['line_height_ratio'], settings['paragraph_spacing_ratio']) == (1.40, 0.95)
    assert (settings['margin'], settings['text_position']) == (132, 'top')
    assert validate_visual_recipe(compact, format_type='short_essay', language='ja',
        expected_hash=canonical_sha256_hex(compact)) == compact
    for fmt in ('quote', 'declaration'):
        with pytest.raises(PieceContractError):
            build_visual_recipe(fmt, tier='premium', paragraph_spacing='relaxed')


def test_body_layout_placement_relocates_exact_text_in_reserved_zone():
    value = candidate(text='今日のことを覚えておきたい。')
    layouts = [render(value, build_visual_recipe('short_essay', tier='premium', text_position=pos,
                      content_margin='narrow')) for pos in ('top', 'center', 'bottom')]
    baselines = [layout['lines'][0]['baseline'] for layout in layouts]
    assert baselines[0] < baselines[1] < baselines[2]
    assert all(layout['margin'] == 72 and
               ''.join(line['text'] for line in layout['lines']) == value['piece_text'] for layout in layouts)
