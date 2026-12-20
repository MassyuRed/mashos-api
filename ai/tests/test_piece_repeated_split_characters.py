"""Check the new long-form cases at the actual model and Piece boundaries."""
import json

import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from piece_9b_json import decode_selected_memo, encode_selected_memo, _SPLIT_KANJI
from test_piece_model_long_memo import (
    BACKGROUND, PROFILE, WRITTEN_CHOICE, build_piece_model_messages, prepare_piece_model_request,
    saved_request,
)


CASES = [
    '私は日曜日に手芸店へ行った。雨が止んだ。入口では小さな展示が始まった。日曜日に手芸店へ行ったのは、苺の刺繍を入れた栞を作りたかったからだ。',
    '私は朝に魚屋に寄った。店先の旗が揺れていた。\n魚屋に寄ったのは、祖母に鮭と鯵の食べ比べを楽しんでもらいたかったからだ。',
    '僕は春の景色を覚えておきたかったので、岬で鴎と鷺の写真を撮ることにした。\n僕は季節の変化を比べたかったので、毎年岬の先端で写真を撮ることにした。',
    '私は夕方に公園へ行った。広場に音楽が流れた。時計台で鐘が鳴った。夕方に公園へ行ったのは、凪いだ池で鷺の親子を見たかったからだ。',
    '私は朝の静かな時間を大事にしたかったので、苺と林檎を切る時間を早めることにした。',
    'わたしは家族に海の色を伝えたかったから、岬の灯台と鴎を絵葉書に描くことにした。',
    '私は朝一番に果樹園に寄った。隣の道路でバスが止まった。\n果樹園に寄ったのは、祖父に林檎と苺を届けたかったからだ。',
    '僕は夏の海を忘れたくなかったので、岬を飛ぶ鴎を写真に残すことにした。\n僕は風の変化を比べたかったので、翌日も海辺で写真を撮ることにした。',
    '私は昼休みに画材店に行った。\n公園で風が吹いた。子どもたちが走り出した。\n画材店に行ったのは、薔薇と鶯の絵に使う絵筆を選びたかったからだ。',
]


@pytest.mark.parametrize('index', range(len(CASES)))
def test_escaped_literal_preserves_exact_field_boundaries(index):
    tier = ('free', 'plus', 'premium')[index % 3]
    focus = CASES[index]
    request = saved_request(tier=tier, focus=focus)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    from test_piece_model_long_memo import piece_model_source_plan
    meaning, _ = piece_model_source_plan(request, realization_profile=PROFILE)
    source = request.source.original_text
    assert source[slice(*meaning.long_memo_span)] == focus
    for node, evidence in zip(meaning.graph.nodes, meaning.evidence, strict=True):
        assert source[evidence.scalar_start:evidence.scalar_end] == node.value
        assert source.encode()[evidence.utf8_start:evidence.utf8_end].decode() == node.value
    instruction, prompt = build_piece_model_messages(
        prepared, include_authoring_constraints=True, source_request=request)
    wire = prompt['content']
    special = list(dict.fromkeys(ch for ch in focus if ch in _SPLIT_KANJI))
    assert len(special) >= 2
    assert '展示の写真' not in wire and '会で頼まれた資料' not in wire
    slots = json.loads(wire)['control']['field_slots']
    sent = {k: v['literal'] for k, v in slots.items()}
    for ch in special:
        assert f'【U{ord(ch):04X}】' in wire and ch not in wire
    assert '【U' in instruction['content']
    from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots
    original = piece_model_field_slots(prepared.payload())
    assert list(decode_selected_memo(sent, original).values()) == focus.splitlines()
    assert [row['literal'] for row in original.values()] == focus.splitlines()
    assert [(s['scalar_start'], s['scalar_end']) for s in slots.values()] == [
        (s['scalar_start'], s['scalar_end']) for s in original.values()]


def test_preserve_backslashes_and_metadata_and_reject_corrupted_code_points():
    text = r'\u681e' + '栞鮭鷺鯵苺鴎岬栞' + r'\苺'
    slots = {'memo_0': {'field_path': 'memo', 'literal': text}}
    raw = json.dumps(dict(control=dict(field_slots=slots), category='苺'), ensure_ascii=False)
    prompt, wire = encode_selected_memo('original', raw, slots)
    encoded = json.loads(wire)['control']['field_slots']['memo_0']['literal']
    assert not _SPLIT_KANJI.intersection(encoded)
    assert json.loads(wire)['category'] == '苺'
    assert decode_selected_memo({'memo_0': encoded}, slots) == {'memo_0': text}
    for changed in [encoded[:-1], encoded.replace('【U681E】', '【U9BAD】', 1),
                    encoded + ' ', encoded.replace('【U681E】', '', 1)]:
        with pytest.raises(ValueError):
            decode_selected_memo({'memo_0': changed}, slots)
    slots['memo_action_1'] = {'field_path': 'memo_action', 'literal': text}
    assert encode_selected_memo('original', raw, slots) == ('original', raw)
    slots = {'memo_0': {'field_path': 'memo', 'literal': text + '【U681E】'}}
    assert encode_selected_memo('original', raw, slots) == ('original', raw)


def test_encoded_receipt_requirements_hold_through_reread():
    from test_piece_model_long_memo import (
        PIECE_FIELD_SLOTS_FORMAT, PieceContractError, PieceModelInputV1,
        generate_piece_candidate, receive_piece_model_candidate,
    )
    request = saved_request(tier='premium', focus=CASES[2])
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    _, msg = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=request)
    slots = json.loads(msg['content'])['control']['field_slots']
    encoded = {k: s['literal'] for k, s in slots.items()}

    def read(raw):
        receipt = receive_piece_model_candidate(prepared, raw_output=raw, finish_reason='stop',
            candidate_format=PIECE_FIELD_SLOTS_FORMAT, realization_profile=PROFILE)
        assert receipt.raw_output == raw
        return generate_piece_candidate(request.source, authenticated_owner_id='owner', tier=request.tier,
                                        model_candidate=PieceModelInputV1(prepared, receipt))

    raw = json.dumps(dict(field_blocks=encoded), ensure_ascii=False)
    assert read(raw)['piece_text'] == '\n\n'.join(CASES[2].splitlines())
    for bad in [raw[:-1], raw.replace('【U5CAC】', '【U9D0E】', 1),
                raw.replace('【U9D0E】', ''), raw.replace('季節', '天気'),
                json.dumps(dict(field_blocks=dict(zip(encoded, reversed(encoded.values())))))]:
        with pytest.raises(PieceContractError):
            read(bad)


@pytest.mark.parametrize('focus', CASES[-3:])
@pytest.mark.parametrize('change', ['訂正します。', 'これは姉の文章です。', 'やっぱりやめた。'])
def test_no_detached_correction_or_other_writer(focus, change):
    memo = BACKGROUND + focus
    assert long_piece_memo_span(memo + '\n' + change) is None
    assert long_piece_memo_span(memo, action=change) is None


@pytest.mark.parametrize('focus', [
    CASES[-3].replace('果樹園に寄ったのは', '夕方に果樹園に寄ったのは'),
    CASES[-3].replace('バスが止まった', '姉も果樹園に寄った'),
    CASES[-2].replace('海辺で写真を撮る', '海辺で夕日を見る'),
    CASES[-2].replace('僕は風', '姉は風'),
    CASES[-1].replace('画材店に行ったのは', '画材店に行こうと思ったのは'),
])
def test_only_the_same_action_or_the_same_medium_can_be_linked(focus):
    assert long_piece_memo_span(BACKGROUND + focus) is None


@pytest.mark.parametrize('focus', CASES[-3:])
def test_old_explicit_focus_still_wins(focus):
    memo = BACKGROUND + focus + '\n' + WRITTEN_CHOICE
    assert long_piece_memo_span(memo) == (memo.index(WRITTEN_CHOICE), len(memo))
