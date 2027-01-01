"""A neighbouring sentence must not hide a different decision in a map comparison."""
import pytest

from test_emlis_premium_choice_proof import contrast as contrast
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map


@pytest.mark.parametrize('answer', [False, True])
@pytest.mark.parametrize('position,memo', [
    ('current', '少し迷った。通院があったので、私は機材の貸し出しを断った。'),
    ('current', '午後が空いていたので、私は機材の貸し出しを引き受けました。少し不安です。'),
    ('accepted', '急な話だった。通院があったので、私は機材の貸し出しを断った'),
    ('declined', '朝に連絡があった。午後が空いていたので、私は機材の貸し出しを引き受けた。少し迷った。'),
])
def test_conflicting_choice_still_counts_inside_longer_entry(contrast, position, memo, answer):
    assert contrast(position, memo, answer=answer) is None


@pytest.mark.parametrize('memo', [
    '少し迷った。通院があったので、私は機材の運搬を断った。',
    '少し迷った。通院があったので、兄は機材の貸し出しを断った。',
    '少し迷った。通院があったので、私は機材の貸し出しを断りたかった。',
    '少し迷った。倉庫の鍵を持っていたので、私は機材の貸し出しを引き受けました。',
])
def test_only_a_completed_choice_by_the_same_person_on_the_same_request_matters(contrast, memo):
    assert contrast('accepted', memo)['text'] == contrast('accepted', '')['text']


def test_an_embedded_sentence_alone_cannot_authorize_a_new_comparison(request_map):
    receive, original, add_pair, _, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    original.update(memo='少し迷った。' + _ACCEPT, memo_action='')
    visible.return_value[original['id']].update(original)
    assert receive(answers=[_ACCEPT]) is None
