"""Conditional answers must be bound to a speaker and a particular day."""
import pytest

from test_analysis_reply_boundaries import _review
from test_analysis_request_passages import OWNER, _prepare, reader, service


_RECORDS = [
    ('父から駅までの迎えを頼まれた。その時間は歯医者の予約がある。', '「今日は行けない」と断った。'),
    ('友人から日曜の引っ越しの手伝いを頼まれた。日曜は午後からバイトだ。', '「午前中なら行けるよ」と返した。'),
    ('妹から犬の散歩を頼まれた。夕飯まであと一時間ある。', '「いいよ」と答えた。'),
]
_INLINE = [
    ('あと三十分時間がある。', '友人に荷物を見ていてと頼まれ、「いいよ、行っておいで」と答えた。'),
    ('午後はバイトの予定だ。', '先輩から荷物を運んでほしいと頼まれ、「午前中なら行けるよ」と返した。'),
    ('もう帰る時間だ。', '母から犬の散歩を頼まれた。「ごめん、今日は無理」と断った。'),
]


@pytest.mark.parametrize('records', [_RECORDS, _INLINE])
def test_quote_and_condition_survive_without_inferring_an_obligation_or_completed_work(records):
    parent = _prepare(records)
    assert [row[-1] for row in reader.reasoned_replies(parent)] == [None, None, None]
    artifact, coverage = _review(records)
    assert coverage['mapped_count'] == 3
    for plan in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), plan)
        assert '「午前中なら行けるよ」と返しました。' in text
        assert '引き受け' not in text and '決め手' not in text and '理由' not in text
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        for idx, (thought, action) in enumerate(records):
            answer = '「' + action.partition('「')[2].partition('」')[0] + '」'
            edge = graph['edges'][idx]['explanation']
            assert answer in edge and thought.rstrip('。').split('。')[-1] in edge
            assert text.count(answer) == 1


@pytest.mark.parametrize('action', [
    '弟が「午前中なら行けるよ」と返した。', '「午前中なら行けるよ」と返す予定だ。',
    '「午前中なら行けるよ」と返したそうだ。', '「午前中なら行けるよ」と返したのは姉だ。',
    '「午前中なら行けるよ」と返した。でも撤回した。', '「午前中なら行けるよ」と返す練習をした。',
    '「午前中なら行けるよ」と返したかった。', '「午前中なら行けるよ」と言われた。',
    '「午前中なら行けるよ」と聞いた。', '「姉が行けるよ」と伝えた。', '「返事はまだ」と伝えた。',
    '「今日は無理」と断った。「午後なら」と返事した。', '「午前中なら行けるよ」',
])
def test_only_the_writers_own_completed_reply_is_displayed(action):
    assert not reader.reasoned_replies(_prepare([_RECORDS[0], (_RECORDS[1][0], action), _RECORDS[2]]))


@pytest.mark.parametrize('thought', [
    '弟が先生に係を頼まれた。来週は時間がある。', '先生から係を頼まれた。兄が代わりに行く予定だ。',
    '先生に係を頼まれた。時間がある。後で撤回した。', '友人に係を頼まれた。日曜なら空いているという話を聞いた。',
    '先生に係を頼まれた。叔父から朝の運転も頼まれた。', '先生から係を頼まれた。明日の予定を確認する練習用の例文。',
])
def test_mixed_sources_and_later_corrections_in_the_other_field_stop_admission(thought):
    assert not reader.reasoned_replies(_prepare([_RECORDS[0], (thought, _RECORDS[1][1]), _RECORDS[2]]))


def test_only_a_model_selection_of_the_actual_answer_counts():
    def change(units):
        units[0]['evidence'][0]['quote'] = 'と返した'
    assert not _review(_RECORDS, change)


@pytest.mark.parametrize('note,action', [
    ('近所の人に、土曜の店番を代わってほしいと声をかけられた。朝から通院だ。', '「土曜日は行けません」とお断りした。'),
    ('会長さんから、片付けを手伝ってくれないかって。夕方まで用事はない。', '「私でよければ、行きますよ」と答えた。'),
    ('今度は隣のお店の人から、搬入の手伝いを頼まれた。朝九時には会社に着きたい。', '「八時までなら運べます」と伝えた。'),
])
def test_a_request_to_cover_a_shift_does_not_change_the_author_of_a_reply(note, action):
    rows = [(note, action), *_RECORDS[1:]]
    artifact, _ = _review(rows)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert action.split('」')[0] + '」' in text
    assert not reader.reasoned_replies(_prepare([(note, '弟が代わりに' + action), *_RECORDS[1:]]))


@pytest.mark.parametrize('subject,context,reply', [
    ('迎え', '仕事が早く終わった。', '迎えを引き受けた。'),
    ('荷物の受け取り', '今日は家に誰もいない。', '荷物の受け取りを断った。'),
])
def test_repeated_object_and_availability_must_refer_to_this_request(subject, context, reply):
    group = [(f'姉から{subject}を頼まれた。' + context, reply), *_RECORDS[1:]]
    result, _ = _review(group)
    assert result
    assert not reader.reasoned_replies(_prepare([('姉から留守番を頼まれた。' + context, reply), *_RECORDS[1:]]))


def test_recipient_is_not_the_speaker_and_ending_time_is_not_a_completed_action():
    records = [
        ('合唱部の後輩に、今日の伴奏を頼まれた。その時間に面談がある。', '後輩に「今日は弾けないよ」と答えた。'),
        ('後輩が今日の練習も伴奏してほしいって。委員会がなくなって、最後までいられる。', '私は「今日の伴奏は任せて」と言った。'),
        ('後輩から伴奏をお願いされた。塾に間に合うには四時半に出たい。', '帰り際に後輩に「四時半までなら弾けるよ」と返事をした。'),
    ]
    result, _ = _review(records)
    _, text = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), 'premium')
    assert '「四時半までなら弾けるよ」と返事をしました。' in text
    assert '弾きました' not in text
    for i, substitute in [(0, '先輩に'), (0, '後輩が'), (1, '友人は'), (1, ''), (2, '後輩の姉に')]:
        changed = records.copy()
        changed[i] = (records[i][0], substitute + '「' + records[i][1].partition('「')[2])
        assert not reader.reasoned_replies(_prepare(changed))
