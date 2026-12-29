"""A past refusal, a principle for shared chores and a proposed division of time."""
import asyncio
import json

import analysis_cumulative_service as maps
import analysis_if_route_service as service
import analysis_if_route_store as store
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_if_household import STEPS
from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import OWNER, EngineStatus, if_route, response
from test_analysis_if_service import request_body
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    source,
    theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = 'これからのこと'
_DRAFT = '家事の分担を決めるとしたら、何を一番大切にしますか？'
_PRIOR = 'これから誰かと一緒に暮らすことを考えるとき、' + _DRAFT
_QUESTION = '誰かと一緒に暮らすとしたら、家事の分担で何をいちばん大切にしたいですか？'
_RECORD = '母から掃除を頼まれた。掃除する場所と必要な時間を確認してから断った。'
_ASK = '母から掃除を頼まれ、場所と必要な時間を確認したあと、断ったのはなぜですか？'
_PAST = '自分の仕事が終わっていませんでした。'
_PLAN = '母と週末の掃除を分担したい。'
_LIMITS = ('母の担当を私だけで決めない。', '私が一人で全部の掃除を引き受けない。', '私が掃除に使える時間は30分まで。訂正、20分まで。')


def _options(prepared):
    return options(prepared, [(a, b.replace('家族', '母'), c) for a, b, c in STEPS])


def test_reason_and_preference_then_three_choices(choice_sql_source, sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    answer = 'お互いの予定と公平さ。訂正、「公平さ」ではなく「負担の偏り」です。'
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_RECORD, record_target=_ASK,
        scene='together', theme_name=_THEME, theme_body=_DRAFT,
        answers_by_lane=[('records', _PAST), ('theme', answer)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        event, criterion = view['meta']['overview']['primary_structures']
        assert event['description'] == '場所と必要な時間を確認したあと、掃除を断りました。自分の仕事が終わっていなかったからです。'
        assert criterion['description'] == '家事を分担するときに気を配りたいのは「お互いの予定と負担の偏り」です。'
        assert all(s['description'] in view['content_text'] for s in (event, criterion))
        assert event['scope'] == 'in_this_record' and criterion['scope'] == 'self_report'
        edge, = view['meta']['edges']
        ref, = criterion['node_refs']
        nodes = {n['node_ref']: n['title'] for n in view['meta']['nodes']}
        assert 'お互いの予定と負担の偏り' in nodes[ref] and '公平さ' not in view['content_text']
        assert edge['explanation'] == event['description'] and '仕事が終わっていなかった' in nodes[edge['from_ref']]
        for node, expected in ((edge['from_ref'], (_ASK, _PAST)), (ref, (_QUESTION, answer))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == expected
            assert item['deep_insight'] == {'question_text': expected[0], 'answer_text': expected[1]}

    sql_script(db, '20261201051517_analysis_if_history_offsets.sql')
    _, rpc = sql_source
    monkeypatch.setattr(store, '_rpc', rpc)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def proposals(prepared):
        packet = json.loads(prepared.messages()[1]['content'])
        assert packet['reflection_answers'] == [{'anchors': [edge['to_ref']], 'text': _PAST}]
        assert '負担の偏り' not in prepared.messages_json
        wrong = _options(prepared)
        wrong['scenarios'][0]['nodes'][1]['text'] = '自分の仕事が終わっていないので、掃除を断ります。'
        rejected = if_route.admit_if_model_response(prepared, response(prepared, wrong))
        assert rejected.status is EngineStatus.QUESTION_PENDING and not rejected.artifact
        return response(prepared, _options(prepared))

    body = dict(request_body({'projection': saved['meta']}, count=3, key='clean'),
                branch_point_id=edge['to_ref'], branch_intent_text=_PLAN, constraint_texts=list(_LIMITS),
                constraints_confirmed=True)
    created = asyncio.run(service.create_scenario_set(OWNER, body, model_source=proposals))
    assert created['status'] == 'GENERATED'
    reread = asyncio.run(service.get_artifact(OWNER, 'scenario_set', created['id']))
    assert reread['content_text'] == created['content_text'] and '30分' not in reread['content_text']
    assert '私が掃除に使える時間は20分まで。' in reread['content_text']
    prompts = set()
    for i, option in enumerate(reread['projection']['scenarios']):
        step = option['nodes'][1]['visible_label']
        assert all(k in step for k in ('母', '週末の掃除', '20分以内'))
        assert step in reread['content_text'] and step.count('？') == 1 and '仕事が終わって' not in step
        shown = [*_LIMITS[:2], '私が掃除に使える時間は20分まで。']
        assert option['edges'][0]['visible_condition_labels'] == option['required_conditions'] == shown
        assert created['projection'] == reread['projection']
        prompts.add(step.split('。')[-1])
        selected = asyncio.run(service.save_intent(OWNER, {
            'source_scenario_set_ref': created['scenario_set_ref'], 'selected_scenario_ref': option['scenario_ref'],
            'user_note': '考えてみます。', 'idempotency_key': f'clean-choice-{i}'}))
        check = asyncio.run(service.get_artifact(OWNER, 'saved_intent', selected['id']))
        assert check['projection'] == selected['projection']
    assert len(prompts) == 3


@pytest.mark.parametrize('draft', [_DRAFT, '家事の分担を決めるとき、何を一番重視しますか？'])
def test_future_sharing_is_a_preference_not_an_agreement(draft):
    result, calls = theme_run(_THEME, draft, choose_theme=select_theme_angle('together', 'priority'))
    assert result.candidate.text == _QUESTION and calls[-1][1]['answer_kind'] == 'priority'
    old = insight.Question.model_construct(theme=_THEME, lane='theme', question_text=_PRIOR)
    assert old.display_question_text(_PRIOR) == _QUESTION
    for q in (_QUESTION, _PRIOR):
        for answer, expected in (
            ('お互いの都合を大切にしたいです。', 'お互いの都合'),
            ('一人に負担が偏らないことと公平さ。訂正、「公平さ」ではなく「お互いの予定」です。', '一人に負担が偏らないこととお互いの予定'),
            ('相手の希望。訂正、「相手の希望」ではなく「お互いの希望」です。', 'お互いの希望'),
        ):
            assert short._theme(_THEME, q, answer)[2] == expected
        for invalid in ('私は掃除をしました。', '予定は決まっています。', '母は公平さを重視します。', '公平さと公平さ。',
                        '公平さ。訂正、「予定」ではなく「お互いの予定」です。'):
            assert not short._theme(_THEME, q, invalid)


def test_how_long_a_chore_takes_differs_from_when_it_is_due():
    theme = '日々の過ごし方'
    lead = '家の用事がいくつかたまったとき、'
    duration = lead + '取りかかる順番を決める前に、それぞれの用事にかかる時間について何を確かめますか？'
    deadline = lead + '順番を決める前に、それぞれの用事の期限について何を確かめますか？'
    assert short._theme(theme, duration, '作業にかかる時間を調べます。')[2] == '作業にかかる時間'
    assert not short._theme(theme, duration, '締め切りです。')
    assert short._theme(theme, deadline, '今日中に済ませる必要があるかを確認します。')[2] == '今日中に済ませる必要があるか'
    assert not short._theme(theme, deadline, '所要時間です。')
    for body in ('どの用事を先に済ませるかは、何を目安に選びますか？', '最初に済ませる用事を選ぶ決め手は何ですか？'):
        assert short._theme(theme, lead + body, '所要時間と締め切りです。')[2] == '所要時間と締め切り'


@pytest.mark.parametrize('separator', ['。', '\n', '。\r\n　'])
@pytest.mark.parametrize('peer,task,check', [('家族', '掃除', '掃除の範囲と所要時間'), ('姉', '洗濯', '洗濯物の量'),
                                             ('同居人', '食器洗い', '食器の量と必要な時間'), ('母', '掃除', '掃除する場所と必要な時間')])
def test_household_reply_preserves_who_asked_and_exact_evidence(separator, peer, task, check):
    text = f'{peer}から{task}を頼まれた{separator}{check}を確認してから断った。'
    result, _ = run(material(source(text)), ask(quote='断った'), 'そうしたのはなぜですか？')
    q = result.candidate
    shown = check.removeprefix('掃除する').removeprefix('掃除の')
    assert q.text == f'{peer}から{task}を頼まれ、{shown}を確認したあと、断ったのはなぜですか？'
    start, end = q.receipt['start'], q.receipt['end']
    assert text[start:end] == check + 'を確認してから断った'
    assert short._decision(text, q.text, start, end) == (peer, task, '断った')
    assert short._record_reasons(q.text, _PAST) == ('自分の仕事が終わっていなかった',)
    assert not short._record_reasons(q.text, '母の仕事が終わっていませんでした。')
    assert not short._decision(text, q.text.replace(peer, '上司'), start, end)


@pytest.mark.parametrize('reply', ['母が断った', '断る予定だった', '断ったと聞いた', '断っていない', '断った。訂正、引き受けた'])
def test_uncertain_and_non_personal_replies_do_not_become_a_decision(reply):
    result, _ = run(material(source(_RECORD.replace('断った', reply))), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert not result.candidate or result.candidate.text != _ASK


@pytest.mark.parametrize('action', ['母の担当を私だけで決めます。', '母に台所の掃除を割り当てます。', '私が週末の掃除を全部引き受けます。',
                                    '母がすべて引き受けます。', '私は30分かけて掃除します。', '作業を一覧にして、私は一時間掃除します。'])
def test_third_condition_cannot_drop_the_first_two_or_hide_an_overrun(action):
    prepared = if_route.prepare_if_model_request(scenario(_PLAN, _LIMITS))
    data = _options(prepared)
    data['scenarios'][1]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


@pytest.mark.parametrize('bound', ['私が掃除に使える時間は二十分まで。', '自分が掃除に使える時間は２０分以内です。',
                                   '私が掃除に使える時間は40分まで。訂正：私が掃除に使える時間は20分以内。'])
def test_time_is_mine_and_a_clock_is_not_a_duration(bound):
    limits = (bound, *_LIMITS[:2])
    prepared = if_route.prepare_if_model_request(scenario(_PLAN, limits))
    data = _options(prepared)
    for row in data['scenarios']:
        row['required_conditions'].reverse()
    data['scenarios'][0]['nodes'][1]['text'] = '14時30分に作業を一覧にします。'
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    stored = out.artifact.to_storage()
    for row in stored['safe_projection']['scenarios']:
        assert '20分以内' in row['nodes'][1]['visible_label']
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def test_previously_saved_conditions_keep_their_original_wording(monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(if_route, 'household_share', lambda *_: None)
        prepared = if_route.prepare_if_model_request(scenario(_PLAN, _LIMITS))
        data = _options(prepared)
        previous = if_route.admit_if_model_response(prepared, response(prepared, data)).artifact.to_storage()
    assert '訂正、20分' in previous['content_text']
    assert if_route.from_storage(previous, authenticated_owner_scope=OWNER).to_storage() == previous


def test_follow_only_the_reason_for_the_exact_household_reply():
    action = {'explanation': _RECORD, 'title': '場所と必要な時間を確認したあと、掃除を断った'}
    reason = {'explanation': _PAST, 'title': '自分の仕事が終わっていなかった'}
    label = '返事の決め手'
    assert short.matches_reply_reason(action, reason, label)
    assert not short.matches_reply_reason(action, reason, '判断の決め手')
    assert not short.matches_reply_reason(action, dict(reason, explanation='母の仕事が終わっていませんでした。'), label)
    assert not short.matches_reply_reason(dict(action, explanation=_RECORD.replace('断った', '引き受けた')), reason, label)
    assert not short.matches_reply_reason(dict(action, title='掃除を断った'), reason, label)


def test_comparing_chores_uses_actions_while_replaying_old_packets(monkeypatch):
    req = scenario(_PLAN, _LIMITS)
    current = if_route.prepare_if_model_request(req)
    advice = if_route._IF_CHORE_CHOICES
    assert current.messages()[0]['content'].endswith(advice)
    assert all(term in advice for term in ('作業を一覧', '担当したいか聞き', 'できる範囲'))
    with monkeypatch.context() as old:
        old.setattr(if_route, '_IF_CHORE_CHOICES', '')
        previous = if_route.prepare_if_model_request(req)
        previous_reply = response(previous, _options(previous))
    assert current.request_ref != previous.request_ref
    assert current.messages()[1] == previous.messages()[1]
    assert if_route.prepare_if_model_request(req, response=previous_reply) == previous
    outcome = if_route.admit_if_model_response(previous, previous_reply)
    assert outcome.status is EngineStatus.GENERATED
    saved = outcome.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for prepared in (previous, current):
        same_steps = _options(prepared)
        for row in same_steps['scenarios']:
            row['nodes'][1]['text'] = '母の担当を私だけで決めず、私が一人で全部の掃除を引き受けない。'
        result = if_route.admit_if_model_response(prepared, response(prepared, same_steps))
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


@pytest.mark.parametrize('intent,limits', [
    (_PLAN, _LIMITS[:2]), (_PLAN, _LIMITS[1:]), (_PLAN, _LIMITS[:2] + ('20分以内に話し合う。',)),
    ('同居人と週末の掃除を分担したい。', _LIMITS), ('母と週末の洗濯を分担したい。', _LIMITS),
])
def test_chore_advice_only_for_matched_household_and_duration(intent, limits):
    prepared = if_route.prepare_if_model_request(scenario(intent, limits))
    assert if_route._IF_CHORE_CHOICES not in prepared.messages()[0]['content']


@pytest.mark.parametrize('action', [
    '自分が週末に掃除に割けるのは20分だけであることを伝え、それ以外の時間は母に任せる。',
    '自分ができる範囲を伝え、残りは母に任せます。',
    '母にできる範囲を伝え、残りの作業は母に全部やってもらいます。',
    '母の担当を私だけで決めず、私が一人で全部の掃除を引き受けない。',
])
def test_a_time_limit_is_not_permission_to_assign_the_rest_to_someone_else(action):
    prepared = if_route.prepare_if_model_request(scenario(_PLAN, _LIMITS))
    candidate = _options(prepared)
    candidate['scenarios'][-1]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, candidate))
    assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact


@pytest.mark.parametrize('bound', [
    '私が掃除に使える時間は30分じゃなくて、20分まで。',
    '私が掃除に使える時間は三十分ではなく二十分まで。',
    '私が掃除に使える時間は３０分以内ではなく、２０分までです。',
])
def test_corrected_duration_agrees_in_text_and_diagram_without_rewriting_the_record(bound):
    limits = (*_LIMITS[:2], bound)
    prepared = if_route.prepare_if_model_request(scenario(_PLAN, limits))
    out = if_route.admit_if_model_response(prepared, response(prepared, _options(prepared)))
    artifact = out.artifact
    stored = artifact.to_storage()
    content = stored['content_text']
    shown = [*limits[:2], '私が掃除に使える時間は20分まで。']
    assert shown[2] in content and bound not in content
    view = artifact.safe_projection(authenticated_owner_scope=OWNER)
    service._display_shared_conditions(view, content.replace(shown[2], bound))
    assert view == stored['safe_projection']
    service._display_shared_conditions(view, content)
    for row in view['scenarios']:
        assert row['edges'][0]['visible_condition_labels'] == row['required_conditions'] == shown
        assert '20分以内' in row['nodes'][1]['visible_label']
    assert stored['safe_projection']['scenarios'][0]['required_conditions'] == list(limits)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('field', [
    '母が掃除に使える時間は30分ではなく20分まで。',
    '私が掃除に使える時間は30分ではなく母が掃除に使える時間は20分まで。',
    '私が掃除に使える時間は30分ではなく20分かもしれない。',
    '私が掃除に使える時間は30分ではなく20分まで。やっぱり違う。',
    '私が洗濯に使える時間は30分ではなく20分まで。',
])
def test_do_not_infer_a_revised_limit_for_a_different_person_or_task(field):
    assert not if_route.household_share([*_LIMITS[:2], field], _PLAN)
