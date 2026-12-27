"""Related paragraphs stay whole, with independently checked full-source offsets."""
import json

import httpx
import pytest
from test_emlis_two_preparations import consent  # noqa: F401

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_long_decision_accounts import ACT, EVENT, RETURN, WHY, BACKGROUND
from test_piece_model_long_memo import (
    PIECE_FIELD_SLOTS_FORMAT, PieceContractError, PieceModelInputV1, PROFILE,
    _prepare_saved_request, _finish_saved_request, build_piece_model_messages,
    generate_piece_candidate, piece_model_source_plan, prepare_piece_model_request,
    receive_piece_model_candidate, saved_piece_db, saved_piece_visual_db, saved_request,
)


CASES = [
    '私は帰りに花屋に寄った。雨が降り始めた。駅前の時計が鳴った。花屋に寄ったのは、祖父の好きな花を選びたかったからだ。',
    '僕は土曜に科学館に行った。階段で友人に会った。広場で音楽が流れた。風が強くなった。土曜に科学館に行ったのは、隕石に触れたかったからだ。',
    '私は週末に弟に手紙を書くことにしました。隣の部屋で電話が鳴りました。窓の外で犬が走りました。弟に手紙を書くことにしたのは、感謝を自分の字で伝えたかったからです。',
    '私は帰りに靴屋に寄った。\n信号が青に変わった。自転車が通った。\n靴屋に寄ったのは、歩きやすい靴を試したかったからだ。',
    'わたしは友達に絵本を送った。港で汽笛が鳴った。\n友達に絵本を送ったのは、好きな物語を読んでもらいたかったからだ。',
    '僕は夜に写真を整理することにした。\n机から手帳が落ちた。写真を整理することにしたのは、家族の歴史を残したかったからだ。',
    '私は海辺の景色を残したかったので、旅行にカメラを持っていくことにした。\n私は荷物を軽くしたかったので、カメラを一台に絞ることにした。',
    '僕は古い音源を残したかったから、演奏会の録音を整理することにした。\n僕は後で探しやすくしたかったから、録音を年代順に並べることにした。',
    '私は読みやすくしたかったので、案内状を大きな字で書くことにした。\n私は宛先を間違えたくなかったので、案内状を一通ずつ確認することにした。'
]

@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', CASES + [ACT + '\n' + EVENT + WHY, ACT + EVENT + '駅まで歩いた。' + WHY])
def test_exact_source_blocks_and_rejection_of_altered_reasons(tier, focus):
    request = saved_request(focus=focus, tier=tier)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    meaning, _ = piece_model_source_plan(request, realization_profile=PROFILE)
    original = request.source.original_text
    assert original[slice(*meaning.long_memo_span)] == focus
    for node, evidence in zip(meaning.graph.nodes, meaning.evidence, strict=True):
        assert original[evidence.scalar_start:evidence.scalar_end] == node.value
        assert original.encode()[evidence.utf8_start:evidence.utf8_end].decode() == node.value
    wire = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=request)
    slots = json.loads(wire[1]['content'])['control']['field_slots']
    fields = {k: slot['literal'] for k, slot in slots.items()}
    from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots
    from piece_9b_json import decode_selected_memo
    source_slots = piece_model_field_slots(prepared.payload())
    assert [slot['literal'] for slot in source_slots.values()] == focus.splitlines()
    assert list(decode_selected_memo(fields, source_slots).values()) == focus.splitlines()
    assert '展示の写真' not in wire[1]['content'] and '会で頼まれた資料' not in wire[1]['content']

    def admit(candidate):
        receipt = receive_piece_model_candidate(prepared,
            raw_output=json.dumps(dict(field_blocks=candidate), ensure_ascii=False),
            finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT, realization_profile=PROFILE)
        return generate_piece_candidate(request.source, authenticated_owner_id='owner', tier=tier,
                                        model_candidate=PieceModelInputV1(prepared, receipt))

    assert admit(fields)['piece_text'] == '\n\n'.join(focus.splitlines())
    last = list(fields)[-1]
    with pytest.raises(PieceContractError, match='PIECE_CONTENT_UNAVAILABLE'):
        admit({**fields, last: '初めての場所に行きたかったからだ。'})
    if len(fields) > 1:
        with pytest.raises(PieceContractError, match='PIECE_CONTENT_UNAVAILABLE'):
            admit(dict(zip(fields, reversed(fields.values()))))


@pytest.mark.parametrize('index', range(len(CASES)))
def test_saved_linked_diary(saved_piece_visual_db, monkeypatch, consent, index):
    import piece_model_source as model

    focus, tier = CASES[index], ('free', 'plus', 'premium')[index % 3]
    seen = []

    def receive(request):
        payload = json.loads(request.content)
        slots = json.loads(payload['messages'][1]['content'])['control']['field_slots']
        fields = {k: slot['literal'] for k, slot in slots.items()}
        seen.append(list(fields.values()))
        return httpx.Response(200, json=dict(model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(
                dict(field_blocks=fields), ensure_ascii=False)))]))

    factory = model.SharedPieceModelSource
    monkeypatch.setattr(model, 'SharedPieceModelSource',
                        lambda **kw: factory(**kw, transport=httpx.MockTransport(receive)))
    monkeypatch.setenv('PIECE_MODEL_SOURCE', model.CMEE_9B_SELECTOR)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', 'https://synthetic.invalid/v1/chat/completions')
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_MODEL', model.NINE_B_MODEL)
    monkeypatch.setenv('EMLIS_NATURAL_REPLY_API_KEY', 'synthetic-existing-piece-key-32')
    record = json.loads(saved_request(focus=focus, tier=tier).source.saved_original_json)
    record['category'] = ['生活']
    record['created_at'] = saved_piece_visual_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    state = _prepare_saved_request(saved_piece_visual_db, monkeypatch, record, tier=tier)
    consent(state["owner"])
    result = _finish_saved_request(saved_piece_visual_db, monkeypatch, state, fixed_image_format=True)
    assert seen == [focus.splitlines()]
    assert result['detail']['content_payload']['body_blocks'] == focus.splitlines()
    assert result['detail']['visual_recipe']['aspect_ratio'] == '9:16'
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('focus', CASES)
@pytest.mark.parametrize('outside', [
    '前の段落は兄が書いたものです。', '訂正します。', '予定を取り消した。', '実際には行っていない。',
    '次の文章は友人の手紙です。', 'やっぱりやめた。', '昨日の話は白紙に戻した。'])
def test_no_context_or_correction_lost(focus, outside):
    assert long_piece_memo_span(BACKGROUND + outside + '\n' + focus) is None
    assert long_piece_memo_span(BACKGROUND + focus, action=outside) is None


@pytest.mark.parametrize('focus', [
    CASES[0].replace('駅前の時計が鳴った', '姉も花屋に寄った'),
    CASES[0].replace('駅前の時計が鳴った', '気が変わった'),
    CASES[1].replace('階段で友人に会った。', '鳥が鳴いた。雨が降った。船が着いた。'),
    CASES[3].replace('靴屋に寄ったのは', 'そこへ寄ったのは'),
    CASES[4].replace('友達に絵本を送ったのは', '兄に絵本を送ったのは'),
    CASES[5].replace('することにしたのは', 'したのは'),
    CASES[6].replace('私は荷物', '友人は荷物'),
    CASES[7].replace('録音を年代順', '名簿を年代順'),
    CASES[8].replace('私は宛先', '僕は宛先'),
    CASES[6] + '\n' + CASES[7],
])
def test_ambiguous_or_unrelated_decisions_are_not_combined(focus):
    assert long_piece_memo_span(BACKGROUND + focus) is None


@pytest.mark.parametrize('separator', ['\r', '\n', '\r\n', '\u2028', '\u2029'])
def test_source_ranges_survive_paste(separator):
    focus = CASES[3].replace('\n', separator)
    request = saved_request(focus=focus)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    partition = prepared.payload()['control']['block_partition']
    assert [request.source.original_text[p['scalar_start']:p['scalar_end']] for p in partition] == focus.splitlines()


def test_previous_explanation_still_owns_its_saved_piece():
    memo = BACKGROUND + CASES[0] + '\n' + RETURN
    assert long_piece_memo_span(memo) == (memo.index(RETURN), len(memo))


@pytest.mark.parametrize('noun,escape', [('隕石', r'\u9695'), ('栞', r'\u681e'), ('苺', r'\u82fa'),
                                         ('家族の絆', None), ('琥珀', None), ('化石', None)])
def test_only_split_characters_need_json_escapes(noun, escape):
    text = CASES[1].replace('隕石', noun)
    req = saved_request(focus=text)
    prepared = prepare_piece_model_request(req, realization_profile=PROFILE)
    instruction, wire = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=req)
    assert json.loads(wire['content'])['control']['field_slots']['memo_0']['literal'] == text
    if escape:
        assert escape in wire['content'] and escape in instruction['content']
        assert noun not in wire['content']
    else:
        assert noun in wire['content'] and 'Unicodeエスケープ' not in instruction['content']
