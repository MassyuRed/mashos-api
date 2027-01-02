"""Inspect only native, unmodified plan replies to complete, attributed requests."""
import hashlib
import json

import pytest

from test_analysis_request_passages import HOURS, _prepare, _selected, reader, read_original_history


def _review(records, rewrite=None):
    parent = _prepare(records)
    picked = _selected(parent)
    if rewrite:
        plan = json.loads(picked['raw'])
        rewrite(plan['nodes'][1]['units'])
        picked['raw'] = json.dumps(plan, ensure_ascii=False)
        picked['raw_sha256'] = hashlib.sha256(picked['raw'].encode()).hexdigest()
    return read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=picked)


def _split(units):
    point = units[0]['evidence'][0]
    assert point['quote'] == 'やります'
    units.append(dict(evidence=[dict(point, quote='って送った')]))


def test_plan_may_also_locate_the_send_verb_from_the_very_same_reply():
    assert _review(HOURS, _split)[1]['mapped_count'] == 3


def test_sending_is_not_enough_without_the_reply_itself():
    def send_only(units):
        units[0]['evidence'][0]['quote'] = 'って送った'
    assert not _review(HOURS, send_only)


@pytest.mark.parametrize('note,activity', [
    ('図書館から読み聞かせを頼まれた。来週まででいいそうだ。', 'いいよ、と返した。'),
    ('子ども会から紙芝居を頼まれた。自分で選べるならと思って引き受けた。', ''),
    ('授業を抜けるのは難しくて断った。', '商店街から清掃を頼まれた。'),
    ('原稿を今から用意するのは無理だ。', '同僚から挨拶を頼まれたけど断った。'),
])
def test_read_the_request_in_its_original_field(note, activity):
    rows = [(note, activity), *HOURS[1:]]
    assert _review(rows)[1]['mapped_count'] == 3


@pytest.mark.parametrize('speaker', ['司書', '担任', '委員長', '主催者', '係長', '図書館員', '店主', '隣の学生', 'あの子', '祖父'])
def test_someone_else_can_introduce_their_own_reason(speaker):
    row = ('図書館から受付を頼まれた。' + speaker + 'が、今日は時間がないから断った。', '')
    assert not reader.reasoned_replies(_prepare([row, *HOURS[1:]]))


@pytest.mark.parametrize('other', [
    '後から取り消した。', '最後には了承した。', 'その後お受けした。', 'これは仮の例です。', 'これは委員長の日記。',
    '一度白紙にした。', 'さっきのは取り下げて、承知した。', 'この記録は私のことではない。',
])
def test_second_field_can_disprove_the_interpretation(other):
    row = ('時間の都合がついた。' + other, '図書館から受付を頼まれたけど断った。')
    assert not reader.reasoned_replies(_prepare([row, *HOURS[1:]]))


@pytest.mark.parametrize('reply', [
    '引き受けたそうだ。', '母が引き受けた。', '断ったと聞いた。', '断ったのは私ではない。',
    '断った。撤回した。', '未定です。', '引き受けた。後で取り下げた。', 'いいよ、と返すつもり。',
])
def test_a_reported_deadline_cannot_authorize_a_reported_reply(reply):
    row = ('図書館から受付を頼まれた。明日まででいいそうだ。', reply)
    assert not reader.reasoned_replies(_prepare([row, *HOURS[1:]]))


@pytest.mark.parametrize('person', ['班長', '母', '健太', '職員'])
def test_request_addressed_to_somebody_else(person):
    row = ('図書館から私ではなく' + person + 'に受付を頼まれた。時間がないので断った。', '')
    assert not reader.reasoned_replies(_prepare([row, *HOURS[1:]]))


@pytest.mark.parametrize('before', [
    '司書が今日は時間がないから', '担任は、予定が詰まっていて、', '印刷屋が忙しくて時間がないから',
])
def test_context_can_name_a_subject_before_a_reason(before):
    row = ('図書館から受付を頼まれた。' + before + '断った。', '')
    assert not reader.reasoned_replies(_prepare([row, *HOURS[1:]]))


@pytest.mark.parametrize('thought,action', [
    ('同僚から留守番を頼まれた。何度も行った家だし引き受けた。', ''),
    ('管理の費用が予想より高かった。', '幹事から別館の予約を頼まれたけど断った。'),
    ('楽譜を用意してくれるそうだ。', '叔母から伴奏を頼まれた。いいですよ、と返した。'),
    ('倉庫の責任者から伝票の確認を依頼された。', '今夜中に終わるので引き受けた。'),
    ('師匠の先生から発表の準備を頼まれた。水曜は授業がないから引き受けた。', ''),
])
def test_completion_is_not_required_but_the_reply_is(thought, action):
    assert _review([(thought, action), *HOURS[1:]])[1]['mapped_count'] == 3


@pytest.mark.parametrize('reply', [
    '本人が引き受けてくれるそうだ。', '断ったそうだ。', '先輩が返事をしてくれるそうだ。', '用意してくれるかもしれないそうだ。'
])
def test_arrangement_is_not_a_reported_response(reply):
    rec = (reply, '叔母から伴奏を頼まれた。いいですよ、と返した。')
    assert not reader.reasoned_replies(_prepare([rec, *HOURS[1:]]))
