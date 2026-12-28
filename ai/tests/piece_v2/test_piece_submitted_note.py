"""A submitted memo is a whole unit, even with informal punctuation."""
from dataclasses import replace

import pytest

from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import (
    _finish_saved_request, _request, _saved,
    consent as consent, saved_piece_db as saved_piece_db, saved_piece_visual_db as saved_piece_visual_db,
)

_BRIEF = ['窓を開けると涼しかった。', '昼間より夜の風が好きかも。', 'ただ、外の音は気になる']
_ESSAY = ['ホシアカリが公開した短編には、昔好きだった風景がいくつも描かれていて、また読み返したくなった。',
          '「いつか」には続きがある。', '「また」を楽しみに待ちたい。', 'しかし、今は静かに余韻を味わっていたい。']
_EDITED = [_ESSAY[0].replace('ホシアカリが公開した', '公開された'), _ESSAY[1] + _ESSAY[2], _ESSAY[3]]


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('lines,expected,status', [
    (_BRIEF, _BRIEF, 'ready'),
    (_ESSAY, _EDITED, 'adjusted'),
])
def test_whole_note_saved_and_read_back(saved_piece_visual_db, monkeypatch, consent,
                                        tier, lines, expected, status):
    db = saved_piece_visual_db
    action = '送付先は preview@example.invalid。'
    state = _saved(db, monkeypatch, tier, '\n'.join(lines), action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('Submitted note must be composed locally')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['preview']['safety_state'] == status
    assert result['detail']['content_payload']['body_blocks'] == expected
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(expected)
    assert result['detail']['visibility_scope'] == 'private'
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


def _note(memo):
    return saved_submitted_note(_request(memo, None, 'free').source)


@pytest.mark.parametrize('end', ('', '…', '‥', '〜', '、、', 'けど'))
@pytest.mark.parametrize('sep', ('\n', '\r\n', '\n\n', ''))
def test_preserve_author_ending_without_continuation(end, sep):
    memo = sep.join(_BRIEF) + end
    artifact = _note(memo)
    assert artifact is not None
    assert artifact.piece_text == ('\n\n'.join(_BRIEF) + end if sep else memo)


def test_reflow_neither_drops_lines_nor_fuses_words():
    lines = ('紺色', '夕映え', '月', '遠くの灯り', '朝が来るまで')
    artifact = _note('\n'.join(lines))
    assert len(artifact.body_blocks) == 3
    assert artifact.piece_text.split() == list(lines)


def test_quoted_concepts_remain_in_order_even_without_reflow():
    memo = '「進む」の意味を考えた。「待つ」を選ぶ日があってもいい。'
    assert _note(memo).piece_text == memo


@pytest.mark.parametrize('memo', [
    '色' * 421, '夏だ。' * 7 + '夜空', '「きっと明日は', 'やっと。\n」未対応',
    '連絡はtest@\nexample.invalidまで', '今日は。\n案内は０９０\n１２３４\n５６７８まで',
    '友達のサンプルさんに会えそう', 'これは見本ちゃんの話', '本名は星見ひかる', '名前は星見ひかる', '彼の学校は見本学園高等学校',
    '友人の三角晴代が合格した', '同級生の勤務先はサンプル企画', '銀行口座は架空銀行みほん支店 1234567',
    'Alex Placeholderに会えた', '同級生がうつ病と診断された', '同僚は横領していた',
    'ホシアカリが公開した曲をホシアカリと聴いた', '思い\u200b出', '   ', '…',
])
def test_note_plan_cannot_override_privacy_scope_or_output_limits(memo):
    assert _note(memo) is None


def test_memo_is_proved_from_the_exact_saved_original():
    memo = '\n'.join(_BRIEF)
    source = _request(memo, None, 'plus').source
    assert saved_submitted_note(source) is not None
    for change in (dict(original_text=memo[:-1]), dict(source_role='supplemental'),
                   dict(saved_original_json=None), dict(saved_input_id='other'), dict(owner_id=''),
                   dict(source_stage='refined_observation')):
        assert saved_submitted_note(replace(source, **change)) is None
    assert saved_submitted_note(_request(memo, '別の欄', 'free').source) is None


@pytest.mark.parametrize('phrase', [
    'たくさん食べた', '住所は教えたくなかった', '友人の誕生日が楽しみ', '友達のアドバイスが嬉しかった',
    'うつ病についての本を読んだ', 'おばあちゃんが好き', '私はただちゃんと休みたい',
    '友人のケーキが好き', 'お疲れ様でした', '彼氏に会いたい', '明日からはちゃんと眠ろう',
])
def test_everyday_language_is_not_an_identifier(phrase):
    from piece_v2_submitted_note import private_note_details
    assert not private_note_details(phrase)


@pytest.mark.parametrize('memo', [
    '友人のミナが来た', '同僚が肝炎で入院した', '同僚が妊娠中だと知った',
    '三角晴代が訪ねてくれた', 'Ms. Violet arrived',
])
def test_protect_third_party_even_when_a_line_is_unpunctuated(memo):
    assert _note(memo + '。\n気持ちがまとまらない') is None


@pytest.mark.parametrize('lines', [_BRIEF, _ESSAY])
def test_rebuilt_body_requires_the_same_words_and_redactions(lines):
    import asyncio
    import hashlib
    from piece_v2_contract import canonical_json_bytes, canonical_sha256_hex
    from piece_v2_preview_service import PiecePreviewService
    from piece_v2_safety_review import review_prepared_original
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter('premium')
    saved = adapter.handoff.original
    row = dict(saved.original_payload(), memo='\n'.join(lines))
    saved = replace(saved, record_commitment='sha256:' + canonical_sha256_hex(row),
                    _original_json=canonical_json_bytes(row))
    adapter.handoff = replace(adapter.handoff, original=saved)
    service = PiecePreviewService(source_adapter=adapter)
    prepared = asyncio.run(service.prepare_original(None, request(adapter.handoff, 'short_essay')))
    expected = 'transformed' if lines == _ESSAY else 'ready'
    assert asyncio.run(review_prepared_original(prepared)) == expected
    for change in ('drop', 'add', 'replace'):
        value = prepared.artifact_payload()
        payload = value['content_payload']
        blocks = payload['body_blocks']
        if change == 'drop':
            blocks.pop()
        elif change == 'add':
            blocks[-1] += '。'
        else:
            blocks[0] = lines[0] if lines == _ESSAY else '昼間の方が好き。'
        value['piece_text'] = '\n\n'.join(blocks)
        value['piece_text_hash'] = hashlib.sha256(value['piece_text'].encode()).hexdigest()
        value['content_payload_hash'] = canonical_sha256_hex(payload)
        edited = replace(prepared, _artifact_json=canonical_json_bytes(value))
        assert asyncio.run(review_prepared_original(edited)) in ('ineligible', 'blocked')
