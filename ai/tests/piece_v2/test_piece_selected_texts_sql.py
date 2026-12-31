"""Selected authored material against disposable PostgreSQL and the actual Piece SQL."""
import json
from asyncio import run
from uuid import uuid4

import pytest

from piece_v2_source_adapter import piece_selected_handoff_from_binding
from test_b05_selected_reason_correction import (
    corrected_db, effective_fence_db, history_piece_db, image_quota_db, mixed_fence_db,
    natural_refined_db, piece_db, recovered_natural_db, refined_pipeline_db, revised_frame_db,
    save_definition_before_image_quota, saved_piece_db, selected_answer_db, selected_reason_db, migrate,
)
from test_b05_refined_source_fence_sql import _RECORD, _issue_args, _mutation_args, _saved_args, rpc, _update
from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from emlis_thread_service import EmlisThreadService, Q3_PROFILE
from test_b05_natural_refined_saved_pipeline import _bind, ONE, THREE
from test_eius_observation import install_eius


ISSUE = 'piece_issue_preview_v2'
VISUAL = 'piece_mutate_preview_visual_v2'
SAVE = 'piece_save_v2'
NOTE = '誘う前に何度も相談に乗ってくれた相手です。'
ANSWERS = ('今は、私は嬉しい。', '今は、私は怖い。', '今は、私は寂しい。')


@pytest.fixture(scope='module')
def selected_db(selected_reason_db):
    db = selected_reason_db
    install_eius(db)
    migrate(db, '20261231112000_emlis_eius_piece_choices.sql')
    migrate(db, '20261231112100_emlis_piece_selected_material.sql')
    return db


def eius(db, state, action, **payload):
    t = state['snapshot_before']['thread']
    body = dict(thread_id=t['id'], expected_revision=t['revision'], target_event_id=t['last_observation_event_id'],
                key='note', explanation=NOTE, target_text='引用したAIの文章')
    result = db.query("select public.emlis_interpretation_update($1,$2,$3,'synthetic',1) as item",
                      [state['owner'], action, json.dumps(body | payload)], 'service_role', error_message=True)
    assert 'code' not in result, result
    return result['rows'][0]['item']


def question_first(db, monkeypatch, tier, choices, *, skip_last=False):
    owner, parent = str(uuid4()), str(uuid4())
    _update(db, 'insert into auth.users values ($1)', [owner])
    _update(db, 'insert into public.profiles values ($1,$2)', [owner, tier])
    _update(db, """insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,'',
                   array['仕事'],array['不安'],$4::jsonb)""",
            [parent, owner, THREE if tier == 'premium' else ONE, json.dumps([dict(type='不安', strength='medium')])])
    _bind(db, monkeypatch, owner, 'selected')

    async def provider(material):
        return NaturalReply('記録を受け取る合成の返事です。', 'synthetic-natural-provider', material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=provider, paid_question_policy=True)
    current = run(service.start(owner, parent))
    tid = current['thread_id']
    for index, selected in enumerate(choices):
        current = run(service.answer(owner, tid, question_id=current['pending_question']['question_id'],
            expected_revision=current['revision'], idempotency_key='answer-'+str(index),
            answer_text=ANSWERS[index], include_in_piece=selected,
            authored_at=db.query('select clock_timestamp() as t')['rows'][0]['t']))
        if index+1 < len(choices) or skip_last:
            current = run(service.action(owner, tid, action='continue',
                expected_revision=current['revision'], idempotency_key='continue-'+str(index)))
    if not choices or skip_last or current['state']=='AWAITING_CONTINUE':
        action = 'skip' if not choices or skip_last else 'stop'
        current = run(service.action(owner, tid, action=action, expected_revision=current['revision'],
            question_id=(current['pending_question'] or {}).get('question_id'), idempotency_key=action))
    assert current['state']=='COMPLETED' and current['current_observation']
    snapshot = run(service.store.read(owner, input_id=parent))
    return dict(owner=owner, source_id=parent, token='selected', thread_id=tid,
                snapshot_before=snapshot, original=snapshot['original'])


def prepare(db, monkeypatch, choices, note, *, tier='plus', **kwargs):
    state = question_first(db, monkeypatch, tier, choices)
    choice = {} if note is None else dict(include_in_piece=note)
    created = eius(db, state, 'submit', **choice, **kwargs)
    assert 'item' in created, created
    note_id = created['item']['id']
    return state | dict(note_id=note_id)


def read(db, state, commitment=None):
    result = db.query('select public.piece_selected_texts_binding($1,$2,$3) as binding',
                      [state['owner'], state['source_id'], commitment], 'service_role', error_message=True)
    assert 'code' not in result, result
    return result['rows'][0]['binding']


def typed_case(state, binding):
    selected = piece_selected_handoff_from_binding(state['owner'], state['source_id'], binding)
    lineage = selected.lineage_payload()
    record = _RECORD()
    record['source_lineage'] = lineage
    return dict(owner=state['owner'], record=record, expected=dict(original=state['original'], lineage=lineage))


@pytest.mark.parametrize('answer,note', [(False, False), (True, False), (False, True), (True, True)])
def test_answer_and_note_are_independent(selected_db, monkeypatch, answer, note):
    db = selected_db
    state = prepare(db, monkeypatch, [answer], note)
    binding = read(db, state)
    assert binding and set(binding) == {'original', 'subscription_tier', 'commitment', 'texts'}
    assert binding['original'] == state['original'] and binding['subscription_tier'] == 'plus'
    assert binding['texts'] == ([ANSWERS[0]] if answer else []) + ([NOTE] if note else [])
    assert binding['commitment'].startswith('sha256:') and len(binding['commitment']) == 71
    assert read(db, state, binding['commitment']) == binding
    assert read(db, state, 'sha256:' + '0' * 64) is None
    assert read(db, state | dict(owner=str(uuid4()))) is None
    case = typed_case(state, binding)
    issued = rpc(db, ISSUE, _issue_args(case) | dict(p_expected_subscription_tier='plus'))
    assert issued.get('preview_revision') == 1, issued
    payload = dict(id=state['note_id'], key='reread')
    assert eius(db, state, 'reread', **payload)['acquired']
    assert read(db, state, binding['commitment']) == binding
    assert eius(db, state, 'finish_reread', reply_text='返信', **payload)['item']['state'] == 'ready'
    assert read(db, state, binding['commitment']) == binding
    saved = rpc(db, SAVE, _saved_args(case, issued) | dict(p_expected_subscription_tier='plus'))
    assert saved.get('visibility_scope') == 'private', saved


@pytest.mark.parametrize('choices,note,expected', [
    ((True, False, True), True, [ANSWERS[0], ANSWERS[2], NOTE]),
    ((True, True, True), True, [*ANSWERS, NOTE]),
    ((None, False), True, [NOTE]),
    ((None,), True, [NOTE]),
    ((), True, [NOTE]),
])
def test_only_selected_authored_text_in_order(selected_db, monkeypatch, choices, note, expected):
    db = selected_db
    state = prepare(db, monkeypatch, choices, note, tier='premium')
    binding = read(db, state)
    assert binding and binding['texts'] == expected
    case = typed_case(state, binding)
    args = _issue_args(case)
    issued = rpc(db, ISSUE, args)
    assert issued.get('preview_revision') == 1, issued
    assert rpc(db, ISSUE, args)['idempotency_replayed']
    mutated = rpc(db, VISUAL, _mutation_args(db, case, issued))
    assert mutated.get('preview_revision') == 2, mutated
    save_args = _saved_args(case, issued | mutated)
    saved = rpc(db, SAVE, save_args)
    assert saved.get('lifecycle_status') == 'saved' and saved['visibility_scope'] == 'private', saved
    assert eius(db, state, 'delete', id=state['note_id'], expected_revision=1)['ok']
    assert read(db, state, binding['commitment']) is None
    replay = rpc(db, SAVE, save_args | dict(p_replay_only=True, p_expected_source_state=None))
    assert replay == saved | dict(idempotency_replayed=True)


def test_only_current_note_and_never_legacy_material(selected_db, monkeypatch):
    db = selected_db
    state = prepare(db, monkeypatch, [None], None)
    assert read(db, state)['texts'] == []
    state = prepare(db, monkeypatch, [False], True, needs_detail=True)
    assert read(db, state)['texts'] == [NOTE]
    created = eius(db, state, 'submit', include_in_piece=True, key='other', explanation='補足です。')
    assert read(db, state)['texts'] == ['補足です。']
    assert eius(db, state, 'delete', id=created['item']['id'], expected_revision=1)['ok']
    assert read(db, state)['texts'] == []


@pytest.mark.parametrize('change', ['edit', 'delete', 'secret', 'downgrade', 'answer', 'record', 'malformed', 'unfenced'])
def test_drafts_recheck_current_selection_and_source(selected_db, monkeypatch, change):
    db = selected_db
    state = prepare(db, monkeypatch, [True], True, tier='premium')
    binding = read(db, state)
    case = typed_case(state, binding)
    args = _issue_args(case)
    issued = rpc(db, ISSUE, args)
    assert issued.get('preview_revision') == 1, issued
    changes = {
        'secret': ('update public.emotions set is_secret=true where id=$1', state['source_id']),
        'record': ("update public.emotions set memo=memo||'更新' where id=$1", state['source_id']),
        'downgrade': ("update public.profiles set subscription_tier='free' where id=$1", state['owner']),
        'answer': ("""update public.emlis_thread_events set payload=payload||'{"include_in_piece":false}'
                      where thread_id=$1 and kind='ANSWER'""", state['thread_id']),
        'malformed': ("""update public.emlis_thread_events set payload=payload||'{"include_in_piece":"true"}'
                         where thread_id=$1 and kind='ANSWER'""", state['thread_id']),
    }
    save_args = _saved_args(case, issued)
    if change == 'unfenced':
        save_args.update(p_expected_source_state=None, p_expected_subscription_tier=None)
    else:
        if change in ('edit', 'delete'):
            assert eius(db, state, change, id=state['note_id'], expected_revision=1, explanation='変更した補足')['ok']
            assert read(db, state)['texts'] == [ANSWERS[0]]
        else:
            sql, parameter = changes[change]
            _update(db, sql, [parameter])
        assert read(db, state, binding['commitment']) is None
        assert rpc(db, ISSUE, args).get('message') == 'PIECE_CONFLICT'
        assert rpc(db, VISUAL, _mutation_args(db, case, issued)).get('message') == 'PIECE_CONFLICT'
    assert rpc(db, SAVE, save_args).get('message') == 'PIECE_CONFLICT'
    assert db.query('select 1 from public.piece_quota_consumptions where owner_user_id=$1', [state['owner']])['rows'] == []


def test_typed_issue_and_rpc_access_are_fenced(selected_db, monkeypatch):
    db = selected_db
    state = prepare(db, monkeypatch, [True], True)
    for role in ('anon', 'authenticated'):
        assert db.query('select public.piece_selected_texts_binding($1,$2)',
                        [state['owner'], state['source_id']], role).get('code') == '42501'
    args = _issue_args(typed_case(state, read(db, state)))
    args.pop('p_expected_subscription_tier')
    args.pop('p_expected_source_state')
    issued = rpc(db, ISSUE, args)
    assert issued.get('preview_revision') == 1, issued
    args['p_record']['source_lineage']['selected_texts']['source_commitment'] = 'sha256:' + 'f' * 64
    assert rpc(db, ISSUE, args).get('message') == 'PIECE_CONFLICT'
    args['p_idempotency_key_hash'] = '2' * 64
    assert rpc(db, ISSUE, args).get('message') == 'PIECE_CONFLICT'


def test_legacy_correction_without_an_answer_uses_only_original(selected_db, monkeypatch):
    db = selected_db
    state = question_first(db, monkeypatch, 'plus', [])
    t = state['snapshot_before']['thread']

    async def provider(material):
        return NaturalReply('補足の内容を受け取りました。', 'synthetic-natural-provider', material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=provider, paid_question_policy=True)
    corrected = run(service.correct_interpretation(state['owner'], t['id'], expected_revision=t['revision'],
        idempotency_key='correction', target_event_id=t['last_observation_event_id'],
        target_text='記録', explanation=NOTE))
    assert corrected['state'] == 'COMPLETED' and corrected['correction_saved']
    assert read(db, state)['texts'] == []


@pytest.mark.parametrize('answer_count', [1, 2])
def test_skipping_last_issued_question_preserves_the_actual_answers(selected_db, monkeypatch, answer_count):
    state = question_first(selected_db, monkeypatch, 'premium', [True] * answer_count, skip_last=True)
    assert state['snapshot_before']['thread']['issued_count'] == answer_count + 1
    binding = read(selected_db, state)
    assert binding and binding['texts'] == list(ANSWERS[:answer_count]), binding


def test_existing_explicit_draft_survives_new_note_but_new_issue_must_use_selection(selected_db, monkeypatch):
    from test_b05_effective_round_sql_fence import _case

    db = selected_db
    state = question_first(db, monkeypatch, 'premium', [None])
    legacy = _case(state)
    def bundled():
        result = db.query('select public.piece_emlis_source_read_v2($1,$2) as source',
                          [state['owner'], state['source_id']], 'service_role', error_message=True)
        assert 'code' not in result, result
        return result['rows'][0]['source']

    assert 'selected_texts_required' not in bundled()
    assert read(db, state)['texts'] == []
    issued = rpc(db, ISSUE, _issue_args(legacy))
    assert issued.get('preview_revision') == 1, issued
    assert eius(db, state, 'submit', include_in_piece=True)['item']['state'] == 'saved'
    assert read(db, state)['texts'] == [NOTE]
    assert bundled()['selected_texts_required'] is True
    assert rpc(db, ISSUE, _issue_args(legacy)).get('message') == 'PIECE_CONFLICT'
    saved = rpc(db, SAVE, _saved_args(legacy, issued))
    assert saved.get('lifecycle_status') == 'saved', saved


@pytest.mark.parametrize('answer,note', [(False, False), (True, False), (False, True), (True, True)])
def test_selected_preview_to_private_saved_text(selected_db, monkeypatch, answer, note):
    from asyncio import run
    import httpx
    import supabase_client
    import piece_v2_source_adapter as source
    from piece_v2_preview_service import PiecePreviewService
    from piece_v2_save_service import PieceSaveService

    db = selected_db
    state = prepare(db, monkeypatch, [answer], note)
    owner, parent = state['owner'], state['source_id']
    body = state['original']['memo']
    if answer:
        body += '\n' + ANSWERS[0]
    if note:
        body += '\n' + NOTE

    async def identify(auth):
        assert auth == 'Bearer fixture'
        return owner

    async def fetch(name, args, **kwargs):
        assert name == 'piece_selected_texts_binding'
        assert args['p_owner'] == owner and args['p_saved_input'] == parent
        return httpx.Response(200, json=read(db, state, args['p_expected_commitment']))

    async def write(name, args):
        assert name in (ISSUE, SAVE) and args['p_owner_user_id'] == owner
        result = rpc(db, name, args)
        assert 'code' not in result, result
        return result

    async def load_record(who, pid):
        rows = db.query('SELECT to_jsonb(r) AS row FROM public.piece_records r WHERE owner_user_id=$1 AND id=$2',
                        [who, pid], 'service_role')['rows']
        return rows[0]['row'] if rows else None

    def no_model(*args, **kwargs):
        pytest.fail('unnecessary model call')

    monkeypatch.setattr(source, '_require_user_id', identify)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', fetch)
    auth = 'Bearer fixture'
    handoff = run(source.PieceSavedSourceAdapter().resolve_selected_handoff(auth, parent))
    request = dict(source_ref=dict(source_kind='selected_texts', source_input_id=parent,
                                  source_commitment=handoff.source_commitment),
                   requested_format=None, visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))
    issued = run(PiecePreviewService(model_source=no_model).issue_original(
        auth, request, idempotency_key='saved-selection', ttl_seconds=600, load_record=load_record,
        renderer_version='piece.rn_bitmap_renderer.ios.v2', allowed_renderers=('piece.rn_bitmap_renderer.ios.v2',),
        rpc=write, expected_subscription_tier='plus'))
    assert issued['piece_text'] == body
    save_body = {key: issued[key] for key in ('preview_id', 'piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')}
    save_body['expected_preview_revision'] = issued['preview_revision']
    saved = run(PieceSaveService(load_record=load_record, rpc=write).save(
        auth, authenticated_user_id=owner, request=save_body, idempotency_key='confirm-selection'))
    assert saved['lifecycle_status'] == 'saved'
    row = run(load_record(owner, issued['preview_id']))
    assert row['visibility_scope'] == 'private' and row['piece_text'] == body
