"""Explicit CMEE realization of admitted model prose, without inference.

The recorded rows are fictional November 14 raw, not mock outputs invented
for this implementation. Re-review under a new private profile does not claim
a new model response, the original request's admission, or human acceptance.
"""
import asyncio
from dataclasses import replace
import hashlib
import json
from pathlib import Path

import httpx
import pytest

import piece_model_source as model
from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
from cocolon_meaning_experience_engine.piece_semantic_admission import (
    PieceModelInputV1, PIECE_FIELD_SLOTS_FORMAT, prepare_piece_model_request,
    receive_piece_model_candidate,
)
from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE, MODEL_REALIZATION_PROFILE
from piece_v2_contract import canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, generate_piece_candidate
from test_cmee_piece_finite_request_reuse import source
from test_piece_model_finite_scope import request
from test_cmee_piece_request_saved_pipeline import saved_piece_db, _run_saved_request


RECORDED = json.loads((Path(__file__).parent / 'fixtures/piece_cmee_realization_recorded.json').read_text())
IMMEDIATE_THOUGHT = (
    'このあと初めて展示会の受付をする。'
    '私が受付の手順を間違えることより、来た人が場所を聞けないまま通り過ぎることが心配だ。'
    '案内のあとに、質問してもらう時間を取りたい。'
)
INDEPENDENT_ACTION = '案内の手順を紙一枚にまとめた。地図も用意しておいた。'


@pytest.mark.parametrize(('opening', 'reason'), [
    ('このあと初めて展示会の受付をする。', None),
    ('この後、初めて展示会の受付をする。', None),
    ('このあとの予定を確認する。', 'unresolved_reference'),
    ('この後半を読み直す。', 'unresolved_reference'),
    ('この後輩に案内する。', 'unresolved_reference'),
    ('このあと、そこで展示会の受付をする。', 'unresolved_reference'),
    ('これから、そこへ行く。', 'unresolved_reference'),
    ('これから、二週間の作業予定を確認する。', 'unresolved_reference'),
    ('これから取り出した資料を見直す。', 'unresolved_reference'),
    ('私はこれから、資料を取り出した。', 'unresolved_reference'),
    ('これから、部品を取り外した。', 'unresolved_reference'),
    ('私はこれから、資料を取り出したい。', 'unresolved_reference'),
    ('これから、sample@example.comの連絡先を確認する。', 'existing_safety_detector'),
])
def test_immediate_time_keeps_the_written_scope_and_the_rest_of_the_record(opening, reason):
    thought = opening + IMMEDIATE_THOUGHT.split('。', 1)[1]
    saved = source(thought, field='memo', other=INDEPENDENT_ACTION, emotions=['不安'],
        details=[dict(type='不安', strength='strong')])
    req = replace(request(saved), tier='plus')
    prepared = prepare_piece_model_request(req, realization_profile=MODEL_MEMO_SELECTION_PROFILE)

    def generate(body):
        receipt = receive_piece_model_candidate(prepared,
            raw_output=json.dumps({'field_blocks': {'memo_0': body}}, ensure_ascii=False),
            finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            realization_profile=MODEL_MEMO_SELECTION_PROFILE)
        assert receipt.status == 'CANDIDATE_UNREVIEWED'
        return MeaningExperienceEngine().generate(req, semantic_input=PieceModelInputV1(prepared, receipt))

    out = generate(thought)
    if reason is not None:
        assert out.artifact is None
        assert out.reason_codes == (reason,)
        return
    assert out.artifact.body_blocks == (thought,)
    assert out.source_meaning.saved_snapshot == saved
    for changed in (thought.replace('受付をする。', '受付をした。'),
                    thought.replace('聞けないまま', '聞けるまま'),
                    thought.replace('時間を取りたい。', '時間を取った。')):
        assert generate(changed).artifact is None


@pytest.mark.parametrize(('tier', 'paragraphs', 'action', 'preserve_surface'), [
    ('plus', tuple(sentence + '。' for sentence in IMMEDIATE_THOUGHT.rstrip('。').split('。')),
     INDEPENDENT_ACTION, True),
    ('plus', ('これから、陶芸教室で手順を確認する。', '道具を触ってもいいかはまだ決めていない。',
              '始める前に、先生に尋ねたい。'), '持ち物の一覧を手帳に書いた。', True),
    ('free', ('このあとは譜面を整理する。演奏会に出るかはまだ決めていない。',),
     '譜面を机に並べた。', True),
    ('free', ('これから二週間、毎日手順を確認する。',), '練習日を手帳に書いた。', False),
    ('plus', ('これからまず窓口の順番を確認します。まだ交代は決めていません。',),
     '当番表を机に並べました。', True),
])
def test_written_future_time_from_history_uses_normal_piece_preview_save_and_reread(
        saved_piece_db, monkeypatch, tier, paragraphs, action, preserve_surface):
    seen = []

    def receive(request):
        payload = json.loads(request.content)
        prompt, user = payload['messages']
        control = json.loads(user['content'])['control']
        field_blocks = {key: slot['literal'] for key, slot in control['field_slots'].items()}
        assert ('preserve_source_surfaceがtrue' in prompt['content']) is preserve_surface
        assert all(control['content_selection']['field_slots'][key].get('preserve_source_surface', False)
                   is preserve_surface for key in field_blocks)
        assert action not in user['content']
        seen.append(tuple(field_blocks.values()))
        return httpx.Response(200, json=dict(
            model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(
                {'field_blocks': field_blocks}, ensure_ascii=False)))]))

    source_type = model.SharedPieceModelSource
    monkeypatch.setattr(model, 'SharedPieceModelSource',
        lambda **kwargs: source_type(**kwargs, transport=httpx.MockTransport(receive)))
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_9B_SELECTOR)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', 'https://synthetic-piece.invalid/v1/chat/completions')
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_MODEL', model.NINE_B_MODEL)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_API_KEY', 'synthetic-existing-piece-key-32')

    stamp = saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    record = dict(id='immediate-time', created_at=stamp, memo='\n'.join(paragraphs),
        memo_action=action, category=['仕事', '学習'], emotions=['不安'],
        emotion_details=[dict(type='不安', strength='strong')])
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert seen == [paragraphs]
    assert result['detail']['content_payload']['body_blocks'] == list(paragraphs)
    assert result['source_unchanged'] and result['emlis_unchanged']


def fixed_input(monkeypatch, saved, raw, *, new, tier='free', fmt=None):
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_SELECTOR if new else model.SELECTOR)
    req = replace(request(saved), tier=tier, requested_format=fmt)
    prepared = prepare_piece_model_request(req)
    receipt = receive_piece_model_candidate(prepared, raw_output=raw, finish_reason='stop',
        candidate_format=PIECE_FIELD_SLOTS_FORMAT,
        realization_profile=MODEL_REALIZATION_PROFILE if new else None)
    return req, PieceModelInputV1(prepared, receipt)


def recorded_source(row):
    rec = row['original']
    return PieceSourceSnapshot('recorded-fictional-owner', rec['id'], 'emlis.current_input_bundle.v1',
        '\n\n'.join(rec[k] for k in ('memo', 'memo_action') if rec[k]),
        saved_original_json=canonical_json_bytes(rec))


@pytest.mark.parametrize('row', RECORDED['rows'], ids=lambda row: row['case_id'])
def test_recorded_whole_outputs_change_without_mutating_raw_or_source(monkeypatch, row):
    assert RECORDED['all_fictional'] is True
    raw = row['raw_output']
    assert hashlib.sha256(raw.encode()).hexdigest() == row['raw_sha256']
    saved = recorded_source(row)
    original = saved.saved_original_json
    old_req, old_input = fixed_input(monkeypatch, saved, raw, new=False)
    old = MeaningExperienceEngine().generate(old_req, semantic_input=old_input)
    new_req, new_input = fixed_input(monkeypatch, saved, raw, new=True)
    new = MeaningExperienceEngine().generate(new_req, semantic_input=new_input)
    assert old.artifact is not None, old.reason_codes
    assert new.artifact is not None, new.reason_codes
    assert new.artifact.model_body_blocks == old.artifact.body_blocks
    assert old_input.receipt.raw_output == new_input.receipt.raw_output == raw
    assert saved.saved_original_json == original
    assert new.artifact.piece_text != old.artifact.piece_text
    assert new.artifact.realization_profile == MODEL_REALIZATION_PROFILE
    if row['case_id'] == 'COHERENT-PARAGRAPH':
        assert new.artifact.piece_text == old.artifact.piece_text.replace(
            '私は、返事をする前にメモを見返したい。', '返事をする前にメモを見返したい。')
        # Unproved narrator links stay explicit. This is not general editing.
        assert new.artifact.piece_text.count('私は、') == 4
    else:
        assert new.artifact.piece_text == old.artifact.piece_text.replace(
            'おれは、同僚となら', '同僚となら').replace(
            '僕は、相手に合わせるために', '相手に合わせるために')
        assert new.artifact.body_blocks[0].startswith('おれは、')
        assert new.artifact.body_blocks[1].startswith('僕は、')
        assert '気がする。まだ、次に行く日は決めていない。' in new.artifact.body_blocks[0]
    candidate = generate_piece_candidate(saved, authenticated_owner_id=saved.owner_id,
        model_candidate=new_input)
    assert candidate['piece_text'] == new.artifact.piece_text
    assert new.artifact.realization_edits


@pytest.mark.parametrize('text,body', [
    ('私は司書から資料の確認を頼まれませんでした。', '私は司書から資料の確認を頼まなかった。'),
    ('僕は農作業が好きでした。', '僕は農作業が好きだ。'),
])
def test_failed_model_meaning_is_never_replaced_by_native_author(monkeypatch, text, body):
    raw = json.dumps({'field_blocks': {'memo_0': body}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo'), raw, new=True)
    out = MeaningExperienceEngine().generate(req, semantic_input=value)
    assert out.artifact is None
    assert value.receipt.raw_output == raw


def test_duplicate_occurrences_and_quote_boundaries_are_not_guessed(monkeypatch):
    text = '私は、静かな時間を大切にしたい。私は、静かな時間を大切にしたい。'
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo'), raw, new=True)
    out = MeaningExperienceEngine().generate(req, semantic_input=value)
    assert out.artifact is not None, out.reason_codes
    assert out.artifact.piece_text == text and out.artifact.realization_edits == ()


@pytest.mark.parametrize('text,expected', [
    ('僕にとって重要なのは、一人で予定を考える時間です。',
     '僕にとって、一人で予定を考える時間が重要です。'),
    ('疲れているなら、私が選びたいのは、音楽を聴く時間です。まだ、出かける日は決めていません。',
     '疲れているなら、私は音楽を聴く時間を選びたい。まだ、出かける日は決めていません。'),
])
def test_existing_evaluation_and_scoped_expression_are_realized_not_only_topic_elision(
        monkeypatch, text, expected):
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo'), raw, new=True)
    out = MeaningExperienceEngine().generate(req, semantic_input=value)
    assert out.artifact is not None, out.reason_codes
    assert out.artifact.piece_text == expected
    assert value.receipt.raw_output == raw


def test_quoted_discourse_keeps_all_model_words_and_does_not_gain_a_narrator(monkeypatch):
    text = '友人が「よかった！！また会おう」と言ってくれた。私は一緒に過ごせたことが嬉しかった。'
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo', emotions=['喜び'],
        details=[dict(type='喜び', strength='strong')]), raw, new=True)
    out = MeaningExperienceEngine().generate(req, semantic_input=value)
    assert out.artifact is not None, out.reason_codes
    assert out.artifact.piece_text == text and out.artifact.realization_edits == ()


@pytest.mark.parametrize('fmt', ['short_essay', 'quote', 'declaration'])
def test_three_formats_use_existing_source_eligibility(monkeypatch, fmt):
    text = '私が大切にしたいのは、自分で納得して選ぶ時間です。'
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo'), raw,
        new=True, tier='premium', fmt=fmt)
    out = MeaningExperienceEngine().generate(req, semantic_input=value)
    assert out.artifact is not None, out.reason_codes
    assert out.artifact.format_type == fmt
    assert out.artifact.piece_text == '私は、自分で納得して選ぶ時間を大切にしたい。'
    assert value.receipt.raw_output == raw
    assert generate_piece_candidate(req.source, authenticated_owner_id=req.source.owner_id,
        tier='premium', requested_format=fmt, model_candidate=value)['format_type'] == fmt


def test_model_cannot_award_declaration_to_uncertain_or_multisentence_source(monkeypatch):
    text = '私は、陶芸を選びたい。まだ決めていない。'
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo'), raw,
        new=True, tier='premium', fmt='declaration')
    assert MeaningExperienceEngine().generate(req, semantic_input=value).artifact is None
    req = replace(req, tier='free', requested_format='quote')
    assert MeaningExperienceEngine().generate(req, semantic_input=value).artifact is None


def test_profile_is_frozen_in_preparation_receipt_and_configured_transport(monkeypatch):
    text = '私は、静かな時間を大切にしたい。私は、自分で確かめたい。'
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, value = fixed_input(monkeypatch, source(text, field='memo'), raw, new=True)
    for key, val in dict(EMLIS_NATURAL_REPLY_ENDPOINT='https://synthetic-piece.invalid/v1/chat/completions',
                        EMLIS_NATURAL_REPLY_MODEL='synthetic-existing-model',
                        EMLIS_NATURAL_REPLY_API_KEY='synthetic-existing-piece-key-32').items():
        monkeypatch.setenv(key, val)
    seen = []
    def handler(http_request):
        payload = json.loads(http_request.content)
        material = json.loads(payload['messages'][1]['content'])
        assert material['control']['realization_profile'] == MODEL_REALIZATION_PROFILE
        seen.append(payload)
        return httpx.Response(200, json=dict(model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=raw))]))
    real = model.Shared4BPieceModelSource
    monkeypatch.setattr(model, 'Shared4BPieceModelSource',
        lambda **kwargs: real(**kwargs, transport=httpx.MockTransport(handler)))
    configured = model.application_piece_model_source()
    receipt = asyncio.run(model.call_piece_model_source(configured, value.prepared, source_request=req))
    assert len(seen) == 1 and receipt.raw_output == raw
    assert json.loads(receipt.metadata_json)['realization_profile'] == MODEL_REALIZATION_PROFILE
    assert MeaningExperienceEngine().generate(req,
        semantic_input=PieceModelInputV1(value.prepared, receipt)).artifact is not None
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.SELECTOR)
    with pytest.raises(RuntimeError, match='configuration_changed'):
        configured.require_current()


def test_explicit_realization_authoring_reuses_frozen_profile_without_env_rebinding(monkeypatch):
    from cocolon_meaning_experience_engine.piece_semantic_admission import (
        PieceSemanticError, validate_piece_model_input,
    )

    text = '私は、静かな時間を大切にしたい。私は、自分で確かめたい。'
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    req, old = fixed_input(monkeypatch, source(text, field='memo'), raw, new=False)
    build = lambda prepared: model.build_piece_model_messages(prepared,
        include_authoring_constraints=True, source_request=req, include_editorial_choices=True)
    old_messages = build(old.prepared)
    old_bytes = old.prepared.private_json, old.receipt
    monkeypatch.setenv('PIECE_MODEL_SOURCE', 'off')
    explicit = prepare_piece_model_request(req, realization_profile=MODEL_REALIZATION_PROFILE)
    frozen = explicit.private_json
    messages = build(explicit)
    assert json.loads(messages[1]['content'])['control']['realization_profile'] == MODEL_REALIZATION_PROFILE
    assert explicit.private_json == frozen
    assert build(old.prepared) == old_messages
    assert (old.prepared.private_json, old.receipt) == old_bytes
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_SELECTOR)
    with pytest.raises(PieceSemanticError, match='piece_model_input_binding'):
        validate_piece_model_input(req, old)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_configured_realization_is_saved_and_reread_without_model_reacquisition(
        saved_piece_db, monkeypatch, tier):
    text = ('私は、静かに考える時間を大切にしたい。'
            '私は、返事の前にメモを見返したい。')
    expected = text.replace('私は、返事の前に', '返事の前に')
    raw = json.dumps({'field_blocks': {'memo_0': text}}, ensure_ascii=False)
    for key, val in dict(PIECE_MODEL_SOURCE=model.CMEE_SELECTOR,
                        EMLIS_NATURAL_REPLY_ENDPOINT='https://synthetic-piece.invalid/v1/chat/completions',
                        EMLIS_NATURAL_REPLY_MODEL='synthetic-existing-model',
                        EMLIS_NATURAL_REPLY_API_KEY='synthetic-existing-piece-key-32').items():
        monkeypatch.setenv(key, val)
    seen = []
    def handler(http_request):
        payload = json.loads(http_request.content)
        seen.append(payload)
        return httpx.Response(200, json=dict(model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=raw))]))
    real = model.Shared4BPieceModelSource
    monkeypatch.setattr(model, 'Shared4BPieceModelSource',
        lambda **kwargs: real(**kwargs, transport=httpx.MockTransport(handler)))
    record = dict(id='fictional-private-realization-save',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=text, memo_action=None, category=['生活'], emotions=['自己理解'],
        emotion_details=[dict(type='自己理解', strength='medium')])
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert result['detail']['piece_text'] == expected
    assert result['quota_consumptions'] == 1
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert len(seen) == 1
