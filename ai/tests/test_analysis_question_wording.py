"""Replay a persisted Emlis question and answer through cumulative map admission."""
from dataclasses import asdict, replace
import json

import pytest
from cocolon_meaning_experience_engine.emlis_question import (
    legacy_question_prompt, original_meaning_plan, question_candidate,
)
from cocolon_meaning_experience_engine.emlis_thread_source import admit_emlis_thread
from emlis_thread_service import Q3_PROFILE, _request
from analysis_semantic_map import prepare_semantic_map, SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
from test_analysis_active_update_material import source_snapshot
from test_emlis_analysis_material import prepare
from test_analysis_saved_period import OWNER, snapshot, with_answer


THOUGHT = 'ずっと楽しみにしていた撮影会に誘われたのに、少し寂しかった。'
ACTION = '友達から「日曜、久しぶりにみんなで写真を撮りに行かない？」と連絡が来た。「行くよ」と返して、カレンダーに予定を入れた。'
ANSWER = 'いつも一緒に行っていた友人が、今度は来られないからです。'


def _answered(memo=THOUGHT, action=ACTION, answer=ANSWER, *, historical=False):
    saved = snapshot()
    saved['original'].update(memo=memo, memo_action=action, category=['趣味', '人間関係'],
        emotions=['悲しみ'], emotion_details=[dict(type='悲しみ', strength='weak')])
    saved = with_answer(saved, answer)
    thread = saved['thread']
    thread['data']['runtime_profile'] = Q3_PROFILE
    thread['issued_count'] = 0
    request = _request(dict(saved, events=[]), include_context=False)
    admitted = admit_emlis_thread(request)
    _, question = question_candidate(admitted, original_meaning_plan(admitted),
        parent_request_id=request.request_id, allow_affect_question=True,
        allow_unspecified_concern=True, allow_self_understanding=True)
    if historical:
        question = replace(question, prompt_private=legacy_question_prompt(question.prompt_private))
    thread['issued_count'] = 1
    prompt, response, _ = saved['events']
    prompt.update(question_id=question.question_id, payload=asdict(question))
    response['question_id'] = response['payload']['source']['question_id'] = question.question_id
    return saved


def _map(saved):
    prepared = prepare_semantic_map(OWNER, source_snapshot(saved), prompt_version=SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    return json.loads(prepared.material_json)


def test_new_question_binds_the_answer_to_the_named_feeling_and_keeps_both_fields():
    saved = _answered()
    prompt = saved['events'][0]['payload']['prompt_private']
    assert prompt == 'ずっと楽しみにしていた撮影会に誘われたとき、どんなことに少し寂しさを感じましたか？'
    derived = prepare(saved)
    assert derived['coverage']['active_state'] == 'RESOLVED'
    assert [f['text'] for f in derived['active_fields']] == [THOUGHT, ACTION, ANSWER]
    material = _map(saved)
    fields = [f for f in material['fields'] if f['record'] == 1]
    assert [f['text'] for f in fields] == [THOUGHT, ACTION, ANSWER]
    assert fields[-1]['source_role'] == 'SUPPLEMENTAL_ANSWER'
    assert prompt not in json.dumps(material, ensure_ascii=False)
    assert not material.get('received_answer_thoughts')
    binding, = material['answered_feeling_circumstances']
    for key, number, expected in [('feeling', 1, '少し寂しかった'), ('circumstance', 3, ANSWER[:-1])]:
        assert binding[key]['field'] == number
        lo, hi = binding[key]['scalar_range']
        assert fields[number - 1]['text'][lo:hi] == expected


@pytest.mark.parametrize('historical', [True, False])
def test_independent_action_and_previous_answer_remain_separate(historical):
    saved = _answered('褒められたのに、嬉しくなかった。', '会議で発表した。', 'その時は重かった。', historical=historical)
    material = _map(saved)
    assert not material.get('answered_feeling_circumstances')
    binding, = material['received_answer_thoughts']
    assert [binding[k] for k in ('thought_field', 'action_field', 'answer_field')] == [1, 2, 3]


@pytest.mark.parametrize('case', ['historical', 'different-feeling', 'uncertain'])
def test_no_new_binding_for_old_questions_changed_focus_or_uncertain_answers(case):
    saved = _answered(answer='友人が来られないかもしれないからです。' if case == 'uncertain' else ANSWER,
        historical=case == 'historical')
    if case == 'different-feeling':
        question = saved['events'][0]['payload']
        question['prompt_private'] = question['prompt_private'].replace('寂しさ', '怖さ')
    assert not _map(saved).get('answered_feeling_circumstances')
