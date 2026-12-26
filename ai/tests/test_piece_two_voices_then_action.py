"""Two speakers can share the thought field while the writer answers in the action field."""
import pytest

from cocolon_meaning_experience_engine.piece_consultation_episode import split_decision
from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import PROFILE, _make_piece, _request, prepare_piece_model_request


CASES = (
    ('資料の提出先について、同僚は「部長に渡す」と言った。先輩も「部長に渡す」と言った。', '私は課長に渡した。'),
    ('私は妹と兄に旅行について相談した。妹は「海がいい」と言った。兄も「海がいい」と言った。', '私は山を選んだ。'),
    ('私は母と姉に壁紙について相談した。母は「青がいい」と言った。「青がいい」と姉が言った。', '私は白を選んだ。'),
    ('僕は弟と姉に写真展について相談した。「夕方がいい」と弟が言った。姉は「午前がいい」と言った。', '僕は午前に決めた。'),
    ('報告書の送り先について、先輩は「課長に送る」と言った。「部長に送る」と同僚が言った。', '僕は上司に送りました。'),
    ('レポートの提出先の相談で、同級生は「先生に提出する」と言った。友人も「先生に提出する」と言った。', '私は先生に提出した。'),
    ('私は父と母に夕食について相談した。母が「魚がいい」と答えた。「麺がいい」と父が言った。', '私は魚を選んだ。'),
)
DOCUMENT, TRIP, COLOR, EXHIBITION, REPORT, SCHOOL, DINNER = CASES


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', CASES)
def test_voices_do_not_displace_the_writers_choice(tier, memo, action):
    request = _request(memo, action, tier)
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo.rsplit('。', 2)[0] + '。', memo_action_1=action))


@pytest.mark.parametrize('entry,old,new', [
    (DOCUMENT, '課長', '部長'), (REPORT, '上司', '同僚'), (SCHOOL, '先生に提出した', '先生に提出する'),
    (TRIP, '山', '海'), (COLOR, '白', '青'), (EXHIBITION, '午前', '夕方'), (DINNER, '魚', '麺'),
])
def test_never_substitute_a_proposal_or_switch_roles(entry, old, new):
    memo, action = entry
    with pytest.raises(ValueError):
        _make_piece(_request(memo, action, 'plus'),
                    dict(memo_0=memo, memo_action_1=action.replace(old, new)))


@pytest.mark.parametrize('memo,action', [
    (DOCUMENT[0], '私は課長に渡すつもりだった。'),
    (DOCUMENT[0], '先輩は課長に渡した。'),
    (DOCUMENT[0], '私は課長に渡した。訂正、渡していない。'),
    (DOCUMENT[0], '私は課長に渡したそうだ。'),
    (DOCUMENT[0].replace('先輩も', '同僚も'), DOCUMENT[1]),
    (DOCUMENT[0].replace('先輩も「部長', '先輩も「課長'), DOCUMENT[1]),
    (TRIP[0], '兄は山を選んだ。'),
    (TRIP[0].replace('妹と兄', '妹と姉'), TRIP[1]),
    (COLOR[0].replace('姉が', '母が'), COLOR[1]),
    (COLOR[0], '私は白を選んだ。選んだのは母だった。'),
    (EXHIBITION[0], '私は午後に決めた。'),
    (DINNER[0], '私は魚を選んだと聞いた。'),
])
def test_no_incomplete_or_reassigned_reading(memo, action):
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(memo, action, 'plus'), realization_profile=PROFILE)


def test_already_closed_conversation_does_not_require_an_unrelated_action():
    assert split_decision(''.join(TRIP), '手帳を閉じた。') is None
    closed = '僕は兄と姉に席順について相談した。二人の返事は「私は通路側がいい」「景色が見える方がいい」だった。僕は真ん中の席を選んだ。'
    assert split_decision(closed, '手帳を閉じた。') is None
