"""Preserve why the writer used different means, and when no reason was given."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_media import (
    MEDIA_EDGE, PURPOSES_EDGE, comparison, preview, structures,
)
from test_analysis_activity_places import _field
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


DIARY = [('あとで検索したかったので、', 'スマホで日記を書いた。'),
         ('ゆっくり振り返りたかったので、', 'ノートに日記を書いた。')]
NOVEL = [('荷物を減らしたかったので、', '電子書籍で小説を読んだ。'),
         ('画面を見るのに疲れていたので、', '紙の本で小説を読んだ。')]
LIST = [('外出先で見返したかったので、', 'スマホに買い物リストをメモしました。'),
        ('家族にも見てほしかったので、', '冷蔵庫のホワイトボードに買い物リストをメモしました。')]
REVIEW = [('電車の中は混んでいた。', 'アプリで英単語を復習した。'),
          ('家では机が使えた。', '単語帳で英単語を復習した。')]
EXPENSES = [('あとで検索したかったので、', '家計簿アプリに支出を記録した。'),
            ('一週間の支出を見渡したかったので、', 'ノートに支出を記録した。')]
SCHEDULE = [('急いでいたので、', 'スマホに予定を記録した。'),
            ('一週間の予定を見渡したかった。', '手帳に予定を記録した。')]


@pytest.mark.parametrize('rows', [DIARY, NOVEL, LIST, REVIEW, SCHEDULE, EXPENSES])
@pytest.mark.parametrize('reverse', [False, True])
def test_media_keep_the_reasons_and_independent_notes_of_the_original_actions(rows, reverse):
    records = rows[::-1] if reverse else rows
    assert not any(r.get('activity_media') for r in _recorded_pairs(records, 'activity_times'))
    saved = _save(records, reading='activity_media')
    original = deepcopy(saved)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        edge, = graph['edges']
        assert edge['label'] == MEDIA_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        section, = graph['overview']['primary_structures']
        assert section['scope'] == 'across_records' and section['node_refs'] == graph['accessibility_linear_order']
        for node, (thought, action) in zip(graph['nodes'], records, strict=True):
            reason = thought.endswith('ので、')
            note = thought.removesuffix('ので、').removesuffix('。')
            medium = action.split('に')[0].split('で')[0]
            assert node['explanation'] == thought + action
            assert node['title'] == action.removesuffix('。').replace('メモしました', 'メモした')
            assert medium in body and note in body
            assert medium in node['summary'] and note in node['summary']
            assert medium in edge['explanation'] and note in edge['explanation']
            assert node['context'] == (['行動の理由' if reason else '一緒に書いたこと', note]
                                       if tier == 'premium' else [])
            if not reason:
                assert all(note + link not in body + node['summary'] + edge['explanation']
                           for link in ('ので', 'から', 'ため'))
        assert not any(s in body for s in ('家族も見ました', '検索しました', '振り返りました', '見渡せました', '記録した記録'))
        if rows == LIST and tier == 'premium':
            assert '誰が見るか' in body and '自分で外出先で' not in body
        if rows == NOVEL and tier == 'premium':
            assert '負担' in body
    assert original == saved
    saved['nodes'][0]['explanation'] = records[1][0] + records[0][1]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('text', [
    '日記を手帳に書いたのは、すぐに見返したかったからです。',
    'すぐに見返したくて、私は手帳に日記を書きました。',
    '私はすぐに見返したかったから、日記を手帳に書いた。',
])
def test_action_order_and_polite_forms(text):
    pair = comparison([text, ''.join(DIARY[0])])
    assert pair['choice_titles'] == ['手帳に日記を書いた', 'スマホで日記を書いた']
    assert pair['contexts'][0] == ['行動の理由', 'すぐに見返したかった']


@pytest.mark.parametrize('text', [
    '時間があったので、母が手帳に日記を書いた。',
    '私は時間があったので、弟は手帳に日記を書いた。',
    '急いでいたので、手帳に日記を書く予定だった。',
    '急いでいたので、手帳に日記を書かなかった。',
    '急いでいたので、手帳に日記を書いたと思う。',
    '急いでいたので、手帳に日記を書いた。訂正、書くつもりだった。',
    '急いでいたので、スマートフォンで日記を書いた。',
    '急いでいたので、ノートに予定を書いた。',
    '急いでいたので、ノートに日記を記録した。',
    '友達が「急いでいたので、手帳に日記を書いた」と言った。',
    '手帳に日記を書いてほしかった。',
])
def test_do_not_mix_people_aliases_objects_or_intentions(text):
    assert not comparison([''.join(DIARY[0]), text])


def test_complete_grounded_records_without_subsetting():
    fields = [_field(i + 1, i // 2 + 1, part, ('memo', 'memo_action')[i % 2])
              for i, part in enumerate(sum(DIARY, ()))]
    citations = {f['field']: [('RECORDED', f['text'])] for f in fields}

    def entries(rows=fields, roots=citations, occupied=()):
        return list(structures(dict(fields=rows), roots, set(occupied)))

    assert len(entries()) == 1
    assert not entries(occupied=[1])
    assert not entries(fields + [_field(5, 3, '急いでいたので、日記を手帳に書いた。')])
    for key in citations:
        assert not entries(roots={k: v for k, v in citations.items() if k != key})
        assert not entries(roots={**citations, key: [('PERSON_WISH', fields[key - 1]['text'])]})
    for change in (dict(fragment_is_complete_field=False), dict(source_role='SUPPLEMENTAL_ANSWER')):
        assert not entries(fields[:-1] + [dict(fields[-1], **change)])


@pytest.mark.parametrize('first,second', [
    ('スマホ', 'スマホの日記アプリ'), ('PC', 'パソコン'), ('ホワイトボード', '冷蔵庫のホワイトボード'),
])
def test_two_ways_of_naming_the_same_tool_do_not_prove_a_difference(first, second):
    assert not comparison([f'急いでいたので、{first}で日記を書いた。', f'時間があったので、{second}で日記を書いた。'])


@pytest.mark.parametrize('note', ['家では机が使えました', '電車は混んでいました', '時間がありませんでした',
                                   'あとで見返したかったです', '時間がありました'])
def test_separate_polite_thoughts_keep_their_own_words_and_do_not_become_reasons(note):
    pair = comparison([f'{note}。私は単語帳で英単語を復習しました。', ''.join(REVIEW[0])])
    assert pair['contexts'][0] == ['一緒に書いたこと', note]
    for value in (pair['description'], pair['detail']):
        assert '「' + note + '」' in value
        assert note + 'ので' not in value


@pytest.mark.parametrize('records, tool, item', [
    ([('外出先で見返したかったので、', 'スマホに予定をメモした。'),
      ('家族にも見てほしかったので、', 'スマホに予定をメモした。')], 'スマホ', '予定'),
    ([('あとで検索したかったので、', 'パソコンで原稿を書いた。'),
      ('ゆっくり振り返りたかったので、', 'パソコンで原稿を書いた。')], 'パソコン', '原稿'),
    ([('すぐに検索したかったので、', '家計簿アプリに支出を記録しました。'),
      ('家族にも見てほしかったので、', '支出を家計簿アプリに記録した。')], '家計簿アプリ', '支出'),
])
@pytest.mark.parametrize('reverse', [False, True])
def test_same_tool_and_action_preserve_each_explicit_aim(records, tool, item, reverse):
    if reverse:
        records = records[::-1]
    entry, = _recorded_pairs(records, 'activity_media')
    assert entry['shared_action'] and not entry['comparison']
    saved = _save(records, reading='activity_media')
    original = deepcopy(saved)
    aims = [thought.removesuffix('ので、') for thought, _ in records]
    bodies = {}
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        bodies[tier] = body
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        edge, = graph['edges']
        assert edge['label'] == PURPOSES_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        assert [n['title'] for n in graph['nodes']] == aims
        for n, row, aim in zip(graph['nodes'], records, aims, strict=True):
            assert n['explanation'] == ''.join(row)
            assert n['context'] == (['行動の理由', aim] if tier == 'premium' else [])
            for text in (n['summary'], edge['explanation'], body):
                assert all(word in text for word in (tool, item, aim))
                assert not any(result in text for result in ('家族が見た', '検索しました', '振り返りました'))
    assert bodies['plus'] != bodies['premium']
    assert original == saved
    saved['nodes'][0]['explanation'] = ''.join(records[1])
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('second', [
    'あとで見返したかったので、スマホに予定をメモした。',
    'あとで読み返したかったので、スマホに予定をメモした。',
    'すぐに確認したかったので、予定をスマホにメモしました。',
    '家族にも見てほしかった。スマホに予定をメモした。',
    '家族にも見てほしかったので、スマートフォンに予定をメモした。',
    '家族にも見てほしかったので、スマホのメモアプリに予定をメモした。',
    '家族にも見てほしかったので、母がスマホに予定をメモした。',
    '家族にも見てほしかったので、スマホに予定をメモしなかった。',
    '家族にも見てほしかったので、スマホに予定をメモするつもりだった。',
    '家族にも見てほしかったので、スマホに予定をメモした。訂正、メモはしなかった。',
    '家族にも見てほしかったので、スマホに献立をメモした。',
])
def test_rewording_or_an_unconfirmed_action_does_not_establish_a_new_aim(second):
    assert not comparison(['外出先で見返したかったので、スマホに予定をメモした。', second])


@pytest.mark.parametrize('open_fields', [(), (1,), (3,), (1, 3)])
def test_pending_thoughts_can_prompt_review_but_only_resolved_ones_support_the_map(open_fields):
    from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
    from test_analysis_named_contacts import _prepare
    from test_analysis_occurrence_v17_record_owners import packet
    from test_analysis_v24_direct_capacity_recovery import bind_reply

    action = 'パソコンで原稿を書いた。'
    records = [(thought, action) for thought, _ in DIARY]
    prepared = _prepare(records)
    raw = packet(prepared, [[[(1, records[0][0]), (2, action)], [(2, action)]],
                            [[(3, records[1][0]), (4, action)]]])
    plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
    messages = core.semantic_node_local_v4_wire_messages(prepared, 'NODES', plan=plan)
    _, _, raw = bind_reply(messages)
    for i, (thought, _) in enumerate(records):
        raw['nodes'][f'n{i + 1}']['units']['u1']['unknowns'] = [
            dict(source_field=2 * i + 1, source_quote=thought)]
    nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
    original = deepcopy(nodes)
    messages = core.semantic_node_local_v4_wire_messages(prepared, 'RELATIONS', plan=plan, nodes=nodes)
    reading, guided = next(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, nodes, messages))
    assert reading == 'activity_media' and nodes == original
    _, _, reply = bind_reply(guided)
    reply['primary_structures'] = []
    review = core._semantic_qualification_candidates(core._semantic_v4_join(plan, nodes), predicate_cues=True)
    assert len(review) == 2
    reply['qualification_review'] = {
        key: (dict(status='OPEN', source_quote=u['source_quote']) if u['source_field'] in open_fields
              else dict(status='STATED')) for key, u in review.items()}
    retained = []
    core.semantic_node_local_v4_relations(prepared, plan, nodes, reply, ordinary_reading=reading, retained_axes=retained)
    assert nodes == original
    assert any(raw.get('witnessed_ordinary_structure', {}).get('activity_media')
               for _, raw in retained) == (not open_fields)
    text = json.dumps(retained, ensure_ascii=False)
    for i, (thought, _) in enumerate(records):
        assert (thought.removesuffix('ので、') in text) == (2 * i + 1 not in open_fields)


def test_media_review_does_not_reinterpret_an_action_a_fragment_or_someone_elses_words():
    fields = [_field(i + 1, i // 2 + 1, part, ('memo', 'memo_action')[i % 2])
              for i, part in enumerate(sum(DIARY, ()))]
    material = dict(fields=fields)
    thought, action = [dict(source_field=f['field'], source_quote=f['text']) for f in fields[:2]]
    unit = dict(source_mode='RECORDED', unknowns=[thought],
                evidence=[dict(field=f['field'], quote=f['text']) for f in fields[:2]])

    def pending(perspective='SELF', **changes):
        nodes = [dict(perspective=perspective, units=[dict(unit, **changes)])]
        before = deepcopy(nodes)
        result = preview(material, nodes)
        assert nodes == before
        return result[0]['units'][0]['unknowns']

    assert not pending()
    assert pending('OBSERVED_INTERACTION') == [thought]
    assert pending(source_mode='PERSON_WISH') == [thought]
    assert pending(unknowns=[action]) == [action]
    assert pending(unknowns=[thought, action]) == [thought, action]
    assert pending(evidence=unit['evidence'][1:]) == [thought]
    assert pending(unknowns=[dict(thought, source_quote='検索したかった')])
    fields[0]['fragment_is_complete_field'] = False
    assert pending() == [thought]
