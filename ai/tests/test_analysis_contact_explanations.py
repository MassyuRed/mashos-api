"""A second sentence can explain a contact. It never establishes a reply."""
from copy import deepcopy
import json

import pytest

import test_analysis_consultation_turns as turns
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.contact_reasons import (
    METHOD_EDGE, REASON, read, structures,
)
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_named_contacts import core, maps


_MAIL = '私は同僚にメールを送りました。同僚が会議中だと思ったからです。'
_CALL = '私は同僚に電話しました。すぐに相談したかったからです。'
_PLACE = '私は友達にメールを送りました。待ち合わせの場所を文字で残したかったからです。'
_QUIET = '私は友達にメールを送りました。友達の仕事の邪魔をしたくなかったからです。'
_EXAMPLES = [(_MAIL, '仕事'), (_CALL, '仕事'), (_PLACE, '趣味'), (_QUIET, '生活')]


def _save(monkeypatch, records):
    def prepare(rows):
        snapshot = source_snapshot(len(rows), tier='plus')
        for row, (memo, category) in zip(snapshot['members'], records, strict=True):
            row['original'].update(memo=memo, memo_action='', category=[category], emotions=['平穏'],
                                   emotion_details=[dict(type='平穏', strength='medium')])
        return maps.prepare_semantic_map(OWNER, snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3',
            recover_witnessed_structures=True)

    monkeypatch.setattr(turns, '_prepare', prepare)
    return turns._save([(text, '') for text, _ in records], reading='contact_reasons')


@pytest.mark.parametrize('rows', [_EXAMPLES, _EXAMPLES[::-1], _EXAMPLES[::2] + _EXAMPLES[1::2]])
def test_separate_contacts_and_categories_survive_switching_plans(monkeypatch, rows):
    saved = _save(monkeypatch, rows)
    original = deepcopy(saved)
    outputs = {}
    for tier in ('plus', 'premium', 'plus'):
        view, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (view, body)
        assert outputs.setdefault(tier, body) == body
        assert len(view['nodes']) == 4 and len(view['edges']) == 2
        assert {node['explanation'] for node in view['nodes']} == {r[0] for r in rows}
        assert all(text in body for text in ('仕事', '趣味', '生活', '会議中だと思', 'すぐに相談', '文字で残し', '邪魔をしたくなかった'))
        assert not any(text in body for text in ('返事が来た', '電話に出た', '会議中だったので', '会議中でした', '記録では', '一方では'))
        nodes = {node['node_ref']: node for node in view['nodes']}
        for edge in view['edges']:
            assert edge['label'] == METHOD_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
            pair = [nodes[edge[key]] for key in ('from_ref', 'to_ref')]
            assert len({read(n['explanation']).person for n in pair}) == 1
            assert all(read(n['explanation']).person in edge['explanation'] for n in pair)
        for node in view['nodes']:
            text = node['explanation']
            account = read(text)
            assert dict(rows)[text] in node['title'] and account.plain in node['title']
            assert node['evidence_badge_count'] == 1
            assert node['context'] == ([REASON, account.reason] if tier == 'premium' else [])
            assert not any(person in str(node) for person in {'同僚', '友達'} - {account.person})
    assert saved == original and outputs['plus'] != outputs['premium']


@pytest.mark.parametrize('change', ['wrong-category', 'wrong-person', 'other-reason', 'changed-axis'])
def test_project_only_verified_saved_pairs(monkeypatch, change):
    saved = _save(monkeypatch, _EXAMPLES[:2])
    if change == 'wrong-category':
        saved['nodes'][0]['title'] = saved['nodes'][0]['title'].replace('仕事', '趣味')
    elif change == 'wrong-person':
        saved['nodes'][0]['explanation'] = _PLACE
    elif change == 'other-reason':
        saved['nodes'][0]['explanation'] = _MAIL.replace('会議中', '仕事中')
    else:
        saved['overview']['primary_structures'][0]['description'] += '別の話。'
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('line', [
    '私は同僚にメールを送りました。同僚が会議中でした。',
    '私は同僚にメールを送りました。友人が会議中だと思ったからです。',
    '私は同僚にメールを送りました。同僚が会議中だと聞きました。',
    '私は同僚にメールを送るつもりでした。話したかったからです。',
    '私は同僚にメールを送りませんでした。話したかったからです。',
    '姉が同僚にメールを送りました。話したかったからです。',
    '同僚が私にメールを送りました。話したかったからです。',
    '私は同僚にメールを送りました。話したかったからかもしれません。',
    '例として、' + _CALL, _CALL + '訂正、電話したのは友達です。', '「' + _CALL + '」と姉が言った。',
])
def test_a_reported_reason_belongs_to_one_specific_completed_contact(line):
    assert not read(line)


@pytest.mark.parametrize('line', [
    '私は母に電話しました。声を聞きたかったからです。', '声を聞きたかった。だから私は母に電話した。',
    '私は声を聞きたかった。そのため母に電話しました。', '母に電話した。声を聞きたかったから。',
])
def test_repeated_citation_does_not_make_a_second_call(line):
    field = dict(field=1, record=1, field_path='memo', source_role='ORIGINAL_INPUT', text=line)
    material = dict(fields=[field])
    a, b = line.strip('。').split('。')
    both = [('RECORDED', a + '。'), ('RECORDED', b + '。')]
    for origins in (both, [*both, *both], [*both, *both[:1], ('RECORDED', line)]):
        row, = structures(material, {1: origins}, set())
        assert len(row['scenes']) == 1 and row['scenes'][0][2] == line
        assert row['scenes'][0][0] == [dict(field=1, quote=line)]
    for incomplete in (both[:1], both[1:], [*both[:1], ('PERSON_WISH', b)], [*both, ('RECORDED', '弟に電話した。')]):
        assert not list(structures(material, {1: incomplete}, set()))
    assert not list(structures(material, {1: both}, {1}))
    assert not list(structures(dict(fields=[dict(field, fragment_is_complete_field=False)]), {1: both}, set()))


@pytest.mark.parametrize('order', [(0, 2, 1, 3), (3, 2, 0, 1)])
def test_recipient_role_shared_between_two_settings_does_not_collapse_four_contacts(monkeypatch, order):
    records = [(_MAIL, '仕事'), (_CALL, '仕事'), (_PLACE.replace('友達', '同僚'), '趣味'),
               (_QUIET.replace('友達', '同僚'), '趣味')]
    saved = _save(monkeypatch, [records[i] for i in order])
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert len(graph['nodes']) == 4 and len(graph['edges']) == 2
        assert '同じ同僚' not in body and 'いつも' not in body
        nodes = {n['node_ref']: n for n in graph['nodes']}
        for edge in graph['edges']:
            segment = {nodes[edge[k]]['explanation'] for k in ('from_ref', 'to_ref')}
            assert segment in ({records[0][0], records[1][0]}, {records[2][0], records[3][0]})


def test_not_enough_evidence_to_assign_four_contacts_to_two_settings():
    texts = [line.replace('友達', '同僚') for line, _ in _EXAMPLES]
    fields = [dict(record=i, field=i, field_path='memo', text=line, source_role='ORIGINAL_INPUT')
              for i, line in enumerate(texts, 1)]
    quotations = {f['field']: [('RECORDED', f['text'])] for f in fields}

    def project(categories, origins):
        records = [dict(record=i, selected_categories=topics) for i, topics in enumerate(categories, 1)]
        return list(structures(dict(records=records, fields=fields), origins, set()))

    topics = [['仕事'], ['仕事'], ['趣味'], ['趣味']]
    assert len(project(topics, quotations)) == 2
    assert not project(topics, {i: q for i, q in quotations.items() if i != 2})
    for unassigned in ([], ['仕事'], ['その他'], ['仕事', '趣味']):
        assert not project(topics[:3] + [unassigned], quotations)
