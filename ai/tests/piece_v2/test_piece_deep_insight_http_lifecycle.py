"""Normal ASGI handlers with isolated PostgreSQL and a synthetic model reply."""

import json
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

import api_deep_insight
import api_piece_v2
import piece_model_source
import piece_v2_source_adapter
import supabase_client
from cocolon_meaning_experience_engine.piece_semantic_admission import (
    PIECE_FIELD_SLOTS_FORMAT, receive_piece_model_candidate,
)
from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots
from piece_v2_runtime_control import create_piece_preview_application
from test_b05_deep_insight_lifecycle import (
    corrected_db, effective_fence_db, mixed_fence_db, natural_refined_db, piece_db,
    recovered_natural_db, refined_pipeline_db, revised_frame_db, saved_piece_db,
)
from test_b05_effective_round_sql_fence import _apply
from test_b05_refined_source_fence_sql import rpc
from test_piece_deep_insight_source_binding import ANSWER, QUESTION, RECORD, selection, value


FOCUS = ('私が今回の記録に残したいのは、終了時刻を確かめてから字幕係を手伝いたいことです。'
         '字幕係を引き受けたわけではありません。')
BACKGROUND = '教室で配る資料にページ番号を付けました。\n' * 25
LATER_ANSWER = '私は担当する時間を選べる日なら、字幕係を手伝いたいです。'
ANSWER_PARAGRAPHS = ('私は、来月の搬入を手伝いたいです。',
    '私は、返却時刻が決まるまでは笛を貸したくないです。')
LONG_SELECTION = dict(memo=BACKGROUND + FOCUS + '\n' + BACKGROUND.rstrip(),
    span='終了時刻を確かめてから字幕係を手伝いたい', question='字幕係を手伝うとき、時間について何を大切にしたいですか？',
    answer=LATER_ANSWER)

AUTH = {'Authorization': 'Bearer synthetic-owner'}
PREVIEW = '/emotion/piece/preview'


@pytest.fixture(scope='module')
def linked_db(piece_db):
    _apply(piece_db, '20261121194000_deep_insight_question_by_id.sql')
    _apply(piece_db, '20261128062500_deep_insight_piece_history_links.sql')
    return piece_db


@pytest.fixture
def application(linked_db, selection, monkeypatch):
    owner, _, source, question, _ = selection
    model_calls = []
    server = create_piece_preview_application(
        preview_requested=True, preview_ready=True,
        save_requested=True, save_ready=True, owner_read_requested=True, owner_read_ready=True,
        export_requested=True, export_ready=True, public_read_requested=True, public_read_ready=True,
        public_write_requested=True, public_write_ready=True,
        visibility_toggle_requested=True, visibility_toggle_ready=True,
        preview_runtime={'ttl_seconds': 600, 'renderer_version': 'piece.rn_bitmap_renderer.ios.v1'},
    )
    api_deep_insight.register_deep_insight_routes(server)
    server.dependency_overrides[api_deep_insight._owner] = lambda: owner

    async def authenticate(authorization):
        assert authorization == AUTH['Authorization']
        return owner

    async def post_rpc(name, args, **_kwargs):
        if name == 'deep_insight_piece_history_links':
            ids = [str(UUID(item)) for item in args['p_question_ids']]
            body = value(linked_db, 'select public.deep_insight_piece_history_links($1,$2::uuid[]) as v',
                         args['p_owner'], '{' + ','.join(ids) + '}')
        else:
            body = rpc(linked_db, name, args)
        if isinstance(body, dict) and 'code' in body:
            return httpx.Response(400, json=body)
        if body is None:
            return httpx.Response(200, content=b'null', headers={'Content-Type': 'application/json'})
        return httpx.Response(200, json=body)

    async def read_table(path, *, params, **_kwargs):
        assert path == '/rest/v1/piece_records'
        columns = params['select'].split(',')
        assert all(column.replace('_', '').isalnum() for column in columns)
        result = linked_db.query(f"select {','.join(columns)} from public.piece_records where id=$1 and owner_user_id=$2",
                                 [params['id'][3:], params['owner_user_id'][3:]])
        assert 'code' not in result, result
        return httpx.Response(200, json=result['rows'])

    model = object()

    async def call_model(selected, prepared, *, source_request):
        assert selected is model
        assert source_request.source.question_id == question
        assert QUESTION not in prepared.private_json
        slots = piece_model_field_slots(prepared.payload())
        model_calls.append(tuple(slot['literal'] for slot in slots.values()))
        return receive_piece_model_candidate(prepared, raw_output=json.dumps({
            'field_blocks': {key: slot['literal'] for key, slot in slots.items()},
        }, ensure_ascii=False), finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            realization_profile=MODEL_MEMO_SELECTION_PROFILE)

    monkeypatch.setattr(api_piece_v2, '_verify_bearer', authenticate)
    monkeypatch.setattr(piece_v2_source_adapter, '_require_user_id', authenticate)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', post_rpc)
    monkeypatch.setattr(api_deep_insight, 'sb_post_rpc', post_rpc)
    monkeypatch.setattr(supabase_client, 'sb_get', read_table)
    monkeypatch.setattr(piece_model_source, 'application_piece_model_source', lambda: model)
    monkeypatch.setattr(piece_model_source, 'application_piece_realization_profile', lambda: MODEL_MEMO_SELECTION_PROFILE)
    monkeypatch.setattr(piece_model_source, 'require_current_piece_model_source', lambda selected: None)
    monkeypatch.setattr(piece_model_source, 'call_piece_model_source', call_model)
    return TestClient(server, headers=AUTH), model_calls


@pytest.mark.parametrize('selection,model_fields,blocks', [
    (ANSWER, (RECORD, ANSWER), (RECORD, ANSWER)),
    *[pytest.param(separator.join(ANSWER_PARAGRAPHS), (RECORD, *ANSWER_PARAGRAPHS),
                   (RECORD, *ANSWER_PARAGRAPHS), id='written-answer-paragraphs-' + name)
      for name, separator in [('lf', '\n'), ('crlf', '\r\n'), ('unicode', '\u2029')]],
    pytest.param(LONG_SELECTION, (FOCUS, LATER_ANSWER),
        (FOCUS, LATER_ANSWER.replace('私は', '私は、', 1)), id='long-original-and-later-conditional-wish'),
    pytest.param(LONG_SELECTION | {
        'memo': LONG_SELECTION['memo'] + '\n' + '午後は合奏室の窓を閉めました。',
        'action': '午後は合奏室の窓を閉めました。'},
        (FOCUS, '午後は合奏室の窓を閉めました。', LATER_ANSWER),
        (FOCUS, '午後は合奏室の窓を閉めました。', LATER_ANSWER.replace('私は', '私は、', 1)),
        id='long-original-independent-action-and-later-wish'),
    ('言い方を大切にしたい。', (RECORD, '言い方を大切にしたい。'), (RECORD, '言い方を大切にしたい。')),
    pytest.param((ANSWER, 'だから、同僚に順番を説明しました。'),
        (RECORD, 'だから、同僚に順番を説明しました。', ANSWER),
        (RECORD + 'だから、同僚に順番を説明しました。', ANSWER), id='written-connection'),
    pytest.param((ANSWER, '昼休みに公園を散歩した。'),
        (RECORD, '昼休みに公園を散歩した。', ANSWER),
        (RECORD, '昼休みに公園を散歩した。', ANSWER), id='independent-action'),
], indirect=['selection'])
def test_selected_answer_survives_piece_issue_edit_save_and_reload(application, selection, model_fields, blocks):
    client, model_calls = application
    _, _, source, question, _ = selection
    history = client.get('/deep-insight')
    assert history.status_code == 200, history.text
    assert [(row['id'], row.get('piece_source_input_id')) for row in history.json()['history']] == [(question, source)]

    # Older ready notifications can reopen a single answer by question ID.
    reopened = client.get(f'/deep-insight/questions/{question}')
    assert reopened.status_code == 200, reopened.text
    assert reopened.json() == history.json()['history'][0]
    selected = reopened.json()
    url = f"/emotion/piece/source-ref/{selected['piece_source_input_id']}"
    ref = client.get(url, params={'deep_insight_question_id': selected['id']})
    assert ref.status_code == 200, ref.text
    wire = ref.json()
    assert wire == {'source_kind': 'deep_insight_record_answer', 'source_input_id': source,
                    'deep_insight_question_id': question, 'source_commitment': wire['source_commitment']}

    visuals = {'theme_id': 'soft_paper', 'aspect_ratio': '4:5', 'branding_mode': None}
    request = {'source_ref': wire, 'requested_format': None, 'visual_selection': visuals}
    issued = client.post(PREVIEW, headers={'Idempotency-Key': 'selected-piece'}, json=request)
    assert issued.status_code == 200, issued.text
    preview = issued.json()
    assert model_calls == [model_fields]
    assert preview['piece_text'] == '\n\n'.join(blocks)
    assert preview['content_payload']['body_blocks'] == list(blocks)
    assert QUESTION not in issued.text and 'source_lineage' not in preview

    visual = client.patch(f"{PREVIEW}/{preview['preview_id']}", json={
        'expected_preview_revision': preview['preview_revision'],
        'visual_selection': visuals | {'aspect_ratio': '9:16'},
    })
    assert visual.status_code == 200, visual.text
    edited = visual.json()
    assert edited['piece_text'] == preview['piece_text'] and edited['preview_revision'] == 2
    saved = client.post('/emotion/piece/save', headers={'Idempotency-Key': 'save-selected-piece'}, json={
        'preview_id': edited['preview_id'], 'expected_preview_revision': edited['preview_revision'],
        **{key: edited[key] for key in ('piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')},
    })
    assert saved.status_code == 200, saved.text
    saved_url = f"/emotion/piece/{saved.json()['piece_id']}"
    detail = client.get(saved_url)
    assert detail.status_code == 200, detail.text
    assert detail.json()['piece_text'] == edited['piece_text']
    assert detail.json()['content_payload']['body_blocks'] == list(blocks)
    assert QUESTION not in detail.text and 'source_lineage' not in detail.json()
    posted = client.patch(f'{saved_url}/visibility', headers={'X-Piece-Publication': '1'}, json={
        'expected_row_version': detail.json()['row_version'], 'visibility_scope': 'public'})
    assert posted.status_code == 200, posted.text
    detail = client.get(saved_url)
    assert detail.status_code == 200 and detail.json()['visibility_scope'] == 'public'
    assert detail.json()['piece_text'] == preview['piece_text']
    export = client.get(f'{saved_url}/export')
    assert export.status_code == 200, export.text
    assert export.json() == detail.json()
    assert model_calls == [model_fields]


@pytest.mark.parametrize('selection', [LONG_SELECTION | {
    'action': 'だから、午後は合奏室の窓を閉めました。'}], indirect=True)
def test_long_source_cannot_move_a_dependent_action_to_the_selected_paragraph(application, selection):
    client, model_calls = application
    _, _, source, question, _ = selection
    ref = client.get(f'/emotion/piece/source-ref/{source}', params={'deep_insight_question_id': question})
    assert ref.status_code == 422, ref.text
    answer = client.get(f'/deep-insight/questions/{question}').json()
    assert answer['answer_text'] == LATER_ANSWER
    assert 'piece_source_input_id' not in answer and model_calls == []


@pytest.mark.parametrize('selection', [LONG_SELECTION], indirect=True)
@pytest.mark.parametrize('change', ['edited', 'deleted'])
def test_stale_ref_cannot_issue_a_piece_from_the_old_long_record(application, linked_db, selection, change):
    client, model_calls = application
    _, _, source, question, _ = selection
    ref_path = f'/emotion/piece/source-ref/{source}'
    ref = client.get(ref_path, params={'deep_insight_question_id': question})
    assert ref.status_code == 200, ref.text
    if change == 'edited':
        updated = linked_db.query('update public.emotions set memo=$1 where id=$2',
                                  ['今日は資料だけ受け取りました。', source])
    else:
        updated = linked_db.query('delete from public.emotions where id=$1', [source])
    assert 'code' not in updated, updated
    for _ in range(2):
        stale = client.post(PREVIEW, headers={'Idempotency-Key': 'stale-long-piece'}, json={
            'source_ref': ref.json(), 'requested_format': None,
            'visual_selection': {'theme_id': 'soft_paper', 'aspect_ratio': '4:5', 'branding_mode': None}})
        assert stale.status_code in (404, 409), stale.text
    assert model_calls == []
    reopened = client.get(f'/deep-insight/questions/{question}')
    assert reopened.status_code == 200 and reopened.json()['answer_text'] == LATER_ANSWER
    assert 'piece_source_input_id' not in reopened.json()


def test_notification_reopens_piece_source_outside_recent_history(application, linked_db, selection):
    client, model_calls = application
    owner, _, source, question, _ = selection
    assert 'code' not in linked_db.query("""
        update public.deep_insight_questions
        set issued_on=issued_on-41, issued_at=issued_at-interval '41 days',
            answered_at=answered_at-interval '41 days'
        where user_id=$1 and id=$2
    """, [owner, question])
    assert 'code' not in linked_db.query("""
        insert into public.deep_insight_questions
          (user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key,answer_text,answered_at)
        select q.user_id,'theme','仕事・学び','今日の工夫は何ですか？',q.issued_on+day,
          q.issued_at+day*interval '1 day','theme-key-'||day,'theme-text-'||day,'今朝は先に資料を確認しました。',
          q.answered_at+day*interval '1 day'
        from public.deep_insight_questions q cross join generate_series(1,40) day
        where q.user_id=$1 and q.id=$2
    """, [owner, question])

    history = client.get('/deep-insight').json()
    assert len(history['history']) == 40 and all(row['id'] != question for row in history['history'])
    assert history['records'] is None
    reopened = client.get(f'/deep-insight/questions/{question}')
    assert reopened.status_code == 200 and reopened.json()['id'] == question
    assert reopened.json()['answer_text'] == ANSWER and reopened.json()['piece_source_input_id'] == source
    assert model_calls == []


def test_wrong_or_revoked_selection_does_not_reach_model(application, linked_db, selection):
    client, model_calls = application
    owner, _, source, question, other_record = selection
    wrong = client.get(f'/emotion/piece/source-ref/{other_record}', params={'deep_insight_question_id': question})
    assert wrong.status_code == 404
    source_path = f'/emotion/piece/source-ref/{source}'
    ref = client.get(source_path, params={'deep_insight_question_id': question})
    assert ref.status_code == 200, ref.text
    assert 'code' not in linked_db.query("update public.profiles set subscription_tier='plus' where id=$1", [owner])
    assert client.get(source_path, params={'deep_insight_question_id': question}).status_code == 404
    assert 'piece_source_input_id' not in client.get('/deep-insight').json()['history'][0]
    reopened = client.get(f'/deep-insight/questions/{question}')
    assert reopened.status_code == 200 and reopened.json()['answer_text'] == ANSWER
    assert 'piece_source_input_id' not in reopened.json()
    assert model_calls == []


def test_history_omits_an_answer_that_requires_the_generated_question(application, linked_db, selection):
    client, model_calls = application
    _, _, source, question, _ = selection
    assert 'code' not in linked_db.query(
        'update public.deep_insight_questions set answer_text=$1 where id=$2',
        ['相手が一人の時です。', question],
    )
    assert 'piece_source_input_id' not in client.get('/deep-insight').json()['history'][0]
    reopened = client.get(f'/deep-insight/questions/{question}')
    assert reopened.status_code == 200 and 'piece_source_input_id' not in reopened.json()
    result = client.get(f'/emotion/piece/source-ref/{source}', params={'deep_insight_question_id': question})
    assert result.status_code == 422
    assert model_calls == []
