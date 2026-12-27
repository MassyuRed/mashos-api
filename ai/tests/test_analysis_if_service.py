"""Real IF compiler/service with synthetic authenticated storage and model I/O."""
import asyncio
import copy
from dataclasses import asdict, replace
import json
import importlib.util
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import HTTPException
import analysis_if_route_service as service
import analysis_if_route_store as store
from analysis_if_model_source import SelfHostedAnalysisIfModelSource
from analysis_observed_service import private_storage_evidence
import analysis_cumulative_service as cumulative
from test_analysis_cumulative import OWNER, source_snapshot
from test_emlis_two_preparations import consent as consent  # noqa: F401
from test_analysis_if_routes import duplicate_action_packet, duplicate_two_step_packet, packet, response


def base_fixture():
    snapshot = source_snapshot(2, tier='premium')
    artifact, coverage = cumulative.build_cumulative_map(OWNER, snapshot)
    private = private_storage_evidence(artifact)
    private['coverage'] = coverage
    private['source_record_refs'] = [r['original']['id'] for r in snapshot['members']]
    return dict(snapshot=snapshot, private=private, id=str(UUID(artifact.artifact_id[9:])),
        projection=artifact.safe_projection(authenticated_owner_scope=OWNER),
        text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'])


def request_body(base, *, key='test-person-operation', count=2):
    return dict(base_observed_map_ref=base['projection']['projection_of'],
        branch_point_id=base['projection']['nodes'][0]['node_ref'],
        branch_intent_text='次は自分の意見を言ってみたい。',
        constraint_texts=['相手が話している間は、話を遮りたくない。'],
        constraints_confirmed=False, requested_candidate_count=count,
        scenario_choice_texts=[], idempotency_key=key)


def base_context(base, guard=None):
    return dict(base_observed_map_ref=base['projection']['projection_of'],
        base_source_guard=guard or base['snapshot']['guard'],base_projection=base['projection'],
        base_private_evidence=base['private'],subscription_tier='premium',
        source_record_refs=[r['original']['id'] for r in base['snapshot']['members']])


def sql_fixture(guard=None, base=None):
    """Real immutable artifacts; PGlite supplies its own DB-native guard."""
    base = base_fixture() if base is None else copy.deepcopy(base)
    body = request_body(base)
    context = base_context(base, guard)
    key, _ = service._identity(OWNER, body)
    request = service._request(OWNER, body, context, key)
    pure = service._pure()
    prepared = pure.prepare_if_model_request(request)
    outcome = service._engine().generate(prepared.request,semantic_input=response(prepared))
    assert outcome.artifact is not None, outcome.reason_codes
    selected = outcome.artifact.safe_projection(authenticated_owner_scope=OWNER)['scenarios'][0]['scenario_ref']
    saved = service._engine().save_analysis_route_intent(outcome.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=selected,
        selection_source=service._session_source(OWNER, 'sql-selection', 'selection', selected),
        note_source=service._session_source(OWNER, 'sql-selection', 'note', '次に考えるときのために残します。'),
        saved_at='2026-11-14T09:00:00+00:00')
    return dict(base=base,set_storage=outcome.artifact.to_storage(),saved_storage=saved.to_storage(),
        operation_material=service._freeze_prepared(prepared),provider_receipt=asdict(response(prepared)))


class MemoryRpc:
    def __init__(self, base):
        self.base = base
        self.rows = {'scenario_set': [], 'saved_intent': []}
        self.calls = []
        self.tier = 'premium'
        self.operations = {}
        self.commit_failures = 0
        self.receive_ack_failure = False
        self.reserve_ack_failure = False

    async def __call__(self, name, p):
        self.calls.append((name, copy.deepcopy(p)))
        if p['p_user_id'] != OWNER or self.tier != 'premium':
            raise HTTPException(403, 'analysis_if_access_unavailable')
        if name == 'analysis_if_base_context':
            return copy.deepcopy(base_context(self.base))
        if name == 'analysis_if_operation_reserve':
            operation = self.operations.get(p['p_key_hash'])
            if operation is not None:
                if operation['request_hash'] != p['p_request_hash']:
                    raise HTTPException(409,'analysis_if_request_conflict')
                if p.get('p_reclaim') is True and operation['state']=='RESERVED':
                    operation['token']=str(uuid4())
                    return dict(state='RESERVED',operation_id=operation['id'],call_token=operation['token'],
                        material=copy.deepcopy(operation['material']),receipt=None,artifact_id=None)
                return dict(state=operation['state'],operation_id=operation['id'],call_token=None,
                    material=copy.deepcopy(operation['material']) if operation['state']=='RECEIVED' else None,
                    receipt=copy.deepcopy(operation['receipt']) if operation['state']=='RECEIVED' else None,
                    artifact_id=operation.get('artifact_id'))
            if p['p_material'] is None:
                return None
            operation=dict(state='RESERVED',id=str(UUID(int=500+len(self.operations))),
                token=str(UUID(int=600+len(self.operations))),request_hash=p['p_request_hash'],
                material=copy.deepcopy(p['p_material']),receipt=None)
            self.operations[p['p_key_hash']]=operation
            if self.reserve_ack_failure:
                self.reserve_ack_failure=False
                raise HTTPException(503,'synthetic_reserve_ack_lost')
            return dict(state='RESERVED',operation_id=operation['id'],call_token=operation['token'],
                material=None,receipt=None,artifact_id=None)
        if name in {'analysis_if_operation_start','analysis_if_operation_receive','analysis_if_operation_fail'}:
            operation=self.operations[p['p_key_hash']]
            valid_token=p['p_token']==operation['token']
            if name=='analysis_if_operation_start':
                started=valid_token and operation['state']=='RESERVED'
                if started:
                    operation['state']='CALL_STARTED'
                return dict(started=started)
            if name=='analysis_if_operation_receive':
                if not valid_token:
                    return dict(received=False)
                if operation['state']=='CALL_STARTED':
                    operation['state']='RECEIVED'
                    operation['receipt']=copy.deepcopy(p['p_receipt'])
                if self.receive_ack_failure:
                    self.receive_ack_failure=False
                    raise HTTPException(503,'synthetic_ack_lost')
                return dict(received=operation['state']=='RECEIVED')
            failed=valid_token and operation['state'] in {'RESERVED','CALL_STARTED'}
            if failed:
                operation['state']='FAILED'
            return dict(failed=failed)
        kind = p.get('p_kind')
        if name == 'analysis_if_artifacts_read':
            rows = self.rows[kind]
            if p.get('p_id'):
                rows = [r for r in rows if r['id'] == p['p_id']]
            if p.get('p_set_ref'):
                rows = [r for r in rows if r['storage']['bundle']['primary_artifact'].get('candidate_set_id', '')+'@1' == p['p_set_ref']]
            if p.get('p_key_hash'):
                rows = [r for r in rows if r['key'] == p['p_key_hash']]
                if rows and rows[0]['request'] != p['p_request_hash']:
                    raise HTTPException(409, 'analysis_if_request_conflict')
            rows = rows[p['p_offset']:p['p_offset']+p['p_limit']]
            return dict(items=[{k:r[k] for k in ('id','storage','created_at')} for r in rows], subscription_tier=self.tier)
        if name in {'analysis_if_set_commit','analysis_if_intent_commit'}:
            kind = 'scenario_set' if name == 'analysis_if_set_commit' else 'saved_intent'
            if kind=='scenario_set':
                operation=self.operations[p['p_key_hash']]
                assert operation['state']=='RECEIVED'
                if self.commit_failures:
                    self.commit_failures-=1
                    raise HTTPException(503,'synthetic_commit_ack_unknown')
            payload = p['p_storage']
            identity = str(UUID(payload['safe_projection']['projection_of'][9:41]))
            self.rows[kind].append(dict(id=identity,storage=copy.deepcopy(payload),
                created_at='2026-11-14T09:00:00+00:00',key=p['p_key_hash'],request=p['p_request_hash']))
            if kind=='scenario_set':
                operation['state']='COMPLETED'
                operation['artifact_id']=identity
            return identity
        raise AssertionError(name)


@pytest.fixture
def transport_consent(consent):
    # Bind and reset the receipt in the same fixture context.
    consent(OWNER)


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','development')
    base = base_fixture()
    rpc = MemoryRpc(base)
    monkeypatch.setattr(store, '_rpc', rpc)
    return base, rpc


@pytest.mark.asyncio
async def test_normal_model_save_and_reads_keep_identity_without_regeneration(setup, monkeypatch):
    base, rpc = setup
    model = AsyncMock(side_effect=lambda p: response(p))
    body = request_body(base)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == 'GENERATED' and len(created['projection']['scenarios']) == 2
    assert created['scenario_set_ref'].startswith('scenario-set:')
    saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
        selected_scenario_ref=created['projection']['scenarios'][1]['scenario_ref'],
        user_note='自分で考えるために残します。',idempotency_key='person-selected-second'))
    assert saved['projection']['visible_note'] == '自分で考えるために残します。'
    assert saved['selected_scenario_label'] == created['projection']['scenarios'][1]['visible_label']
    assert saved['projection']['projection_of'] != created['projection']['projection_of']
    assert rpc.rows['saved_intent'][0]['storage']['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
    monkeypatch.setattr(service._pure(), 'prepare_if_model_request', lambda *a: pytest.fail('read generated'))
    monkeypatch.setattr(service._pure(), 'admit_if_model_response', lambda *a: pytest.fail('read admitted a new proposal'))
    assert (await service.get_artifact(OWNER,'scenario_set',created['id']))['projection'] == created['projection']
    assert (await service.get_artifact(OWNER,'saved_intent',saved['id']))['content_text'] == saved['content_text']
    assert (await service.create_scenario_set(OWNER,body,model_source=model))['idempotency_replayed'] is True
    assert (await service.list_artifacts(OWNER,'scenario_set'))['items'][0]['id'] == created['id']
    assert model.await_count == 1
    public = json.dumps([created,saved])
    assert 'private_evidence' not in public and 'session_sources' not in public and 'model_receipt' not in public


@pytest.mark.asyncio
@pytest.mark.parametrize('anchors', ('both', 'missing', 'duplicated'))
async def test_route_from_a_relationship_preserves_both_endpoints(setup, anchors):
    from test_analysis_semantic_map import build as build_semantic_map, sample

    _, rpc = setup
    _, artifact, _ = build_semantic_map()
    snapshot = sample()
    snapshot['tier'] = 'premium'
    base = dict(snapshot=snapshot, private=artifact.private_evidence(),
        projection=artifact.safe_projection(authenticated_owner_scope=OWNER))
    rpc.base = base
    body = dict(request_body(base), branch_point_id=base['projection']['edges'][0]['edge_ref'],
        branch_intent_text='理由を考える時間を残しながら、自分の意見も伝えたい。',
        constraint_texts=['返事をその場で求めない。'])

    def model_result(prepared):
        material = json.loads(prepared.messages()[1]['content'])
        first, second = material['anchors']
        assert first['node_ref'] != second['node_ref']
        proposal = packet(prepared)
        for i, route in enumerate(proposal['scenarios']):
            route['nodes'][1]['text'] = ('考えた理由を短い手紙で伝える。', '翌日に理由を話す時間を尋ねる。')[i]
            if i == 1 and anchors == 'missing':
                continue
            anchor = first if i == 1 and anchors == 'duplicated' else second
            route['nodes'].insert(1, {**route['nodes'][0], 'node_id': 'other-anchor',
                'text': anchor['visible_label'], 'anchor_ref': anchor['node_ref']})
            route['edges'].insert(1, {**route['edges'][0], 'edge_id': 'other-edge', 'from': 'other-anchor'})
        return response(prepared, proposal)

    model = AsyncMock(side_effect=model_result)
    if anchors != 'both':
        with pytest.raises(HTTPException) as rejected:
            await service.create_scenario_set(OWNER, body, model_source=model)
        assert rejected.value.status_code == 422
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert not any(name == 'analysis_if_set_commit' for name, _ in rpc.calls)
    else:
        created = await service.create_scenario_set(OWNER, body, model_source=model)
        scenarios = created['projection']['scenarios']
        titles = [node['title'] for node in base['projection']['nodes']]
        assert all([node['visible_label'] for node in scenario['nodes']
                    if node['origin'] == 'OBSERVED_ANCHOR'] == titles for scenario in scenarios)
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=scenarios[1]['scenario_ref'], user_note='翌日、話せる時間があるか考えたい。',
            idempotency_key='save-relationship-route'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
        assert rpc.rows['saved_intent'][0]['storage']['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('result', ('valid', 'inverted', 'omitted'))
async def test_route_preserves_the_persons_conditions_before_saving(setup, result):
    base, rpc = setup
    cutoff = '家の予定があるので、18時を過ぎてからは連絡しない。'
    cost = '費用が発生する場合は、手数料5％までに収めたい。'
    possible = '夕方の予定より先に連絡できる場合。'
    body = dict(request_body(base), branch_intent_text='手伝える範囲を、先に相手へ伝えておきたい。',
                constraint_texts=[cutoff, cost])

    def model_result(prepared):
        value = packet(prepared)
        for index, scenario in enumerate(value['scenarios']):
            scenario['nodes'][1]['text'] = ('昼休みに伝えられる範囲を短い文にして送る。',
                                             '午後の休憩で短く電話して伝える。')[index]
        scenario = value['scenarios'][1]
        if result == 'inverted':
            scenario['required_conditions'][0]['text'] = '18時を過ぎてから連絡する。'
        elif result == 'omitted':
            scenario['required_conditions'].pop(0)
            scenario['edges'][0]['condition_refs'].remove('c1')
        else:
            scenario['required_conditions'].append(dict(condition_id='before', text=possible, source_refs=[]))
            scenario['edges'][0]['condition_refs'].append('before')
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    if result != 'valid':
        with pytest.raises(HTTPException, match='analysis_if_generation_unavailable') as exc:
            await service.create_scenario_set(OWNER, body, model_source=model)
        assert exc.value.status_code == 422
        assert not rpc.rows['scenario_set']
        assert not any(name == 'analysis_if_set_commit' for name, _ in rpc.calls)
    else:
        created = await service.create_scenario_set(OWNER, body, model_source=model)
        first, second = created['projection']['scenarios']
        assert first['required_conditions'] == [cutoff, cost]
        assert second['required_conditions'] == [cutoff, cost, possible]
        assert second['edges'][0]['visible_condition_labels'] == [cutoff, cost, possible]
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=second['scenario_ref'], user_note='予定の前に無理なく伝えられるか考えたい。',
            idempotency_key='save-route-before-evening'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('result', ('authored', 'mixed', 'copied', 'copied_intent', 'copied_constraint', 'borrowed_source',
                                    'omitted', 'combined', 'renamed', 'duplicated', 'intent'))
async def test_route_keeps_each_authored_alternative_as_its_own_candidate(setup, result):
    base, rpc = setup
    written = ['金曜の休憩に焼き窯を見に行く。', '土曜に見に行き、帰りは寄り道しない。']
    if result in {'mixed', 'copied', 'copied_intent', 'copied_constraint', 'borrowed_source'}:
        written.pop()
    body = dict(request_body(base), branch_intent_text='陶芸の展示に無理なく立ち寄りたい。',
                scenario_choice_texts=written)

    def model_result(prepared):
        proposed = packet(prepared)
        first, second = proposed['scenarios']
        for number, (scenario, text) in enumerate(zip((first, second), written), 3):
            scenario['label'] = text
            scenario['nodes'][1].update(origin='USER_CHOICE', text=text, source_refs=[number])
        if result in {'omitted', 'intent'}:
            second['label'] = '帰り道に寄り道して会場へ向かう'
            second['nodes'][1].update(origin='SIMULATED_EXTENSION',
                text='帰り道に寄り道して会場へ向かう。', source_refs=[1])
            if result == 'intent':
                second['nodes'][1].update(origin='USER_CHOICE', text=body['branch_intent_text'])
        elif result == 'combined':
            first['nodes'].insert(2, {**second['nodes'][1], 'node_id': 'second-choice'})
        elif result == 'renamed':
            second['label'] = '土曜に出かけ、帰り道にも寄り道する'
        elif result == 'duplicated':
            second['nodes'][1].update(text=written[0], source_refs=[3])
        elif result == 'mixed':
            second['label'] = '展示の担当者に写真を見せてもらう'
            second['nodes'][1]['text'] = '都合が合えば展示の担当者に写真を見せてもらう。'
        elif result == 'copied':
            second['label'] = '休憩中の見学'
            second['nodes'][1]['text'] = written[0]
        elif result in {'copied_intent', 'copied_constraint'}:
            second['label'] = '展示の入口から順に見学する'
            second['nodes'][1]['text'] = (body['branch_intent_text'] if result == 'copied_intent'
                                         else body['constraint_texts'][0]).removesuffix('。')
        elif result == 'borrowed_source':
            second['label'] = '展示の担当者に写真を見せてもらう'
            second['nodes'][1].update(text='都合が合えば展示の担当者に写真を見せてもらう。', source_refs=[3])
        return response(prepared, proposed)

    model = AsyncMock(side_effect=model_result)
    if result in {'authored', 'mixed', 'renamed'}:
        created = await service.create_scenario_set(OWNER, body, model_source=model)
        shown = created['projection']['scenarios']
        assert [entry['visible_label'] for entry in shown[:len(written)]] == written
        assert [entry['nodes'][1]['origin'] for entry in shown] == [
            'USER_CHOICE', 'SIMULATED_EXTENSION' if result == 'mixed' else 'USER_CHOICE']
        if result == 'renamed':
            assert '帰り道にも寄り道する' not in created['content_text']
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=shown[0]['scenario_ref'], user_note='予定を見てから決める。',
            idempotency_key='save-route-for-pottery'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
        assert saved['selected_scenario_label'] == written[0]
    elif result in {'copied', 'copied_intent', 'copied_constraint', 'borrowed_source'}:
        pending = await service.create_scenario_set(OWNER, body, model_source=model)
        assert pending['status'] == 'QUESTION_PENDING'
        assert pending['artifact'] is None and pending['reason_codes'] == ['analysis_if_choices_required']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == pending
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert not any(name == 'analysis_if_set_commit' for name, _ in rpc.calls)
    else:
        with pytest.raises(HTTPException, match='analysis_if_generation_unavailable') as exc:
            await service.create_scenario_set(OWNER, body, model_source=model)
        assert exc.value.status_code == 422
        assert not rpc.rows['scenario_set']
        assert not any(name == 'analysis_if_set_commit' for name, _ in rpc.calls)
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('ai_step, expected', [
    ('開場前に受付で展示の案内紙を手渡しする。', 'QUESTION_PENDING'),
    ('開場前に受付で展示の案内紙を手渡しをする。', 'QUESTION_PENDING'),
    ('開場前に受付で展示の案内紙を手渡します。', 'QUESTION_PENDING'),
    ('開場前に受付で展示の案内紙を共用の棚に置く。', 'GENERATED'),
    ('開場後に受付で展示の案内紙を手渡しする。', 'GENERATED'),
    ('開場前に受付で次回の申込み用紙を手渡しする。', 'GENERATED'),
])
async def test_mixed_route_distinguishes_delivery_choices_from_wording_changes(setup, ai_step, expected):
    base, rpc = setup
    own = '開場前に受付で、展示の案内紙を手渡す。'
    body = dict(request_body(base), branch_intent_text='展示の案内を来場者に伝えたい。',
                constraint_texts=['来場者の名前は書かない。'], scenario_choice_texts=[own])

    def model_result(prepared):
        value = packet(prepared)
        own_scenario, model_scenario = value['scenarios']
        own_scenario['nodes'][1].update(origin='USER_CHOICE', text=own, source_refs=[3])
        model_scenario['nodes'][1]['text'] = ai_step
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        person, ai = created['projection']['scenarios']
        assert person['visible_label'] == person['nodes'][1]['visible_label'] == own
        assert ai['nodes'][1]['visible_label'] == ai_step
        assert ai['required_conditions'] == person['required_conditions'] == body['constraint_texts']
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=ai['scenario_ref'], user_note='会場の様子を見て選びたい。',
            idempotency_key='save-one-of-two-delivery-methods'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('constraint, step, expected', [
    ('来場者の名前を書かない。', '来場者の名前を書く。', 'QUESTION_PENDING'),
    ('来場者の名前を書かない。', '来場者の名前を書きます。', 'QUESTION_PENDING'),
    ('来場者の名前は書かない。', '来場者の名前を書く。', 'QUESTION_PENDING'),
    ('来場者の氏名は書きません。', '来場者の氏名を書きます。', 'QUESTION_PENDING'),
    ('名札を作らない。', '名札を作る。', 'QUESTION_PENDING'),
    ('来場者の名前は書かない。', '受付の場所を書く。', 'GENERATED'),
    ('来場者の名前は書かない。', '来場者の名前を書かず、入口の場所だけを書く。', 'GENERATED'),
    ('来場者の名前を書かなかった。', '来場者の名前を書く。', 'GENERATED'),
    ('混み合う場合だけ来場者の名前を書かない。', '来場者の名前を書く。', 'GENERATED'),
])
async def test_ai_route_does_not_suggest_the_explicitly_excluded_action(setup, constraint, step, expected):
    base, rpc = setup
    body = dict(request_body(base, count=1),
                branch_intent_text='展示を見に来る人が受付を見つけられるようにしたい。',
                constraint_texts=[constraint])

    def model_result(prepared):
        value = packet(prepared)
        value['scenarios'][0]['nodes'][1]['text'] = step
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert scenario['nodes'][1]['visible_label'] == step
        assert scenario['required_conditions'] == [constraint]
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=scenario['scenario_ref'], user_note='置く場所を確認してから決めたい。',
            idempotency_key='save-route-with-explicit-constraint'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('step, expected', [
    ('受け渡しのときに案内を一枚渡したい', 'QUESTION_PENDING'),
    ('相手が話し終わるまで案内は渡さない', 'QUESTION_PENDING'),
    ('受付で渡せるように短い案内を用意する。', 'GENERATED'),
])
async def test_if_choice_does_not_treat_punctuation_as_a_new_action(setup, step, expected):
    base, rpc = setup
    condition = '相手が話し終わるまで、案内は渡さない。'
    body = dict(request_body(base, count=1),
                branch_intent_text='受け渡しのときに、案内を一枚渡したい。',
                constraint_texts=[condition])

    def model_result(prepared):
        value = packet(prepared)
        value['scenarios'][0]['nodes'][1]['text'] = step
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert scenario['nodes'][1]['visible_label'] == step
        assert scenario['required_conditions'] == [condition]
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('map_kind', ('legacy', 'semantic'))
@pytest.mark.parametrize('step, extra_step, expected', [
    ('私は考えをノートに書いた。', None, 'QUESTION_PENDING'),
    ('私は考えをノートに書いた', 'そのノートを見て、一番先に話す文を一つ決める。', 'QUESTION_PENDING'),
    ('私は考えをノートに書く。', None, 'GENERATED'),
    ('前回書いたノートを見直して、次は話し合いの冒頭で一文だけ伝える。', None, 'GENERATED'),
])
async def test_ai_route_does_not_present_copied_recorded_fact_as_a_future_step(setup, map_kind, step, extra_step,
                                                                               expected):
    base, rpc = setup
    if map_kind == 'semantic':
        import analysis_semantic_map as semantic
        from test_analysis_semantic_map import response as map_response

        snapshot = source_snapshot(2, tier='premium')
        snapshot['members'][0]['original']['memo'] = '私は考えをノートに書いた。続けて、話す順番を考えたい。'
        snapshot['members'][1]['original']['memo'] = '私は平穏だった。'
        prepared_map = semantic.prepare_semantic_map(OWNER, snapshot)
        model_map = {
            'schema_version': semantic.MODEL_SCHEMA,
            'overview': {'title': '以前の話し合いの準備', 'summary': '本人は考えを話す前にノートに書いた。'},
            'nodes': [{
                'node_id': 'n1', 'node_kind': 'CHOICE_OUTPUT', 'title': 'ノートに書いた考え',
                'summary': '考えをノートに書きました。', 'explanation': '考えを書いて残しました。',
                'perspective': 'SELF', 'unknowns': [],
                'evidence': [{'field': 1, 'quote': '私は考えをノートに書いた'}],
            }],
            'edges': [],
        }
        artifact, coverage = semantic.build_semantic_map(prepared_map, map_response(prepared_map, model_map))
        private = artifact.private_evidence()
        private.update(coverage=coverage,
                       source_record_refs=[row['original']['id'] for row in snapshot['members']])
        base = dict(snapshot=snapshot, private=private, id=str(UUID(artifact.artifact_id[9:])),
                    projection=artifact.safe_projection(authenticated_owner_scope=OWNER),
                    text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'])
        rpc.base = base

    body = dict(request_body(base, count=1), branch_intent_text='次の話し合いで考えを短く伝えたい。')

    def model_result(prepared):
        value = packet(prepared)
        route = value['scenarios'][0]
        start = route['nodes'][1]
        start['text'] = step
        if extra_step:
            route['nodes'].insert(2, {**start, 'node_id': 'next-step', 'text': extra_step})
            route['edges'][1]['to'] = 'next-step'
            route['edges'].append({'edge_id': 'last', 'from': 'next-step', 'to': 'after', 'condition_refs': []})
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert scenario['nodes'][1]['visible_label'] == step
        assert scenario['nodes'][0]['origin'] == 'OBSERVED_ANCHOR'
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=scenario['scenario_ref'], user_note='話す前に見直しておきたい。',
            idempotency_key='save-followup-after-a-past-record'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('first, extra_step, expected', [
    ('窯の冷まし方を参加者に知らせる', None, 'QUESTION_PENDING'),
    ('窯の冷まし方を参加者に知らせます。', None, 'QUESTION_PENDING'),
    ('陶器教室が終わる前に、会場出口で手順を書いた紙を配る。', None, 'GENERATED'),
    ('窯の冷まし方を参加者に、会場出口の掲示で知らせる。', None, 'GENERATED'),
    ('冷まし方をひと目で読める紙にまとめる。', '窯の冷まし方を参加者に知らせる', 'GENERATED'),
])
async def test_ai_route_uses_a_method_instead_of_repeating_the_persons_wish(setup, first, extra_step, expected):
    base, rpc = setup
    body = dict(request_body(base, count=1),
                branch_intent_text='窯の冷まし方を参加者に知らせたい。',
                constraint_texts=['陶器教室が終わる前に、窯の冷まし方を知らせたい。', '参加者の名前は書かない。'])

    def model_result(prepared):
        system_message = prepared.messages()[0]['content']
        assert system_message.startswith(service._pure()._IF_MODEL_ACTIONABILITY)
        assert '見出しは提案した手順に沿って' in system_message
        value = packet(prepared)
        route = value['scenarios'][0]
        start = route['nodes'][1]
        start['text'] = first
        if extra_step is not None:
            route['nodes'].insert(2, {**start, 'node_id': 'next-step', 'text': extra_step})
            route['edges'][1]['to'] = 'next-step'
            route['edges'].append({'edge_id': 'last', 'from': 'next-step', 'to': 'after', 'condition_refs': []})
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None and not rpc.rows['scenario_set']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert scenario['nodes'][1]['visible_label'] == first
        assert scenario['required_conditions'] == body['constraint_texts']
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('step, expected', [
    ('展示が終了し、器の写真を見せながら一言伝える。', 'QUESTION_PENDING'),
    ('展示が終わる前に、会場の外で読める短いメモを手渡す。', 'GENERATED'),
    ('休憩が終わってから、展示の出口に案内を持って行く。', 'GENERATED'),
])
async def test_model_option_respects_a_stated_deadline_for_the_same_event(setup, step, expected):
    base, rpc = setup
    owned = '終了前に、受付で見どころを口頭で一つ伝える。'
    body = dict(request_body(base), branch_intent_text='展示が終わる前に、器の見どころを伝えたい。',
                scenario_choice_texts=[owned])

    def result(prepared):
        value = packet(prepared)
        first, second = value['scenarios']
        first['label'] = '本人案の見出し'
        first['nodes'][1].update(origin='USER_CHOICE', text=owned, source_refs=[3])
        second['nodes'][1]['text'] = step
        return response(prepared, value)

    model = AsyncMock(side_effect=result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'GENERATED':
        assert created['projection']['scenarios'][0]['visible_label'] == owned
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
    else:
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('constraint, step, expected', [
    ('譲渡会が終わるまでに済ませる。', '譲渡会が終わってから、案内を手渡す。', 'QUESTION_PENDING'),
    ('譲渡会が終わる前に', '譲渡会が終わってから、案内を手渡す。', 'QUESTION_PENDING'),
    ('譲渡会が終わるまでに済ませる。', '譲渡会が終わる前に、案内を手渡す。', 'GENERATED'),
    ('譲渡会が終わるまでに済ませる。', '受付説明が終わってから、案内を手渡す。', 'GENERATED'),
    ('譲渡会が終わる前に、案内は渡さない。', '譲渡会が終わってから、案内を手渡す。', 'GENERATED'),
])
async def test_route_respects_explicit_deadline_in_constraint_field(setup, constraint, step, expected):
    base, rpc = setup
    body = dict(request_body(base, count=1),
                branch_intent_text='必要な人へ案内を届ける方法を考えたい。',
                constraint_texts=['受け取りを強制しない。', constraint])

    def model_result(prepared):
        value = packet(prepared)
        value['scenarios'][0]['nodes'][1]['text'] = step
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert scenario['nodes'][1]['visible_label'] == step
        assert scenario['required_conditions'] == body['constraint_texts']
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('constraint, first, second, expected', [
    ('譲渡会が終わる前に、案内を届けたい。', '受付に案内を用意する。',
     '譲渡会が終わってから、案内を届ける。', 'QUESTION_PENDING'),
    ('譲渡会が終わる前に、案内を届けたい。', '受付に案内を用意する。',
     '譲渡会が終わってから、案内を届けます。', 'QUESTION_PENDING'),
    ('譲渡会が終わる前に、案内を届けたい。', '受付に案内を用意する。',
     '譲渡会が終わる前に、案内を届ける。', 'GENERATED'),
    ('譲渡会が終わる前に、案内を届けたい。', '譲渡会が終わる前に、案内を届ける。',
     '譲渡会が終わってから、残った案内を片付ける。', 'GENERATED'),
    ('譲渡会が終わる前に、案内を届けたい。', '譲渡会が終わる前に、案内を届ける。',
     '譲渡会が終わってから、案内を届ける。', 'GENERATED'),
    ('譲渡会が終わる前に、案内を届けたい。', '受付に案内を用意する。',
     '説明会が終わってから、案内を届ける。', 'GENERATED'),
    ('譲渡会が終わる前に、案内を届けたくない。', '宛先を確かめる。',
     '譲渡会が終わってから、案内を届ける。', 'GENERATED'),
    ('譲渡会が終わる前に、案内を届ける人の名前は書かない。', '宛先を確かめる。',
     '譲渡会が終わってから、案内を届ける。', 'GENERATED'),
    ('陶器教室が終わる前に、窯の冷まし方を知らせたい。', '会場出口に手順を書いた紙を用意する。',
     '陶器教室が終わってから、窯の冷まし方を知らせる。', 'QUESTION_PENDING'),
    ('陶器教室が終わる前に、窯の冷まし方を知らせたい。', '会場出口に手順を書いた紙を用意する。',
     '陶器教室が終わってから、窯の冷まし方を知らせます。', 'QUESTION_PENDING'),
    ('陶器教室が終わる前に、窯の冷まし方を知らせたい。', '会場出口に手順を書いた紙を用意する。',
     '陶器教室が終わる前に、窯の冷まし方を知らせる。', 'GENERATED'),
    ('陶器教室が終わる前に、窯の冷まし方を知らせたい。', '会場出口に手順を書いた紙を用意する。',
     '陶器教室が終わってから、余った用紙を回収する。', 'GENERATED'),
    ('陶器教室が終わる前に、窯の冷まし方を伝えたい。', '必要な用紙の枚数を確かめる。',
     '窯の冷まし方を手順書に追加し、教室終了時に全員に配布する。', 'QUESTION_PENDING'),
    ('陶器教室が終わるまでに、窯の冷まし方を伝えたい。', '必要な用紙の枚数を確かめる。',
     '窯の冷まし方を手順書に追加し、教室終了時に全員に配布する。', 'GENERATED'),
    ('陶器教室が終わる前に、窯の冷まし方を伝えたい。', '必要な用紙の枚数を確かめる。',
     '窯の冷まし方を手順書に追加し、教室終了前に全員に配布する。', 'GENERATED'),
    ('陶器教室が終わる前に、窯の冷まし方を伝えたい。', '窯の冷まし方を伝える。',
     '窯の冷まし方をまとめた手順書は、教室終了時に全員に配布する。', 'GENERATED'),
    ('陶器教室が終わる前に、窯の冷まし方を伝えたい。', '必要な用紙の枚数を確かめる。',
     '窯の冷まし方を手順書に追加し、別の教室終了時に全員に配布する。', 'GENERATED'),
])
async def test_an_action_specific_deadline_is_checked_against_that_action(setup, constraint, first, second, expected):
    base, rpc = setup
    body = dict(request_body(base, count=1),
                branch_intent_text='必要な人へ案内を届ける方法を考えたい。',
                constraint_texts=['受け取りを強制しない。', constraint])

    def model_result(prepared):
        value = packet(prepared)
        route = value['scenarios'][0]
        start = route['nodes'][1]
        start['text'] = first
        route['nodes'].insert(1, {**start, 'node_id': 'deliver', 'text': second})
        route['edges'][1]['to'] = 'deliver'
        route['edges'].append({'edge_id': 'last', 'from': 'deliver', 'to': 'after', 'condition_refs': []})
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert created['artifact'] is None
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert {item['visible_label'] for item in scenario['nodes']} >= {first, second}
        assert scenario['required_conditions'] == body['constraint_texts']
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('first, second, expected', [
    ('譲渡会が終わってから、配る案内を数える。', '一枚ずつ必要な人へ手渡す。', 'QUESTION_PENDING'),
    ('受付で渡す案内を一枚ずつ用意する。', '譲渡会が終わる前に、必要な人へ手渡す。', 'GENERATED'),
    ('譲渡会が終わる前に、必要な人へ案内を手渡す。', '譲渡会が終わってから、余った案内を片付ける。', 'GENERATED'),
    ('説明会が終わってから、配る案内を数える。', '譲渡会の会場で必要な人へ手渡す。', 'GENERATED'),
])
async def test_route_with_several_steps_starts_within_the_persons_deadline(setup, first, second, expected):
    base, rpc = setup
    body = dict(request_body(base, count=1), branch_intent_text='譲渡会が終わる前に、案内を届けたい。',
                constraint_texts=['受け取りを強制しない。'])

    def model_result(prepared):
        value = packet(prepared)
        route = value['scenarios'][0]
        start = route['nodes'][1]
        start['text'] = first
        # List order is for display. Edges place the preparation before the handover.
        route['nodes'].insert(1, {**start, 'node_id': 'next-step', 'text': second})
        route['edges'][1]['to'] = 'next-step'
        route['edges'].append({'edge_id': 'last', 'from': 'next-step', 'to': 'after', 'condition_refs': []})
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == expected
    if expected == 'QUESTION_PENDING':
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == created
    else:
        scenario = created['projection']['scenarios'][0]
        assert {item['visible_label'] for item in scenario['nodes']} >= {first, second}
        assert not rpc.rows['saved_intent']
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref=scenario['scenario_ref'], user_note='渡す数は当日決めたい。',
            idempotency_key='save-adoption-event-intent'))
        assert (await service.get_artifact(OWNER, 'scenario_set', created['id']))['projection'] == created['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ('too_many', 'duplicate'))
async def test_authored_choices_that_cannot_be_compared_ask_before_using_the_model(setup, case):
    base, rpc = setup
    first = '金曜の休憩に焼き窯を見に行く。'
    body = dict(request_body(base, count=1 if case == 'too_many' else 2),
                scenario_choice_texts=[first, '土曜に見に行く。' if case == 'too_many' else first[:-1]])
    model = AsyncMock(side_effect=lambda prepared: response(prepared))
    pending = await service.create_scenario_set(OWNER, body, model_source=model)
    assert pending['status'] == 'QUESTION_PENDING'
    assert pending['clarification_request']['reason_code'] == 'analysis_if_choices_required'
    assert not rpc.rows['scenario_set']
    model.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('choices', (duplicate_action_packet, duplicate_two_step_packet))
async def test_duplicate_action_clarification_reuses_response_without_committing_artifact(setup, choices):
    base, rpc = setup
    body = request_body(base)
    model = AsyncMock(side_effect=lambda prepared: response(prepared, choices(prepared)))
    pending = await service.create_scenario_set(OWNER, body, model_source=model)
    assert pending['status'] == 'QUESTION_PENDING'
    assert pending['artifact'] is None and pending['reason_codes'] == ['analysis_if_choices_required']
    assert await service.create_scenario_set(OWNER, body, model_source=model) == pending
    model.assert_awaited_once()
    assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
    assert not any(name == 'analysis_if_set_commit' for name, _ in rpc.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize('difference', ('single_step', 'two_steps', 'different_action'))
async def test_extra_unknown_outcomes_do_not_make_the_same_actions_a_distinct_route(setup, difference):
    base, rpc = setup
    outcome_text = '相手が話す時間を取れるかは分かりません。'
    body = request_body(base)

    def model_result(prepared):
        choices = duplicate_action_packet if difference == 'single_step' else duplicate_two_step_packet
        value = choices(prepared)
        route = value['scenarios'][1]
        after = route['nodes'][-1]
        last_transition = route['edges'][-1]
        route['nodes'].append({**after, 'node_id': 'other-result', 'text': outcome_text,
            'unknown_reasons': ['AVAILABILITY_NOT_CONFIRMED']})
        route['edges'].append({**last_transition, 'edge_id': 'other-transition', 'to': 'other-result'})
        if difference == 'different_action':
            route['nodes'][2]['text'] = '相手の話を聞き、確認したいことをメモにまとめる。'
        return response(prepared, value)

    model = AsyncMock(side_effect=model_result)
    result = await service.create_scenario_set(OWNER, body, model_source=model)
    if difference == 'different_action':
        assert result['status'] == 'GENERATED'
        selected = result['projection']['scenarios'][1]
        assert [node['visible_label'] for node in selected['nodes'] if node['origin'] == 'UNKNOWN'] == [
            'その後の相手の反応は分かりません。', outcome_text]
        saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=result['scenario_set_ref'],
            selected_scenario_ref=selected['scenario_ref'], user_note='確認したいことを後で考えるために残します。',
            idempotency_key='save-with-two-unknowns'))
        assert (await service.get_artifact(OWNER, 'scenario_set', result['id']))['projection'] == result['projection']
        assert (await service.get_artifact(OWNER, 'saved_intent', saved['id']))['projection'] == saved['projection']
        assert rpc.rows['saved_intent'][0]['storage']['bundle']['epistemic_partition'] == 'USER_SAVED_INTENT'
    else:
        assert result['status'] == 'QUESTION_PENDING'
        assert result['artifact'] is None and result['reason_codes'] == ['analysis_if_choices_required']
        assert await service.create_scenario_set(OWNER, body, model_source=model) == result
        assert not rpc.rows['scenario_set'] and not rpc.rows['saved_intent']
        assert not any(name == 'analysis_if_set_commit' for name, _ in rpc.calls)
    model.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('failures, expected', [
    ([(503, 'analysis_storage_unavailable')], None),
    ([(503, 'analysis_storage_unavailable'), (503, 'analysis_storage_unavailable')], 503),
    ([(503, 'analysis_storage_unavailable'), (403, 'analysis_if_access_unavailable')], 403),
    ([(404, 'analysis_if_unavailable')], 404),
    ([(503, 'analysis_if_saved_artifact_invalid')], 503),
])
async def test_confirmed_intent_save_retries_only_transient_read_failures(setup, monkeypatch, failures, expected):
    base, rpc = setup
    model = AsyncMock(side_effect=response)
    created = await service.create_scenario_set(OWNER, request_body(base), model_source=model)
    selected = created['projection']['scenarios'][1]
    request = dict(source_scenario_set_ref=created['scenario_set_ref'],
        selected_scenario_ref=selected['scenario_ref'], user_note='考え直すときのために残します。',
        idempotency_key='person-selected-second')
    read_ids = []
    read = store.read

    async def read_with_failure(owner, kind, **kwargs):
        if kind == 'saved_intent' and kwargs.get('identity'):
            read_ids.append(kwargs['identity'])
            attempt = len(read_ids) - 1
            if attempt < len(failures):
                raise HTTPException(*failures[attempt])
        return await read(owner, kind, **kwargs)

    monkeypatch.setattr(store, 'read', read_with_failure)
    if expected is None:
        saved = await service.save_intent(OWNER, request)
        assert saved['selected_scenario_label'] == selected['visible_label']
        assert saved['projection']['visible_note'] == request['user_note']
    else:
        with pytest.raises(HTTPException) as error:
            await service.save_intent(OWNER, request)
        assert error.value.status_code == expected
        assert error.value.detail == failures[-1][1]
    identity = rpc.rows['saved_intent'][0]['id']
    assert read_ids == [identity] * (2 if failures[0][1] == 'analysis_storage_unavailable' else 1)
    if expected is None:
        assert saved == await service.get_artifact(OWNER, 'saved_intent', identity)
        replayed = await service.save_intent(OWNER, request)
        assert replayed == dict(saved, idempotency_replayed=True)
    assert len(rpc.rows['saved_intent']) == 1
    assert sum(name == 'analysis_if_intent_commit' for name, _ in rpc.calls) == 1
    model.assert_awaited_once()


@pytest.mark.asyncio
async def test_confirmed_scenario_set_retry_does_not_repeat_model_or_write(setup, monkeypatch):
    base, rpc = setup
    model = AsyncMock(side_effect=response)
    body = request_body(base)
    read = store.read
    read_calls = []

    async def read_after_temporary_failure(owner, kind, **kwargs):
        read_calls.append((owner, kind, kwargs['identity']))
        if len(read_calls) == 1:
            raise HTTPException(503, 'analysis_storage_unavailable')
        return await read(owner, kind, **kwargs)

    monkeypatch.setattr(store, 'read', read_after_temporary_failure)
    created = await service.create_scenario_set(OWNER, body, model_source=model)
    assert created['status'] == 'GENERATED'
    assert created['idempotency_replayed'] is False
    assert read_calls == [(OWNER, 'scenario_set', created['id'])] * 2
    assert await service.get_artifact(OWNER, 'scenario_set', created['id']) == created
    replayed = await service.create_scenario_set(OWNER, body, model_source=model)
    assert replayed == dict(created, idempotency_replayed=True)
    assert len(rpc.rows['scenario_set']) == 1
    assert sum(name == 'analysis_if_set_commit' for name, _ in rpc.calls) == 1
    model.assert_awaited_once()


@pytest.mark.asyncio
async def test_missing_intent_or_constraints_asks_before_model_or_write(setup):
    base, rpc = setup
    for field,value,reason in [('branch_intent_text',None,'analysis_if_intent_required'),
                                ('constraint_texts',[],'analysis_if_constraints_required')]:
        model = AsyncMock(side_effect=AssertionError('insufficient material called model'))
        body = dict(request_body(base),**{field:value,'idempotency_key':field})
        result = await service.create_scenario_set(OWNER,body,model_source=model)
        assert result['status'] == 'QUESTION_PENDING' and result['reason_codes'] == [reason]
        assert result['artifact'] is None and result['clarification_request']['answer_source_role'] == 'SIMULATION_SESSION_MATERIAL'
        model.assert_not_awaited()
    assert not rpc.rows['scenario_set']


@pytest.mark.asyncio
async def test_concurrent_duplicate_does_one_model_call_and_one_write(setup):
    base,rpc = setup
    started,release = asyncio.Event(),asyncio.Event()
    async def provider(prepared):
        started.set()
        await release.wait()
        return response(prepared)
    model = AsyncMock(side_effect=provider)
    first=asyncio.create_task(service.create_scenario_set(OWNER,request_body(base),model_source=model))
    await started.wait()
    second=asyncio.create_task(service.create_scenario_set(OWNER,request_body(base),model_source=model))
    release.set()
    a,b=await asyncio.gather(first,second)
    assert a['id']==b['id'] and model.await_count==1 and len(rpc.rows['scenario_set'])==1
    with pytest.raises(HTTPException) as caught:
        await service.create_scenario_set(OWNER,dict(request_body(base),branch_intent_text='別の意向です。'),model_source=model)
    assert caught.value.status_code==409 and model.await_count==1


@pytest.mark.asyncio
async def test_model_failure_off_or_runtime_stop_never_commits(setup,monkeypatch):
    base,rpc=setup
    body=request_body(base)
    monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_SOURCE','off')
    with pytest.raises(HTTPException) as caught:
        await service.create_scenario_set(OWNER,body)
    assert caught.value.status_code==503
    with pytest.raises(HTTPException):
        await service.create_scenario_set(OWNER,dict(body,idempotency_key='model-failed'),model_source=AsyncMock(side_effect=RuntimeError('synthetic')))
    async def stopping(prepared):
        monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','read_only')
        return response(prepared)
    with pytest.raises(HTTPException):
        await service.create_scenario_set(OWNER,dict(body,idempotency_key='runtime-stopped'),model_source=stopping)
    assert not rpc.rows['scenario_set']


@pytest.mark.asyncio
async def test_nonmember_selection_and_corrupt_saved_data_fail_closed(setup):
    base,rpc=setup
    created=await service.create_scenario_set(OWNER,request_body(base),model_source=AsyncMock(side_effect=lambda p:response(p)))
    with pytest.raises(HTTPException) as caught:
        await service.save_intent(OWNER,dict(source_scenario_set_ref=created['scenario_set_ref'],
            selected_scenario_ref='analysis-if-scenario:outside@1',user_note=None,idempotency_key='invalid-selection'))
    assert caught.value.status_code==422 and not rpc.rows['saved_intent']
    rpc.rows['scenario_set'][0]['storage']['content_text']='corrupt'
    with pytest.raises(HTTPException) as caught:
        await service.get_artifact(OWNER,'scenario_set',created['id'])
    assert caught.value.status_code==503


@pytest.mark.asyncio
async def test_actual_if_transport_is_one_bounded_request_with_bound_receipt(setup, transport_consent):
    base,rpc=setup
    calls=[]
    async def handler(req):
        data=json.loads(req.content)
        calls.append(data)
        materials=json.loads(data['messages'][1]['content'])
        assert materials['requested_candidate_count']==2
        # The application uses the actual frozen prepare object for the mock
        # response, just as the configured transport returns its raw receipt.
        key,_=service._identity(OWNER,request_body(base))
        prepared=service._pure().prepare_if_model_request(service._request(OWNER,request_body(base),base_context(base),key))
        return httpx.Response(200,json=dict(model='existing-4b',choices=[dict(finish_reason='stop',
            message=dict(role='assistant',content=json.dumps(packet(prepared),ensure_ascii=False)))]))
    model=SelfHostedAnalysisIfModelSource(endpoint='https://synthetic.invalid/v1/chat/completions',
        model='existing-4b',api_key='synthetic-only',transport=httpx.MockTransport(handler))
    result=await service.create_scenario_set(OWNER,request_body(base),model_source=model)
    assert result['status']=='GENERATED' and len(calls)==1
    assert calls[0]['chat_template_kwargs']=={'enable_thinking':False}
    assert rpc.rows['scenario_set'][0]['storage']['model_receipt']['finish_reason']=='stop'


@pytest.mark.asyncio
@pytest.mark.parametrize('selector,budget', [('self_hosted.v1', 2048),
    ('self_hosted.semantic.v1', 4096)])
async def test_configured_if_transport_matches_existing_analysis_server_budget(setup, monkeypatch,
        selector, budget, transport_consent):
    """Use the real request handler in memory: no socket, GPU or model call."""
    from io import BytesIO
    from types import SimpleNamespace
    import time
    import analysis_if_model_source as source
    from ai.tools.serve_emlis_natural_reply import make_handler

    base, rpc = setup
    frozen_settings = (selector, 'https://synthetic.invalid/v1/chat/completions',
        'existing-analysis-4b', 'fictional-key-only')
    monkeypatch.setattr(source, '_settings', lambda: frozen_settings)
    model = source.application_analysis_if_model_source()
    seen = []
    key, _ = service._identity(OWNER, request_body(base))
    prepared = service._pure().prepare_if_model_request(service._request(OWNER,
        request_body(base), base_context(base), key))

    def generate(messages, deadline):
        seen.append(messages)
        return json.dumps(packet(prepared), ensure_ascii=False), 'stop'

    handler_type = make_handler(generate, api_key=frozen_settings[3],
        model_name=frozen_settings[2], deadline=time.monotonic() + 20,
        max_requests=1, max_new_tokens=budget)

    def handle(request):
        body = json.loads(request.content)
        assert body['max_tokens'] == budget
        assert body['model'] == frozen_settings[2]
        assert body['messages'] == prepared.messages()
        handler = handler_type.__new__(handler_type)
        handler.path = '/v1/chat/completions'
        handler.headers = dict(request.headers)
        handler.headers['Content-Length'] = str(len(request.content))
        handler.headers['Authorization'] = request.headers['authorization']
        handler.rfile = BytesIO(request.content)
        handler.connection = SimpleNamespace(settimeout=lambda seconds: None)
        captured = []
        handler.reply = lambda status, value: captured.append((status, value))
        handler.do_POST()
        status, value = captured[0]
        return httpx.Response(status, json=value)

    model._transport = httpx.MockTransport(handle)
    result = await service.create_scenario_set(OWNER, request_body(base), model_source=model)
    assert result['status'] == 'GENERATED' and len(seen) == 1
    assert len(rpc.rows['scenario_set']) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('failure',['status','truncated','wrong_model','tool'])
async def test_transport_failure_never_retries_or_saves(setup,failure, transport_consent):
    base,rpc=setup
    calls=[]
    async def handler(req):
        calls.append(req)
        if failure=='status':
            return httpx.Response(503,json={'untrusted':'synthetic only'})
        message=dict(role='assistant',content='{}')
        if failure=='tool':
            message['tool_calls']=[{'name':'unexpected'}]
        return httpx.Response(200,json=dict(model='other' if failure=='wrong_model' else 'existing-4b',
            choices=[dict(finish_reason='length' if failure=='truncated' else 'stop',message=message)]))
    model=SelfHostedAnalysisIfModelSource(endpoint='https://synthetic.invalid/v1/chat/completions',
        model='existing-4b',api_key='synthetic-only',transport=httpx.MockTransport(handler))
    with pytest.raises(HTTPException) as caught:
        await service.create_scenario_set(OWNER,request_body(base),model_source=model)
    assert caught.value.status_code==503 and len(calls)==1 and not rpc.rows['scenario_set']


@pytest.mark.asyncio
async def test_another_service_instance_cannot_start_same_provider_operation(setup):
    base,rpc=setup
    spec=importlib.util.spec_from_file_location('analysis_if_second_service',service.__file__)
    second_service=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(second_service)
    assert second_service._locks is not service._locks
    started,release=asyncio.Event(),asyncio.Event()
    async def provider(prepared):
        started.set()
        await release.wait()
        return response(prepared)
    model=AsyncMock(side_effect=provider)
    first=asyncio.create_task(service.create_scenario_set(OWNER,request_body(base),model_source=model))
    await started.wait()
    other_model=AsyncMock(side_effect=AssertionError('another process repeated provider'))
    pending=await second_service.create_scenario_set(OWNER,request_body(base),model_source=other_model)
    assert pending['status']=='PENDING' and pending['state']=='CALL_STARTED'
    other_model.assert_not_awaited()
    release.set()
    completed=await first
    again=await second_service.create_scenario_set(OWNER,request_body(base),model_source=other_model)
    assert again['id']==completed['id'] and again['idempotency_replayed']
    assert model.await_count==1 and len(rpc.rows['scenario_set'])==1


@pytest.mark.asyncio
@pytest.mark.parametrize('failure',['receipt_ack','commit_after_receipt'])
async def test_received_raw_survives_failure_and_resumes_without_new_provider(setup,failure):
    base,rpc=setup
    rpc.receive_ack_failure=failure=='receipt_ack'
    rpc.commit_failures=1 if failure=='commit_after_receipt' else 0
    model=AsyncMock(side_effect=lambda p:response(p))
    with pytest.raises(HTTPException) as caught:
        await service.create_scenario_set(OWNER,request_body(base),model_source=model)
    assert caught.value.status_code==503
    key,_=service._identity(OWNER,request_body(base))
    operation=rpc.operations[key]
    assert operation['state']=='RECEIVED' and operation['receipt']['finish_reason']=='stop'
    raw=operation['receipt']['raw']
    no_provider=AsyncMock(side_effect=AssertionError('resumption regenerated'))
    completed=await service.create_scenario_set(OWNER,request_body(base),model_source=no_provider)
    assert completed['status']=='GENERATED' and model.await_count==1
    assert rpc.rows['scenario_set'][0]['storage']['model_receipt']['raw']==raw
    no_provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancelled_started_operation_is_terminal_for_the_same_key(setup):
    base,rpc=setup
    started=asyncio.Event()
    async def cancelled_provider(prepared):
        started.set()
        await asyncio.Event().wait()
    model=AsyncMock(side_effect=cancelled_provider)
    task=asyncio.create_task(service.create_scenario_set(OWNER,request_body(base),model_source=model))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    no_provider=AsyncMock(side_effect=AssertionError('cancelled operation regenerated'))
    with pytest.raises(HTTPException) as caught:
        await service.create_scenario_set(OWNER,request_body(base),model_source=no_provider)
    assert caught.value.status_code==409 and model.await_count==1
    no_provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_read_only_after_received_preserves_raw_for_explicit_resume(setup,monkeypatch):
    base,rpc=setup
    async def model(prepared):
        monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','read_only')
        return response(prepared)
    with pytest.raises(HTTPException):
        await service.create_scenario_set(OWNER,request_body(base),model_source=model)
    key,_=service._identity(OWNER,request_body(base))
    assert rpc.operations[key]['state']=='RECEIVED' and not rpc.rows['scenario_set']
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','development')
    no_provider=AsyncMock(side_effect=AssertionError('runtime restart regenerated'))
    assert (await service.create_scenario_set(OWNER,request_body(base),model_source=no_provider))['status']=='GENERATED'
    no_provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_read_only_during_start_claim_does_not_call_provider(setup,monkeypatch):
    base,rpc=setup
    original_start=store.start
    async def start_and_stop(*args):
        result=await original_start(*args)
        monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','read_only')
        return result
    monkeypatch.setattr(store,'start',start_and_stop)
    no_provider=AsyncMock(side_effect=AssertionError('runtime stop was ignored'))
    with pytest.raises(HTTPException):
        await service.create_scenario_set(OWNER,request_body(base),model_source=no_provider)
    key,_=service._identity(OWNER,request_body(base))
    assert rpc.operations[key]['state']=='FAILED'
    no_provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_lost_reservation_ack_reclaims_frozen_material_without_refresh(setup,monkeypatch):
    base,rpc=setup
    rpc.reserve_ack_failure=True
    model=AsyncMock(side_effect=lambda p:response(p))
    with pytest.raises(HTTPException) as caught:
        await service.create_scenario_set(OWNER,request_body(base),model_source=model)
    assert caught.value.status_code==503
    key,_=service._identity(OWNER,request_body(base))
    old_token=rpc.operations[key]['token']
    original_material=copy.deepcopy(rpc.operations[key]['material'])
    monkeypatch.setattr(store,'base_context',AsyncMock(side_effect=AssertionError('reclaim refreshed base')))
    result=await service.create_scenario_set(OWNER,request_body(base),model_source=model)
    assert result['status']=='GENERATED' and model.await_count==1
    assert model.await_args.args[0]==service._restore_prepared(original_material)
    assert rpc.operations[key]['token']!=old_token
    assert await store.start(OWNER,key,old_token)=={'started':False}


@pytest.mark.asyncio
async def test_read_only_reserved_lookup_does_not_replace_token_or_material(setup,monkeypatch):
    base,rpc=setup
    body=request_body(base)
    key,request_hash=service._identity(OWNER,body)
    prepared=service._pure().prepare_if_model_request(service._request(OWNER,body,base_context(base),key))
    await store.reserve(OWNER,key,request_hash,base_ref=body['base_observed_map_ref'],
        guard=base_context(base)['base_source_guard'],material=service._freeze_prepared(prepared))
    before=copy.deepcopy(rpc.operations[key])
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE','read_only')
    model=AsyncMock(side_effect=AssertionError('read-only lookup called provider'))
    result=await service.create_scenario_set(OWNER,body,model_source=model)
    assert result['status']=='PENDING' and result['state']=='RESERVED'
    assert rpc.operations[key]==before
    assert all(not p.get('p_reclaim') for name,p in rpc.calls if name=='analysis_if_operation_reserve')
    model.assert_not_awaited()


@pytest.mark.asyncio
async def test_reclaim_fences_original_service_before_its_start_claim(setup,monkeypatch):
    base,rpc=setup
    spec=importlib.util.spec_from_file_location('analysis_if_reclaim_service',service.__file__)
    other=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(other)
    original_start=store.start
    paused,release=asyncio.Event(),asyncio.Event()
    old_tokens=[]
    async def delayed_start(*args):
        if not old_tokens:
            old_tokens.append(args[2])
            paused.set()
            await release.wait()
        return await original_start(*args)
    monkeypatch.setattr(store,'start',delayed_start)
    old_model=AsyncMock(side_effect=AssertionError('fenced original token called provider'))
    original=asyncio.create_task(service.create_scenario_set(OWNER,request_body(base),model_source=old_model))
    await paused.wait()
    new_model=AsyncMock(side_effect=lambda p:response(p))
    completed=await other.create_scenario_set(OWNER,request_body(base),model_source=new_model)
    release.set()
    pending=await original
    assert pending['status']=='PENDING' and completed['status']=='GENERATED'
    old_model.assert_not_awaited()
    assert new_model.await_count==1 and len(rpc.rows['scenario_set'])==1
    again=await service.create_scenario_set(OWNER,request_body(base),model_source=old_model)
    assert again['id']==completed['id'] and again['idempotency_replayed']


def old_instruction_prepared(prepared, instruction_version='legacy'):
    from cocolon_meaning_experience_engine.cores.analysis.if_route_realizer import (
        _IF_MODEL_INSTRUCTION, _IF_MODEL_INSTRUCTION_LEGACY, _IF_MODEL_INSTRUCTION_PERSON_ALTERNATIVES,
        _IF_MODEL_INSTRUCTION_UNKNOWN_ORDER, _IF_MODEL_INSTRUCTION_PERSON_OPTIONS, _IF_MODEL_INSTRUCTION_FIXED_PERSON, _IF_MODEL_INSTRUCTION_STANDARD)
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import commitment
    messages=prepared.messages()
    messages[0]['content']=({'pre_actionability': _IF_MODEL_INSTRUCTION, 'legacy':_IF_MODEL_INSTRUCTION_LEGACY,
        'person_alternatives':_IF_MODEL_INSTRUCTION_PERSON_ALTERNATIVES,
        'unknown_order':_IF_MODEL_INSTRUCTION_UNKNOWN_ORDER,
        'person_options':_IF_MODEL_INSTRUCTION_PERSON_OPTIONS, 'fixed_person':_IF_MODEL_INSTRUCTION_FIXED_PERSON, 'standard':_IF_MODEL_INSTRUCTION_STANDARD}[instruction_version])
    old_request = asdict(prepared.request)
    old_request.pop('reflection_answers_json')
    ref='analysis-if-request:'+commitment([old_request,json.loads(prepared.base_seed_json),messages])[7:]
    return replace(prepared,request_ref=ref,messages_json=json.dumps(messages,ensure_ascii=False,sort_keys=True,separators=(',',':')))


@pytest.mark.asyncio
@pytest.mark.parametrize('state',['RESERVED','RECEIVED'])
@pytest.mark.parametrize('instruction_version',['legacy','person_alternatives','unknown_order','person_options','fixed_person','standard','pre_actionability'])
async def test_prior_instruction_operation_keeps_its_exact_material_and_raw(setup,state,instruction_version):
    base,rpc=setup;body=request_body(base);key,request_hash=service._identity(OWNER,body)
    current=service._pure().prepare_if_model_request(service._request(OWNER,body,base_context(base),key))
    legacy=old_instruction_prepared(current,instruction_version)
    assert legacy.request_ref!=current.request_ref and legacy.messages()!=current.messages()
    op=await store.reserve(OWNER,key,request_hash,base_ref=body['base_observed_map_ref'],
        guard=base_context(base)['base_source_guard'],material=service._freeze_prepared(legacy))
    receipt=response(legacy)
    if state=='RECEIVED':
        assert await store.start(OWNER,key,op['call_token'])=={'started':True}
        assert await store.receive(OWNER,key,op['call_token'],asdict(receipt))=={'received':True}
        model=AsyncMock(side_effect=AssertionError('received raw was regenerated'))
    else:
        async def old_provider(prepared):
            assert prepared==legacy and prepared.messages_json==legacy.messages_json
            return receipt
        model=AsyncMock(side_effect=old_provider)
    result=await service.create_scenario_set(OWNER,body,model_source=model)
    assert result['status']=='GENERATED' and model.await_count==(state=='RESERVED')
    stored=rpc.rows['scenario_set'][0]['storage']
    assert stored['model_receipt']==asdict(receipt)
    assert stored['model_receipt']['request_ref']==legacy.request_ref


@pytest.mark.parametrize('instruction_version',['legacy','person_alternatives','unknown_order','person_options','fixed_person','standard','pre_actionability'])
def test_if_prior_instruction_admission_refuses_mixed_or_unrecognized_bindings(instruction_version):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import digest
    base=base_fixture();body=request_body(base);key,_=service._identity(OWNER,body)
    current=service._pure().prepare_if_model_request(service._request(OWNER,body,base_context(base),key))
    legacy=old_instruction_prepared(current,instruction_version);receipt=response(legacy)
    assert service._engine().generate(legacy.request,semantic_input=receipt).status.value=='GENERATED'
    mixed=replace(receipt,messages_sha256=digest(current.messages()))
    assert service._engine().generate(legacy.request,semantic_input=mixed).status.value=='REJECTED'
    assert service._engine().generate(legacy.request,semantic_input=replace(receipt,request_ref='invented')).status.value=='REJECTED'
