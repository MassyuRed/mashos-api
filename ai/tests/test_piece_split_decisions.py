"""A correction, speaker or outcome in another input field must travel with its context."""
import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import PROFILE, _make_piece, _request, prepare_piece_model_request


CASES = (
    ('私は集合場所を東口にした。時間を六時にした。訂正、東口を西口にした。', '訂正、六時を七時にした。再訂正、西口を東口にした。'),
    ('僕は遠足の集合場所を正門に決めた。集合時刻を八時にした。訂正、正門を裏門にした。', '訂正、八時を九時にした。再訂正、裏門を正門にした。'),
    ('私は音楽会の会場を講堂に決めた。曜日を水曜に決めた。', '会場を体育館に決め直した。曜日を木曜に決め直した。会場を講堂に決め直した。'),
    ('わたしは夕食会の料理を和食にした。曜日を土曜にした。時間を六時にした。', '訂正、和食を洋食にした。訂正、六時を七時にした。再訂正、洋食を和食にした。'),
    ('私は妹と兄に旅行について相談した。妹は「海がいい」と言った。', '兄も「海がいい」と言った。私は山を選んだ。'),
    ('私は母と姉に壁紙について相談した。母は「青がいい」と言った。', '「青がいい」と姉が言った。私は白を選んだ。'),
    ('僕は弟と姉に写真展について相談した。「夕方がいい」と弟が言った。', '姉は「午前がいい」と言った。僕は午前に決めた。'),
)
GATE, TRIP, CONCERT, MEAL, SEA, COLOR, EXHIBITION = CASES


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', CASES)
def test_both_fields_and_every_update_are_required(tier, memo, action):
    request = _request(memo, action, tier)
    fields = dict(memo_0=memo, memo_action_1=action)
    assert _make_piece(request, fields) == memo + '\n\n' + action
    for bad in (dict(memo_0=memo), dict(fields, memo_action_1=action.partition('。')[2]),
                dict(fields, memo_action_1=action.partition('。')[0] + '。')):
        with pytest.raises(ValueError):
            _make_piece(request, bad)


@pytest.mark.parametrize('entry,old,new', [
    (GATE, '七時', '八時'), (TRIP, '裏門を正門', '正門を裏門'),
    (CONCERT, '木曜', '火曜'), (MEAL, '洋食を和食', '和食を洋食'),
    (SEA, '兄も', '母も'), (COLOR, '姉が', '母が'), (EXHIBITION, '午前', '夕方'),
])
def test_never_reassign_a_speaker_or_rewrite_a_change(entry, old, new):
    memo, action = entry
    changed = action.replace(old, new)
    assert changed != action
    with pytest.raises(ValueError):
        _make_piece(_request(memo, action, 'plus'), dict(memo_0=memo, memo_action_1=changed))


@pytest.mark.parametrize('memo,action', [
    (GATE[0], GATE[1].replace('西口を東口', '東口を南口')),
    (GATE[0], GATE[1].replace('六時を七時', '五時を七時')),
    (TRIP[0], TRIP[1].replace('八時を九時', '妹は集合時刻を九時')),
    (CONCERT[0], CONCERT[1].replace('曜日を', '演奏会の曜日を')),
    (CONCERT[0], CONCERT[1].replace('曜日を', '僕は曜日を')),
    (MEAL[0], MEAL[1].replace('六時を', '再訂正、六時を')),
    (MEAL[0], '再' + MEAL[1]),
    (MEAL[0], MEAL[1] + '取り消した。'),
    (SEA[0], SEA[1].replace('兄も', '妹も')),
    (SEA[0], SEA[1].replace('兄も', '母も')),
    (SEA[0], SEA[1].replace('海がいい', '川がいい')),
    (COLOR[0], COLOR[1].replace('姉が', '母が')),
    (COLOR[0], COLOR[1].replace('私は', '兄は')),
    (EXHIBITION[0], EXHIBITION[1].replace('僕は', '私は')),
    (EXHIBITION[0], EXHIBITION[1] + '実は母が決めた。'),
])
def test_unresolved_action_cannot_leave_just_the_earlier_account(memo, action):
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(memo, action, 'plus'), realization_profile=PROFILE)
