"""Keep the stated period of a commitment in the diary, map and possible next steps."""
import json

import pytest

import test_analysis_consultation_turns as turns
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.paired_requests import comparison, paired_choice
from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import work_reply_stage
from test_analysis_if_routes import EngineStatus, if_route, response, source
from test_analysis_if_two_requests import options
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot

_REQUEST = '同僚から受付を頼まれた。'
_ONE = _REQUEST + '午後に先約があったので、午前だけ引き受けた。'
_TWO = _REQUEST + '一日空いていたので、終日引き受けた。'
_INTENT = '上司から司会を頼まれた。午後に先約があったので、午前だけ引き受けた。司会の準備をどう進めるか考えたい。'


@pytest.mark.parametrize('reverse', [False, True])
def test_same_role_with_a_different_period_in_each_setting(monkeypatch, reverse):
    rows = [(_ONE, ['仕事', '人間関係']), (_TWO, ['趣味', '人間関係'])]
    if reverse:
        rows.reverse()

    def prepare(records):
        snapshot = source_snapshot(len(records), tier='plus')
        for row, (memo, categories) in zip(snapshot['members'], rows, strict=True):
            row['original'].update(memo=memo, memo_action='', category=categories, emotions=['平穏'],
                                   emotion_details=[dict(type='平穏', strength='medium')])
        return maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
                                         primary_structures='karen.v3')

    monkeypatch.setattr(turns, '_prepare', prepare)
    stored = turns._save([(text, '') for text, _ in rows], reading='paired_requests')
    original = json.dumps(stored)
    plus, summary = map_projection_for_plan(stored, 'plus')
    premium, full = map_projection_for_plan(json.loads(original), 'premium')
    assert summary != full and json.dumps(stored) == original
    assert '仕事では午後に先約があったので、午前だけ引き受けました。' in summary
    assert '趣味では一日空いていたので、終日引き受けました。' in summary
    assert '担当する時間は違いました。' in full
    if reverse:
        assert '趣味で引き受けたのは終日です。一日空いていたからです。' in full
        assert '仕事では午後に先約があったので、午前だけ引き受けました。' in full
    else:
        assert '仕事で引き受けたのは午前だけです。午後に先約があったからです。' in full
        assert '趣味では一日空いていたので、終日引き受けました。' in full
    for graph in (plus, premium):
        assert len(graph['edges']) == 1
        assert graph['edges'][0]['label'] == '引き受けた時間の違い'
        for node, (memo, topics) in zip(graph['nodes'], rows, strict=True):
            assert node['title'].startswith(topics[0] + 'では')
            assert node['explanation'] == memo
            assert '断' not in node['summary']
    assert all(n['context'][-1] == n['summary'] for n in premium['nodes'])


def test_aliases_are_not_distinct_periods_and_omitting_a_reason_is_not_a_refusal():
    diary = _REQUEST + '午前だけ引き受けた。'
    other = _REQUEST + '午後だけ引き受けた。'
    assert not comparison([diary, other, diary], categories=[['仕事']] * 3)
    assert not comparison([diary, other], labels=['仕事では午前だけ'])
    assert not comparison([diary, diary.replace('午前だけ', '午前中のみ')])
    assert not comparison([diary, other.replace('同僚', '先輩')])
    assert not comparison([diary, other.replace('受付', '写真撮影')])
    read = comparison([diary, other], categories=[['仕事'], ['趣味']])
    assert '仕事では午前だけ、趣味では午後だけでした。' in read['description']
    assert '断' not in str(read) and 'ので' not in str(read)
    for invalid in ('同僚が午前だけ引き受けた', '午前だけ引き受けたかった', '午前だけ引き受けた。訂正、断った'):
        assert not comparison([_REQUEST + invalid + '。', other])
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=diary)
    assert not paired_choice(1, {'memo': (field, diary)}, {1: [('RECORDED', '午前だけ引き受けた')]})


def test_a_separate_action_keeps_the_same_owner_and_the_stated_reason():
    rows = [('同僚から司会を頼まれた。', '午後は会議があったので、午前だけ引き受けた。'),
            ('同僚から司会を頼まれた。', '午前は会議があったので、午後だけ引き受けた。')]
    saved = turns._save(rows, reading='paired_requests')
    _, brief = map_projection_for_plan(saved, 'plus')
    assert '午後に会議があったときは午前だけ、午前に会議があったときは午後だけ引き受けました。' in brief
    graph, full = map_projection_for_plan(saved, 'premium')
    assert '午後に会議があったときは司会を午前だけ引き受け、' in full
    assert '午前に会議があったときは午後だけ引き受けました。' in full
    assert [n['explanation'] for n in graph['nodes']] == [a + b for a, b in rows]


def test_if_prepares_only_the_accepted_role():
    assert work_reply_stage(_INTENT) == 'prepare'
    assert work_reply_stage(_INTENT.replace('司会の準備', '受付の準備')) is None
    prepared, rows = options(_INTENT, 'prepare')
    output = if_route.admit_if_model_response(prepared, response(prepared, rows))
    assert output.status is EngineStatus.GENERATED
    saved = output.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for row in saved['safe_projection']['scenarios']:
        ref = row['scenario_ref']
        assert row['nodes'][1]['visible_label'].count('？') == 1
        selected = if_route.save_route_intent(output.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-29T10:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    first = rows['scenarios'][0]['nodes'][1]
    original = first['text']
    first['text'] = original + '午後の司会を担当します。'
    changed = if_route.admit_if_model_response(prepared, response(prepared, rows))
    assert changed.status is EngineStatus.QUESTION_PENDING
    first['text'] = original + '今回は司会を断ります。'
    assert if_route.admit_if_model_response(prepared, response(prepared, rows)).status is EngineStatus.QUESTION_PENDING
    for bad in ('引き受けたかった', '断った', '先輩が引き受けた', '引き受けた。訂正、断った'):
        assert work_reply_stage(_INTENT.replace('引き受けた', bad)) is None


def test_the_selected_setting_and_the_reason_can_use_the_same_noun():
    request = '先輩から写真撮影を頼まれた。'
    pair = comparison([request + '午前中は授業があったので、午後だけ引き受けた。',
                       request + '午後は仕事があったので、午前中だけ引き受けた。'],
                      categories=[['趣味'], ['仕事']])
    for text in (pair['description'], pair['detail'], pair['choice_summaries'][1]):
        assert '仕事で写真撮影を頼まれたときは、午後に仕事があったので、午前中だけ引き受けました。' in text


def test_when_the_model_only_describes_getting_ready_the_saved_steps_keep_the_signed_up_period():
    prepared, rows = options(_INTENT, 'prepare')
    raw_steps = [
        '司会の担当範囲を依頼者に確認する準備をする',
        '準備に必要な作業をリスト化し、午前の空き時間を埋める準備をする',
        '当日の流れを頭の中で通し、一度練習する時間を作る準備をする',
    ]
    for row, text in zip(rows['scenarios'], raw_steps, strict=True):
        row['nodes'][1]['text'] = text
    rows['scenarios'].reverse()
    raw = response(prepared, rows)
    output = if_route.admit_if_model_response(prepared, raw)
    assert output.status is EngineStatus.GENERATED
    data = output.artifact.to_storage()
    assert data['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(data, authenticated_owner_scope=OWNER).to_storage() == data
    for row in data['safe_projection']['scenarios']:
        visible = row['nodes'][1]['visible_label']
        assert visible.count('？') == 1 and '午前' in visible and '司会' in visible
        assert '準備をする' not in visible and '埋める' not in visible
        ref = row['scenario_ref']
        selected = if_route.save_route_intent(output.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-29T10:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    for index, old, new in [(1, '午前', '午後'), (2, '司会', '受付')]:
        row = rows['scenarios'][index]['nodes'][1]
        text = row['text']
        row['text'] = text.replace(old, new)
        out = if_route.admit_if_model_response(prepared, response(prepared, rows))
        assert out.status is EngineStatus.QUESTION_PENDING
        assert '返事をする' not in out.clarification_request['prompt_private']
        row['text'] = text


@pytest.mark.parametrize('task', ['', '会計は', '会計を'])
def test_a_comma_and_a_repeated_role_do_not_hide_the_two_choices(task):
    event = '同僚から会計を頼まれた。'
    rows = [(event, task + period + 'だけ、引き受けた。') for period in ('午前', '午後')]
    saved = turns._save(rows, reading='paired_requests')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert '午前だけ' in text and '午後だけ' in text
        assert graph['edges'][0]['label'] == '引き受けた時間の違い'
        assert [n['explanation'] for n in graph['nodes']] == [a + b for a,b in rows]
    assert not comparison([event + '司会は午前だけ引き受けた。', event + rows[1][1]])


def test_choose_whole_records_that_give_the_reasons_for_their_hours():
    event = '同僚から会計を頼まれた。'
    rows = [(event, reply) for reply in (
        '午前だけ引き受けた。', '午後だけ引き受けた。',
        '午後から打ち合わせがあったので、午前だけ引き受けた。',
        '午前に予定が入っていたので、午後だけ引き受けた。')]
    saved = turns._save(rows, reading='paired_requests')
    for tier in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, tier)
        assert '午後から打ち合わせ' in text and '午前に予定' in text
        assert {n['explanation'] for n in graph['nodes']} == {a + b for a, b in rows[2:]}
        assert ('ほかの予定と重ならない時間' in text) == (tier == 'premium')


def test_only_two_explicit_complementary_periods_support_a_shared_reason():
    first = _REQUEST + '午後から会議があったので、午前だけ引き受けた。'
    for why in ('午前中から会議があったので、', '午前から授業があったので、', '午後に用事があったので、', ''):
        other = _REQUEST + why + '午後だけ引き受けた。'
        assert '重ならない時間' not in comparison([first, other])['detail']
    other = _REQUEST + '午前に用事があったので、午後だけ引き受けた。'
    assert '重ならない時間' in comparison([other, first])['detail']


@pytest.mark.parametrize('ending, allowed', [
    ('午後も司会をします。', False), ('午後の司会も担当します。', False),
    ('午後は私が司会を担当します。', False), ('午後からも司会を担当します。', False),
    ('午後の司会を担当する同僚に確認します。', True), ('午後の司会を担当する必要はありません。', True),
])
def test_planning_with_a_colleague_is_not_accepting_another_shift(ending, allowed):
    prepared, rows = options(_INTENT, 'prepare')
    rows['scenarios'][0]['nodes'][1]['text'] += ending
    output = if_route.admit_if_model_response(prepared, response(prepared, rows))
    assert output.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)
