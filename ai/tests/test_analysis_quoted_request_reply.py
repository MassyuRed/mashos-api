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


_CONTEXTUAL = [
    ('兄から、明日の朝に車で迎えに来てくれないかと電話があった。開店の時間に重なる。', '開店に間に合わないから、今回は行けないと断った。'),
    ('お隣の山田さんに、留守の間、花壇に水をやってほしいと頼まれた。朝なら家にいる。',
     '「いいですよ、朝は私の鉢と一緒にやりますね」と引き受けた。道具の置き場所も聞いておいた。'),
    ('同僚に、動画に字幕を付けてほしいと頼まれた。午後は用事がある。',
     '上映に間に合うように、「午前中ならできます」と返事をした。'),
]
_ADDRESS = [
    ('姉から犬の散歩を頼まれた。今日は早く帰れる。',
     '私が行くよと姉に返事をした。犬を連れて川沿いを歩いた。'),
    ('今日も姉から犬の散歩のお願い。歯医者を出る頃には姉が帰っている時間だ。',
     '今日は散歩に行けないと姉に電話で断った。'),
    ('姉に犬の散歩を頼まれた。六時には家で荷物を受け取りたい。',
     '五時半までなら散歩に行けると姉に伝えて、今日は犬と公園を一周した。'),
]


@pytest.mark.parametrize('rows', [_CONTEXTUAL, _ADDRESS])
def test_answer_pointer_cannot_be_replaced_by_reason_detail_or_followup(rows):
    result, _ = _review(rows)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        assert '決め手' not in text and '傾向' not in text
        for i, (note, _) in enumerate(rows):
            assert note.split('。')[1] in graph['edges'][i]['explanation']
        if rows == _ADDRESS:
            assert '五時半までなら散歩に行けると姉に伝えて、今日は犬と公園を一周した' in text
        else:
            assert '今回は行けないと断りました' in text
            assert '「今回は行けない」' not in text
            assert '上映に間に合うように、「午前中ならできます」と返事をしました。' in text
            assert '字幕を付けました' not in text
    for idx, other in ([(0, '犬を連れて川沿いを歩いた'), (2, '今日は犬と公園を一周した')] if rows == _ADDRESS
                       else [(0, '開店に間に合わないから'), (1, 'いいですよ'), (1, '道具の置き場所も聞いておいた'),
                             (2, '上映に間に合うように')]):
        def change(units):
            units[0]['evidence'][0]['quote'] = other
        # _review rewrites the middle node. Place the tested entry there.
        shuffled = rows.copy()
        shuffled[1], shuffled[idx] = rows[idx], rows[1]
        assert not _review(shuffled, change)


@pytest.mark.parametrize('records,index,before,instead', [
    (_CONTEXTUAL, 0, '兄から', '兄に'),
    (_CONTEXTUAL, 0, '開店に', '母が開店に'),
    (_CONTEXTUAL, 0, 'と断った', 'と断ったと聞いた'),
    (_CONTEXTUAL, 1, '花壇に', '友達に'),
    (_CONTEXTUAL, 1, 'いいですよ', '無理'),
    (_CONTEXTUAL, 1, '道具の置き場所も聞いておいた', '結局取り消した'),
    (_CONTEXTUAL, 1, '聞いておいた', '聞いておいた。後で撤回した'),
    (_CONTEXTUAL, 2, '動画に', '別人に'),
    (_CONTEXTUAL, 2, '上映に', '姉が上映に'),
    (_CONTEXTUAL, 2, '上映に', '母の代理で上映に'),
    (_ADDRESS, 0, 'と姉に', 'と妹に'),
    (_ADDRESS, 0, '私が', '弟が'),
    (_ADDRESS, 0, '犬を連れて', 'あとで断り、弟が'),
    (_ADDRESS, 1, 'には姉が', 'には父が'),
    (_ADDRESS, 2, '散歩に行ける', '仕事に行ける'),
    (_ADDRESS, 2, '一周した', '一周した。訂正、これは姉の返事だ'),
    (_ADDRESS, 2, '伝えて、今日は犬と公園を一周した', '伝える予定だ'),
])
def test_context_cannot_introduce_a_different_speaker_or_retraction(records, index, before, instead):
    rows = records.copy()
    rows[index] = tuple(text.replace(before, instead) for text in records[index])
    assert rows != records
    assert not reader.reasoned_replies(_prepare(rows))


def test_refusal_to_cover_a_shift_is_neither_a_proxy_reply_nor_execution():
    note = '姉から今夜、犬の散歩を代わってほしいと頼まれた。今日は夜勤で、もう出る時間だ。'
    answer = '「ごめん、今夜は代われない」と答えた。'
    records = [(note, answer), ('隣のおばさんに、買い物のついでに牛乳を買ってきてと頼まれた。今から店に行くところだ。',
                                 '「いいよ、買ってくるね」と答えた。'), _RECORDS[2]]
    artifact, _ = _review(records)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert '「ごめん、今夜は代われない」と答えました。' in text
    assert '買ってきました' not in text
    for ask, response in [
        (note.replace('犬の散歩', '返事'), answer),
        (note.replace('姉から', '弟が姉から'), answer),
        (note, answer.replace('今夜は', '弟は')),
        (note, '弟の代わりに' + answer),
    ]:
        assert not reader.reasoned_replies(_prepare([(ask, response), *records[1:]]))
