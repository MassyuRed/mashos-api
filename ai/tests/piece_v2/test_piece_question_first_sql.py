"""The three real Piece writers over isolated question-first and archived threads."""
from copy import deepcopy

import pytest

from test_b05_selected_reply_piece_sql import (
    corrected_db as corrected_db,
    effective_fence_db as effective_fence_db,
    history_piece_db as history_piece_db,
    image_quota_db as image_quota_db,
    mixed_fence_db as mixed_fence_db,
    natural_refined_db as natural_refined_db,
    piece_db as piece_db,
    recovered_natural_db as recovered_natural_db,
    refined_pipeline_db as refined_pipeline_db,
    revised_frame_db as revised_frame_db,
    save_definition_before_image_quota as save_definition_before_image_quota,
    saved_piece_db as saved_piece_db,
    selected_answer_db as selected_answer_db,
    migrate,
)
from test_b05_effective_round_sql_fence import _case
from test_b05_refined_source_fence_sql import (
    _catalog, _canonical_lineage, _RECORD, _issue_args, _mutation_args, _saved_args, _update, rpc,
)
from test_b05_question_first_handoff import prepare_question_first
from test_emlis_two_preparations import consent as consent


@pytest.fixture(scope='module')
def question_db(selected_answer_db):
    db = selected_answer_db
    before = _catalog(db)
    migrate(db, '20261213040000_piece_question_first.sql')
    quota_writer = """select oid, proowner, prosecdef, proconfig, proacl::text from pg_proc
                      where proname='piece_save_with_image_quota_v2'"""
    quota = db.query(quota_writer)['rows']
    assert len(quota) == 1
    migrate(db, '20261221120000_piece_question_first_corrections.sql')
    assert db.query(quota_writer)['rows'] == quota
    assert before == _catalog(db)
    return db


@pytest.mark.parametrize('tier,rounds,ending,failed_saves', [
    ('plus', 0, 'skip', 0), ('plus', 1, None, 0), ('plus', 1, None, 2), ('premium', 1, 'stop', 0),
    ('premium', 2, 'stop', 0), ('premium', 2, None, 0), ('premium', 3, None, 0),
])
def test_question_first_sql(question_db, monkeypatch, tier, rounds, ending, failed_saves):
    db = question_db
    state, handoff, _ = prepare_question_first(db, monkeypatch, tier, rounds, ending=ending, failed_saves=failed_saves)
    if rounds:
        case = _case(state)
    else:
        record = _RECORD()
        record['source_lineage'] = _canonical_lineage(handoff)
        case = dict(owner=state['owner'], record=record, expected=dict(
            original=state['original'], thread_id=handoff.thread_id, thread_revision=handoff.thread_revision,
            lineage=record['source_lineage']))
    preview = rpc(db, 'piece_issue_preview_v2', dict(_issue_args(case), p_expected_subscription_tier=tier))
    assert 'code' not in preview, preview
    visual = rpc(db, 'piece_mutate_preview_visual_v2', dict(_mutation_args(db, case, preview), p_expected_subscription_tier=tier))
    assert 'code' not in visual, visual
    saved = rpc(db, 'piece_save_v2', dict(_saved_args(case, visual), p_expected_subscription_tier=tier))
    assert 'code' not in saved, saved


@pytest.mark.parametrize('rounds,ending', [(1, 'stop'), (3, None)])
def test_new_source_requires_matching_receipts_and_every_earlier_decision(question_db, monkeypatch, rounds, ending):
    db = question_db
    state, _, _ = prepare_question_first(db, monkeypatch, 'premium', rounds, ending=ending)
    case = _case(state)
    preview = rpc(db, 'piece_issue_preview_v2', _issue_args(case))
    assert 'code' not in preview, preview
    thread = case['snapshot']['thread']['id']
    for name, request in [('piece_issue_preview_v2', _issue_args(case)),
                          ('piece_mutate_preview_visual_v2', _mutation_args(db, case, preview)),
                          ('piece_save_v2', _saved_args(case, preview))]:
        for change in [
            "UPDATE public.emlis_input_threads SET data=data-'question_first' WHERE id=$1",
            """UPDATE public.emlis_thread_events SET payload=payload-'reply' WHERE thread_id=$1
               AND payload->>'stage'='NATURAL_REPLY_RECEIVED'""",
            """UPDATE public.emlis_thread_events SET payload=payload-'status' WHERE thread_id=$1
               AND payload->>'status'='AWAITING_CONTINUE' AND round_index=1""",
            """UPDATE public.emlis_thread_events SET payload=payload-'status' WHERE thread_id=$1
               AND payload->>'status'='AWAITING_ANSWER'""",
            """UPDATE public.emlis_thread_events SET payload=payload-'assessment_status' WHERE thread_id=$1
               AND kind='MEANING_UPDATE' AND round_index=1""",
        ]:
            assert 'code' not in db.query('BEGIN')
            try:
                _update(db, change, [thread])
                result = rpc(db, name, deepcopy(request))
                assert result.get('message') == 'PIECE_CONFLICT', (name, change, result)
            finally:
                assert 'code' not in db.query('ROLLBACK')


@pytest.mark.parametrize('rounds,stopped', [(1, False), (1, True), (3, False)])
def test_existing_opening_and_followup_receipts_remain_valid(question_db, monkeypatch, rounds, stopped):
    from test_b05_natural_refined_saved_pipeline import _prepare_natural

    db = question_db
    state, _, _ = _prepare_natural(db, monkeypatch, tier='premium', rounds=rounds, stopped=stopped)
    case = _case(state)
    preview = rpc(db, 'piece_issue_preview_v2', _issue_args(case))
    assert 'code' not in preview, preview
    visual = rpc(db, 'piece_mutate_preview_visual_v2', _mutation_args(db, case, preview))
    assert 'code' not in visual, visual
    saved = rpc(db, 'piece_save_v2', _saved_args(case, visual))
    assert 'code' not in saved, saved


def _correct_thought_not_action(monkeypatch):
    """Keep the corrected clause in the thought, with an unrelated saved action."""
    import test_b05_answer_correction_application as flow
    import test_b05_question_first_handoff as handoff

    monkeypatch.setattr(handoff, 'ONE', flow.ACTION + handoff.ONE)
    monkeypatch.setattr(handoff, 'THREE', flow.ACTION + handoff.THREE)
    monkeypatch.setattr(flow, 'ACTION', flow.UNRELATED_ACTION)


def test_action_alone_cannot_establish_a_piece_correction(question_db, monkeypatch):
    from piece_v2_contract import PieceContractError
    from test_b05_answer_correction_application import answer_correction_case
    from test_b05_refined_source_fence_sql import _piece_state

    before = _piece_state(question_db)
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        answer_correction_case(question_db, monkeypatch, tier='plus', rounds=1,
            question_first=True, issue=False)
    assert _piece_state(question_db) == before


@pytest.mark.parametrize('tier,rounds,ending,question_first', [
    ('plus', 1, None, True), ('premium', 2, None, True), ('premium', 3, None, True),
    ('premium', 1, 'stop', True), ('premium', 2, 'stop', True),
    ('free', 1, None, False), ('premium', 3, None, False),
])
def test_corrected_piece_preserves_the_latest_answer_and_saves_once(
        question_db, monkeypatch, tier, rounds, ending, question_first):
    from test_b05_answer_correction_application import (
        LATEST_ADD, ACTION, UNRELATED_ACTION, answer_correction_case, _finish_saved_case,
    )
    if question_first:
        _correct_thought_not_action(monkeypatch)
    case = answer_correction_case(question_db, monkeypatch, tier=tier, rounds=rounds,
        question_first=question_first, ending=ending)
    text = case['issued']['piece_text']
    original = case['snapshot']['original']
    assert original['memo_action'] == UNRELATED_ACTION and UNRELATED_ACTION not in text
    assert original['memo'].count(ACTION) == 1
    retained = original['memo'].replace(ACTION, '')
    if not question_first:
        # The archived wish keeps its existing first-person punctuation.
        retained = retained.replace('私は仕事を続けたい。', '私は、仕事を続けたい。')
    assert text == '\n\n'.join((retained, LATEST_ADD, '私は約束を守りたい'))
    assert text.count(LATEST_ADD) == text.count('私は約束を守りたい') == 1
    assert all(excluded not in text for excluded in ('私は怖かった', '資料を調べた', '記録を受け取る'))
    _finish_saved_case(case, question_db, tier)


def test_three_writers_recheck_every_question_and_correction(question_db, monkeypatch):
    from uuid import uuid4
    from test_b05_answer_correction_application import answer_correction_case
    from test_b05_answer_correction_sql_fence import WRITERS, _args, _sql_case, _sync
    from test_b05_refined_source_fence_sql import _piece_state

    db = question_db
    _correct_thought_not_action(monkeypatch)
    case = _sql_case(answer_correction_case(db, monkeypatch, tier='premium', rounds=3,
        question_first=True))
    thread = case['snapshot']['thread']['id']
    changes = {
        'missing opening': "delete from public.emlis_thread_events where thread_id=$1 and kind='OPERATION' and payload->>'stage'='INITIAL'",
        'missing question': "delete from public.emlis_thread_events where thread_id=$1 and kind='QUESTION' and round_index=1",
        'missing checkpoint': "delete from public.emlis_thread_events where thread_id=$1 and kind='MEANING_UPDATE' and round_index=2",
        'missing continue': "update public.emlis_thread_events set payload=payload-'status' where thread_id=$1 and kind='OPERATION' and round_index=1 and payload->>'status'='AWAITING_CONTINUE'",
        'wrong receipt': "update public.emlis_thread_events set payload=payload-'reply' where thread_id=$1 and kind='OPERATION' and payload->>'stage'='NATURAL_REPLY_RECEIVED'",
        'altered correction': "update public.emlis_thread_events set payload=payload-'source' where thread_id=$1 and kind='OPERATION' and payload->>'stage'='INTERPRETATION_CORRECTION'",
        'wrong policy': "update public.emlis_input_threads set data=data-'question_first' where id=$1",
    }
    for op, writer in WRITERS.items():
        for change in ('control', 'other owner', 'previous answer', 'stale correction', 'stale action', *changes):
            assert 'code' not in db.query('BEGIN')
            try:
                args = _args(db, case, op)
                if change == 'other owner':
                    args['p_owner_user_id'] = str(uuid4())
                elif change == 'previous answer':
                    lineage = args['p_expected_source_state']['lineage']
                    lineage['observation']['supplemental_answer_identity'] = case['handoff'].answer_sources[0].answer_id
                elif change == 'stale correction':
                    frozen = args['p_expected_source_state']['interpretation_correction']
                    frozen['source']['correction_id'] = str(uuid4())
                elif change == 'stale action':
                    # Even an excluded field must still match the original saved input.
                    args['p_expected_source_state']['original']['memo_action'] = '別の日に相談した。'
                elif change in changes:
                    _update(db, changes[change], [thread])
                    _sync(db, case, args)
                before = _piece_state(db)
                result = rpc(db, writer, args)
                if change == 'control':
                    assert 'code' not in result, (op, change, result)
                else:
                    assert result.get('code') == 'P0001' and result['message'].startswith('PIECE_'), (op, change, result)
                    assert before == _piece_state(db)
            finally:
                assert 'code' not in db.query('ROLLBACK')


@pytest.mark.parametrize('tier,rounds,operation,old,new', [
    ('plus', 1, 'REVISE', '私は嬉しかった', '私は家族を守りたい'),
    ('premium', 2, 'REVISE', '私は嬉しかった', '私は寂しかった'),
    ('premium', 3, 'REVISE', '私は嬉しかった', '私は不安だった'),
    ('plus', 1, 'WITHDRAW', '私は嬉しかった', ''),
    ('premium', 3, 'WITHDRAW', '私は嬉しかった', ''),
])
def test_change_the_answer_itself_after_the_observation(
        question_db, monkeypatch, tier, rounds, operation, old, new):
    import test_b05_answer_correction_application as flow
    change = f'「{old}」ではなく「{new}」です。' if new else f'「{old}」は取り消します。'
    monkeypatch.setattr(flow, 'LATEST_ADD', old + '。')
    monkeypatch.setitem(flow.EXPLANATIONS, operation, change)
    case = flow.answer_correction_case(question_db, monkeypatch, tier=tier, rounds=rounds,
        operation=operation, question_first=True)
    text = case['issued']['piece_text']
    assert old not in text and '取り消します' not in text and 'ではなく' not in text
    original = case['snapshot']['original']
    assert original['memo_action'] == flow.ACTION and flow.ACTION not in text
    assert '褒められたのに、嬉しくなかった。' in original['memo']
    assert text == original['memo'] + ('\n\n' + new if new else '')
    if new:
        assert text.count(new) == 1
    flow._finish_saved_case(case, question_db, tier)


@pytest.mark.parametrize('rounds,action', [(2, ''), (2, '私は資料を調べた。'), (3, '私は資料を調べた。')])
def test_revise_earlier_answer_keep_selected_and_original(question_db, monkeypatch, rounds, action, consent):
    import json
    import httpx
    import piece_model_source as model
    import piece_v2_preview_service as preview
    import test_b05_answer_correction_application as flow
    import test_b05_question_first_handoff as handoff
    from cocolon_meaning_experience_engine.piece_semantic_admission import (
        PIECE_FIELD_SLOTS_FORMAT, PieceSemanticError, _piece_model_body, piece_model_source_plan,
    )
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE, realize_piece_model_artifact
    from piece_v2_contract import PieceContractError

    def distinct_answers(*args, **kwargs):
        if rounds == 3:
            kwargs['answer_texts'][0] = '今は、私は嬉しい。'
        return prepare_question_first(*args, **kwargs)

    monkeypatch.setattr(handoff, 'prepare_question_first', distinct_answers)
    monkeypatch.setattr(flow, 'ACTION', action)
    monkeypatch.setitem(flow.EXPLANATIONS, 'REVISE', '「私は怖かった」ではなく「私は寂しかった」です。')
    case = flow.answer_correction_case(question_db, monkeypatch, tier='premium', rounds=rounds,
        question_first=True, issue=False)
    consent(case['owner'])
    source, prepared = preview._prepare_model_inputs(case['handoff'], case['request'])
    original = case['snapshot']['original']
    assert original['memo_action'] == action
    memo = original['memo']
    assert prepared.payload()['sources'][0]['original']['memo'] == memo
    expected = [memo, flow.LATEST_ADD, '私は寂しかった']
    fields = dict(memo_0=memo, answer_text_private_1=flow.LATEST_ADD, memo_2=expected[-1])
    for altered in (dict(fields, memo_action_1='私は資料を調べた。'), dict(fields, memo_0='')):
        raw = json.dumps(dict(field_blocks=altered))
        with pytest.raises(PieceSemanticError, match='piece_model_field_slots_shape'):
            _piece_model_body(raw, prepared=prepared, candidate_format=PIECE_FIELD_SLOTS_FORMAT)
    profile = MODEL_MEMO_SELECTION_PROFILE
    meaning, plan = piece_model_source_plan(source, realization_profile=profile)
    additions = [memo + '私は断った。', memo.replace('誘われた', '誘った')]
    if action:
        additions.extend((memo + action, action + memo, memo + action + action))
    for blocks in [(altered, *expected[1:]) for altered in additions] + [
            (memo, '私は怖かった。', expected[2]), (memo, expected[1]), (memo, *reversed(expected[1:]))]:
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=blocks, tier='premium',
                requested_format=None, realization_profile=profile)
    calls = []

    def generate(request):
        data = json.loads(request.content)
        wire = data['messages'][1]['content']
        calls.append(wire)
        raw = json.dumps(dict(field_blocks=fields), ensure_ascii=False)
        return httpx.Response(200, json=dict(model=data['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=raw))]))

    factory = model.SharedPieceModelSource
    monkeypatch.setattr(model, 'SharedPieceModelSource',
        lambda **kw: factory(**kw, transport=httpx.MockTransport(generate)))
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_9B_SELECTOR)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', 'https://synthetic.invalid/v1/chat/completions')
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_MODEL', model.NINE_B_MODEL)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_API_KEY', 'synthetic-existing-piece-key-32')
    case['preview'] = flow.PiecePreviewService(source_adapter=case['adapter'])
    case['issued'] = flow.run(case['preview'].issue_original('Bearer ' + case['token'],
        case['request'], **case['issue_args']))
    assert case['issued']['content_payload']['body_blocks'] == expected
    flow._finish_saved_case(case, question_db, 'premium')
    wire, = calls
    material = json.loads(wire)
    assert all(excluded not in str(material) for excluded in (
        '私は怖かった', '今は、私は嬉しい', '私は資料を調べた', 'ではなく', '記録を受け取る'))
    slots = material['control']['field_slots']
    assert {key: ''.join(span['literal'] for span in slot['literal_ranges'])
            for key, slot in slots.items()} == fields
    assert {key: slot['source_role'] for key, slot in slots.items()} == {
        'memo_0': 'ORIGINAL_INPUT', 'answer_text_private_1': 'SUPPLEMENTAL_ANSWER',
        'memo_2': 'USER_INTERPRETATION_CORRECTION',
    }
