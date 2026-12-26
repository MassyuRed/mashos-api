"""A contact method can be acceptable for just one of two recipients."""
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source

WISH = '市民農園の収穫日が変わったことを父と兄に知らせたい。'
FATHER = '父には電話をかけたくない。'
BROTHER = '兄にはメールを送らない。'
PERSONAL = '父と兄に、会ったときに直接伝えます。'
ALLOWED = '父にはメッセージを送り、兄には電話をかけます。'


def propose(action, limits=(FATHER, BROTHER), count=3, own=False, personal=PERSONAL, wish=WISH):
    req = scenario(wish, limits, scenario_choices=(source('mine', personal),) if own else ())
    prepared = if_route.prepare_if_model_request(replace(req, requested_candidate_count=count))
    data = packet(prepared)
    steps = (
        ('会うときに話す自分', '次に父と兄に会う日を確かめてから、直接話します。', 'いつ会えるかは分かりません。'),
        ('都合を聞く自分', '父と兄にそれぞれ、連絡の取りやすい時間を尋ねます。', '都合のいい時間は分かりません。'),
        ('伝え方を選ぶ自分', action, 'いつ返事が来るかは分かりません。'),
    )
    for row, (title, step, unknown) in zip(data['scenarios'], steps[-count:], strict=True):
        row.update(label=title, frictions=['伝えたいことを整理すること'], unmodelled_factors=['収穫日の天気'])
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = unknown
    if own:
        data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=personal, source_refs=[len(limits) + 2])
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('count,own,limits', [
    (1, False, (FATHER, BROTHER)), (2, True, (BROTHER + FATHER,)),
    (3, False, (FATHER.rstrip('。') + '、' + BROTHER,)), (3, True, (FATHER, BROTHER)),
])
@pytest.mark.parametrize('step,ask', [
    ('父に電話をかけます。', '父には、電話以外のどんな方法で連絡したいですか？'),
    ('兄にメールを送ります。', '兄には、メール以外のどんな方法で連絡したいですか？'),
    ('父には電話で収穫日を伝えます。', '父には、電話以外のどんな方法で連絡したいですか？'),
    ('父に手紙を書き、兄にはメールで知らせます。', '兄には、メール以外のどんな方法で連絡したいですか？'),
    (ALLOWED, None),
])
def test_one_contact_limit_does_not_replace_another(step, ask, count, own, limits):
    result = propose(step, limits, count, own)
    if ask:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert result.clarification_request['prompt_private'] == ask
    else:
        assert result.status is EngineStatus.GENERATED


@pytest.mark.parametrize('step', [
    '祖父には電話をかけます。', '父に電話番号を知らせます。', '兄にメールを送るのはやめます。',
    '母が、父に電話をかけます。', '父からの電話を待ちます。', '兄にはメールを送らずに直接話します。',
    '「父に電話をかけます」と書いたメモを読み直します。', '父にはメールで、兄には電話で伝えます。',
])
def test_another_sender_recipient_incoming_call_and_negated_or_quoted_actions_are_preserved(step):
    assert propose(step).status is EngineStatus.GENERATED


@pytest.mark.parametrize('limit,step,allowed', [
    ('父にはLINEを使わない。', '父には LINE で日程を伝えます。', False),
    ('父には LINE を使わない。', '父にはLINE のメッセージで日程を知らせます。', False),
    ('父にはLINEを使わない。', 'LINE のテキストメッセージで父に日程を伝えます。', False),
    ('父にはLINEを使わない。', '父に LINE のメッセージを送ります。', False),
    ('父にはLINEを使わない。', '兄には LINE で日程を伝えます。', True),
    ('父にはLINEを使わない。', '父には LINE を送らない。', True),
    ('父にはLINEを使わない。', '「父には LINE で伝えます」と書いたメモを読みます。', True),
    ('父にはLINEを使わない。', '父から LINE のメッセージを受け取ります。', True),
    ('父にはLINEを使わない。', '父に LINE の通知設定を尋ねます。', True),
    ('父にはLINEを使わない。訂正、父には LINE を使ってもいい。', '父にLINEで知らせます。', True),
    ('父にはLINEを使わない。訂正、兄には LINE を使ってもいい。', '父にLINEで知らせます。', False),
    ('父親には電話をしません。', '父に電話します。', False),
    ('兄へはメールで連絡したくありません。', 'メールで兄に収穫日を知らせます。', False),
    ('兄にはメールを送らない。', '兄と父にメールを送ります。', False),
    ('父には電話をかけない。', '父に電話をかけ、兄には手紙を書きます。', False),
    ('兄にはメールを送りたくない。', '兄にメールを送り、父には手紙を書きます。', False),
    ('前回は、父に電話をかけないと決めていた。', '父に電話します。', True),
    ('兄が父には電話をかけない。', '父に電話します。', True),
    (FATHER + '訂正、父には電話をかけてもいい。', '父に電話します。', True),
    (FATHER + '訂正、兄には電話をかけてもいい。', '父に電話します。', False),
])
def test_named_method_changes_only_for_the_same_person(limit, step, allowed):
    result = propose(step, (limit,))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_an_intent_can_supply_a_limit_but_a_personal_alternative_cannot():
    assert propose('父に電話します。', (BROTHER,), wish=WISH + FATHER).status is EngineStatus.QUESTION_PENDING
    assert propose('父に電話します。', (BROTHER,), own=True, personal=FATHER).status is EngineStatus.GENERATED


def test_personal_choice_and_simulated_actions_stay_distinct_after_saving_interest():
    prepared = if_route.prepare_if_model_request(scenario(WISH, (FATHER, BROTHER)))
    assert '誰にどの方法で伝えるか' in prepared.messages()[0]['content']
    result = propose(ALLOWED, own=True)
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert len(rows) == 3
    assert rows[0]['visible_label'] == PERSONAL
    assert rows[-1]['nodes'][1]['visible_label'] == ALLOWED
    for index, row in enumerate(rows):
        choice = 'SIMULATED_EXTENSION' if index else 'USER_CHOICE'
        assert [node['origin'] for node in row['nodes']] == ['OBSERVED_ANCHOR', choice, 'UNKNOWN']
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [FATHER, BROTHER]
    assert all(part in stored['content_text'] for part in (FATHER, BROTHER, PERSONAL, ALLOWED))
    ref = rows[-1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-21T11:09:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
