"""A long diary can preserve two calls or both sides of a conversation."""
import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import BACKGROUND, WRITTEN_CHOICE


CALLS = ('私は今朝、父に二度電話した。\n'
         '一度目は鍵の置き場所を確かめたかったからだ。二度目は玄関に入れたことを伝えたかったからだ。')
MAIL = ('私は昼休みに先輩にメールを二通送った。二通目は下見の写真を届けたかったからだ。'
        '一通目は見学の日程を確かめたかったからだ。')
REPEAT = ('僕は夕方に妹に電話した。待ち合わせの目印を伝えたかったからだ。\n'
          '僕は夕方に妹にもう一度電話した。帰りの電車の時刻も知らせたかったからだ。')
CHANGE = ('私は友人に住む場所について相談した。友人は最後まで話を聞いてくれた。\n'
          '今度は友人から働き方について相談された。私は意見を言わずに話を聞いた。')
REVERSE = ('私は兄から職場の異動について相談された。私はまず兄の話を聞いた。\n'
           'その後、私も兄に進学について相談した。兄は私の話を聞いてくれた。')
ADVICE = ('私は同僚に講座の選び方について相談した。同僚は具体的な案を出してくれた。'
          'その後、同僚から勤務時間について相談された。私は同僚の話を聞いた。')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', [
    CALLS.replace('二度電話', '三度電話'),  # third purpose deliberately unwritten
    CALLS, MAIL, REPEAT, CHANGE, REVERSE, ADVICE, REPEAT.replace('もう一度', ''),
    CHANGE.replace('された。私', 'された。\n私'),
    CHANGE.replace('友人から', '友人が私に').replace('相談された', '相談した'),
    CHANGE.replace('友人から', '友人からも'),
    REVERSE.replace('私は兄から', '兄が私に').replace('相談された', '相談した'),
    CALLS.replace('二度電話した', '電話を二度かけた'),
    CALLS.replace('二度', '２回').replace('一度', '１回'),
])
def test_both_events_reach_the_piece_in_original_order(tier, focus):
    check_blocks(tier, focus)


@pytest.mark.parametrize('ambiguous', [
    CALLS.replace('二度目', '一度目'), CALLS.replace('二度電話', '一度電話'),
    CALLS.replace('二度目', '二通目'), CALLS.replace('一度目は', '一度目は母が'),
    MAIL.replace('二通送った', '二度送った'),
    MAIL.replace('通目', '回目'),
    CHANGE.replace('友人から', '友人が妹に').replace('相談された', '相談した'),
    CHANGE.replace('友人から', '友人が僕に').replace('相談された', '相談した'),
    MAIL.replace('一通目', '一度目'), MAIL.replace('一通目', '二通目'),
    REPEAT.replace('夕方に妹にもう', '午前に妹にもう'), REPEAT.replace('妹にもう', '弟にもう'),
    REPEAT.replace('もう一度電話した', 'もう一度メールを送った'),
    CHANGE.replace('友人から', '先輩から'), CHANGE.replace('友人から', '友人に'),
    CHANGE.replace('今度は', '今度は妹が'), CHANGE.replace('友人は最後', '私は最後'),
    CHANGE.replace('今度は', ''), REVERSE.replace('進学', 'そのこと'),
    ADVICE.replace('その後、同僚から勤務時間について相談された。', 'その後、授業が始まった。'),
    CHANGE + '\n' + CALLS, '友人の手記を転記した。\n' + CHANGE,
    '仮にこうなったと想像した。\n' + REPEAT, MAIL + '\n訂正。順番は逆でした。',
    '「' + CHANGE + '」', REVERSE + '\nその後の返事は書いていない。',
])
def test_no_partial_or_invented_exchange(ambiguous):
    assert long_piece_memo_span(BACKGROUND + ambiguous + '\n' + BACKGROUND) is None


@pytest.mark.parametrize('action', ['父には電話していない。', '兄から相談されたのは私ではない。', '実際は一度だけだ。'])
def test_action_cannot_contradict_the_selected_account(action):
    assert long_piece_memo_span(BACKGROUND + CALLS, action=action) is None


def test_explicit_focus_keeps_precedence():
    text = BACKGROUND + WRITTEN_CHOICE + '\n' + CALLS
    assert text[slice(*long_piece_memo_span(text))] == WRITTEN_CHOICE
