"""A complete personal name can be written without さん or a quoted turn."""
import asyncio
from dataclasses import replace

import pytest
from piece_v2_contract import PieceContractError, canonical_json_bytes, canonical_sha256_hex
from piece_v2_preview_service import PiecePreviewService
from piece_v2_safe_transform import review_piece_source_text
from test_b05b_piece_visual_change import Adapter, request


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', (
    '風が気持ちいい。三角晴代に連絡した。',
    '風が気持ちいい。青海智樹に連絡した。',
    '帰り道で少し話した。浅木杏奈に電話した。',
    '今日は晴れ。東雲映子に会った。',
    '雨音が好き。三角晴代に電話した。',
    '今日は晴れ。\n東雲　映子と話した。',
    '帰り道で、三角\n晴代に挨拶した。',
))
def test_untagged_recipient_is_checked_before_a_model_can_see_the_note(monkeypatch, tier, memo):
    adapter = Adapter(tier)
    original = adapter.handoff.original
    row = dict(original.original_payload(), memo=memo)
    original = replace(original, record_commitment='sha256:' + canonical_sha256_hex(row),
                       _original_json=canonical_json_bytes(row))
    adapter.handoff = replace(adapter.handoff, original=original)
    service = PiecePreviewService(source_adapter=adapter)

    def no_model(*args, **kwargs):
        pytest.fail('Do not pass a recipient name to a writer')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    with pytest.raises(PieceContractError) as error:
        asyncio.run(service.prepare_original(None, request(adapter.handoff)))
    assert error.value.code == 'PIECE_SAFETY_UNAVAILABLE'
    assert review_piece_source_text(memo).decision == 'blocked'


@pytest.mark.parametrize('memo', (
    '今日は晴れ。友人に会った。', '同級生に電話した。', '今日家族に電話した。', '先輩後輩と話した。',
    '営業開始前に電話した。', '卒業式当日に会った。', '会議終了後に電話した。', '関係者全員に連絡した。',
    '総務担当者に電話した。', '友人の田中さんに連絡した。', '田中さんの話を聞いた。', '今日は晴れ。夕焼けがきれい。',
))
def test_role_time_or_known_relationship_still_uses_ordinary_piece_review(memo):
    assert review_piece_source_text(memo).decision == 'unchanged'
