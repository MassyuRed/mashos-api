"""Keep the time an activity occurred separate from reasons and other times mentioned."""
import json
from copy import deepcopy

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_times import TIME_EDGE, comparison, structures
from test_analysis_activity_places import _field
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


STUDY = [('夜は予定が入っていたので、', '出勤前に英語を勉強した。'),
         ('朝は時間がなかったので、', '帰宅後に英語を勉強した。')]
WALK = [('朝は雨が降っていた。', '夕方に散歩した。'), ('夕方は用事があった。', '朝に散歩した。')]
DIARY = [('一日を振り返りたかったので、', '寝る前に日記を書きました。'),
         ('忘れないうちに書きたかったので、', '昼休みに日記を書きました。')]
PAPERS = [('午後は会議があったので、', '午前中に資料を読んだ。'), ('午前中は来客があった。', '午後に資料を読んだ。')]
MATH = [('夜は集中できなかった。', '朝食の前に数学の勉強をした。'),
        ('朝は集中できなかった。', '夕食の後に数学の勉強をした。')]


@pytest.mark.parametrize('rows', [STUDY, WALK, WALK[::-1], DIARY, PAPERS, PAPERS[::-1], MATH])
def test_actual_time_and_reason_or_note_survive_both_projections(rows):
    assert not any(r.get('activity_times') for r in _recorded_pairs(rows, 'contact_reasons'))
    saved = _save(rows, reading='activity_times')
    original = deepcopy(saved)
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (graph, body)
        edge, = graph['edges']
        assert edge['label'] == TIME_EDGE and edge['relation_kind'] == 'CONTEXT_CONTRAST'
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        section, = graph['overview']['primary_structures']
        assert section['scope'] == 'across_records'
        assert section['node_refs'] == graph['accessibility_linear_order']
        for node, (thought, action) in zip(graph['nodes'], rows, strict=True):
            explained = thought.endswith('ので、')
            note = thought.removesuffix('ので、').removesuffix('。')
            when = action.split('に')[0]
            assert node['explanation'] == thought + action
            assert node['title'] == action.removesuffix('。').replace('書きました', '書いた')
            assert when in body and when in node['summary']
            assert node['context'] == (['行動の理由' if explained else '一緒に書いたこと', note]
                                       if tier == 'premium' else [])
            if not explained:
                assert 'と書いたときは' not in body + node['summary']
                assert all(note in text for text in (node['summary'], body, edge['explanation']))
                assert all(note + link not in body for link in ('ので', 'から', 'ため'))
        assert not any(s in body for s in ('いつも', '必ず', '集中できました', '一日を振り返りました'))
        if rows == DIARY:
            assert '忘れないうちに書きたかった' in body and '一日を振り返りたかった' in body
        if rows == STUDY and tier == 'premium':
            assert '出勤前に英語を勉強したのは、夜に予定が入っていたからです。' in body
            assert '帰宅後に英語を勉強したのは、朝に時間がなかったからです。' in body
    assert original == saved
    saved['nodes'][0]['explanation'] = rows[1][0] + rows[0][1]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('text', [
    '昼休みに散歩したのは、朝は時間がなかったからです。',
    '朝は予定がありました。私は昼休みに散歩しました。',
    '朝は予定が入っていました。私は昼休みに散歩しました。',
    '朝は時間がなかったので、わたしは昼休みに散歩した。',
])
def test_a_later_reason_or_polite_form_does_not_change_the_actual_time(text):
    pair = comparison([text, ''.join(WALK[0])])
    assert pair['choice_titles'] == ['昼休みに散歩した', '夕方に散歩した']


@pytest.mark.parametrize('text', [
    '朝は時間がなかったので、寝る前に散歩した。',
    '朝は時間がなかったので、父が寝る前に日記を書いた。',
    '朝は時間がなかったので、寝る前に日記を書く予定だった。',
    '朝は時間がなかったので、寝る前に日記を書こうと思った。',
    '夕方は予定があったので、昼休みに日記を書かなかった。',
    '夕方は予定があったので、昼休みに日記を書いたかもしれない。',
    '朝は時間がなかったので、就寝前に日記を書いた。',
    '朝は時間がなかったので、寝る前に日記を書きました。',
    '朝は時間がなかったので、昼休みにレポートを書いた。',
    '忘れないうちに書きたかったので、昼休みに日記を書いた。訂正、翌朝だった。',
    '弟は「朝は時間がなかったので、昼休みに日記を書いた」と言った。',
])
def test_not_a_pair_with_the_first_diary_entry(text):
    assert not comparison([''.join(DIARY[0]), text])


def test_do_not_select_just_two_of_three_or_use_an_incomplete_or_unwitnessed_entry():
    fields = [_field(i + 1, i // 2 + 1, part, ('memo', 'memo_action')[i % 2])
              for i, part in enumerate(sum(WALK, ()))]
    citations = {f['field']: [('RECORDED', f['text'])] for f in fields}

    def entries(rows=fields, roots=citations, occupied=()):
        return list(structures(dict(fields=rows), roots, set(occupied)))

    assert len(entries()) == 1
    assert not entries(occupied=[1])
    assert not entries(fields + [_field(5, 3, '朝は仕事があったので、昼休みに散歩した。')])
    for key in citations:
        assert not entries(roots={k: v for k, v in citations.items() if k != key})
        assert not entries(roots={**citations, key: [('PERSON_WISH', fields[key-1]['text'])]})
    for change in (dict(fragment_is_complete_field=False), dict(source_role='SUPPLEMENTAL_ANSWER')):
        assert not entries(fields[:-1] + [dict(fields[-1], **change)])


def test_same_weather_in_both_records_does_not_explain_the_time():
    rows = [('雨が降っていました。', '朝に散歩した。'), ('雨が降っていました。', '夕方に散歩した。')]
    saved = _save(rows, reading='activity_times')
    graph, text = map_projection_for_plan(saved, 'premium')
    assert 'どちらにも「雨が降っていました」とあります。' in text
    assert '散歩したのは、一方では朝、もう一方では夕方でした。' in text
    assert all(node['context'] == ['一緒に書いたこと', '雨が降っていました'] for node in graph['nodes'])
