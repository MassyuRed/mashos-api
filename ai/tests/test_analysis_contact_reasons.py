"""The channel and its stated reason are not evidence of an answer."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.contact_reasons import (
    METHOD_EDGE, REASON, comparison, read, structures, verified_contact,
)
from test_analysis_consultation_turns import _save


MOVE = '待ち合わせの場所が変わったので、私は妹に電話をかけた。'
LATE = '僕が兄にメッセージを送ったのは、もう夜遅かったからだ。'
NOTE = '私は集合時刻を文字で残したかったので、父にメールを送った。'
CALL = '急ぎの用件だったので、私は姉に電話した。'
MESSAGE = '夜遅い時間だったので、私は姉にメッセージを送った。'
REPLY = '私はすぐに返事がほしかったので、母に電話をかけた。'
VOICE = '私は声を聞きたかったので、母に電話をかけた。'


@pytest.mark.parametrize('fields,reason,action,polite', [
    ((MOVE, ''), '待ち合わせの場所が変わった', '妹に電話をかけた', '妹に電話をかけました'),
    ((LATE, ''), 'もう夜遅かった', '兄にメッセージを送った', '兄にメッセージを送りました'),
    ((NOTE, ''), '集合時刻を文字で残したかった', '父にメールを送った', '父にメールを送りました'),
    ((CALL, ''), '急ぎの用件だった', '姉に電話した', '姉に電話しました'),
    ((MESSAGE, ''), '夜遅い時間だった', '姉にメッセージを送った', '姉にメッセージを送りました'),
    ((REPLY, ''), 'すぐに返事がほしかった', '母に電話をかけた', '母に電話をかけました'),
    ((VOICE, ''), '声を聞きたかった', '母に電話をかけた', '母に電話をかけました'),
    (('急ぎだったため、', '私は祖父に電話をかけました。'), '急ぎだった', '祖父に電話をかけた', '祖父に電話をかけました'),
    (('私は会議の時間が変わったので、', '同僚にメールを送った。'), '会議の時間が変わった', '同僚にメールを送った', '同僚にメールを送りました'),
    (('', 'わたしは起こしたくなかったから、叔母にLINEを送った。'), '起こしたくなかった', '叔母にLINEを送った', '叔母にLINEを送りました'),
])
def test_reason_and_recipient_survive_plan_changes_without_inventing_an_answer(fields, reason, action, polite):
    saved = _save([fields], reading='contact_reasons')
    stored = json.loads(json.dumps(saved, ensure_ascii=False))
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(stored, tier)
        node, = graph['nodes']
        section, = graph['overview']['primary_structures']
        assert section['scope'] == 'in_this_record' and section['node_refs'] == [node['node_ref']]
        assert node['evidence_badge_count'] == 1 and not graph['edges']
        assert node['explanation'] == ''.join(fields)
        assert node['title'] == f'{reason}ので、{action}'
        for unsupported in ('返事が来た', '電話に出た', 'つながった', '伝わった', '読んだ', '声を聞けた',
                            '眠っていた', '文字で残せた', 'いつも', '性格', '傾向'):
            assert unsupported not in str(graph) + body
        if tier == 'premium':
            assert node['context'] == [REASON, reason]
            assert node['summary'] == f'{action}のは、{reason}からです。' and body.endswith(node['summary'])
        else:
            assert not node['context'] and body.endswith(f'{polite}。{reason}からです。')
    assert stored == saved


@pytest.mark.parametrize('notes', [(CALL, MESSAGE), (MESSAGE, CALL), (VOICE, REPLY), (REPLY, VOICE)])
def test_same_recipient_with_same_or_different_method_keeps_each_reason_with_the_correct_event(notes):
    saved = _save([(n, '') for n in notes], reading='contact_reasons')
    original = deepcopy(saved)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert plus['edges'] == premium['edges']
    edge, = plus['edges']
    assert edge['label'] == METHOD_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
    assert [edge['from_ref'], edge['to_ref']] == plus['accessibility_linear_order']
    if CALL in notes:
        assert '急ぎの用件だったので、姉に電話しました。' in brief
        assert '夜遅い時間だったので、姉にメッセージを送りました。' in brief
        assert '姉に電話したのは、急ぎの用件だったからです。' in detail
        assert '姉にメッセージを送ったのは、夜遅い時間だったからです。' in detail
    else:
        assert 'どちらの場面でも母に電話をかけました。' in brief
        assert 'すぐに返事がほしかったので、母に電話をかけました。' in detail
        assert '声を聞きたかったので、母に電話をかけました。' in detail
        assert '方法は、二つの場面で異なりました' not in brief
    for graph in (plus, premium):
        for i, (note, node) in enumerate(zip(notes, graph['nodes'], strict=True)):
            reason, action = note.replace('私は', '').removesuffix('。').split('ので、')
            other = notes[1 - i].replace('私は', '').split('ので、')[0]
            assert node['title'] == f'{reason}ので、{action}' and other not in str(node)
            assert node['explanation'] == note and node['evidence_badge_count'] == 1
            assert node['context'] == ([REASON, reason] if graph is premium else [])
    assert saved == original
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('text,negative', [
    ('急ぎの用件だったので、私は姉に電話をかけたが、つながらなかった。', 'つながらなかった'),
    ('声を聞きたかったので、母に電話したけど、繋がらなかった。', '繋がらなかった'),
    ('すぐに返信がほしかったので、私は兄にメールを送ったが、返信はまだ来ていない。', '返信はまだ来ていない'),
    ('急いでいたので、父にLINEを送ったが、返事は来なかった。', '返事は来なかった'),
])
def test_an_explicit_unanswered_contact_is_preserved_without_an_explanation_for_the_other_person(text, negative):
    saved = _save([(text, '')], reading='contact_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        node, = graph['nodes']
        assert node['explanation'] == text and negative in node['title'] and negative in body
        assert all(term not in body + str(node) for term in ('無視', '忙しかった', '拒否', '寝ていた', '未読'))


def test_different_recipients_are_not_two_methods_of_contacting_the_same_person():
    notes = CALL, MESSAGE.replace('姉に', '妹に')
    assert not comparison(notes)
    saved = _save([(n, '') for n in notes], reading='contact_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert [n['explanation'] for n in graph['nodes']] == list(notes)
        assert not graph['edges'] and '姉に電話' in body and '妹にメッセージ' in body


def test_repeated_verb_or_spelling_variants_do_not_create_a_reason_difference():
    alternate = REPLY.replace('ほしかった', '欲しかった').replace('電話をかけた', '電話しました')
    assert read(alternate)
    assert not comparison((REPLY, alternate))
    assert not comparison((VOICE, VOICE))
    assert not comparison((CALL, LATE))


def test_a_third_episode_does_not_disappear_into_a_two_way_comparison():
    notes = [CALL, MESSAGE, NOTE.replace('父に', '姉に')]
    saved = _save([(n, '') for n in notes], reading='contact_reasons')
    graph, body = map_projection_for_plan(saved, 'premium')
    assert [n['explanation'] for n in graph['nodes']] == notes and not graph['edges']
    assert len(graph['overview']['primary_structures']) == 3
    for reason in ('急ぎの用件だった', '夜遅い時間だった', '集合時刻を文字で残したかった'):
        assert reason in body


@pytest.mark.parametrize('text', [
    CALL.replace('私は', '従兄弟が'), CALL.replace('私は', '母は'), CALL.replace('私は', '明日は'),
    CALL.replace('ので、', '。'), CALL.replace('ので、', 'ときに、'), CALL.replace('ので、', 'らしいので、'),
    CALL.replace('電話した', '電話をかけたかった'), CALL.replace('電話した', '電話しなかった'),
    CALL.replace('電話した', '電話しようとした'), CALL.replace('電話した', '電話したかもしれない'),
    CALL.replace('電話した', '電話すると決めた'), CALL.replace('電話した', '電話する予定だ'),
    CALL.replace('電話した', '電話してほしいと頼んだ'), CALL.replace('電話した', '電話したと聞いた'),
    CALL.replace('姉に電話した', '姉から電話が来た'), CALL + '訂正、連絡したのは兄だった。',
    CALL.replace('姉に', '姉と弟に'), CALL.replace('姉に', '姉が弟に'),
    '「' + VOICE + '」と弟が話した。', '例として、' + VOICE, 'もし' + VOICE,
    LATE.replace('僕が', '上司が'), LATE.replace('送った', '送ろうとした'),
    LATE.replace('からだ。', 'からかもしれない。'), LATE.replace('からだ。', 'と聞いたからだ。'),
    NOTE.replace('メールを送った', 'メールの下書きを保存した'), NOTE.replace('送った', '送れていない'),
    NOTE.replace('送った', '送ったが、つながらなかった'), NOTE.replace('送った', '送ったが、妹から返事が来なかった'),
    REPLY.replace('返事がほしかった', '母が返事を欲しがっていた'),
    REPLY.replace('母に電話をかけた', '弟が母に電話をかけた'),
    '私は母の声を聞きたかったので、兄に電話をかけた。', '父は急いでいたので、母に電話した。',
])
def test_indirect_unfinished_hypothetical_or_other_speaker_is_not_the_recorded_contact(text):
    assert not read(text)


def _fields():
    return [dict(field=i, record=1, field_path=path, source_role='ORIGINAL_INPUT', text=text)
            for i, (path, text) in enumerate([('memo', '声を聞きたかったので、'), ('memo_action', '私は母に電話した。')], 1)]


def _entries(fields, citations=None, occupied=()):
    return list(structures(dict(fields=fields), citations or {f['field']: [('RECORDED', f['text'])] for f in fields},
                           set(occupied)))


@pytest.mark.parametrize('update', [
    dict(field=1), dict(record=2), dict(source_role='USER_DEEP_INSIGHT_ANSWER'),
    dict(fragment_is_complete_field=False), dict(field_path='memo'),
    dict(text='明日母に電話する予定だ。'), dict(text='妹が母に電話した。'),
])
def test_both_original_fields_are_required_for_one_contact(update):
    fields = _fields()
    entry, = _entries(fields[::-1])
    assert entry['scenes'][0][0] == [dict(field=f['field'], quote=f['text']) for f in fields]
    assert not _entries(fields, occupied={1})
    fields[-1].update(update)
    assert not _entries(fields)


@pytest.mark.parametrize('mode', [None, 'PERSON_WISH', 'PERSON_JUDGMENT', 'DECIDED_PLAN'])
def test_only_a_fully_recorded_contact_is_an_actual_action(mode):
    fields = _fields()
    why, action = [f['text'] for f in fields]
    origins = {1: [('RECORDED', why)], 2: [('RECORDED', action)] * 2}
    assert _entries(fields, origins)
    assert not _entries(fields, {1: [('RECORDED', why)]})
    assert not _entries(fields, {1: [('RECORDED', why)], 2: [('RECORDED', action[:-2])]})
    assert not _entries(fields, {1: [('RECORDED', why)], 2: [(mode, action)]})
    origins[2].append((mode, action))
    assert not _entries(fields, origins)


def test_rereading_checks_the_complete_source_and_recipient():
    saved = _save([(MOVE, '')], reading='contact_reasons')
    node, = saved['nodes']
    axis, = saved['overview']['primary_structures']
    assert verified_contact(axis, node)
    assert not verified_contact(axis, dict(node, perspective='OTHER'))
    assert not verified_contact(axis, dict(node, evidence_badge_count=0))
    assert not verified_contact(axis, dict(node, explanation=MOVE.replace('妹に', '兄に')))
    assert not verified_contact(dict(axis, title='兄に電話をかけた理由'), node)
