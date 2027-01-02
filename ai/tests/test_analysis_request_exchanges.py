"""Verify evidence and scope across separate thought and action fields."""
import pytest

from test_analysis_request_passages import _prepare, _selected, reader, read_original_history, service, OWNER
from test_analysis_reply_boundaries import _review


_DUTY = [
    ('今日は夕方まで時間がある。', '先輩に受付を頼まれた。いいよと答えた。'),
    ('歯医者の予約がある。', '先輩に受付を頼まれた。断った。'),
    ('朝の用事がなくなった。', '先輩に受付を頼まれた。引き受けた。'),
]
_CARE = [
    ('冷蔵庫の棚が空いている。', '母にプリンを預かってほしいと頼まれて、二箱とも冷蔵庫に入れた。'),
    ('明日は外出する予定がある。', '母にまたプリンを預かってと頼まれたけど、今日は断った。'),
    ('今日は一箱分しか場所がない。', '母にプリンを二箱預かるよう頼まれて、私は一箱だけ預かった。'),
]
_CALLBACK = [
    ('兄から、庭の掃除に来られないかって。午前中なら時間がある。', 'いいよって返事した。'),
    ('兄から庭の掃除の相談。午前中は仕事で無理だ。', '今日は行けないって電話した。'),
    ('兄に庭の掃除を頼まれた。昼までには帰れる。', '引き受けた。道具を用意した。'),
]
_DELIVERY = [
    ('今日は荷物が少ない。', '姉に頼まれた梨を買って、帰りに届けた。'),
    ('バスが出るまであと二分だ。', '姉に果物の買い物を頼まれたけど、断った。'),
    ('布袋に入る。', '姉に頼まれた箱を買って渡した。'),
]


@pytest.mark.parametrize('records', [_DUTY, _CALLBACK, _CARE, _DELIVERY])
def test_each_response_keeps_its_own_context(records):
    prepared = _prepare(records)
    artifact, coverage = read_original_history(prepared, phase='DIRECT_REPLY_PLAN', selection=_selected(prepared))
    assert coverage["mapped_count"] == 3
    for plan in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), plan)
        assert len(graph['nodes']) == 6 and len(graph['edges']) == 3
        for i in range(3):
            nodes = graph['nodes'][2*i:2*i+2]
            for node, source in zip(nodes, records[i], strict=True):
                assert node['explanation'] in source
            assert graph['edges'][i]['explanation'] in text
        if records == _CARE:
            assert '私は一箱だけ預かった' in text
            assert '二箱預かった' not in text and '引き受けています' not in text


@pytest.mark.parametrize('note,response', [
    ('姉から受付の相談。明日は時間がある。', '妹が引き受けた。'),
    ('姉から受付の相談。明日は時間がある。', '引き受けた。あとで撤回した。'),
    ('姉から受付の相談。明日は時間がある。', '引き受けた。あとで断った。'),
    ('姉から受付の相談。明日は時間がある。', '引き受けたそうだ。'),
    ('姉から受付の相談。明日は時間がある。', '引き受けた。別件の話。'),
    ('姉から受付の相談。ほかの人が行く予定だ。', '引き受けた。'),
    ('いとこが田中さんから受付を頼まれた。午後は時間がある。', '引き受けた。'),
    ('先輩からいとこへの受付のお願い。時間は空いている。', '引き受けた。'),
    ('先輩から受付のお願い。時間は空いている。', '「いいよ」と姉が返事した。'),
    ('先輩に受付を頼まれた。時間がある。', 'いいよって返事して、姉に代わってもらった。'),
    ('兄に受付を頼まれた。時間がある。', '引き受けた。と言ったのは弟だ。'),
    ('兄に受付を頼まれた。時間がある。', '引き受けた。と書くつもり。'),
    ('母から犬の世話を頼まれた。仕事で無理。', '断った。あとで引き受けた。'),
    ('今日は時間がある。', '母にプリンを預かるよう頼まれて、姉が一箱預かった。'),
    ('今日は時間がある。', '母にプリンの写真を撮るよう頼まれて、二箱預かった。'),
    ('今日は時間がある。', '母に荷物を預かってほしいと頼まれて、二箱預かる予定だ。'),
    ('妹が病院に行くので、車を出す予定だ。', '先輩に受付を頼まれた。妹が断った。'),
    ('妹が病院に行くので、車を出す予定だ。', '先輩に受付を頼まれた。断った。'),
])
def test_no_transfer_or_reversal(note, response):
    assert not reader.reasoned_replies(_prepare([_CALLBACK[0], (note, response), _CALLBACK[2]]))


def test_request_alone_does_not_witness_partial_storage():
    def change(units):
        units[0]['evidence'][0]['quote'] = '母にプリンを二箱預かるよう頼まれて'
    assert not _review([_CARE[0], _CARE[2], _CARE[1]], change)


def test_unattributable_repetition_is_not_split_into_three_new_meanings():
    assert not reader.reasoned_replies(_prepare([_DUTY[0], _DUTY[0], _DUTY[2]]))


@pytest.mark.parametrize('line', [
    '先輩に受付を頼まれた。「いいですよ」と答えた。',
    '先輩に受付を頼まれた。「引き受けます」と伝えた。',
])
def test_first_hand_quoted_reply_preserves_the_exact_utterance(line):
    entries = [(_DUTY[0][0], line), *_DUTY[1:]]
    parent = _prepare(entries)
    artifact, _ = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=_selected(parent))
    graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert line.split('。')[1] in text
    assert len(graph['edges']) == 3


@pytest.mark.parametrize('line', [
    '先輩に受付を頼まれた。弟が「いいですよ」と答えた。',
    '先輩に受付を頼まれた。「いいですよ」と答えた。でも後で撤回した。',
    '先輩に受付を頼まれた。「いいですよ」と答えようと思った。',
    '先輩に受付を頼まれた。「いいですよ」と聞いた。',
    '先輩に受付を頼まれた。「いいですよ」と答えたのは妹だ。',
    '先輩に受付を頼まれた。「いいですよ」と答えたそうだ。',
    '先輩に受付を頼まれた。私は「いいですよ」と言われた。',
])
def test_a_quote_does_not_erase_who_said_it(line):
    assert not reader.reasoned_replies(_prepare([(_DUTY[0][0], line), *_DUTY[1:]]))


@pytest.mark.parametrize('subject,ok', [('庭の掃除', True), ('掃除', True), ('別の用件', False), ('私が掃除', False)])
def test_spoken_object_can_only_repeat_the_requested_task(subject, ok):
    note = '先輩から庭の掃除を頼まれた。今日は午後に時間がある。'
    entries = [(note, subject + 'を引き受けた。'), *_CALLBACK[1:]]
    assert bool(reader.reasoned_replies(_prepare(entries))) == ok


@pytest.mark.parametrize('answer', ['今日は無理と断った。', '今日は無理だと断った。', '今は無理ですと断った。'])
def test_explicit_decline_after_a_copula_stays_with_its_own_request(answer):
    entry = ('仕事に出る時間だ。', '先輩に受付を頼まれた。' + answer)
    rows = [_DUTY[0], entry, _DUTY[2]]
    artifact, _ = _review(rows)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert answer[:-1] in text
    assert text.count(answer[:-1]) == 1
