"""Recover a reply only from the same complete, witnessed first-person memo."""
import json
from dataclasses import replace

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.invitation_decisions import comparison
from test_analysis_cumulative import OWNER
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_named_contacts import _prepare
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v24_direct_capacity_recovery import bind_reply


NO = '返事を急かされたので、読書会の誘いを断った。'
YES = '週末まで待ってもらえたので、読書会に参加すると返事をした。'


def _pair(one=NO, two=YES):
    prepared = replace(_prepare(((one, ''), (two, ''))), recover_witnessed_structures=True)
    nodes = []
    for field in json.loads(prepared.material_json)['fields']:
        n, text = field['field'], field['text']
        evidence = dict(field=n, quote=text.partition('。')[0].split('、')[0])
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[evidence])
        nodes.append(dict(node_id=f'n{n}', node_kind='CHOICE_OUTPUT', perspective='SELF', title=text, units=[unit]))
    return prepared, nodes


@pytest.mark.parametrize('sentences', [(NO, YES), (YES, NO),
    ('翌日が仕事なので、誘いを断りました。', '翌朝が休みだから、誘いに応じました。'),
    ('今回は先約があったので、演奏会の誘いをお断りした。', '前回は予定が合ったので、演奏会の誘いに応じた。')])
def test_two_explicit_replies(sentences):
    prepared, nodes = _pair(*sentences)
    item, = comparison(prepared, nodes)
    assert [scene[0][0]['quote'] for scene in item['scenes']] == list(sentences)
    assert '参加しました' not in item['visible']['description']


@pytest.mark.parametrize('reply', [
    '読書会の誘いを受けた。', '読書会に誘われた。', '読書会に参加すると伝えた。', '読書会に行きたい。',
    '読書会に行くかは決めていない。', '読書会の誘いを受けた。返事はまだだ。',
    '読書会の誘いに応じなかった。', '読書会の誘いを断りました。',
    '読書会の誘いに応じることにしたい。', '読書会に参加した。', '読書会の誘いに応じたらよかった。',
    '読書会に参加すると返事をした。後で取り消した。', '姉は読書会の誘いに応じた。',
    '「読書会の誘いに応じた」と父が言った。', '講演会の誘いに応じました。', '誘いに応じた。'])
def test_do_not_infer_a_contrast(reply):
    assert not comparison(*_pair(NO, '予定が合ったので、' + reply))


@pytest.mark.parametrize('mode', ['foreign', 'unknown', 'plan', 'title', 'partial', 'node', 'cross',
                                  'map_update', 'correction', 'history', 'disabled', 'multi'])
def test_missing_or_untrusted_basis(mode):
    prepared, nodes = _pair()
    first = nodes[0]
    unit = first['units'][0]
    if mode == 'foreign':
        first['perspective'] = 'OBSERVED_INTERACTION'
    elif mode == 'unknown':
        unit['unknowns'] = [dict(source_field=1, source_quote='返事')]
    elif mode == 'plan':
        unit['source_mode'] = 'DECIDED_PLAN'
    elif mode == 'title':
        first['title'] = '返事を急かされた'
    elif mode == 'partial':
        unit['evidence'][0]['quote'] = '事'
    elif mode == 'node':
        first['node_kind'] = 'STATE_CONTEXT'
    elif mode == 'cross':
        unit['evidence'][0]['field'] = 2
    elif mode == 'map_update':
        prepared = replace(prepared, map_correction_sources_json='[{}]')
    elif mode == 'correction':
        prepared = replace(prepared, active_source_updates=True)
    elif mode == 'history':
        prepared = replace(prepared, material_json=json.dumps(dict(json.loads(prepared.material_json),
                                                                   history_stage={'kind': 'LEAF'})))
    elif mode == 'disabled':
        prepared = replace(prepared, recover_witnessed_structures=False)
    elif mode == 'multi':
        first['units'].append(dict(unit))
    assert not comparison(prepared, nodes)


def _saved_projection(rows, anchors, titles, *, positions=False):
    prepared, _ = _pair(*rows)
    phases, plan, nodes = [], None, None
    for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
        messages = core.semantic_node_local_v4_wire_messages(prepared, phase, plan=plan, nodes=nodes)
        if phase == 'PLAN':
            raw = packet(prepared, [[[(i, t)]] for i, t in enumerate(anchors, 1)])
            plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
        elif phase == 'NODES':
            _, _, raw = bind_reply(messages)
            for i, title in enumerate(titles, 1):
                raw['nodes'][f'n{i}']['title'] = title
                if positions:
                    raw['nodes'][f'n{i}']['node_kind'] = 'SELF_POSITION'
            nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
        else:
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


def test_saved_reason_only_plan_with_complete_node_titles():
    rows = (NO, YES)
    saved = _saved_projection(rows, [t.split('、')[0] for t in rows], rows)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert all(node['context'] == ['人間関係：平穏・中'] for node in graph['nodes'])
        assert graph['overview']['title'] == '読書会についての二つの返事'
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert '読書会の誘いを断りました。' in text and '読書会に参加すると返事をしました。' in text
        assert '参加しました' not in text


FIRST = '先輩に陶芸教室に誘われて、釉薬を選びたいから「行きます」と返しました。'
LAST = '先輩に陶芸教室に誘われたけど、用事があるので「今回は行けない」と答えた。'


def test_direct_replies_keep_the_speaker_reason_and_exact_words():
    entry, = comparison(*_pair(FIRST, LAST))
    assert [(s[0][0]['quote'], s[1]) for s in entry['scenes']] == [
        (FIRST, '「行きます」と返しました'), (LAST, '「今回は行けない」と答えました')]
    assert entry['visible']['description'] == FIRST + LAST.replace('答えた。', '答えました。')


@pytest.mark.parametrize('before,after', [
    ('先輩に', '父に'), ('陶芸教室', '絵画教室'), ('行けない', '行く'), ('行けない', '行けないかも'),
    ('今回は行けない', '待って'), ('今回は行けない', '何時からですか'), ('と答えた', 'と答えたかった'),
    ('と答えた', 'と答えたらしい'), ('と答えた', 'と答えなかった'), ('と答えた', 'と母が答えた'),
    ('用事が', '兄は用事が'), ('用事が', '父の代わりに用事が'), ('ので', 'ので妹は'),
    ('行けない', '行けない？'), ('と答えた。', 'と答えた。翌日、取り消した。'),
])
def test_quoted_but_not_a_comparable_answer(before, after):
    assert not comparison(*_pair(FIRST, LAST.replace(before, after)))


PASSIVE = '兄にまた陶芸教室に誘われたけど、明日は仕事だから「今回はパス」と答えた。'
ACTIVE = '兄が今週も陶芸教室に誘ってくれて、予定が空いたので「行くよ、材料は僕が買っとく」と返した。'
OFFER = '兄からまた陶芸教室のお誘いが来て、やっと時間が取れたので「行く！」と返事した。'


@pytest.mark.parametrize('yes', [
    ACTIVE, OFFER, ACTIVE.replace('今週も', '私を'),
    ACTIVE.replace('今週も', '').replace('材料は僕が買っとく', '道具は私が用意しておくね'),
    ACTIVE.replace('今週も', 'また').replace('に誘ってくれて', 'へ誘ってくれたので').replace('、材料は僕が買っとく', ''),
    OFFER.replace('また', '今回も').replace('お誘いが来て', '誘いがあって').replace('！', '!'),
    ACTIVE.replace('予定が', '私は予定が').replace('と返した', 'と言った'),
])
@pytest.mark.parametrize('reverse', [False, True])
def test_same_inviter_distinct_replies_preserve_each_original(yes, reverse):
    rows = [PASSIVE, yes]
    if reverse:
        rows.reverse()
    item, = comparison(*_pair(*rows))
    assert item['visible']['title'] == '陶芸教室についての二つの返事'
    for (evidence, answer, description), original in zip(item['scenes'], rows, strict=True):
        assert evidence[0]['quote'] == original
        quote = original[original.index('「'):original.index('」') + 1]
        assert answer.startswith(quote) and description.startswith(original.split('」')[0] + '」')
    assert '参加しました' not in item['visible']['description']


@pytest.mark.parametrize('text', [
    ACTIVE.replace('兄が', '父が'), ACTIVE.replace('陶芸教室', '工作教室'),
    ACTIVE.replace('陶芸教室', '妹を陶芸教室'), ACTIVE.replace('陶芸教室', '友人に陶芸教室'),
    ACTIVE.replace('誘ってくれて', '誘っていて'), ACTIVE.replace('返した', '言った'),
    ACTIVE.replace('予定が', '晴香は予定が'), ACTIVE.replace('予定が', '美穂が予定が'),
    ACTIVE.replace('予定が', '妹は予定が'), ACTIVE.replace('予定が', '太郎さんは予定が'),
    ACTIVE.replace('予定が', '私の代わりに予定が'), ACTIVE.replace('返した', '母が返した'),
    ACTIVE.replace('予定が空いたので', '父が行くから'),
    ACTIVE.replace('行くよ、材料は僕が買っとく', '今回はやめとく'),
    ACTIVE.replace('行くよ、材料は僕が買っとく', '行けたら行く'),
    ACTIVE.replace('行くよ、材料は僕が買っとく', '行くよ、たぶん'),
    ACTIVE.replace('行くよ、材料は僕が買っとく', '行くよ、やっぱりやめよう'),
    ACTIVE.replace('僕が', '弟が'), ACTIVE.replace('買っとく', '買っとくかも'),
    ACTIVE.replace('買っとく', '買わない'), ACTIVE.replace('買っとく', '断っとく'),
    ACTIVE.replace('材料', '欠席届'), ACTIVE.replace('。', '。その後取り消した。'),
    OFFER.replace('兄から', '妹から'), OFFER.replace('行く！', '行く！？'),
    OFFER.replace('行く！', '行きたい！'), OFFER.replace('行く！', '待って！'),
    OFFER.replace('行く！', '行かない！'), OFFER.replace('行く！', '行ければ行く！'),
    OFFER.replace('やっと時間が取れたので', '弟が休みなので'),
    OFFER.replace('やっと時間が取れたので', '行けるかもしれないから'),
])
def test_alternative_constructions_do_not_grant_a_reply(text):
    assert not comparison(*_pair(PASSIVE, text))


@pytest.mark.parametrize('other', ['家族', '両親', 'みんな', 'チーム'])
def test_group_invitation_does_not_identify_a_single_speaker(other):
    assert not comparison(*_pair(PASSIVE.replace('兄', other), ACTIVE.replace('兄', other)))


SPOKEN_YES = '父から釣りの誘いが来て、私は「新しい竿を試したいから行く」と返信した。'
SPOKEN_NO = '父からまた釣りの誘いが来たので、私は「その日は引っ越しの手伝いがあるから行けない」と返信した。'


@pytest.mark.parametrize('first,second', [
    (SPOKEN_YES, SPOKEN_NO),
    (SPOKEN_NO, SPOKEN_YES),
    ('姉に陶芸教室に誘われて、僕は「その日は仕事だから行けません」と返した。',
     '姉にまた陶芸教室に誘われて、僕は「今度は休みなので行きます」と返した。'),
])
def test_explicit_spoken_reason_is_still_part_of_the_reply(first, second):
    item, = comparison(*_pair(first, second))
    description = item['visible']['description']
    for text in (first, second):
        assert text[text.index('「'):text.index('」')+1] in description
    assert '参加した' not in description and '行った' not in description


@pytest.mark.parametrize('changed', [
    SPOKEN_NO.replace('私は', ''), SPOKEN_NO.replace('私は', '兄が'),
    SPOKEN_NO.replace('行けない', '行けないかも'), SPOKEN_NO.replace('行けない', '迷っている'),
    SPOKEN_NO.replace('行けない', '今はまだ決められない'),
    SPOKEN_NO.replace('手伝いがある', '手伝いがあれば困る'),
    SPOKEN_NO.replace('その日は', '妹が'), SPOKEN_NO.replace('父から', '母から'),
    SPOKEN_NO.replace('釣り', '卓球'), SPOKEN_NO + '後で行くと返した。',
    SPOKEN_NO.replace('その日は', 'もしかしたら'), SPOKEN_NO.replace('その日は', 'たぶん'),
    SPOKEN_NO.replace('「', '用事があるから「'),
])
def test_dont_promote_someone_elses_or_conditional_reply(changed):
    assert not comparison(*_pair(SPOKEN_YES, changed))


SPLIT_YES = '叔母に写真展に誘われた。私は午後の予定が空いたので「今回は行くよ」と答えた。'
SPLIT_NO = '叔母からまた写真展のお誘いが来た。私は「その日は仕事だから行けない」と返信した。'


@pytest.mark.parametrize('head', [
    '叔母に写真展に誘われたとき、', '叔母から写真展へ誘われた時、',
    'また叔母に写真展に誘われ、', '叔母が私を写真展に誘ってくれた。',
    '叔母から写真展の誘いがあった。', '叔母に写真展に誘われました。',
])
def test_adjacent_first_person_reply_keeps_the_invitation_and_reason(head):
    one = head + SPLIT_YES.partition('。')[2]
    item, = comparison(*_pair(one, SPLIT_NO))
    first, second = item['scenes']
    assert first[0] == [dict(field=1, quote=one)]
    assert second[0] == [dict(field=2, quote=SPLIT_NO)]
    assert first[1] == '「今回は行くよ」と答えました'
    assert second[1] == '「その日は仕事だから行けない」と返信しました'
    assert '午後の予定が空いたので' in first[2] and '仕事だから' in second[2]


def test_self_reply_with_comma_preserves_the_spoken_words():
    yes = SPLIT_YES.replace('私は', '私は、').replace('今回は行くよ', 'うん、行くよ')
    item, = comparison(*_pair(yes, SPLIT_NO))
    assert '私は、午後の予定が空いたので「うん、行くよ」と答えました。' in item['visible']['description']


def test_saved_two_sentence_replies_compare_the_actual_responses():
    rows = (SPLIT_YES, SPLIT_NO)
    saved = _saved_projection(rows, rows, [s.partition('。')[0] + '。' for s in rows])
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert graph['overview']['title'] == '写真展についての二つの返事'
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert '午後の予定が空いたので「今回は行くよ」と答えました。' in text
        assert '「その日は仕事だから行けない」と返信しました。' in text
        assert '参加しました' not in text and '行きました' not in text


def test_preserve_exact_inviter_and_quoted_speech_in_a_complete_title():
    one = '同僚の由紀が僕を登山に誘ってくれて、僕は「明日は休みだから行く」って返した。'
    two = '同僚の由紀が僕を登山に誘ってくれて、僕は「明日は出勤だから行けない」って返した。'
    prepared, nodes = _pair(one, two)
    nodes[1]['units'][0]['evidence'][0]['quote'] = '明日は出勤だから行けない'
    item, = comparison(prepared, nodes)
    assert '同僚の由紀' in item['visible']['description']
    assert '「明日は出勤だから行けない」って返しました' in item['visible']['description']
    nodes[1]['units'][0]['evidence'][0]['quote'] = '行けない'
    assert not comparison(prepared, nodes)
    assert not comparison(*_pair(one, two.replace('由紀', '美咲')))
    assert not comparison(*_pair(one, two.replace('の由紀', '')))


@pytest.mark.parametrize('before,after', [
    ('叔母', '伯母'), ('写真展', '写真教室'), ('私は', '兄は'), ('私は', ''),
    ('私は', '私は友人の代わりに'), ('私は', '私は弟が'), ('私は', '私はたぶん'),
    ('午後の予定が空いたので', ''), ('午後の予定が空いたので', '会社から'),
    ('午後の予定が空いたので', '別の誘いが来たので'), ('午後の予定が空いたので', '出席を聞かれたので'),
    ('午後の予定が空いたので', '予定が空いたらいいから'),
    ('行くよ', '行くかもしれない'), ('行くよ', '行きたい'), ('行くよ', '行かない'),
    ('行くよ', '行けたら行く'), ('行くよ', '行くかは未定'), ('行くよ', '待って'),
    ('と答えた', 'と答えたかった'), ('と答えた', 'と答えていない'), ('と答えた', 'と姉が答えた'),
    ('と答えた。', 'と答えた。あとで断った。'), ('。私は', '。別の誘いも来た。私は'),
])
def test_never_bridge_a_change_of_subject_topic_modality_or_correction(before, after):
    assert not comparison(*_pair(SPLIT_YES.replace(before, after), SPLIT_NO))


@pytest.mark.parametrize('mode', ['whole-title', 'invite-title', 'reply-title', 'ordered', 'fragment',
                                  'other-field', 'reversed', 'duplicate', 'borrowed-title', 'only-invite'])
def test_two_sentence_evidence_must_cover_one_complete_record_in_one_node(mode):
    prepared, nodes = _pair(SPLIT_YES, SPLIT_NO)
    first, _, second = SPLIT_YES.partition('。')
    node = nodes[0]
    root = dict(field=1, quote=first + '。')
    answer = dict(field=1, quote=second)
    evidence = [root]
    if mode == 'invite-title':
        node['title'], evidence = first, [answer]
    elif mode == 'reply-title':
        node['title'] = second
    elif mode == 'ordered':
        evidence = [root, answer]
    elif mode == 'fragment':
        evidence = [root, dict(answer, quote='行くよ')]
    elif mode == 'other-field':
        evidence = [root, dict(answer, field=2)]
    elif mode == 'reversed':
        evidence = [answer, root]
    elif mode == 'duplicate':
        evidence = [root, root]
    elif mode == 'borrowed-title':
        node['title'] = SPLIT_NO.partition('。')[2]
    elif mode == 'only-invite':
        node['title'] = first
    node['units'][0]['evidence'] = evidence
    assert bool(comparison(prepared, nodes)) == (mode in {'whole-title', 'invite-title', 'reply-title', 'ordered'})


NAMED = '放課後、同級生のサキに美術館に誘われた。僕は「ずっと気になってるから行く」と答えた。'
SHORT = 'サキからまた美術館に誘われた。僕は「明日は用事があるから行けない」と返した。'


def _spoken_anchors(first=NAMED, second=SHORT):
    prepared, nodes = _pair(first, second)
    for i, (node, text) in enumerate(zip(nodes, (first, second), strict=True), 1):
        event, _, answer = text.partition('。')
        node['title'] = event + '。'
        node['units'][0]['evidence'] = [
            dict(field=i, quote=event.removeprefix('放課後、')),
            dict(field=i, quote=answer.partition('「')[2].partition('」')[0]),
        ]
    return prepared, nodes


@pytest.mark.parametrize('rows', [(NAMED, SHORT), (SHORT, NAMED)])
def test_two_verbatim_anchors_keep_the_speaker_and_stated_reason(rows):
    item, = comparison(*_spoken_anchors(*rows))
    assert [scene[0][0]['quote'] for scene in item['scenes']] == list(rows)
    assert '僕は「ずっと気になってるから行く」と答えました。' in item['visible']['description']
    assert '僕は「明日は用事があるから行けない」と返しました。' in item['visible']['description']


@pytest.mark.parametrize('changed', [
    SHORT.replace('サキ', 'サキコ'), SHORT.replace('サキ', '先輩のサキ'),
    SHORT.replace('僕は', '兄は'), SHORT.replace('僕は', ''),
    SHORT.replace('返した。', '下書きした。'), SHORT.replace('返した。', '返した。あとで撤回した。'),
    SHORT.replace('用事がある', '雨だって聞いた'), SHORT.replace('美術館', '水族館'),
    SHORT.replace('行けない', '行けないかもしれない'), SHORT.replace('行けない', '行く'),
])
def test_short_name_does_not_override_the_actual_reply_or_invitation(changed):
    assert not comparison(*_spoken_anchors(NAMED, changed))


@pytest.mark.parametrize('mode', ['speaker', 'label', 'reason', 'action', 'partial', 'quote-of-other', 'source'])
def test_split_quotes_do_not_lose_node_attribution(mode):
    prepared, nodes = _spoken_anchors()
    node = nodes[1]
    lead, reply = node['units'][0]['evidence']
    if mode == 'speaker':
        node['perspective'] = 'OBSERVED_INTERACTION'
    elif mode == 'label':
        node['node_kind'] = 'SELF_POSITION'
    elif mode == 'reason':
        reply['quote'] = '明日は用事があるから'
    elif mode == 'action':
        reply['quote'] = '行けない'
    elif mode == 'partial':
        lead['quote'] = '美術館に誘われた'
    elif mode == 'quote-of-other':
        reply['field'] = 1
    elif mode == 'source':
        node['title'] = nodes[0]['title']
    assert not comparison(prepared, nodes)


TRY = '友人の奈緒に料理教室に誘われたとき、私は「生地を自分で練ってみたいから行く」と答えた。'
EARLY = '友人の奈緒に料理教室に誘われたとき、私は「朝から授業があるから今回は行けない」と返した。'


@pytest.mark.parametrize('start,action', [
    ('朝から', '生地を自分で練ってみたい'), ('午後から', '新しい道具を使ってみたい'),
    ('明日の夜から', '一度やってみたかった'), ('来週から', 'パンを焼いてみたい'),
])
def test_start_time_and_trial_auxiliary_are_not_extra_speakers_or_causes(start, action):
    one = TRY.replace('生地を自分で練ってみたい', action)
    two = EARLY.replace('朝から', start)
    item, = comparison(*_pair(one, two))
    assert [scene[0][0]['quote'] for scene in item['scenes']] == [one, two]
    assert f'「{action}から行く」' in item['visible']['description']
    assert f'「{start}授業があるから今回は行けない」' in item['visible']['description']


@pytest.mark.parametrize('reason', [
    '朝', '明日の朝', '午前中', '朝から', '朝から母が出かける', '朝から兄が作ってみたい',
    '朝から妹が仕事だって聞いた', '翌日から店長が休みって言った', '先週からたぶん忙しい',
    '午後から友人が来るらしい', '明日から都合がよければ行ける', '昼から予定があるから困る',
    '昨日から同僚が行くって聞いた', '姉から予定を聞いた', '朝から太郎さんが休む',
    '昨日から誰かが来るって聞いた', 'いいって聞いて作ってみたい', '忙しいって言ってみたい',
])
def test_time_does_not_excuse_a_missing_reason_or_another_voice(reason):
    assert not comparison(*_pair(TRY, EARLY.replace('朝から授業がある', reason)))


@pytest.mark.parametrize('changed', [
    TRY.replace('私は', '弟は'), TRY.replace('私は', ''),
    TRY.replace('から行く', 'から行きたい'), TRY.replace('から行く', 'から返事は待って'),
    TRY.replace('から行く', 'からたぶん行く'), TRY.replace('から行く', 'から行けたら行く'),
    TRY.replace('と答えた', 'と答えたかった'), TRY.replace('と答えた', 'と母が答えた'),
])
def test_trying_something_is_not_itself_consent(changed):
    assert not comparison(*_pair(changed, EARLY))


LIBRARY = '職場の人から朗読会に誘われた。私は「好きな詩の朗読を待ってたから参加する」と答えた。'
SHIFT = '職場の人からまた朗読会に誘われた。私は「夜勤と重なるから今回は欠席します」と返信した。'


def test_position_with_a_fully_witnessed_actual_reply_survives_reopening():
    rows = LIBRARY, SHIFT
    saved = _saved_projection(rows, rows, [s.partition('。')[0] for s in rows], positions=True)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert graph['overview']['title'] == '朗読会についての二つの返事'
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert '「好きな詩の朗読を待ってたから参加する」と答えました。' in text
        assert '「夜勤と重なるから今回は欠席します」と返信しました。' in text
        assert '参加しました' not in text and '欠席しました' not in text


def _full_positions(rows=(LIBRARY, SHIFT), separate=False):
    prepared, nodes = _pair(*rows)
    for i, (node, text) in enumerate(zip(nodes, rows, strict=True), 1):
        invite, _, reply = text.partition('。')
        quotes = [dict(field=i, quote=s) for s in (invite + '。', reply)]
        groups = [[q] for q in quotes] if separate else [quotes]
        node.update(node_kind='SELF_POSITION', title=invite, units=[
            dict(source_mode='RECORDED', unknowns=[], evidence=group,
                 fact=''.join(q['quote'] for q in group)) for group in groups])
    return prepared, nodes


@pytest.mark.parametrize('separate', [True, False])
def test_one_or_two_recorded_units_cover_both_sentences_in_order(separate):
    item, = comparison(*_full_positions(separate=separate))
    assert [scene[0][0]['quote'] for scene in item['scenes']] == [LIBRARY, SHIFT]


@pytest.mark.parametrize('mode', [
    'unconfirmed', 'plan', 'partial', 'fact', 'reversed', 'other_record', 'other_title', 'foreign',
])
def test_a_recorded_opinion_cannot_borrow_or_imply_a_reply(mode):
    prepared, nodes = _full_positions(separate=True)
    node = nodes[1]
    last = node['units'][-1]
    if mode == 'unconfirmed':
        last['unknowns'] = [dict(source_field=2, source_quote='欠席します')]
    elif mode == 'plan':
        last['source_mode'] = 'DECIDED_PLAN'
    elif mode == 'partial':
        last['fact'] = last['evidence'][0]['quote'] = '夜勤と重なるから今回は欠席します'
    elif mode == 'fact':
        last['fact'] = '夜勤と重なるから欠席したい。'
    elif mode == 'reversed':
        node['units'].reverse()
    elif mode == 'other_record':
        last['evidence'][0]['field'] = 1
    elif mode == 'other_title':
        node['title'] = nodes[0]['title']
    elif mode == 'foreign':
        node['perspective'] = 'OBSERVED_INTERACTION'
    assert not comparison(prepared, nodes)


@pytest.mark.parametrize('before,after', [
    ('職場の人', '近所の人'), ('職場の人', '職場の人たち'), ('朗読会', '合唱会'),
    ('私は', '妹は'), ('私は', ''), ('欠席します', '欠席したい'), ('欠席します', '欠席するかも'),
    ('欠席します', '欠席しますか'), ('欠席します', '参加します'), ('返信した', '返信しなかった'),
    ('返信した', '下書きした'), ('返信した', '言った'), ('返信した', '返信したいと思った'),
    ('夜勤と重なる', '休みって言ってた'), ('夜勤と重なる', '行くか迷ってた'),
    ('夜勤と重なる', '妹が困ってた'), ('夜勤と重なる', '代理で返事する'),
])
def test_position_needs_an_unambiguous_first_person_reply(before, after):
    assert not comparison(*_full_positions((LIBRARY, SHIFT.replace(before, after))))


@pytest.mark.parametrize('reply', ['参加できない', '出席しない', '出席できません', '参加しません'])
def test_explicit_first_person_in_a_temporal_clause(reply):
    rows = [s.replace('た。私は', 'たときに、私が').replace('欠席します', reply) for s in (LIBRARY, SHIFT)]
    item, = comparison(*_pair(*rows))
    assert f'私が「夜勤と重なるから今回は{reply}」と返信しました。' in item['visible']['description']


TOGETHER = '従妹に湖畔のキャンプに誘われた。私は「愛犬も一緒に連れて行けるから行く」と返した。'
ON_DUTY = '従妹からまた湖畔のキャンプに誘われた。私は「水曜日は当番だから今回は行かない」と答えた。'


def test_a_calendar_topic_and_an_object_are_not_alternative_speakers():
    rows = (TOGETHER, ON_DUTY)
    saved = _saved_projection(rows, rows, [s.partition('。')[0] for s in rows])
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert graph['overview']['title'] == '湖畔のキャンプについての二つの返事'
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert '「愛犬も一緒に連れて行けるから行く」と返しました。' in text
        assert '「水曜日は当番だから今回は行かない」と答えました。' in text
        assert text.count('従妹') == 2 and '参加しました' not in text


@pytest.mark.parametrize('person,object_reason,calendar_reason', [
    ('従兄', '猫も連れていける', '金曜は予定がある'),
    ('従姉', '楽器も持っていける', '土曜の午前中は仕事だ'),
    ('従弟', '自転車も持ち込める', '今度の日曜日も当番だ'),
    ('義姉', 'カメラも持って行ける', '来週の木曜は夜勤だ'),
    ('姪', 'ペットも同伴できる', '祝日は休めない'),
    ('従妹のユカ', 'テントも持参できる', '月曜日の夜は先約がある'),
    ('義弟', '愛猫も一緒に行ける', '朝は講義がある'),
    ('叔母', 'ペットも一緒に来られる', '夜は仕事だ'),
    ('伯父', '野菜も買える', '昼は会議がある'),
    ('いとこ', '教材も購入できる', '明日の午後は試験だ'),
])
def test_the_actual_reply_keeps_both_qualifications(person, object_reason, calendar_reason):
    first = TOGETHER.replace('従妹', person).replace('愛犬も一緒に連れて行ける', object_reason)
    second = ON_DUTY.replace('従妹', person).replace('水曜日は当番だ', calendar_reason)
    item, = comparison(*_full_positions((first, second), separate=True))
    assert [scene[0][0]['quote'] for scene in item['scenes']] == [first, second]
    assert item['scenes'][0][1] == f'「{object_reason}から行く」と返しました'
    assert item['scenes'][1][1] == f'「{calendar_reason}から今回は行かない」と答えました'


@pytest.mark.parametrize('before,after', [
    ('従妹', '従姉'), ('従妹', '従弟'), ('従妹', 'いとこ'), ('従妹', '従妹たち'),
    ('従妹', '従妹のミキ'), ('湖畔のキャンプ', '海辺のキャンプ'),
    ('私は', '従妹が'), ('私は', ''), ('私は', '私は従妹に代わって'),
    ('行かない', '行きたい'), ('行かない', '行くかも'), ('行かない', '未定'),
    ('と答えた', 'と答えるつもりだ'), ('と答えた', 'と答えたかった'),
    ('と答えた', 'と答えようか迷った'), ('と答えた', 'と答えた。翌日撤回した'),
])
def test_matching_the_calendar_does_not_invent_a_speaker_or_decision(before, after):
    assert not comparison(*_full_positions((TOGETHER, ON_DUTY.replace(before, after))))


@pytest.mark.parametrize('reason', [
    '水曜は従兄が休みだ', '金曜日は姪も遊びに来る', '日曜は同僚が担当する',
    '来週の土曜はユキが来る', '平日は友人も忙しい', '火曜は用事があるらしい',
    '日曜は晴れるかもしれない', '木曜は予定があるって聞いた', '週末は保留だ',
    '犬も連れていけたらいい', '犬も連れていけるって聞いた', '従姉も連れていける',
    '従妹も行ける', '土曜は従弟も持っていける', '猫も来る', '先生も持参できる',
    '日曜日は三浦さんが持っていける', '猫も一緒に連れて行けるかも',
    '妹も一緒に行ける', 'ユキも一緒に行ける', '猫も一緒に行けるらしい',
    '父も買える', '同僚も購入できる', '楽器も買えるなら行きたい',
    '午後は奈緒が来る', '夕方は子どもが忙しい', '朝は先生も買える',
])
def test_day_or_additive_particle_do_not_license_a_reported_or_uncertain_condition(reason):
    changed = TOGETHER.replace('愛犬も一緒に連れて行ける', reason)
    assert not comparison(*_full_positions((changed, ON_DUTY), separate=True))


def test_named_relatives_stay_distinct_even_when_the_activity_is_identical():
    first = TOGETHER.replace('従妹', '従妹のアキ')
    for person in ('従妹のユキ', '従姉のアキ', '同僚のアキ', '従妹'):
        assert not comparison(*_full_positions((first, ON_DUTY.replace('従妹', person))))


PENDING_REPLY = '同僚に読書会に誘われたとき、私は「来月の当番が決まっていないから返事は待って」と答えた。'
DEFINITE_REPLY = '同僚に読書会に誘われたとき、私は「作家に会いたいから行く」と返した。'


@pytest.mark.parametrize('confirmed', [DEFINITE_REPLY, DEFINITE_REPLY.replace('作家に会いたいから行く', '用事があるから行けない')])
@pytest.mark.parametrize('wait_phrase', ['返事は待って', '返事を少し待ってください'])
def test_reply_deferral_is_distinct_from_either_final_answer(confirmed, wait_phrase):
    pending = PENDING_REPLY.replace('返事は待って', wait_phrase)
    rows = (confirmed, pending)
    saved = _saved_projection(rows, [t.partition('、')[0] for t in rows], rows)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert len(graph['nodes']) == 2 and len(graph['edges']) == 1
        assert graph['edges'][0]['label'] == '返事の違い'
        assert f'「来月の当番が決まっていないから{wait_phrase}」と答えました。' in text
        assert graph['nodes'][1]['title'] == f'「来月の当番が決まっていないから{wait_phrase}」と答えました'
        assert '参加しました' not in text and '断りました' not in text


@pytest.mark.parametrize('before,after', [
    ('私は', '母は'), ('私は', ''), ('私は', '私は妹に代わり'),
    ('同僚に', '同級生に'), ('読書会', '上映会'), ('返事は待って', '待って'),
    ('返事は待って', '返事を待ってる'), ('返事は待って', '返事は待ってほしいかも'),
    ('返事は待って', '返事は待って、それともやめようか'),
    ('返事は待って', '返事は待ってくれたら行く'),
    ('返事は待って', '友達の返事は待って'), ('返事は待って', '返事を待ってと言われた'),
    ('返事は待って', 'うん、返事は待って'),
    ('と答えた', 'と断った'), ('と答えた', 'と言った'), ('と答えた', 'と書いたが消した'),
    ('と答えた', 'と答えるつもりだ'), ('と答えた', 'と答えた。あとで取り消した'),
    ('来月の当番が決まっていない', '弟が迷っている'), ('来月の当番が決まっていないから', ''),
])
def test_do_not_assume_a_request_to_wait(before, after):
    assert not comparison(*_pair(DEFINITE_REPLY, PENDING_REPLY.replace(before, after)))


def test_two_requests_to_wait_are_not_opposite_decisions():
    assert not comparison(*_pair(PENDING_REPLY, PENDING_REPLY.replace('返事は待って', '返事をちょっと待って')))
