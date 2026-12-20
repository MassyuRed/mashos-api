"""Compare choices of place and adviser using the writer's own reasons."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.activity_options import OPTION_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs


STUDY = ('家では話し声が気になったので、図書館で資格の勉強をした。',
         '声に出して覚えたかったので、自宅で資格の勉強をした。')
ADVICE = ('転職のことで迷った。業界の事情を知りたかったので、先輩に相談した。',
          '転職のことで迷った。気持ちを整理したかったので、友人に相談した。')


@pytest.mark.parametrize('notes', [STUDY, ADVICE])
@pytest.mark.parametrize('split', [False, True])
def test_choice_and_its_stated_reason_stay_together_in_both_projections(notes, split):
    assert not _recorded_pairs([(note, '') for note in notes], 'reply_sequence')
    rows = [tuple(note.split('、')) for note in notes] if split else notes
    saved = _choices_for_view('activity_options', rows)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    edge, = plus['edges']
    assert plus['edges'] == premium['edges']
    assert edge['label'] == OPTION_EDGE and edge['explanation'] in brief
    assert all(not node['context'] for node in plus['nodes'])
    assert [node['explanation'] for node in premium['nodes']] == list(notes)
    assert [node['title'] for node in plus['nodes']] == [note.split('、')[1][:-1] for note in notes]
    if notes == STUDY:
        assert '家では話し声が気になったので、図書館で資格の勉強をしました。' in brief
        assert '声に出して覚えたかったので、自宅で資格の勉強をしました。' in brief
        assert '図書館で資格の勉強をしたのは、家では話し声が気になったからです。' in detail
        assert '自宅で資格の勉強をしたのは、声に出して覚えたかったからです。' in detail
        assert '集中でき' not in detail + brief and '静か' not in detail + brief
        reasons = ['家では話し声が気になった', '声に出して覚えたかった']
    else:
        assert '転職のことで迷ったとき、業界の事情を知りたかったので、先輩に相談しました。' in brief
        assert '気持ちを整理したかったので、友人に相談しました。' in brief
        assert '先輩に相談したのは、業界の事情を知りたかったからです。' in detail
        assert '友人に相談したのは、気持ちを整理したかったからです。' in detail
        assert '整理でき' not in detail + brief and '教えてくれ' not in detail + brief
        reasons = ['業界の事情を知りたかった', '気持ちを整理したかった']
    assert [node['context'] for node in premium['nodes']] == [['選んだ理由', r] for r in reasons]
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)
    assert all(not n['context'] for n in map_projection_for_plan(saved, 'free')[0]['nodes'])
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('notes,topic,reasons', [
    (('資料が必要だったので、図書館でレポートを書きました。', '落ち着いて書きたかったので、自室でレポートを書いた。'),
     'レポートを書いた場所', ['資料が必要だった', '落ち着いて書きたかった']),
    (('進路について悩んだ。授業の内容を知りたかったので、先生に相談しました。', '進路のことで迷った。意見を聞きたかったので、両親に相談しました。'),
     '進路について相談した相手', ['授業の内容を知りたかった', '意見を聞きたかった']),
    (('集中したかったので、自習室で英語の復習をした。', '人の目が気になったから家で英語の復習をした。'),
     '英語の復習をした場所', ['集中したかった', '人の目が気になった']),
    (('家だと集中できなかったので、喫茶店で原稿を書いた。', '静かな場所で考えたかったので、研究室で原稿を書いた。'),
     '原稿を書いた場所', ['家だと集中できなかった', '静かな場所で考えたかった']),
    (('ゆっくり考えたくて、自室で勉強した。', '資料が必要だったので、学校の図書館で勉強をしました。'),
     '勉強をした場所', ['ゆっくり考えたくて', '資料が必要だった']),
])
def test_other_activities_and_problems_keep_the_literal_reason_and_order(notes, topic, reasons):
    saved = _choices_for_view('activity_options', notes)
    graph, text = map_projection_for_plan(saved, 'premium')
    assert topic in text
    assert [node['context'] for node in graph['nodes']] == [['選んだ理由', r] for r in reasons]
    assert all(r in node['explanation'] for node, r in zip(graph['nodes'], reasons, strict=True))
    if '進路' in topic:
        assert '進路について悩んだとき、先生に相談した' in text
        assert '進路のことで迷ったとき、両親に相談した' in text
    if 'ゆっくり考えたくて' in reasons:
        assert 'ゆっくり考えたかったからです。' in text


@pytest.mark.parametrize('note', [
    '友人が話し声を気にしていたので、図書館で資格の勉強をした。',
    '家では話し声が気になったので、弟が図書館で資格の勉強をした。',
    '家では話し声が気になったので、図書館で資格の勉強をしたかった。',
    '家では話し声が気になったので、図書館で資格の勉強をしなかった。',
    '家では話し声が気になったので、図書館で資格の勉強をしたらしい。',
    'たぶん家では話し声が気になったので、図書館で資格の勉強をした。',
    '友人の話を聞いたので、図書館で資格の勉強をした。',
    '隣の教室の話し声が気になったと聞いたので、図書館で資格の勉強をした。',
    '家では話し声が気になった。図書館で資格の勉強をした。',
    '家では話し声が気になったとき、図書館で資格の勉強をした。',
    '家では話し声が気になったので、図書館で試験の勉強をした。',
    '資料が必要だったので、家で資格の勉強をした。',
    '声に出して覚えたかったので、図書館で資格の勉強をした。',
    '家では話し声が気になったので、図書館で資格の勉強をした。実際には別の話だった。',
])
def test_no_automatic_place_comparison_without_a_matching_task_and_explicit_reason(note):
    entries = _recorded_pairs([(note, ''), (STUDY[1], '')], 'activity_options')
    assert not any(e['connection'][1] == OPTION_EDGE for e in entries)


@pytest.mark.parametrize('note', [
    '業界の事情を知りたかったので、先輩に相談した。',
    '進学のことで迷った。業界の事情を知りたかったので、先輩に相談した。',
    '転職のことで迷った。業界の事情を知りたかったので、先輩に相談された。',
    '転職のことで迷った。業界の事情を知りたかったので、先輩に相談する予定だった。',
    '転職のことで迷った。業界の事情を知りたかったので、友だちに相談した。',
    '転職のことで迷った。業界の事情を知りたかったので、同僚が先輩に相談した。',
])
def test_no_consultation_topic_or_recipient_borrowed_from_the_other_entry(note):
    entries = _recorded_pairs([(note, ''), (ADVICE[1], '')], 'activity_options')
    assert not any(e['connection'][1] == OPTION_EDGE for e in entries)


@pytest.mark.parametrize('mode', ['omitted_scene', 'missing_reason', 'missing_action', 'wish', 'unknown', 'other'])
def test_quoted_decision_can_recover_only_its_own_opening_issue(mode):
    snapshot = source_snapshot(2, tier='plus')
    for row, note in zip(snapshot['members'], ADVICE, strict=True):
        row['original'].update(memo=note, memo_action='', category=['仕事'])
    prepared = maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = []
    for f in material['fields']:
        scene, choice = core._semantic_qualification_spans(f['text'])
        quote = choice
        if f['field'] == 1:
            if mode == 'missing_action':
                quote = scene
            if mode == 'missing_reason':
                quote = choice.split('、')[1]
        unit = dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=f['field'], quote=quote)])
        nodes.append(dict(node_id=f"n{f['field']}", perspective='SELF', units=[unit]))
    if mode == 'wish':
        nodes[0]['units'][0]['source_mode'] = 'PERSON_WISH'
    if mode == 'unknown':
        nodes[0]['units'][0]['unknowns'] = [dict(source_field=1, source_quote=ADVICE[0])]
    if mode == 'other':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('activity_options'))
    options = [e for e in entries if e['connection'] and e['connection'][1] == OPTION_EDGE]
    assert bool(options) == (mode == 'omitted_scene')
    if options:
        assert [scene[2] for scene in options[0]['scenes']] == list(ADVICE)


@pytest.mark.parametrize('source', ['工事の音', '廊下の足音', '隣の教室の話し声', '道路の騒音'])
def test_the_source_of_a_sound_belongs_to_only_the_reported_reason(source):
    reason = f'自宅では{source}が気になった'
    notes = (reason + 'ので、図書館で英語の勉強をした。', '声を出したかったので、家で英語の勉強をした。')
    found, = _recorded_pairs([(note, '') for note in notes], 'activity_options')
    assert found['connection'][1] == OPTION_EDGE
    assert found['visible']['description'].count(source) == 1
    assert found['scenes'][0][-1] == notes[0] and found['scenes'][1][-1] == notes[1]
    assert not any(word in found['visible']['description'] for word in ('欲求', '静寂', '集中できなかった'))


def test_asking_for_an_estimate_does_not_mean_the_writer_received_one():
    notes = ('引っ越しのことで迷った。費用の目安を知りたかったので、兄に相談した。',
             '引っ越しのことで迷った。話を聞いてほしかったので、友人に相談した。')
    saved = _choices_for_view('activity_options', notes)
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert [node['title'] for node in premium['nodes']] == ['兄に相談した', '友人に相談した']
    assert [node['context'][1] for node in premium['nodes']] == ['費用の目安を知りたかった', '話を聞いてほしかった']
    assert '兄に相談したのは、費用の目安を知りたかったからです。' in detail
    assert '友人に相談したのは、話を聞いてほしかったからです。' in detail
    assert '分かった' not in detail and '聞いてもらった' not in detail
