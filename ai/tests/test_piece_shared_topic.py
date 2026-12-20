"""A complete episode must remain the author's sentence sequence."""
import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import (
    BACKGROUND, PROFILE, PieceContractError, WRITTEN_CHOICE, build_piece_model_messages, json,
    prepare_piece_model_request, saved_request,
)
from test_piece_multiple_interactions import _candidate


ESTIMATE = '私は姉から引っ越しの見積もりについて相談された。私は姉の話を最後まで聞いた。\n次に、弟からも引っ越しの見積もりについて相談された。私は弟に意見を伝えた。'
PRACTICE = '僕は先輩に練習場所について相談した。先輩は具体的な案を出してくれた。\nその後、同僚にも練習場所について相談した。同僚は最後まで話を聞いてくれた。'
TRANSPORT = '母が私に祖父の送迎について相談した。私は黙って話を聞いた。\n続いて、父が私に祖父の送迎について相談した。私は父に提案をした。'
ORDER = '兄から展示の順番について相談された。私は兄の話を聞いた。次に妹からも展示の順番について相談された。私は妹の話を聞いた。'
CAPTIONS = '私は友人から公演の字幕について相談された。意見を言わずに話を聞いた。\nそのあと、同期からも同じ件で相談された。私は字幕の案を出した。'
SCHEDULE = '私は上司に研修の日取りについて相談した。次に、同僚にも研修の日取りについて相談した。\n最後に、後輩にも同じ件で相談した。'
FENCE = '私は叔父に畑の柵について相談した。次に叔父から収穫祭の準備について相談された。\n畑の柵の話に戻って、また相談した。'
COVER = '僕は友人から会報の表紙について相談された。今度は僕が友人に印刷所について相談した。\n会報の表紙の話に戻ると、また相談された。黙って話を聞いた。'
CALL = '私は夕方に伯父に電話した。修理の代金を聞きたかったからだ。\n途中で玄関のベルが鳴った。\nその後、また伯父に電話した。支払日を確かめたかったからだ。'
MAIL = '僕は朝に同僚にメールを送った。鍵の番号を伝えたかったからだ。\nその後、別の書類を片付けた。\nまた同僚にメールを送った。開館の時刻も伝えたかったからだ。'
RULES = '私は夜に公募の要項を読み返した。応募の条件を確認したかったからだ。\n夕食の皿を洗った。\nまた公募の要項を読み返した。締め切りを確かめたかったからだ。'
LOST = '私は朝に妹に電話した。忘れ物の中身を聞きたかったからだ。\n妹との電話を切って洗濯物を干した。\nまた電話した。受け渡す場所を伝えたかったからだ。'
ROD = '私は昼に父に三度電話した。\n別件で姉にメールを送った。\n父への電話の話に戻ると、電話したのは、釣り竿の長さを知りたかったからだ。'
SCALE = '僕は夕方に先輩にメールを四通送った。別の用件で後輩に電話した。\n先輩へのメールの話に戻ると、地図の縮尺を確認したかった。'
TITLE = '私は同級生から広報誌の題名の相談を受けた。私はじっくり話を聞いた。\n次は先輩からも同じ相談を受けた。私は先輩に考えを伝えた。'
TRIP = '私は姉と妹から旅行の行き先について相談された。\n私は姉の話を聞いた。私は妹に案を出した。'
POSTER = '僕は部長と同僚にポスターの色について相談した。\n同僚は具体的な案を出してくれた。部長は最後まで話を聞いてくれた。'
FEE = '私は先輩と後輩から出品料の相談を受けた。私は先輩には意見を伝えた。\n私は後輩の話を黙って聞いた。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', [
    ESTIMATE, PRACTICE, TRANSPORT, ORDER, CAPTIONS, SCHEDULE, FENCE.replace("柵", "境界"), COVER,
    CALL, MAIL, RULES, LOST, ROD, SCALE, TITLE, TRIP, POSTER, FEE,
    ESTIMATE.replace('次に、', ''), PRACTICE.replace('練習場所について', '練習場所の件で', 1),
    COVER.replace('また相談された', '友人からまた相談された'),
    FENCE.replace('また相談した', '私が叔父にもう一度相談した').replace('柵', '道'),
    RULES.replace('また公募の要項を', 'もう一度'), MAIL.replace('また同僚に', '同僚にもう一通'),
])
def test_full_source_and_unmodified_blocks(tier, focus):
    check_blocks(tier, focus)


@pytest.mark.parametrize('focus', [
    ESTIMATE.replace('弟に意見', '姉に意見'), ESTIMATE.replace('弟から', '姉から'),
    ESTIMATE.replace('弟から', '弟に'), ESTIMATE.replace('見積もり', '日程', 1),
    ESTIMATE.replace('弟から', '弟が母に'), ESTIMATE.replace('次に、', '次に、僕は'),
    PRACTICE.replace('同僚は最後', '先輩は最後'), PRACTICE.replace('同僚に', '同僚から'),
    TRANSPORT.replace('父が私に', '父が兄に'), ORDER.replace('私は兄', '友人は兄'),
    CAPTIONS.replace('同じ件で', 'その件で'), SCHEDULE.replace('研修の日取り', 'バス', 1),
    FENCE.replace('叔父に畑の柵', '叔父に裏道'), FENCE.replace('また相談した', 'また相談された'),
    COVER.replace('また相談された', '上司から相談された'), COVER.replace('また相談された', '僕から相談された'),
    FENCE.replace('畑の柵の話', 'その話'), COVER.replace('表紙の話', '用紙の話'),
    ESTIMATE + '\n引っ越しの見積もりの話に戻ると、また相談された。',
    CALL.replace('また伯父に', 'また叔父に'), CALL.replace('また伯父に', '一度目も伯父に'),
    CALL.replace('また伯父に', '伯父にもう一通'), CALL.replace('また伯父に電話した', '妹がまた電話した'),
    MAIL.replace('別の書類を片付けた', '友人が資料を片付けた'), RULES.replace('また公募', 'また試験'),
    LOST.replace('妹との', '姉との'), LOST.replace('洗濯物を干した', '姉に電話した'),
    ROD.replace('父への電話', '兄への電話'), ROD.replace('電話したのは', '二度目に電話したのは'),
    SCALE.replace('先輩へのメール', '先輩への電話'), SCALE.replace('地図', '後輩は地図'),
    SCALE.replace('地図', '五通目に地図'), ROD.replace('姉にメールを送った', '父に電話した'),
    TRIP.replace('妹に案', '姉に案'), POSTER.replace('同僚は', '部長は'),
    FEE.replace('後輩の話', '友人の話'), FEE.replace('と後輩', 'と先輩'),
    TITLE.replace('私は先輩に考え', '僕は先輩に考え'),
    '架空の会話を書いた。\n' + ORDER, POSTER + '\n話を聞いたのは別の人だった。',
    ORDER + '\n実際には相談されなかった。', ESTIMATE + '\n' + RULES,
])
def test_never_silently_keep_only_a_prefix(focus):
    assert long_piece_memo_span(BACKGROUND + focus + '\n' + BACKGROUND) is None


@pytest.mark.parametrize('original,changed', [
    (ESTIMATE, ESTIMATE.replace('姉の話', '弟の話')),
    (FENCE, FENCE.replace('また', '三度目も叔父に')),
    (COVER, COVER.replace('また相談された', 'また相談した')),
    (CALL, CALL.replace('また', '三度目に')),
    (ROD, ROD.replace('電話したのは', '二度目に電話したのは')),
    (TRIP, TRIP.replace('姉の話', '妹の話')),
])
def test_model_cannot_fill_in_subject_count_or_speaker(original, changed):
    with pytest.raises(PieceContractError):
        _candidate(original, changed.splitlines())


def test_original_highlight_wins_and_disavowals_stay_in_scope():
    original = BACKGROUND + WRITTEN_CHOICE + '\n' + ESTIMATE
    assert original[slice(*long_piece_memo_span(original))] == WRITTEN_CHOICE
    assert long_piece_memo_span(BACKGROUND + FEE, action='相談を受けたのは私ではない。') is None

@pytest.mark.parametrize('char', ['柵', '岬', '栞'])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_repeated_kanji_in_a_return_to_the_same_topic(tier, char):
    focus = FENCE.replace('柵', char)
    req = saved_request(focus=focus, tier=tier)
    prep = prepare_piece_model_request(req, realization_profile=PROFILE)
    _, prompt = build_piece_model_messages(prep, include_authoring_constraints=True, source_request=req)
    slots = json.loads(prompt['content'])['control']['field_slots']
    marker = f'【U{ord(char):04X}】'
    sent = [v['literal'] for v in slots.values()]
    assert sent == focus.replace(char, marker).splitlines()
    assert _candidate(focus, sent) == '\n\n'.join(focus.splitlines())
    for altered in ['畑', '【U4E00】', '', '【U123】']:
        with pytest.raises(PieceContractError):
            _candidate(focus, [sent[0], sent[1].replace(marker, altered)])


@pytest.mark.parametrize('form', ['同じ用件で', '同じ話題について', '同じ件について', '同じ内容で'])
def test_same_topic_has_a_single_precedent(form):
    check_blocks('plus', CAPTIONS.replace('同じ件で', form))
    assert long_piece_memo_span(BACKGROUND + SCHEDULE.replace('日取り', '予算', 1).replace('同じ件で', form)) is None


def test_topic_reference_on_a_noun_needs_the_initial_consultation():
    check_blocks('premium', TITLE.replace('同じ相談', '同じ用件の相談'))
    assert long_piece_memo_span(BACKGROUND + TITLE.replace('広報誌の題名', '同じ用件')) is None
