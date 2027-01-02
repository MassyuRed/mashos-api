"""Synthetic passages. Keep a recorded action separate from a verbal commitment."""
import pytest
from test_analysis_request_passages import HOURS, _prepare, reader
from test_analysis_reply_boundaries import _review

_DELIVERY = ('今日は車で運べる。時間に余裕がある。', '兄に頼まれた米を一袋、うちの分と一緒に買って、帰りに届けた。')
_STORE = ('あと十分いると、パン屋さんが閉まる。', '夜まで残ってほしいと頼まれたけど、今日は時間で上がった。')
_REQUEST = '先輩に朝の受付を頼まれた。引き受けました。'
_PERSONAL = '明日の朝なら時間がある。'


@pytest.mark.parametrize('entry,word,accepted', [
    (_DELIVERY, '届けた', None), (_STORE, '時間で上がった', None),
    (('帰るまで予定がない。', '店長に少し残れるか聞かれて、いいですよと答えた。最後に窓を閉めて帰った。'), 'いいですよと答えた', True),
    (('一人では難しい。', '受付を代わってもらえるかと声をかけられた。今日は遠慮して、隣で作業を見た。'), '遠慮して', False),
    (('予約の取り消しって、普通にできるんだっけ。', '本の予約を代わってもらえるかと声をかけられた。今日は遠慮して、横で手順を見た。'), '遠慮して', False),
    (('習ったことがない。', '資料室で登録を頼まれたけど、まだ習っていないのでと断った。'), '断った', False),
    (('昼までに帰れるかな。', '母から洗濯をお願いできるかと電話。午前中ならと引き受けた。'), '引き受けた', True),
])
def test_outcome_has_an_exact_witness_in_this_entry(entry, word, accepted):
    rows = [entry, *HOURS[1:]]
    initial = reader.reasoned_replies(_prepare(rows))[0]
    assert initial[-1] is accepted
    assert initial[1]['answer_word'] == word
    assert initial[1]['episode']['action_only'] is (accepted is None)
    assert _review(rows)[1]['mapped_count'] == 3


@pytest.mark.parametrize('reason', [
    '友達の体験談。', '姉の文面。', '妹からの報告。', '妹のこと。', '妹からのメール。', '姉の言葉をそのまま。', 'これは姉の経験。', 'これは委員長のメモ。',
    '後で取り消した。', '取り消しって伝えた。', '冗談だった。', 'その後撤回した。', 'これは他人の記録。', '参考用の例文。',
    '実際は返事を保留した。', 'まだ返事していない。', '昨日の誰かの話。', '予約の取り消しって、そういえば返事も撤回した。',
    'コーチは', '係員は', 'いとこは', '健太は', '親友は', 'リーダーは', '母のほうは'
])
def test_other_subject_in_the_thought_is_not_the_writer(reason):
    assert not reader.reasoned_replies(_prepare([(reason+_PERSONAL, _REQUEST), *HOURS[1:]]))


@pytest.mark.parametrize('line', [
    '先輩からいとこ宛に受付を頼まれた。いいよと返した。', '担当に頼まれた本を姉がうちの分と一緒に買って届けた。',
    '友達に頼まれた本を買って帰っただけ。', '姉に頼まれた本を買って届けるつもり。', '友達に頼まれた本を買って届けたそうだ。',
    '係長が受付を頼まれた。引き受けました。', '先輩に朝の受付を頼まれた。姉に代って無理と、断った。',
    '場所があるかと連絡が来た。引き受けた。', '先輩がやると連絡が来た。引き受けた。',
    '受付を頼まれた。断ったと聞いた。', '受付を頼まれた。引き受けて、あとで取り下げた。', '朝の受付を頼まれた。断った。母は引き受けた。',
    '先輩から受付を頼まれた。引き受けて、自分が断ったと伝えた。', '先輩から仕事を頼まれた。遠慮して、後でやると引き受けた。',
    '健太は店長に受付を頼まれた。引き受けました。','いとこの方は先輩に受付を頼まれた。いいよと返した。'
])
def test_reject_proposals_reports_reassignments_and_other_people(line):
    assert not reader.reasoned_replies(_prepare([(_PERSONAL, line), *HOURS[1:]]))


def test_purchase_alone_cannot_attest_delivery():
    def swap(units):
        units[0]['evidence'][0]['quote'] = 'うちの分と一緒に買って'
    assert not _review([HOURS[0], _DELIVERY, HOURS[2]], swap)
