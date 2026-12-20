"""Contacting two relatives does not make a fully named explanation ambiguous."""
import json

import pytest

import analysis_semantic_map as maps
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.activity_options import OPTION_EDGE
from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_diary_options import _options
from test_analysis_merge_scoped_commitments import receipt
from test_analysis_node_local_v4_phases import response
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_v24_direct_capacity_recovery import bind_reply


CALL = '弟に電話した。'
EMAIL = '弟にメールを送った。'
SPEED = '弟に電話したのは、すぐに返事がほしかったからだ。'
LOCATION = '弟にメールを送ったのは、集合場所を正確に伝えたかったからだ。'
OTHERS = ('母に電話した。', '叔父にメールを送った。')
REASONS = ('母に電話したのは、声を聞きたかったからだ。', '叔父にメールを送ったのは、写真を見せたかったからだ。')
DIARY = ((CALL + OTHERS[0] + SPEED, ''), (EMAIL + OTHERS[1] + LOCATION, ''))
TWO = tuple((memo + reason, '') for (memo, _), reason in zip(DIARY, REASONS, strict=True))
SPLIT = ((SPEED, CALL), (LOCATION, EMAIL))


def _prepare(records):
    snapshot = source_snapshot(len(records), tier='plus')
    for row, (memo, action) in zip(snapshot['members'], records, strict=True):
        row['original'].update(memo=memo, memo_action=action, category=['人間関係'],
                               emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    return maps.prepare_semantic_map(OWNER, snapshot,
        prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')


def _save(records):
    prepared = _prepare(records)
    phases, plan, nodes = [], None, None
    for phase in core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES:
        messages = core.semantic_node_local_v4_wire_messages(prepared, phase, plan=plan, nodes=nodes)
        if phase == 'PLAN':
            fields = json.loads(prepared.material_json)['fields']
            raw = packet(prepared, [[[(f['field'], s) for s in core._semantic_qualification_spans(f['text'])]
                                     for f in fields if f['record'] == record]
                                    for record in range(1, len(records) + 1)])
            plan = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
        elif phase == 'NODES':
            _, _, raw = bind_reply(messages)
            nodes = core.admit_semantic_node_local_v4_nodes_response(prepared, plan, raw)
        else:
            variants = dict(core.semantic_node_local_v4_ordinary_structure_variants(prepared, plan, nodes, messages))
            assert next(iter(variants)) == 'named_contacts'
            messages = variants['named_contacts']
            _, _, raw = bind_reply(messages)
            raw['primary_structures'] = []
        phases.append(receipt(phase, messages, raw))
    data = dict(schema_version=core.semantic_node_local_v4_artifact_schema(prepared), phases=phases)
    result, _ = maps.build_semantic_map(prepared, response(prepared, data))
    return result.safe_projection(authenticated_owner_scope=OWNER)


@pytest.mark.parametrize('records', [DIARY, TWO, SPLIT,
    ((SPEED, CALL.rstrip('。')), (LOCATION, EMAIL.rstrip('。'))),
    ((OTHERS[0] + CALL + REASONS[0] + SPEED, ''), (OTHERS[1] + EMAIL + REASONS[1] + LOCATION, '')),
    ((SPEED + REASONS[0], CALL + OTHERS[0]), (LOCATION + REASONS[1], EMAIL + OTHERS[1])),
])
def test_action_and_reason_remain_with_the_right_recipient_in_each_projection(records):
    assert not any(e['connection'][1] == OPTION_EDGE for e in _recorded_pairs(records, 'restated_reasons'))
    saved = _save(records)
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert 'すぐに返事がほしかった' in opening and '集合場所' not in opening
    assert all(not n['context'] and n['explanation'] == n['title'] for n in free['nodes'])
    assert brief == '弟への連絡方法\nすぐに返事がほしかったので、弟に電話しました。集合場所を正確に伝えたかったので、弟にメールを送りました。'
    assert detail == '弟への連絡方法\n弟に電話したのは、すぐに返事がほしかったからです。弟にメールを送ったのは、集合場所を正確に伝えたかったからです。'
    assert plus['edges'] == premium['edges'] and plus['edges'][0]['label'] == OPTION_EDGE
    assert [n['title'] for n in plus['nodes']] == ['弟に電話した', '弟にメールを送った']
    assert all(not n['context'] for n in plus['nodes'])
    assert [n['context'] for n in premium['nodes']] == [['選んだ理由', 'すぐに返事がほしかった'], ['選んだ理由', '集合場所を正確に伝えたかった']]
    assert [n['explanation'] for n in premium['nodes']] == [SPEED, LOCATION]
    assert all(word not in str(plus) + str(premium) for word in ['叔父', '母', '写真', '声を聞きたかった'])
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)


@pytest.mark.parametrize('note', [
    CALL + OTHERS[0] + SPEED.removeprefix('弟に'), CALL + OTHERS[0] + 'それは、すぐに返事がほしかったからだ。',
    CALL + CALL + SPEED, CALL + OTHERS[0] + SPEED + CALL, CALL + OTHERS[0] + SPEED + '弟に電話したのは、声を聞きたかったからだ。',
    CALL + OTHERS[0] + SPEED + '母に電話したのは姉だ。', CALL + OTHERS[0] + SPEED + '実は電話しなかった。',
    CALL + OTHERS[0] + SPEED + '母に電話したのは、弟が声を聞きたかったからだ。', CALL + OTHERS[0] + LOCATION,
    CALL + OTHERS[0] + REASONS[0], CALL + OTHERS[0] + SPEED + 'その話は作り話です。',
    CALL + OTHERS[0] + '弟に電話したのは、たぶんすぐに返事がほしかったからだ。',
    '弟に電話する予定だ。' + OTHERS[0] + SPEED, '姉が' + CALL + OTHERS[0] + SPEED,
    '「' + CALL + OTHERS[0] + SPEED + '」と聞いた。', CALL + OTHERS[0] + SPEED + '事実ではない。',
    CALL + OTHERS[0] + SPEED + EMAIL, CALL + OTHERS[0] + SPEED + '声を聞きたかったからだ。',
])
def test_no_omitted_recipient_other_actor_ambiguous_or_retracted_action(note):
    assert not _options((note, DIARY[1][0]), 'named_contacts')


@pytest.mark.parametrize('mode', ['recorded', 'missing', 'wish', 'plan', 'other', 'unknown', 'target_only'])
def test_action_requires_an_independent_recorded_citation(mode):
    prepared = _prepare(DIARY)
    material = json.loads(prepared.material_json)
    nodes = []
    for field in material['fields']:
        units = [dict(source_mode='RECORDED', unknowns=[], evidence=[dict(field=field['field'], quote=s)])
                 for s in core._semantic_qualification_spans(field['text'])]
        nodes.append(dict(node_id=f"n{field['field']}", perspective='SELF', units=units))
    first = nodes[0]['units'][0]
    if mode == 'missing':
        nodes[0]['units'].pop(0)
    elif mode in ('wish', 'plan'):
        first['source_mode'] = 'PERSON_WISH' if mode == 'wish' else 'DECIDED_PLAN'
    elif mode == 'other':
        nodes[0]['perspective'] = 'OBSERVED_INTERACTION'
    elif mode == 'unknown':
        first['unknowns'] = [dict(source_field=1, source_quote=CALL)]
    elif mode == 'target_only':
        first['evidence'][0]['quote'] = '弟に電話したのは'
    entries = ordinary_structure_candidates(prepared, material, nodes, **core._ordinary_reading_options('named_contacts'))
    assert bool([e for e in entries if e['connection'] and e['connection'][1] == OPTION_EDGE]) == (mode == 'recorded')


@pytest.mark.parametrize('relative', ['叔父', '伯父', '叔母', '伯母', '祖父', '祖母'])
def test_one_sentence_answers_preserve_contact_and_reason(relative):
    pair = ((f'出発時刻をすぐに確認したかったので、{relative}に電話をかけた。', ''),
            (f'案内図を見せたかったので、{relative}にメールを送った。', ''))
    saved = _save(pair)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert f'{relative}への連絡方法' in brief and f'{relative}への連絡方法' in detail
    assert '出発時刻をすぐに確認したかった' in brief and '案内図を見せたかった' in detail
    assert [node['explanation'] for node in premium['nodes']] == [text for text, _ in pair]
    assert plus['edges'] == premium['edges']


@pytest.mark.parametrize('prefix', ['姉が', '叔父は', '伯母が', 'たぶん', 'きっと', 'おそらく'])
def test_linked_speech_or_guess_is_not_an_owned_choice(prefix):
    pair = (prefix + '出発時刻をすぐに確認したかったので、叔父に電話をかけた。',
            '案内図を見せたかったので、叔父にメールを送った。')
    assert not _options(pair, 'named_contacts')


@pytest.mark.parametrize('attribution', [
    'すぐに返事がほしかったのは姉だ。', 'すぐに返事がほしかったのは友人です。',
    '実際にかけたのは友人だ。', 'これは姉の日記だ。', 'ここまで妹の日記。',
    '叔母の日記を写しました。', '母の手記を転載した。', '本当の理由は別にある。'
])
def test_a_later_attribution_can_change_whose_action_or_reason_it_was(attribution):
    assert not _options((DIARY[0][0] + attribution, DIARY[1][0]), 'named_contacts')
    assert not _recorded_pairs(((attribution + SPEED, CALL), SPLIT[1]), 'named_contacts')
