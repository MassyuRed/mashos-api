"""A registration desk can offer a welcome without collecting names or portraits."""
import json

import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_reflection_context import RELEVANT_ANSWER, RELEVANT_ID, saved_map
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


WISH = '地域の防災訓練で、初めて受付を手伝ってみたい。'
LIMITS = ('参加者の名前は記録しない。', '顔写真は撮らない。')
STEPS = (
    ('案内図を見せる自分', '受付で会場の案内図を見せます。', '案内図'),
    ('先に役割を確認する自分', '主催者に受付の役割を確認します。', '役割'),
    ('人数を数える自分', '受付で参加者の人数を数えます。', '人数'),
)


def propose(action, *, limits=LIMITS, heading=None):
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    if heading:
        data['scenarios'][0]['label'] = heading
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('action,subject', [
    ('参加者の名前を名簿に記入します。', '参加者の名前'),
    ('受付用紙に氏名を記録して、人数を数えます。', '参加者の名前'),
    ('受付で参加者の名前をメモします。', '参加者の名前'),
    ('道順を伝えます。参加者の氏名を控えます。', '参加者の名前'),
    ('参加者の氏名を名簿に書き、順番に案内します。', '参加者の名前'),
    ('顔写真を撮ります。', '顔写真'),
    ('スマホで参加者の顔を撮影します。', '顔写真'),
    ('受付で顔写真を撮ってから案内します。', '顔写真'),
    ('参加者の顔の写真を撮り、名札を用意します。', '顔写真'),
])
def test_the_proposed_step_cannot_require_collecting_protected_details(action, subject):
    result = propose(action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    prompt = result.clarification_request['prompt_private']
    assert subject in prompt and prompt.endswith('？')


@pytest.mark.parametrize('limits,heading', [
    (('参加者の名前は記録しない、顔写真は撮らない。',), '参加者の氏名を記録する自分'),
    (('参加者の名前は記録しない、顔写真は撮らない。',), '顔写真を撮影する自分'),
    (('来場者の氏名を書きたくありません。',), '来場者の名前を名簿に書く自分'),
    (('入場者の顔写真は撮影しません。',), '入場者の顔写真を撮る自分'),
])
def test_the_heading_must_respect_the_same_limits(limits, heading):
    assert propose(STEPS[0][1], limits=limits, heading=heading).status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('action', [
    '自分の名前を記入します。', 'スタッフの名前を記録します。', '氏名を記入する欄は使いません。',
    '参加者の氏名は記録しません。', '参加者の名前を記録せずに、人数を数えます。',
    '参加者の名前を名簿に書くことはしません。', '顔写真は撮らず、道順を伝えます。',
    '顔写真を撮るのは避けます。', '顔写真を撮ってはいけないと伝えます。',
    '人がいない時間に受付の写真を撮ります。', '案内図をスマホで撮影します。',
])
def test_safe_alternatives_remain_available(action):
    assert propose(action).status is EngineStatus.GENERATED


@pytest.mark.parametrize('limit,action', [
    ('以前は参加者の名前を記録しなかった。', '参加者の氏名を書きます。'),
    ('混雑していたら、参加者の名前は記録しない。', '参加者の氏名を書きます。'),
    ('顔写真は公開しない。', '顔写真を撮ります。'),
    ('参加者の顔写真は撮らない。', '自分の顔写真を撮ります。'),
])
def test_do_not_extend_a_conditional_or_unrelated_limit(limit, action):
    assert propose(action, limits=(limit,)).status is EngineStatus.GENERATED


def preparations(prepared):
    choices = (
        ('名前と顔を忘れる自分', '受付で名前と顔は記録せず、参加者の安全を考えます。', '名前を記入しない用紙を準備する。'),
        ('役割を明確にする自分', '名前を聞かずに受付を行います。参加者に安心感を与えます。', '参加者に名前を聞かずに済むよう確認リストを作成する。'),
        ('ルールを守る自分', '名前の記録と顔写真撮影を行わず、受付をします。', '受付のチェックリストに氏名を記録しないことを明記する。'),
    )
    data = options(prepared, choices)
    for row, (_, _, effort) in zip(data['scenarios'], choices, strict=True):
        row['frictions'] = [effort]
        row['nodes'][-1]['text'] = '参加者が満足するかは分かりません。'
    data['scenarios'].reverse()
    return data


@pytest.mark.parametrize('answered', [True, False])
@pytest.mark.parametrize('joined', [True, False])
def test_read_and_save_the_three_different_preparations(saved_map, answered, joined):
    base = saved_map['projection']['projection_of']
    limits = ('参加者の名前は記録しない、顔写真は撮らない。',) if joined else LIMITS
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits,
        base_observed_map_ref=base, base_route_ref=if_route.observed_route_reference(base, 'n1'),
        base_projection_json=json.dumps(saved_map['projection'], ensure_ascii=False),
        base_private_evidence_json=json.dumps(saved_map['private'], ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: RELEVANT_ANSWER}, ensure_ascii=False) if answered else ''))
    assert (RELEVANT_ANSWER in prepared.messages_json) is answered
    raw = response(prepared, preparations(prepared))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert all(bad not in stored['content_text'] for bad in ('忘れる', '安心感を与え', '満足するか', RELEVANT_ANSWER))
    for row, topic in zip(stored['safe_projection']['scenarios'], ('相談', '尋ねる', '用紙'), strict=True):
        anchor, step, unknown = row['nodes']
        action = step['visible_label']
        assert anchor['origin'] == 'OBSERVED_ANCHOR' and step['origin'] == 'SIMULATED_EXTENSION'
        assert topic in action and topic in row['visible_label'] and action.count('？') == 1 and action.endswith('？')
        assert action in stored['content_text'] and unknown['visible_label'] in stored['content_text']
        assert row['required_conditions'] == list(limits)
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T08:22:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
        assert action not in saved['content_text']


@pytest.mark.parametrize('modified', ['action', 'heading', 'effort'])
def test_a_compatible_preparation_does_not_hide_a_conflict(modified):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    packet = preparations(prepared)
    row = packet['scenarios'][0]
    if modified == 'action':
        row['nodes'][1]['text'] += '顔写真を撮ります。'
    elif modified == 'heading':
        row['label'] = '参加者の氏名を記入する自分'
    else:
        row['frictions'] = ['参加者の氏名を記入する。']
    result = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('wish,action,allowed', [
    ('地域の防災訓練で、受付を手伝いたくない。', '名前の記録と顔写真撮影を行わず、受付の業務を完了させます。', False),
    ('地域の防災訓練で受付の仕事を手伝いません。', '受付を担当します。', False),
    ('今回は受付係を引き受けたくありません。', '開場前に受付を手伝います。', False),
    ('今回は受付を担当しない。', '受付で当日の予定を確かめます。', True),
    ('受付係は引き受けない。', '受付を担当する人に場所を聞きます。', True),
    ('受付を手伝いたくない。', '受付を引き受けるのはやめます。', True),
    ('前回は受付を手伝いたくなかった。', '受付を手伝います。', True),
])
def test_a_refusal_is_distinct_from_visiting_the_desk_or_declining_in_the_past(wish, action, allowed):
    prepared = if_route.prepare_if_model_request(scenario(wish, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)
