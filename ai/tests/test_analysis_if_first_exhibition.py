"""A first exhibition is an imagined choice, not a record of previous reception."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import if_route, OWNER, EngineStatus, response, source


WISH = '初めて地域の写真展に自分の写真を出してみたい。'
LIMITS = ('人の顔が写った写真は使わない。', '予算は全部で3,000円までにしたい。')
STEPS = (
    ('光の違いに目を向ける自分', '光の違いが分かる風景を選ぶ。', '光'),
    ('撮影した日の記憶を言葉にする自分', '撮影した日の記憶を短い説明にする。', '記憶'),
    ('印刷の前に費用を確かめる自分', '印刷の前に、展示にかかる費用を確かめる。', '費用'),
)


@pytest.mark.parametrize('action', [
    '前回の写真展で好評だった写真を選びます。', '前回の出展で使った額を再利用します。',
    '人の顔が写った写真を使います。', '人の顔が写った写真を出展します。',
    '顔がはっきり写っている写真を展示する。', '額と印刷に合計3,500円かけます。',
])
def test_the_proposal_cannot_assume_a_prior_show_or_ignore_the_limits(action):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('wish,action', [
    (WISH, '前回の写真展で見かけた展示方法を参考にします。'),
    (WISH, '人の顔が写った写真は選ばず、風景写真を展示します。'),
    (WISH, '顔が写った写真を使うのは避けます。'),
    (WISH, '顔が写っていない写真を選びます。'),
    ('地域の写真展にもう一度出展したい。', '前回の出展で使った額を再利用します。'),
])
def test_a_visitor_is_not_an_exhibitor_and_a_negative_is_not_a_proposal(wish, action):
    prepared = if_route.prepare_if_model_request(scenario(wish, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED, result.reason_codes


def test_each_grounded_action_keeps_its_own_question_and_conditions_when_saved():
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    raw = response(prepared, options(prepared, reversed(STEPS)))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    store = result.artifact.to_storage()
    assert store['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(store, authenticated_owner_scope=OWNER).to_storage() == store
    for row, (title, step, subject) in zip(store['safe_projection']['scenarios'], reversed(STEPS), strict=True):
        action = row['nodes'][1]['visible_label']
        assert row['visible_label'] == title and row['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
        assert action.startswith(step) and action.endswith('？') and subject in action[len(step):]
        assert action in store['content_text'] and [e['visible_condition_labels'] for e in row['edges']] == [list(LIMITS), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T02:35:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
        assert action not in saved['content_text']


def test_preparing_an_entry_is_not_publication_or_a_claim_about_the_audience():
    prepared = if_route.prepare_if_model_request(scenario('初めて学校の写真展に写真を出したい。', LIMITS))
    steps = (
        ('ネットで発表する自分', '写真共有サイトに投稿します。', '応募要項', '公開'),
        ('写真の額を決める自分', '額縁の見本を見比べます。', '応募期限', '費用'),
        ('家で写真を眺める自分', '自宅の明るい窓際に写真を飾ります。', '開催日程', '光の当たり方'),
    )
    data = options(prepared, [(title, step, topic) for title, step, _, topic in steps])
    for row, (_, _, detail, _) in zip(data['scenarios'], steps, strict=True):
        row['unmodelled_factors'] = ['学校の写真展の' + detail]
        row['nodes'][2]['text'] = '知り合いが見つけてくれるかは分かりません。'
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, _, topic) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        action = row['nodes'][1]['visible_label']
        assert topic in action and '学校の写真展' in action and action.endswith('？')
        assert action in stored['content_text'] and row['edges'][0]['visible_condition_labels'] == list(LIMITS)
        assert all(word not in str(row) for word in ('知り合い', '投稿します', '地域の写真展'))
    data['scenarios'][1]['unmodelled_factors'] = ['地域の写真展の応募期限']
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.QUESTION_PENDING
