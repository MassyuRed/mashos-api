"""A PHOTOGRAPH of the result and the later comparison of items are two moments."""
import pytest

from test_emlis_joy_context import context, guide


def prompt(note='一番軽いマグカップが一番しっくりきた。手に取ってみてよかった。',
           event='二つのマグカップを順番に使ってみた。',
           previous='出来上がったマグカップの写真が届いた。', **kwargs):
    return guide(*context(note, event, 'medium', previous=previous, action='写真を拡大した。', **kwargs)) or ''


def test_preference_is_about_the_item_actually_tried():
    for single in (True, False):
        cue = prompt(single=single)
        assert '特徴' in cue and ('以前' in cue) != single
        assert 'マグカップ' not in cue and '軽い' not in cue


@pytest.mark.parametrize('variant', [
    dict(same_day=True), dict(previous='出来上がったお皿の写真が届いた。'),
    dict(event='二つのマグカップを順番に使ってみたい。'),
    dict(event='父が二つのマグカップを順番に使ってみた。'),
    dict(note='一番軽いマグカップが一番いいとは限らない。手に取ってみてよかった。'),
    dict(note='姉が一番軽いマグカップを気に入った。手に取ってみてよかった。'),
])
def test_no_inferred_preference_or_unrelated_history(variant):
    assert '特徴' not in prompt(**variant)
