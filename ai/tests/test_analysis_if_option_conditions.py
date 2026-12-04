"""Each option can depend on its own source as well as the common constraints."""
from unittest.mock import AsyncMock

from fastapi import HTTPException
import pytest

import analysis_if_route_service as service
from test_analysis_if_routes import packet, response
from test_analysis_if_service import OWNER, request_body, setup


OPTIONS = ['資料室で貸出譜を受け取りたい。まだ取り置きは頼んでいない。',
           '自宅で公開音源を聴きながら、手持ちの譜面に弓順を書き込みたい。']
COMMON = '練習に使える時間は三十分だけ。'
CONDITIONS = ['資料室で取り置きできるか確かめられること。', '手持ちの譜面に書き込みできること。']
FRICTIONS = ['移動に練習時間の一部を使うかもしれません。', '弓順を書き込む時間がかかるかもしれません。']
UNKNOWNS = ['貸出譜を取り置きできるかは分かりません。', '録音と手持ちの譜面の小節が一致するかは分かりません。']


def music_proposal(prepared, variant='own'):
    proposal = packet(prepared)
    for i, route in enumerate(proposal['scenarios']):
        is_model_option = variant == 'ai-borrows-person' and i == 1
        chosen = route['nodes'][1]
        if is_model_option:
            route['label'] = '別の版の小節番号を表にして照合する'
            chosen.update(text='別の版の小節番号を表にして照合する案を考える。', source_refs=[1])
        else:
            route['label'] = OPTIONS[i]
            chosen.update(origin='USER_CHOICE', text=OPTIONS[i], source_refs=[3+i])
        route['nodes'][-1]['text'] = UNKNOWNS[i]
        route['frictions'] = [FRICTIONS[i]]
        route['unmodelled_factors'] = [UNKNOWNS[i]]
        refs = [3+i]
        if variant == 'draft-condition':
            refs = []
        if i == 1 and variant in ('borrowed', 'ai-borrows-person', 'partly-borrowed'):
            refs = [3, 4] if variant == 'partly-borrowed' else [3]
        condition = CONDITIONS[0] if i == 1 and variant in ('borrowed', 'partly-borrowed', 'ai-borrows-person') else CONDITIONS[i]
        route['required_conditions'].append(dict(condition_id='local', text=condition, source_refs=refs))
        route['edges'][0]['condition_refs'].append('local')
    return response(prepared, proposal)


@pytest.mark.asyncio
@pytest.mark.parametrize('variant', ['own', 'draft-condition', 'borrowed', 'partly-borrowed', 'ai-borrows-person'])
async def test_option_conditions_cannot_borrow_another_authored_direction(setup, variant):
    base, rpc = setup
    body = dict(request_body(base), branch_intent_text='合奏の準備をする方法を考えたい。',
                constraint_texts=[COMMON], scenario_choice_texts=OPTIONS[:1] if variant == 'ai-borrows-person' else OPTIONS)
    model = AsyncMock(side_effect=lambda prepared: music_proposal(prepared, variant))
    if variant in ('borrowed', 'partly-borrowed', 'ai-borrows-person'):
        for _ in range(2):
            with pytest.raises(HTTPException) as rejected:
                await service.create_scenario_set(OWNER, body, model_source=model)
            assert rejected.value.status_code == 422
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        model.assert_awaited_once()
        return
    result = await service.create_scenario_set(OWNER, body, model_source=model)
    assert not rpc.rows['saved_intent']
    rows = result['projection']['scenarios']
    assert [row['visible_label'] for row in rows] == OPTIONS
    for i, row in enumerate(rows):
        assert row['required_conditions'] == [COMMON, CONDITIONS[i]]
        assert row['frictions'] == [FRICTIONS[i]]
        assert row['unmodelled_factors'] == [UNKNOWNS[i]]
    model.assert_awaited_once()


@pytest.mark.asyncio
async def test_reconsidered_intentions_remain_bound_to_their_own_options_and_session(setup):
    base, rpc = setup
    body = dict(request_body(base), branch_intent_text='合奏の準備をする方法を考えたい。',
                constraint_texts=[COMMON], scenario_choice_texts=OPTIONS)
    model = AsyncMock(side_effect=music_proposal)
    options = await service.create_scenario_set(OWNER, body, model_source=model)
    assert not rpc.rows['saved_intent']
    saved = []
    for i, (item, note) in enumerate(zip(options['projection']['scenarios'],
                                         ['空きがあれば資料室に寄りたい。', '今は自宅で書き込む案に関心がある。'])):
        selection = dict(source_scenario_set_ref=options['scenario_set_ref'],
            selected_scenario_ref=item['scenario_ref'], user_note=note, idempotency_key=f'save-practice-{i}')
        intent = await service.save_intent(OWNER, selection)
        assert (await service.save_intent(OWNER, selection))['id'] == intent['id']
        assert intent['selected_scenario_label'] == OPTIONS[i] and intent['projection']['visible_note'] == note
        saved.append(intent)
    other = await service.create_scenario_set(OWNER, dict(body, idempotency_key='later-practice',
        branch_intent_text='来月の別の合奏の準備を考えたい。'), model_source=model)
    assert other['scenario_set_ref'] != options['scenario_set_ref'] and len(rpc.rows['saved_intent']) == 2
    with pytest.raises(HTTPException) as rejected:
        await service.save_intent(OWNER, dict(source_scenario_set_ref=other['scenario_set_ref'],
            selected_scenario_ref=saved[1]['projection']['selected_scenario_ref'],
            user_note=None, idempotency_key='foreign-option-practice'))
    assert rejected.value.status_code == 422
    for intent in saved:
        fresh = await service.get_artifact(OWNER, 'saved_intent', intent['id'])
        assert fresh['projection'] == intent['projection'] and fresh['selected_scenario_label'] == intent['selected_scenario_label']
    assert (await service.get_artifact(OWNER, 'scenario_set', options['id']))['projection'] == options['projection']
    assert model.await_count == 2
