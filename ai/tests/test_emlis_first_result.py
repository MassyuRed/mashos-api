"""Keep a separate fact on either side of a new, short first reaction."""
import pytest

from emlis_thread_service import _result_beside_feeling


def reached(memo='光った。うれしい。', action='初めて自分で回路をつなぐことができた。', **changes):
    record = dict(memo=memo, memo_action=action, emotions=['喜び'],
                  emotion_details=[dict(type='喜び', strength='strong')])
    return _result_beside_feeling(dict(record, **changes))


def test_separate_fact_is_not_lost():
    assert reached()
    assert reached('嬉しい。最後の一音も出た！', '初めて「春の曲」を通すことができた。')


@pytest.mark.parametrize('changes', [
    dict(memo='うれしい。'), dict(memo='「光った。うれしい。」と聞いた。'),
    dict(memo='光ったので、私はうれしい。'), dict(memo='今日はできるかな。うれしい。'),
    dict(action='「初めてできた」と言われた。'), dict(action='初めてできたらいいな。'),
    dict(action='初めてではなかった。'), dict(emotions=['喜び', '平穏']), dict(is_secret=True),
    dict(emotion_details=[]), dict(emotion_details=[dict(type='喜び', strength='unknown')]),
])
def test_separate_fact_requires_a_supported_reading(changes):
    assert not reached(**changes)


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
def test_preserve_the_result_without_selecting_on_intensity(level):
    assert reached('ランプが点いている。嬉しい。', emotion_details=[dict(type='喜び', strength=level)])
