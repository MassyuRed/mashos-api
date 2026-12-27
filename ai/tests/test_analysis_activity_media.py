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


CLEAN = [('音を立てたくなかったので、', 'ほうきで床を掃除した。'),
         ('細かいごみも取りたかったので、', '掃除機で床を掃除した。')]
STEAM = [('洗い物を減らしたかったので、', '電子レンジで野菜を蒸した。'),
         ('一度にたくさん蒸したかったので、', '蒸し器で野菜を蒸した。')]
RICE = [('炊き上がりの時間を予約したかったので、', '炊飯器でご飯を炊いた。'),
        ('おこげを作りたかったので、', '土鍋でご飯を炊いた。')]
SEPARATE = [('家族が寝ていた。', 'ほうきで床を掃除した。'),
            ('時間がなかった。', '掃除機で床を掃除した。')]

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


@pytest.mark.parametrize('rows', [DIARY, NOVEL, LIST, REVIEW, SCHEDULE, EXPENSES, CLEAN, STEAM, RICE, SEPARATE])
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
        assert not any(s in body for s in ('家族も見ました', '検索しました', '振り返りました', '見渡せました', '記録した記録',
                                            'ごみを取れました', '洗い物が減りました', 'おこげができました'))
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


@pytest.mark.parametrize('second', [
    '細かいごみも取りたかったので、母が掃除機で床を掃除した。',
    '細かいごみも取りたかったので、掃除機で廊下を掃除した。',
    '細かいごみも取りたかったので、掃除機で床を掃除する予定だった。',
    '細かいごみも取りたかったので、掃除機で床を掃除しなかった。',
    '細かいごみも取りたかったので、掃除機で床を掃除したと思う。',
    '細かいごみも取りたかったので、掃除機で床を掃除した。訂正、しなかった。',
    '細かいごみも取りたかったので、箒で床を掃除した。',
    '急いでいたので、ほうきで床を掃除した。',
    'おこげを作りたかったので、掃除機で床を掃除した。',
    'あとで検索したかったので、掃除機で床を掃除した。',
    '友人は「細かいごみも取りたかったので、掃除機で床を掃除した」と言った。',
])
def test_a_household_tool_does_not_prove_the_person_target_action_or_reason(second):
    assert not comparison([''.join(CLEAN[0]), second])


@pytest.mark.parametrize('action, first, second', [
    ('野菜を蒸した', '電子レンジ', 'レンジ'), ('野菜を蒸した', '蒸し器', 'せいろ'),
    ('ご飯を炊いた', '鍋', '土鍋'), ('ご飯を炊いた', '電気圧力鍋', '圧力鍋'),
    ('床を掃除した', 'ロボット掃除機', '掃除機'), ('床を掃除した', '雑巾', 'ぞうきん'),
])
def test_a_generic_name_and_a_specific_one_may_be_the_same_tool(action, first, second):
    assert not comparison([f'急いでいたので、{first}で{action}。', f'時間があったので、{second}で{action}。'])

def test_only_a_duplicate_wish_under_the_same_recorded_action_can_be_set_aside():
    from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
    from test_analysis_named_contacts import _prepare

    prepared = _prepare(CLEAN)
    material = json.loads(prepared.material_json)
    roots = [dict(field=f['field'], quote=f['text']) for f in material['fields']]
    choice = dict(source_mode='RECORDED', unknowns=[], evidence=roots[:2])
    wish = dict(source_mode='PERSON_WISH', unknowns=[], evidence=roots[:1])
    other = dict(source_mode='RECORDED', unknowns=[], evidence=roots[2:])

    def eligible(*units, extra=(), speaker='SELF'):
        nodes = [dict(node_id='n1', perspective=speaker, units=list(units)),
                 dict(node_id='n2', perspective='SELF', units=[other, *extra])]
        entries = ordinary_structure_candidates(prepared, material, nodes,
                                                  **core._ordinary_reading_options('activity_media'))
        return any(entry.get('activity_media') for entry in entries)

    assert eligible(choice, wish)
    assert eligible(wish, choice)
    assert eligible(dict(choice, evidence=choice['evidence'][::-1]), wish)
    assert not eligible(wish)
    assert not eligible(choice, extra=[wish])
    assert not eligible(choice, wish, speaker='OBSERVED_INTERACTION')
    assert not eligible(choice, dict(wish, evidence=roots[1:2]))
    assert not eligible(choice, dict(wish, evidence=roots[:2]))
    assert not eligible(choice, dict(wish, evidence=[dict(field=1, quote='音を立てたくなかった')]))
    assert not eligible(choice, dict(wish, source_mode='DECIDED_PLAN'))
    assert not eligible(choice, dict(wish, unknowns=[dict(source_field=1, source_quote=CLEAN[0][0])]))
    assert not eligible(dict(choice, unknowns=[dict(source_field=2, source_quote=CLEAN[0][1])]), wish)
    assert not eligible(dict(choice, evidence=roots[1:2]), wish)


def test_household_choices_keep_negative_intent_and_distinguish_it_from_a_result():
    rows = [('音を立てたくなくて、', '私は床をほうきで掃除しました。'),
            ('細かいごみも取りたくて、', '掃除機で床を掃除しました。')]
    saved = _save(rows, reading='activity_media')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert '音を立てたくなかった' in body and '細かいごみも取りたかった' in body
        assert [n['title'] for n in graph['nodes']] == ['ほうきで床を掃除した', '掃除機で床を掃除した']
        assert [n['explanation'] for n in graph['nodes']] == [''.join(row) for row in rows]
        assert '音を立てたかった' not in body and '音を立てずに' not in body
        assert 'ごみも取れ' not in body

GOALS = [
    [('出先でも確認できるように、', 'スマホに持ち物をメモした。'),
     ('家族にも見てもらうために、', 'ホワイトボードに持ち物をメモした。')],
    [('子どもを起こさないように、', 'モップで廊下を掃除した。'),
     ('ほこりを吸い取るために、', '掃除機で廊下を掃除した。')],
    [('電車の中で復習するために、', 'アプリで英単語を勉強した。'),
     ('苦手な単語を覚えるために、', '単語帳で英単語を勉強した。')],
    [('手帳に予定を書いた。一週間の予定を見渡すためだ。', ''),
     ('スマホに予定を書いた。外出先で確認できるようにするためだ。', '')],
]


@pytest.mark.parametrize('records', GOALS)
@pytest.mark.parametrize('reverse', [False, True])
def test_explicit_purpose_in_either_order_stays_a_goal_in_text_and_diagram(records, reverse):
    if reverse:
        records = records[::-1]
    saved = _save(records, reading='activity_media')
    pair = comparison([''.join(row) for row in records])
    original = deepcopy(saved)
    bodies = []
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        bodies.append(body)
        edge, = graph['edges']
        assert edge['label'] == MEDIA_EDGE
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        for index, node in enumerate(graph['nodes']):
            kind, goal = pair['contexts'][index]
            assert kind == '行動の目的'
            assert node['explanation'] == ''.join(records[index])
            assert node['title'] == pair['choice_titles'][index]
            assert node['context'] == ([kind, goal] if tier == 'premium' else [])
            for text in (body, node['summary'], edge['explanation']):
                assert goal.removesuffix('ために') in text
                assert not any(word in text for word in (
                    'ためにので', 'ようにから', '見てもらえた', '確認できました', '起こさずに済', '覚えました'))
    assert bodies[0] != bodies[1] and saved == original
    saved['nodes'][0]['explanation'] = ''.join(records[1])
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')

@pytest.mark.parametrize('text', [
    '子どもを起こさないように、母がモップで廊下を掃除した。',
    '子どもを起こさないように、モップで廊下を掃除しなかった。',
    '子どもを起こさないように、モップで廊下を掃除する予定だった。',
    '子どもを起こさないように、モップで廊下を掃除したい。',
    '子どもを起こさないように、モップで廊下を掃除した。訂正、していない。',
    '子どもを起こさないように、モップで階段を掃除した。',
    'モップで廊下を掃除した。子どもが起きなかった。',
    'モップで廊下を掃除した。子どもを起こさないためかもしれない。',
    'モップで廊下を掃除した。子どもを起こさないようにするためだと聞いた。',
    'ほこりを吸い取るために、掃除機で廊下を掃除した。',
    '外出先で確認できるように、モップで廊下を掃除した。',
])
def test_an_intent_or_an_outcome_cannot_replace_the_owners_explicit_choice(text):
    assert not comparison([text, ''.join(GOALS[1][1])])


def test_postposed_purpose_needs_both_sentences_and_no_disputed_or_missing_source():
    fields = [_field(i, i, row[0], 'memo') for i, row in enumerate(GOALS[-1], 1)]
    roots = {i: [('RECORDED', part + '。') for part in field['text'].rstrip('。').split('。')]
             for i, field in enumerate(fields, 1)}

    def eligible(first):
        return list(structures(dict(fields=fields), dict(roots) | {1: first}, set()))

    assert eligible(roots[1])
    assert not eligible(roots[1][:1])
    assert not eligible(roots[1][1:])
    assert not eligible([('PERSON_WISH', roots[1][0][1]), roots[1][1]])
    assert not eligible([roots[1][0], (None, roots[1][1][1])])
    assert not eligible([roots[1][0], roots[2][1]])
    assert not eligible([roots[1][0], ('RECORDED', '予定を見渡すためだ。')])


def test_explicit_goal_and_separate_note_do_not_share_an_explanation():
    result = comparison([''.join(GOALS[1][0]), '時間がなかった。掃除機で廊下を掃除した。'])
    assert result['contexts'] == [['行動の目的', '子どもを起こさないように'], ['一緒に書いたこと', '時間がなかった']]
    for text in (result['description'], result['detail']):
        assert '「時間がなかった」' in text and '時間がなかったので' not in text
    assert not comparison(['漢字を覚えるために、ノートで英単語を勉強した。', ''.join(GOALS[2][0])])
    assert not comparison(['今週の支出を確認するために、ノートに予定を書いた。', GOALS[3][1][0]])

# The same comparison must survive the thought/action field boundary
# without mistaking a hope (or somebody else's action) for a result.
THOUGHTS = [
    [('あとで見返したいと思って、', 'スマホに献立をメモしました。'),
     ('家族にも見てほしいと思って、', '冷蔵庫のホワイトボードに献立をメモしました。')],
    [('荷物を軽くしたいと思い、', '電子書籍で漫画を読みました。'),
     ('画面を見たくないと思い、', '文庫本で漫画を読みました。')],
    [('洗い物を増やしたくないと思って、', '電子レンジでじゃがいもを蒸した。'),
     ('一度にたくさん蒸したいと思って、', 'せいろでじゃがいもを蒸した。')],
]


@pytest.mark.parametrize('records,focus', [
    (THOUGHTS[0], '誰が見るか'), (THOUGHTS[1], '負担'), (THOUGHTS[2], '後片付け'),
    (GOALS[0], '誰が見るか'), (GOALS[1], '子どもの眠り'), (GOALS[2], '移動中に復習'),
    (GOALS[3], '出先で確かめたい'),
])
@pytest.mark.parametrize('reverse', [False, True])
def test_read_the_difference_behind_a_choice_only_after_matching_the_saved_evidence(records, focus, reverse):
    if reverse:
        records = records[::-1]
    saved = _save(records, reading='activity_media')
    original = deepcopy(saved)
    pair = comparison([''.join(row) for row in records])
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, text)
        assert text == graph['overview']['summary']
        assert (focus in text) == (tier == 'premium')
        edge, = graph['edges']
        for node, row, context in zip(graph['nodes'], records, pair['contexts'], strict=True):
            assert node['explanation'] == ''.join(row)
            assert node['context'] == (context if tier == 'premium' else [])
            for part in (node['summary'], text, edge['explanation']):
                assert context[1].removesuffix('ために') in part
                assert not any(x in part for x in ('と書いています', '確認できました', '家族も見た', '洗い物が減った',
                                                   '画面を見たかった', '洗い物を増やしたかった', '目的は「'))
    assert saved == original
    # Changing only a reason must not make the new reading available.
    saved['nodes'][0]['explanation'] = ''.join(records[1])
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('text', [
    '家族にも見てほしいと思って、母がノートに献立をメモしました。',
    '家族にも見てほしいと思って、ノートに献立をメモしなかった。',
    '家族にも見てほしいと思って、ノートに献立をメモすることにしました。',
    '家族にも見てほしいと思った。ノートに献立をメモしました。',
    '妹は家族にも見てほしいと思って、ノートに献立をメモした。',
    '家族にも見てほしいと思って、ノートに献立をメモした。訂正、メモしなかった。',
    '家族にも見てほしいと思って、ノートに予定をメモしました。',
    '家族にも見てほしいと思って、スマートフォンに献立をメモしました。',
    '今週の支出を確認したいと思って、ノートに献立をメモしました。',
    '荷物を減らしたいと思って、ノートに献立をメモしました。',
    '時間があったと思って、ノートに献立をメモしました。',
])
def test_a_thought_cannot_supply_a_missing_action_or_another_persons_reason(text):
    assert not comparison([''.join(THOUGHTS[0][0]), text])


TOPIC_PAIRS = [
    [('出先で確認したいと思ったので、', 'スマホに予定をメモした。', ['仕事']),
     ('家族にも見てほしいと思ったので、', 'ホワイトボードに予定をメモした。', ['趣味'])],
    [('荷物を軽くしたいと思ったから、', 'タブレットで資料を読みました。', ['学習']),
     ('画面を見たくないと思ったから、', '紙の本で資料を読みました。', ['仕事'])],
    [('電車の中で復習したいと思ったので、', 'アプリで英単語を復習した。', ['学習']),
     ('ゆっくり復習したいと思ったので、', '単語帳で英単語を復習した。', ['趣味', '学習'])],
]

def _save_topics(monkeypatch, entries):
    from test_analysis_named_contacts import OWNER, source_snapshot, maps, core
    import test_analysis_consultation_turns as turns

    def prepare(records):
        snapshot = source_snapshot(len(records), tier='plus')
        for row, (memo, action, topics) in zip(snapshot['members'], entries, strict=True):
            row['original'].update(memo=memo, memo_action=action, category=topics,
                                   emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
        return maps.prepare_semantic_map(OWNER, snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')

    monkeypatch.setattr(turns, '_prepare', prepare)
    return turns._save([(memo, action) for memo, action, _ in entries], reading='activity_media')


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('entries,subjects,focus', [
    (TOPIC_PAIRS[0], ['仕事の予定', '趣味の予定'], '誰が見るか'),
    (TOPIC_PAIRS[1], ['学習用の資料', '仕事の資料'], '負担'),
    (TOPIC_PAIRS[2], ['英単語の学習', '単語帳'], '復習のペース'),
])
def test_each_original_topic_follows_its_own_choice_and_never_supplies_the_reason(
        monkeypatch, entries, subjects, focus, reverse):
    if reverse:
        entries, subjects = entries[::-1], subjects[::-1]
    saved = _save_topics(monkeypatch, entries)
    before = deepcopy(saved)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        assert (focus in body) == (tier == 'premium')
        edge, = graph['edges']
        for n, (memo, action, topics), subject in zip(graph['nodes'], entries, subjects, strict=True):
            assert n['explanation'] == memo + action
            assert subject in n['title'] and subject in n['summary']
            assert subject in body and subject in edge['explanation']
            if len(topics) > 1:
                assert '趣味' not in body + n['title'] + n['summary']
                assert '学習' not in n['title'] + n['summary']
        assert not any(word in body + json.dumps(graph, ensure_ascii=False)
                       for word in ('学校', '職場', '上司', '趣味だから', '仕事だから', '家族が見た', '画面を見たかった'))
    assert saved == before
    saved['nodes'][0]['title'] = saved['nodes'][1]['title']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_swapping_only_topics_does_not_move_the_reason_or_the_medium(monkeypatch):
    original = TOPIC_PAIRS[0]
    alternate = [(m, a, other[2]) for (m, a, _), other in zip(original, original[::-1], strict=True)]
    for seq, first, second in [(original, '仕事', '趣味'), (alternate, '趣味', '仕事')]:
        saved = _save_topics(monkeypatch, seq)
        for tier in ('plus', 'premium'):
            view, text = map_projection_for_plan(saved, tier)
            assert first + 'の予定' in text and second + 'の予定' in text
            assert first + 'の予定をスマホ' in view['nodes'][0]['title']
            assert second + 'の予定をホワイトボード' in view['nodes'][1]['title']
            assert '出先で確認したかった' in view['nodes'][0]['summary']
            assert '家族にも見てほしかった' in view['nodes'][1]['summary']


@pytest.mark.parametrize('categories', [[], ['学習', '趣味'], ['不明'], ['学校'], ['仕事', '仕事']])
def test_the_caption_cannot_pick_a_single_topic_from_an_unresolved_selection(categories):
    entries = TOPIC_PAIRS[0]
    fields = [_field(i + 1, i // 2 + 1, value, ('memo', 'memo_action')[i % 2])
              for i, value in enumerate(sum([row[:2] for row in entries], ()))]
    roots = {f['field']: [('RECORDED', f['text'])] for f in fields}
    rows = [dict(record=i, selected_categories=categories) for i in (1, 2)]
    entry, = structures(dict(fields=fields, records=rows), roots, set())
    assert all(topic not in entry['visible']['description'] for topic in categories)
    assert not list(structures(dict(fields=fields, records=rows), {1: roots[1], 3: roots[3]}, set()))


def test_school_is_a_place_only_when_it_is_written_as_one(monkeypatch):
    records = [('学校では机が使えた。', '単語帳で英単語を復習した。', ['学習']),
               ('電車の中は混んでいた。', 'アプリで英単語を復習した。', ['仕事'])]
    saved = _save_topics(monkeypatch, records)
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert '学校では机が使えた' in text and '学校では机が使えた' in graph['nodes'][0]['summary']
        assert '学校' not in graph['nodes'][1]['summary']
        assert '机が使えたので' not in text


@pytest.mark.parametrize('note', [
    '画面を見たくないと思ったので、母が紙の本で資料を読みました。',
    '画面を見たくないと思ったから、紙の本で資料を読む予定でした。',
    '画面を見たくないと思ったから、紙の本で資料を読みませんでした。',
    '画面を見たくないと思ったから、紙の本で資料を読みました。訂正、読んでいない。',
    '画面を見たくないと思った。紙の本で資料を読みました。',
    '支出を確認したいと思ったから、紙の本で資料を読みました。',
])
def test_an_explicit_intention_cannot_replace_the_persons_actual_choice(note):
    assert not comparison([''.join(TOPIC_PAIRS[1][0][:2]), note])


IMPLICIT_NOTE_PAIRS = [
    [('出先で予定を確認したかったので、', 'スマホにメモした。', ['仕事']),
     ('家族にも予定を見てほしかったので、', '冷蔵庫のホワイトボードにメモした。', ['趣味'])],
    [('持ち物をあとで見返したくて、', '手帳にメモしました。', ['学習']),
     ('友達にも持ち物を見てほしかったので、', 'ホワイトボードにメモしました。', ['趣味'])],
    [('あとで連絡事項を見返せるように、', 'ノートにメモした。', ['学習', '仕事']),
     ('同僚にも連絡事項を読んでもらうために、', '付箋にメモした。', ['仕事'])],
    [('献立を外出先で確認したいと思って、', 'スマホにメモしました。', ['生活']),
     ('献立を家族にも見てほしいと思って、', 'ホワイトボードにメモしました。', ['生活'])],
]


@pytest.mark.parametrize('entries', IMPLICIT_NOTE_PAIRS)
@pytest.mark.parametrize('reverse', [False, True])
def test_note_object_can_be_named_in_the_reason_and_omitted_from_the_action(monkeypatch, entries, reverse):
    if reverse:
        entries = entries[::-1]
    saved = _save_topics(monkeypatch, entries)
    before = deepcopy(saved)
    pair = comparison([m + a for m, a, _ in entries])
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        assert body == graph['overview']['summary']
        edge, = graph['edges']
        assert edge['label'] == MEDIA_EDGE
        assert ('誰が見るか' in body) == (tier == 'premium')
        for node, (memo, action, topics), context in zip(graph['nodes'], entries, pair['contexts'], strict=True):
            assert node['explanation'] == memo + action
            assert node['context'] == (context if tier == 'premium' else [])
            tool = action.split('に')[0]
            item = next(s for s in ('予定', '連絡事項', '持ち物', '献立') if s in memo)
            assert item in node['title'] and tool in node['title']
            for part in (node['summary'], edge['explanation'], body):
                assert item in part and tool in part and context[1].removesuffix('ために') in part
            if len(topics) != 1:
                assert all(s not in node['title'] + node['summary'] for s in topics)
        assert all(t not in body for t in ('家族が見た', '確認できました', '同僚が読んだ', '友達が見た', '学校'))
    assert saved == before
    saved['nodes'][0]['explanation'] = ''.join(entries[1][:2])
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('second', [
    '家族にも献立を見てほしかったので、手帳にメモした。',
    '家族にも予定を見てほしかったので、母が手帳にメモした。',
    '家族にも予定を見てほしかったので、手帳にメモしなかった。',
    '家族にも予定を見てほしかったので、手帳にメモするつもりだ。',
    '家族にも予定を見てほしかったので、手帳にメモした。訂正、しなかった。',
    '家族にも予定を見てほしかった。手帳にメモした。',
    '家族にも予定を見てほしかったので、手帳に献立をメモした。',
    '家族にも予定と献立を見てほしかったので、手帳にメモした。',
    '予定を変えたかったので、手帳にメモした。',
    '友人が予定を確認したかったので、手帳にメモした。',
    '家族にも見てほしかったので、手帳にメモした。',
])
def test_never_infer_a_note_object_across_records_or_unrelated_actions(second):
    assert not comparison(['出先で予定を確認したかったので、スマホにメモした。', second])


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('implicit', [False, True])
def test_the_same_note_tool_can_serve_two_different_audiences(monkeypatch, reverse, implicit):
    rows = IMPLICIT_NOTE_PAIRS[0] if implicit else TOPIC_PAIRS[0]
    entries = [(m, rows[0][1], t) for m, a, t in rows]
    if reverse:
        entries = entries[::-1]
    saved = _save_topics(monkeypatch, entries)
    before = deepcopy(saved)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        edge, = graph['edges']
        assert edge['label'] == PURPOSES_EDGE
        assert ('誰に向けて残したか' in body) == (tier == 'premium')
        assert '場所が変わ' not in body and '家族が見た' not in body
        for node, (memo, action, topic) in zip(graph['nodes'], entries, strict=True):
            assert node['explanation'] == memo + action
            assert node['title'] == topic[0] + 'の予定をスマホにメモした'
            why = '出先で確認したかった' if topic == ['仕事'] else '家族にも見てほしかった'
            for part in (node['summary'], edge['explanation'], body):
                assert topic[0] + 'の予定' in part and why in part and 'スマホ' in part
    assert saved == before
    saved['nodes'][0]['title'] = saved['nodes'][1]['title']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('topics', [[], ['趣味', '学習'], ['仕事'], ['不明']])
def test_same_device_does_not_supply_a_missing_category_or_distinguish_identical_topics(monkeypatch, topics):
    rows = IMPLICIT_NOTE_PAIRS[0]
    entries = [rows[0], (rows[1][0], rows[0][1], topics)]
    saved = _save_topics(monkeypatch, entries)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert graph['edges'][0]['label'] == PURPOSES_EDGE
        assert not any(t + 'の予定' in body for t in ['趣味', '仕事', '学習', '不明'])


@pytest.mark.parametrize('mine', ['出先で予定を確認できるように、', '予定をあとで見返すために、', '出先で確認したかったので、'])
@pytest.mark.parametrize('theirs', ['家族にも予定を見てもらうために、', '友達にも予定を読んでほしかったので、'])
@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('named', [True, False])
def test_wants_and_purposes_keep_their_grammar_and_distinct_readers(monkeypatch, mine, theirs, reverse, named):
    entries = [(mine, 'スマホにメモした。' if '予定' in mine else 'スマホに予定をメモした。', ['仕事'] if named else []),
               (theirs, 'スマホにメモした。', ['趣味'] if named else [])]
    if reverse:
        entries = entries[::-1]
    saved = _save_topics(monkeypatch, entries)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        assert graph['edges'][0]['label'] == PURPOSES_EDGE
        for node, (memo, action, topic) in zip(graph['nodes'], entries, strict=True):
            assert node['explanation'] == memo + action
            if topic:
                assert topic[0] + 'の予定' in node['summary'] and topic[0] + 'の予定' in body
            if tier == 'premium':
                assert node['context'][0] == ('行動の理由' if memo.endswith('ので、') else '行動の目的')
        if named and tier == 'premium':
            assert body.count('ご自身が') == 1
            assert 'ご自身が家族' not in body and 'ご自身が友達' not in body
        visible = body + json.dumps(graph, ensure_ascii=False)
        assert all(w not in visible for w in ('ためにので', 'ためにから', 'ようにので', 'ようにから', 'ご自身がご自身が',
                                               'ためにとき', 'ようにとき', '家族が見た', '友達が読んだ'))
