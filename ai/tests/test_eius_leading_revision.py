"""A rejected reading is not an earlier autobiographical explanation."""
import pytest

from emlis_choice_reason import quoted_reply_revision
from test_eius_reason_withdrawals import select


RECORD = dict(memo='受付を引き受けた。', category=['仕事'])
BEFORE = '「時間が余っていたから引き受けた」は違います。'
AFTER = '藤井さんと二人で話したかったからです。'


@pytest.mark.parametrize('source,note,answer,reason,literal', [
    ('受付を引き受けた。', BEFORE + AFTER, '受付を引き受けた', '藤井さんと二人で話したかった', AFTER),
    ('日曜の当番を断った。', '「朝が早いのが嫌だった」んじゃない。仕事が立て込んでいたから断った。',
     '日曜の当番を断った', '仕事が立て込んでいた', '仕事が立て込んでいたから断った。'),
    ('私は臨時の配達を断りました。', 'さっきの「運転に自信がなかったから」は訂正します。これ以上仕事を増やしたくなかったんです。',
     '臨時の配達を断った', 'これ以上仕事を増やしたくなかった', 'これ以上仕事を増やしたくなかったんです。'),
    ('読み聞かせの係を引き受けた。', '「子どもが好きだから」と書いたけど、あれは違う。私が引き受けたのは司書さんと話したかったから。',
     '読み聞かせの係を引き受けた', '司書さんと話したかった', '私が引き受けたのは司書さんと話したかったから。'),
    ('梱包を引き受けました。', '「時間があった」は違います。実際は、今週は仕事が少なかったからです。',
     '梱包を引き受けた', '今週は仕事が少なかった', '今週は仕事が少なかったからです。'),
])
@pytest.mark.parametrize('field', ['memo', 'memo_action'])
def test_only_the_literal_amendment_follows_an_identical_decision(source, note, answer, reason, literal, field):
    row = {field: source, 'category': ['生活']}
    assert quoted_reply_revision(row, note) == (answer, reason, literal)
    assert select(note, record=row) == [literal]
    assert select(note, record=row, current=dict(row, category=['仕事'])) == []
    assert select(note + '今の訂正を取り消します。', record=row) == []
    assert select(note + 'でも本当は違いました。', record=row) == []


@pytest.mark.parametrize('record', [
    dict(memo='兄が受付を引き受けた。'), dict(memo='航平は受付を引き受けた。'), dict(memo='友人の代わりに受付を引き受けた。'),
    dict(memo='受付を引き受けたそうだ。'), dict(memo='「受付を引き受けた」と答えた。'), dict(memo='受付を引き受けたつもり。'),
    dict(memo='受付を引き受けた。案内を断った。'), dict(memo='受付を引き受けた。', memo_action='兄のこと。'),
    dict(memo='受付を引き受けた。', memo_action='受付を断った。'), dict(memo='受付を断った。'),
    dict(memo='受付を引き受けた。', memo_action='後で断った。'), dict(memo='代理で受付を引き受けた。'),
    dict(memo='受付を引き受けた。', memo_action='受付を引き受けた。'),
])
def test_ambiguous_owner_and_opposite_replies_do_not_revive_the_rejected_quote(record):
    assert select(BEFORE + AFTER, record=record) == []
    assert select(BEFORE + AFTER, record=RECORD, current=record) == []


@pytest.mark.parametrize('note', [
    BEFORE, BEFORE + 'たぶん。', BEFORE + '前の担当者と昨日話しました。', BEFORE + '担当者が藤井さんと話したかったからです。',
    BEFORE + '前の担当者は藤井さんと話したかったからです。', BEFORE + '妹の仕事が少なかったからです。',
    BEFORE + '職場の人たちの予定が少なかったからです。', BEFORE + '私が断ったのは会長と話したかったから。',
    BEFORE + '会長と話したかったから断った。', BEFORE + '会長と話したかったらしいからです。',
    BEFORE + '会長と話したかったからだそうです。', BEFORE + '私なら会長と話したかったからです。',
    BEFORE + 'ほかの理由も、自分の担当だったからです。', BEFORE + '時間が余っていたからです。',
    BEFORE + '今週は仕事が少なかったからです。実は別の話です。', BEFORE + '姉にそう伝えたかったからです。',
    '「時間が余っていたから断った」は違います。' + AFTER, '「先輩に会いたかった」は違う。兄のことだ。',
    '「時間があった」は違います。', '「時間があった」は違います。新人が会長と話したかったそうです。',
    '「時間があった」は違います。別の件で前の担当者と話したかったからです。',
    '「姉が会長と話したかった」は違います。' + AFTER,
])
def test_do_not_borrow_a_report_or_withdrawn_explanation(note):
    assert select(note, record=RECORD) == []


@pytest.mark.parametrize('current', [
    '夜間の受付を引き受けた。', '受付を断った。', '受付を断らなかった。', '受付を引き受けなかった。',
    '先輩に受付を頼まれた。受付を引き受けた。', '今日は仕事がなかったので受付を引き受けた。'
])
def test_a_shared_word_cannot_carry_a_nameless_correction(current):
    assert select(BEFORE + AFTER, record=RECORD, current=dict(RECORD, memo=current)) == []


def test_temporal_topic_and_possessive_agree_for_workload_conflicts():
    row = dict(memo='今週の仕事が多かったので、私は受付を断った。', category=['仕事'])
    note = '受付を断ったのは、時間がなかったからです。「時間がなかった」は違います。正しくは、今週は仕事が少なかったからです。'
    assert select(note, record=row) == []
    assert select(note.replace('今週は', '先週は'), record=row) == ['先週は仕事が少なかったからです。']


@pytest.mark.parametrize('source,note,literal', [
    ('写真係を引き受けた。', '「暇だったから」は違います。みんなの晴れ姿を残したかったからです。',
     'みんなの晴れ姿を残したかったからです。'),
    ('余興を断った。', '「人前に出るのが嫌だったから」ではありません。母のそばにいたかったからです。',
     '母のそばにいたかったからです。'),
    ('司会を断った。', '「忙しかったから」じゃなくて、今週は仕事が多かったからです。',
     '今週は仕事が多かったからです。'),
    ('会計係を引き受けた。', '「時間があった」ではなく、前の会長と直接話したかったからです。',
     '前の会長と直接話したかったからです。'),
])
def test_contrast_excludes_the_denied_cause_and_preserves_the_companion(source, note, literal):
    row = dict(RECORD, memo=source)
    assert select(note, record=row) == [literal]
    assert quoted_reply_revision(row, note)[2] == literal
    assert select(note + '訂正を撤回します。', record=row) == []


@pytest.mark.parametrize('why', [
    '母の仕事が多かった', '前の会長が話したかった', '姉の代わりに話したかった',
    '昨日の冗談を繰り返したかった', '今月は部下の打ち合わせが多かった',
    '誰かが隣にいたかった', '父が母のそばにいたかった',
])
def test_do_not_read_others_wants_or_workload_as_the_writers(why):
    text = f'「暇だったから」ではなく、{why}からです。'
    assert not quoted_reply_revision(RECORD, text)
    assert select(text, record=RECORD) == []
