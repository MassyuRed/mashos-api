"""The three real Piece writers over isolated question-first and archived threads."""
from copy import deepcopy

import pytest

from test_b05_selected_reply_piece_sql import (
    corrected_db, effective_fence_db, history_piece_db, image_quota_db, mixed_fence_db,
    natural_refined_db, piece_db, recovered_natural_db, refined_pipeline_db, revised_frame_db,
    save_definition_before_image_quota, saved_piece_db, selected_answer_db, migrate,
)
from test_b05_effective_round_sql_fence import _case
from test_b05_refined_source_fence_sql import (
    _catalog, _canonical_lineage, _RECORD, _issue_args, _mutation_args, _saved_args, _update, rpc,
)
from test_b05_question_first_handoff import prepare_question_first


@pytest.fixture(scope='module')
def question_db(selected_answer_db):
    db = selected_answer_db
    before = _catalog(db)
    migrate(db, '20261213040000_piece_question_first.sql')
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
