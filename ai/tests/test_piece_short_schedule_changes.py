"""A short two-field correction must keep both the initial decision and its update."""
import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import PROFILE, _make_piece, _request, prepare_piece_model_request


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('私は集合場所を東口にした。時間を六時にした。', '訂正、六時を七時にした。'),
    ('僕は旅行の出発時刻を九時に決めた。', '集合場所を南口にした。訂正、南口を北口にした。'),
    ('私は演奏会の曜日を日曜に決めた。会場を体育館にした。', '会場を講堂に決め直した。'),
    ('私は遠足の集合場所を校門にした。', '出発時間を八時にした。訂正、八時を八時半にした。'),
    ('僕は発表会の会場を小ホールに決めた。曜日を土曜にした。', '訂正、小ホールを大ホールにした。'),
    ('私は集合場所を東口にした。', '訂正、東口を西口にした。'),
    ('私は遠足の出発時間を七時にした。', '出発時間を八時に決め直した。'),
    ('私は花見の集合場所を正門に決めた。時間を十時にした。', '時間を訂正、十一時にした。'),
    ('私は練習の会場を体育館にした。曜日を土曜にした。', '曜日を日曜に決め直した。'),
    ('わたしは読書会の時間を午前に決めた。場所を図書館にした。', '訂正、午前を午後にした。'),
    ('わたしは夕食会の飲み物を紅茶に決めた。料理を和食にした。', '訂正、紅茶を緑茶にした。'),
    ('私は同窓会の会場を洋食店に決めた。', '曜日を日曜にした。訂正、洋食店を和食店にした。'),
    ('僕は昼食会の会場を食堂に決めた。飲み物をお茶にした。', '訂正、お茶を水にした。'),
    ('僕は食事会の料理を洋食にした。', '訂正、洋食を中華料理にした。'),
])
def test_keep_each_written_stage_of_one_correction(memo, action, tier):
    request = _request(memo, action, tier)
    fields = dict(memo_0=memo, memo_action_1=action)
    assert _make_piece(request, fields) == memo + '\n\n' + action
    for incomplete in (dict(memo_0=memo), dict(memo_0=action), dict(fields, memo_action_1=memo)):
        with pytest.raises(ValueError):
            _make_piece(request, incomplete)


@pytest.mark.parametrize('memo,action', [
    ('私は集合場所を東口にした。', '訂正、南口を西口にした。'),
    ('私は集合場所を東口にした。', '訂正、東口を東口にした。'),
    ('私は集合場所を東口にした。', '訂正、東口を七時にした。'),
    ('私は集合場所を東口にした。', '再訂正、東口を西口にした。'),
    ('私は集合場所を東口にした。', '訂正、東口を西口にした。訂正を取り消した。'),
    ('僕は会議の時間を七時にした。', '私は時間を八時に決め直した。'),
    ('私は会議の時間を七時にした。', '練習の時間を八時に決め直した。'),
    ('私は会議の時間を七時にした。', '集合時間を八時に決め直した。'),
    ('私は会議の時間を七時にした。', '時間を八時に決め直したそうだ。'),
    ('私は会議の時間を七時にした。', '訂正、時間を日曜にした。'),
    ('私は会議の曜日を月曜にした。', '曜日を七時に決め直した。'),
    ('私は会議の場所を公園にした。', '場所を訂正、火曜にした。'),
    ('私は通院の集合場所を東口にした。', '訂正、東口を西口にした。'),
    ('私は集合場所を東口にした。', '集合場所を訂正、頭が痛いので、西口にした。'),
    ('私は集合場所を東口にした。', '集合場所を訂正、通院の予定があるので、西口にした。'),
    ('私は集合場所を東口にした。', '集合場所を山本さんの家に決め直した。'),
    ('私は集合場所を東口にした。', '訂正、東口を秘密の住所にした。'),
    ('私は集合場所を東口にした。', '訂正、東口を病室にした。'),
    ('私は集合場所を通院先にした。', '訂正、通院先を西口にした。'),
    ('私は集合場所を東口にした。', '薬を飲んだ。集合場所を西口に決め直した。'),
    ('私は夕食会の飲み物を紅茶にした。', '訂正、紅茶を和食にした。'),
    ('私は食事会の料理を和食にした。', '訂正、和食を食堂にした。'),
    ('私は夕食会の飲み物を紅茶にした。', '訂正、緑茶を水にした。'),
    ('私は同窓会の会場を食堂にした。', '訂正、食堂を病院のレストランにした。'),
    ('私は朝食会の飲み物をお茶にした。', '訂正、お茶を薬にした。'),
    ('私は昼食会の料理を和食にした。', '料理を訂正、食物アレルギーがあるので、洋食にした。'),
    ('私は同窓会の会場を食堂にした。', '会場を友達の喫茶店に決め直した。'),
    ('私は昼食会の会場を食堂にした。', '会場を山本さんの店に決め直した。'),
])
def test_do_not_guess_change_other_decisions_or_pass_private_values(memo, action):
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(memo, action, 'plus'), realization_profile=PROFILE)
