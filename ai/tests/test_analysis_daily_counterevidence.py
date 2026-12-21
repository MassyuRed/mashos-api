"""A third recorded decision can disprove a two-scene reason contrast."""
import pytest

from test_analysis_ordinary_structures import _recorded_pairs

FIRST = '予算に余裕があったので、私は扇風機を買った。'
SECOND = '予算に余裕がなかったので、私は扇風機を買わなかった。'


def _compare(extra):
    return _recorded_pairs(((FIRST, ''), (SECOND, ''), (extra, '')), 'daily_reasons')


@pytest.mark.parametrize('extra', [
    '私は、予算に余裕があったので、扇風機を買わなかった。',
    '予算に余裕がありましたので、私は扇風機を買いませんでした。',
    '予算に余裕がなかったので、私は扇風機を買った。',
])
def test_a_second_outcome_under_the_same_condition_blocks_the_simple_comparison(extra):
    assert not _compare(extra)


@pytest.mark.parametrize('extra', [
    '予算に余裕があったので、私は電球を買わなかった。',
    '予算に余裕があったので、弟は扇風機を買わなかった。',
    '予算に余裕があったので、私は扇風機を買いました。',
    '予算に余裕があったので、私は扇風機を買わないかもしれない。',
    '予算に余裕があったので、私は扇風機を買いたかった。',
])
def test_different_objects_people_and_unfinished_decisions_do_not_remove_a_pair(extra):
    entries = _compare(extra)
    assert entries and entries[0]['visible']['title'] == '扇風機を買うかどうか'
