"""Keep incomplete reasons incomplete, while preserving every recorded action."""
import json

import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import (
    BACKGROUND, PIECE_FIELD_SLOTS_FORMAT, PROFILE, PieceContractError, PieceModelInputV1,
    generate_piece_candidate, prepare_piece_model_request, receive_piece_model_candidate, saved_request,
)


CALLS = '私は午前中に伯母に三回電話した。\n三回目は引き渡しの時刻を伝えたかったからだ。一回目は合鍵の本数を聞きたかったからだ。'
EMAIL = '僕は昼休みに後輩にメールを４通送った。２通目は座席の図を送りたかったからだ。'
TWO_LINES = '私は今夜、兄に電話を五度かけた。四度目は自転車の色を聞きたかったからだ。\n二度目は駐輪場の場所を知らせたかったからだ。'
FRIEND = '私は友人に製本について相談した。友人は最後まで話を聞いてくれた。\n今度は友人から朗読について相談された。私は黙って話を聞いた。\nその後、私も友人に紙の厚さについて相談した。友人は具体的な案を出してくれた。'
MOTHER = '私は母から棚の高さについて相談された。私は母の話を聞いた。その後、私は母に机の向きについて相談した。最後に母が私に照明について相談した。私は意見を言わずに話を聞いた。'
FOUR_TURNS = '僕は同僚に弁当の予約について相談した。今度は同僚から送迎について相談された。\nその後、僕は同僚に受付の人数について相談した。最後に同僚から出発時刻について相談された。僕は最後まで話を聞いた。'
REPEAT = '私は夕方に娘に電話した。駅の出口を聞きたかったからだ。\n私は夕方に娘にもう一度電話した。\n私は夕方に娘にもう一度電話した。雨具を持ってきたことを知らせたかったからだ。'
HOME = 'わたしは朝に祖父に三度電話した。二度目は私の到着予定を知らせたかったからです。'
MANUSCRIPT = '私は午前中に発表の原稿を三回読み返した。二回目は発音を確かめたかったからだ。'
MAP = '僕は昼休みに案内の地図を四度見直した。\n三度目は坂道の長さを確かめたかったからだ。一度目は裏門の位置を知りたかったからだ。'
SIGN = '私は今朝、避難所の掲示板を３回確認した。３回目は開場の時刻を確かめたかったからだ。'

@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', [
    CALLS, EMAIL, TWO_LINES, FRIEND, MOTHER, FOUR_TURNS, REPEAT, HOME, MANUSCRIPT, MAP, SIGN,
    EMAIL.replace('４通', '12通').replace('２通目', '１１通目'),
    CALLS + '二回目の理由は覚えていない。',
])
def test_keep_whole_original_without_guessing_a_missing_reason(tier, focus):
    check_blocks(tier, focus)


@pytest.mark.parametrize('text', [
    CALLS.replace('三回目', '四回目'), CALLS.replace('三回目', '1回目'),
    CALLS.replace('三回電話した', '何度か電話した'), CALLS.replace('一回目', '1通目'),
    CALLS.replace('一回目は', '一回目は兄が'), CALLS.replace('一回目は', '一回目は多分姉が'),
    EMAIL.replace('２通目', '０通目'), EMAIL.replace('４通', '４回'),
    EMAIL.replace('２通目は座席の図を送りたかったからだ', '２通目の理由は覚えていない'),
    EMAIL + '\n五通目は封筒の色を伝えたかったからだ。',
    EMAIL + '\n二通目は印刷の向きを聞きたかったからだ。',
    REPEAT.replace('娘にもう', '息子にもう', 1), REPEAT.replace('夕方に娘にもう', '朝に娘にもう'),
    MANUSCRIPT.replace('発表の原稿', '母が書いた手紙'), MAP.replace('三度目', '五度目'),
    FRIEND.replace('私も友人', '私も先輩'), FRIEND.replace('私も友人', '兄も友人'),
    FRIEND.replace('私は黙って', '友人は黙って'), FRIEND.replace('私は黙って', '私は帰りに'),
    FOUR_TURNS.replace('最後に同僚から', '最後に同僚に'),
    FOUR_TURNS.replace('最後に同僚から', '最後に姉から'),
    MOTHER.replace('母が私に', '母が祖父に'), MOTHER + '\n実際は母から相談されなかった。',
    MOTHER + '\n' + EMAIL, EMAIL + '\n' + MANUSCRIPT, '架空の場面を書いた。\n' + FOUR_TURNS,
])
def test_no_shorter_prefix_on_conflict(text):
    assert long_piece_memo_span(BACKGROUND + text + '\n' + BACKGROUND) is None


def _candidate(focus, blocks):
    request = saved_request(focus=focus, tier='plus')
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    raw = json.dumps(dict(field_blocks={f'memo_{i}': value for i, value in enumerate(blocks)}), ensure_ascii=False)
    receipt = receive_piece_model_candidate(prepared, raw_output=raw, finish_reason='stop',
        candidate_format=PIECE_FIELD_SLOTS_FORMAT, realization_profile=PROFILE)
    assert receipt.raw_output == raw
    return generate_piece_candidate(request.source, authenticated_owner_id='owner', tier=request.tier,
                                    model_candidate=PieceModelInputV1(prepared, receipt))['piece_text']


def test_accept_only_equivalent_count_spelling():
    output = EMAIL.replace('４通', ' 4 通').replace('２通目', '2 通目')
    assert _candidate(EMAIL, [output]) == EMAIL
    for edited in [output.replace(' 4 ', ' 5 '), output.replace('2 通目', '3 通目'),
                   output.replace('2 通目', '2 回目'), output.replace('座席', '受付'),
                   output.replace('後輩', '先輩'), output.replace('2 通目', ''), output[:-2]]:
        with pytest.raises(PieceContractError):
            _candidate(EMAIL, [edited])


def test_unpack_only_a_verbatim_pair_of_paragraphs():
    a, b = TWO_LINES.splitlines()
    for separator in [':', ': ']:
        assert _candidate(TWO_LINES, [a + b, separator]) == a + '\n\n' + b
    for merged, rest in [(a, ':'), (a + b[:-1], ':'), (b + a, ':'), (a + b, '追記'),
                         (a + b.replace('二度目', '三度目'), ':')]:
        with pytest.raises(PieceContractError):
            _candidate(TWO_LINES, [merged, rest])


def test_an_unrelated_check_does_not_change_an_existing_exchange():
    diary = BACKGROUND + FRIEND
    span = long_piece_memo_span(diary, action='家を出る前に戸締まりを確認した。')
    assert diary[slice(*span)] == FRIEND
