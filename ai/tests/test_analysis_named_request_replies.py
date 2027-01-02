"""Distinguish a named requester from people inside a task or its rationale."""
import pytest

from test_analysis_composed_requests import _point_at
from test_analysis_request_fields import OWNER, _prepare, _selection, read_original_history, reader, service


SCHEDULE = [
    ('私の夜勤が日勤に変わって、夜は空いたから。', '合唱団の高田さんから当日の受付を頼まれて、引き受けた。'),
    ('その晩は私が駅で妹を迎えるので。', '同僚の篠原くんに金曜に荷物を運んでほしいと頼まれたけど、断った。'),
    ('自宅の点検が来週に移って、水曜は出かけられるようになったから。', '後輩の原さんに選手の撮影を頼まれて、引き受けた。'),
]
EXHIBITS = [
    ('夏希さんに私の編み物の裏側を教室で全員に見せてほしいと頼まれた。', '手順がよく見える方が参考になると思ったので引き受けた'),
    ('書店の松田さんから、私が描いた家族の似顔絵を店の壁に飾らせてと頼まれたけど、', '大勢の人に弟の顔を見せたくなくて断った'),
    ('姉に私が撮った旅行の動画を披露宴で映してほしいと頼まれた。', 'まだ新郎に内緒のプレゼントも写っているから断った'),
]


def test_named_requester_and_the_calendar_change_remain_in_their_own_fields():
    parent = _prepare(SCHEDULE)
    artifact, _ = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=_selection(parent))
    for plan in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), plan)
        assert [n['explanation'] for n in graph['nodes']] == [field for row in SCHEDULE for field in row]
        assert '同僚の篠原くんから「金曜に荷物を運んでほしい」と頼まれ、断っています。' in text


def test_only_the_outgoing_answer_locates_the_decision_about_showing_a_work():
    p = _prepare([(task + answer + '。', '') for task, answer in EXHIBITS])
    cues = [answer for _, answer in EXHIBITS]
    wrong = _point_at(p, [cues[0], '書店の松田さんから', cues[2]])
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=wrong)
    artifact, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, cues))
    for plan in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), plan)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        for section, answer, node in zip(text.split('\n\n'), cues, graph['nodes'][1::2], strict=True):
            # Full verbatim evidence survives on the graph. The summary
            # quotes the reason without repeating the decision.
            assert node['explanation'] == answer + '。'
            assert answer.removesuffix('引き受けた').removesuffix('断った') in section
            assert answer not in section
            assert 'から「私' not in section
        assert '夏希さんからの依頼を引き受けています' in text
        assert '書店の松田さんからの依頼を断っています' in text


@pytest.mark.parametrize('row', [
    ('妹の夜勤が日勤に変わって、夜は空いたから。', SCHEDULE[0][1]),
    ('その晩は父が駅で妹を迎えるので。', SCHEDULE[0][1]),
    ('その晩は私が駅で妹を迎えると聞いたので。', SCHEDULE[0][1]),
    (SCHEDULE[0][0], SCHEDULE[0][1].replace('引き受けた', '弟が引き受けた')),
    (SCHEDULE[0][0], SCHEDULE[0][1].replace('受付', '先生に受付')),
    (SCHEDULE[0][0], SCHEDULE[0][1].replace('引き受けた', '引き受けたわけではない')),
    (SCHEDULE[0][0], SCHEDULE[0][1].replace('引き受けた', '引き受ける予定だ')),
    (EXHIBITS[1][0] + '大勢の人に弟の顔を見せたくなくて姉が断った。', ''),
    (EXHIBITS[2][0] + 'プレゼントも写っているから断ったらしい。', ''),
    ('姉に「私が撮った旅行の動画を披露宴で映してほしい」と頼まれた。' + EXHIBITS[2][1] + '。', ''),
    ('姉から弟に私が撮った旅行の動画を披露宴で映してほしいと頼まれた。' + EXHIBITS[2][1] + '。', ''),
])
def test_no_implicit_change_of_author_or_inferred_acceptance(row):
    assert not reader.reasoned_replies(_prepare([row, SCHEDULE[2]]))


def test_a_mention_of_the_same_medium_stays_an_event_in_a_sparse_history():
    records = [(request + answer + '。', '') for request, answer in EXHIBITS]
    entries = [('庭で月を見た。', '')] * 14
    entries[0], entries[7], entries[13] = records
    def plan(rows):
        p = _prepare(rows)
        messages = reader.core.semantic_node_local_v4_wire_messages(reader.reply_view(p), 'PLAN')
        return reader.selection_messages(p, messages)[0]['content']
    assert 'field 8から返事を示す短句' in plan(entries)
    mixed = plan(entries + [('美術館で絵を見た。', '')])
    assert '依頼のない記録では出来事を選びます' in mixed
    assert 'n4はrecord 15のfield 15' in mixed
