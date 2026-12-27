"""Compare full replies across several successive choices, including early exits."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from cocolon_meaning_experience_engine.natural_reply import _weighing_response
from test_emlis_preparation_voice import EARLIER, CASES
from test_emlis_purchase_use import PURCHASES

OTHER_CHOICES = [EARLIER[0], EARLIER[2], EARLIER[4], CASES[1], CASES[3], CASES[5]]


def _read(case, count, strength=None):
    thought, action, _, mood, level, check, feeling, replies, markers = case
    scene = q.pending_experience(thought, action)
    original = dict(emotions=[mood], emotion_details=[dict(type=mood, strength=strength or level)])
    text = _weighing_response(scene, replies[:count], original)
    assert text and all(term in text for term in (scene.subject, check, *markers[:count]))
    assert not any(term in text for term in markers[count:])
    if strength is None:
        assert feeling in text
    assert text.count('伺いました') <= 1 and '？' not in text
    return text


@pytest.mark.parametrize('count', [0, 1, 2, 3])
@pytest.mark.parametrize('group', [PURCHASES, OTHER_CHOICES])
def test_successive_entries_are_not_a_series_of_identical_receipts(group, count):
    texts = [_read(record, count) for record in group]
    assert len({t.rstrip('。').split('。')[-1] for t in texts}) >= 5
    assert sum('気持ちも' in t for t in texts) <= 2
    if group is PURCHASES:
        assert sum('今の' in t for t in texts) <= 3
    assert all('少し悲しい気持ちが少し' not in t for t in texts)
    assert sum('ことも、今の' in t for t in texts) <= 1
    assert not any('ないことも、今の' in t or '伝わってきました。伝わって' in t for t in texts)


@pytest.mark.parametrize('case', PURCHASES)
@pytest.mark.parametrize('count', [0, 1, 2, 3])
def test_degree_of_joy_does_not_become_degree_of_concern_or_a_decision(case, count):
    weak, strong = [_read(case, count, strength) for strength in ('weak', 'strong')]
    assert '少しうれしい' in weak and 'とてもうれしい' in strong
    assert weak.replace('少しうれしい', 'とてもうれしい') == strong
    assert '買いました' not in strong and '買うことにした' not in strong
