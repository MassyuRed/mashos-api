"""A quoted action alone cannot override the other field in the same entry."""
import pytest

from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map


@pytest.fixture
def contrast(request_map):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    first, second = [visible.return_value[n['record_refs'][0]] for n in saved.return_value['nodes']]

    def compare(position, memo, *, answer=False):
        if position == 'current':
            original['memo'] = memo
            visible.return_value[original['id']]['memo'] = memo
        else:
            (first if position == 'accepted' else second)['memo'] = memo
        return receive(answers=[_ACCEPT] if answer else [])

    return compare


@pytest.mark.parametrize('answer', [False, True])
@pytest.mark.parametrize('position,memo', [
    ('accepted', '引き受けたのは私ではなく兄です。'),
    ('accepted', '倉庫の鍵が理由だったわけではない。'),
    ('accepted', '時間があったので、私は機材の貸し出しを引き受けた。'),
    ('declined', '実際に断ったのは私ではなく姉です。'),
    ('declined', '予定があったので、私は機材の貸し出しを断った。'),
    ('declined', '私は機材の貸し出しを引き受けました。'),
    ('current', '私は機材の貸し出しを断った。'),
    ('current', '私は機材の貸し出しを引き受けていない。'),
    ('current', '早く終わるので、私は機材の貸し出しを引き受けた。'),
])
def test_qualified_or_conflicting_record_cannot_supply_a_deciding_reason(contrast, position, memo, answer):
    assert contrast(position, memo, answer=answer) is None


@pytest.mark.parametrize('position,memo', [
    ('accepted', '倉庫の鍵を持っていたので、私は機材の貸し出しを引き受けました。'),
    ('declined', '私は機材の貸し出しを断った。'),
    ('accepted', '時間がなかったので、私は機材の運搬を断った。'),
    ('current', '私は機材の運搬を断った。'),
    ('current', '少しほっとした。'),
])
def test_compatible_or_separate_remark_keeps_the_contrast(contrast, position, memo):
    line = contrast(position, memo)['text']
    assert '倉庫の鍵を持っていなかった' in line and '倉庫の鍵を持っていたこと' in line
    assert '運搬' not in line
