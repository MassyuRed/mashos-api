"""Exercise the selected change through all three writers on disposable PostgreSQL."""
import json

import httpx
import pytest

import piece_model_source as model
from test_emlis_two_preparations import consent as consent
import test_b05_question_first_handoff as handoff
from test_b05_selected_reply_piece_sql import (
    corrected_db, effective_fence_db, history_piece_db, image_quota_db, mixed_fence_db,
    natural_refined_db, piece_db, recovered_natural_db, refined_pipeline_db, revised_frame_db,
    save_definition_before_image_quota, saved_piece_db, selected_answer_db, migrate,
)
from test_b05_refined_preview_saved_pipeline import _finish_refined_pipeline
from test_b05_refined_source_fence_sql import _catalog
from test_piece_model_long_memo import PIECE_FIELD_SLOTS_FORMAT

THOUGHT = '前回も今回も同僚から休日出勤を頼まれた。'
ACTION = '前回は引き受けた。今回は断った。'
INITIAL = '先約があったし、準備する時間もなかったからです。'
FIRST = '「先約があった」ではなく「体調が悪かった」です。'
SECOND = '「準備する時間もなかった」ではなく「体調が悪かった」です。'
REST = 'ゆっくり休みたかったです。'
MIGRATION = '20261221160000_piece_selected_reason_correction.sql'


@pytest.fixture(scope='module')
def selected_reason_db(selected_answer_db):
    db = selected_answer_db
    catalog = _catalog(db)
    quota = """select oid, proowner, prosecdef, proconfig, proacl::text from pg_proc
               where proname='piece_save_with_image_quota_v2'"""
    original = db.query(quota)['rows']
    assert len(original) == 1
    for migration in ('20261213040000_piece_question_first.sql',
                      '20261221120000_piece_question_first_corrections.sql', MIGRATION,
                      '20261228194000_piece_selected_reason_memo_only.sql'):
        migrate(db, migration)
    assert _catalog(db) == catalog and db.query(quota)['rows'] == original
    return db


@pytest.mark.parametrize('answers', [
    (INITIAL, FIRST), (INITIAL, SECOND),
    (INITIAL, FIRST, REST), (INITIAL, SECOND, REST),
    (INITIAL, '先約を優先したかったです。', FIRST),
])
def test_selected_change_preserves_the_authored_range_and_opt_in(selected_reason_db, monkeypatch, answers, consent):
    db = selected_reason_db
    monkeypatch.setattr(handoff, 'ONE', THOUGHT)
    monkeypatch.setattr(handoff, 'THREE', THOUGHT)
    state, saved, _ = handoff.prepare_question_first(db, monkeypatch, 'premium', len(answers),
        ending='stop' if len(answers) == 2 else None, action_text=ACTION, answer_texts=answers)
    consent(state['owner'])
    assert saved.compared_reply_question_id == saved.supplemental.question_id
    correction, (start, end) = (saved.prior_revisions[0] if answers[-1] == REST
                                else (saved.supplemental, saved.supplemental_active_range))
    assert correction.answer_text_private[start:end] == '体調が悪かった'
    if answers[-1] == REST:
        blocks = [THOUGHT, '体調が悪かった', REST]
        keys = ('memo_0', 'answer_text_private_1', 'answer_text_private_2')
    else:
        blocks = [THOUGHT, '体調が悪かった']
        keys = ('memo_0', 'answer_text_private_1')
    requests = []

    def receive(request):
        payload = json.loads(request.content)
        material = json.loads(payload['messages'][1]['content'])
        requests.append(material)
        assert ACTION not in str(material)
        # The quoted locator and the earlier independent answer are private.
        assert all(text not in str(material) for text in ('先約', '準備する時間', 'ではなく'))
        assert set(material['control']['field_slots']) == set(keys)
        content = json.dumps({'field_blocks': dict(zip(keys, blocks, strict=True))}, ensure_ascii=False)
        return httpx.Response(200, json=dict(model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=content))]))

    factory = model.SharedPieceModelSource
    monkeypatch.setattr(model, 'SharedPieceModelSource',
        lambda **kw: factory(**kw, transport=httpx.MockTransport(receive)))
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_9B_SELECTOR)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', 'https://synthetic.invalid/v1/chat/completions')
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_MODEL', model.NINE_B_MODEL)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_API_KEY', 'synthetic-selected-answers-test-only')
    result = _finish_refined_pipeline(db, monkeypatch, state, visual_change=True, expected_blocks=blocks)
    assert len(requests) == 1 and result['source_unchanged'] and result['emlis_unchanged']
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['quota_consumptions'] == 1
