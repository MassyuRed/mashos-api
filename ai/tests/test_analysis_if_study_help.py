"""The child keeps the opportunity to find an answer when someone helps."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus
from test_analysis_if_routes import if_route, OWNER, _everyday_options, _leave_choice_request, commitment, response, source


WISH = '子どもが自分で考えられるように、宿題を手伝いたい。'
LIMIT = '子どもに答えを教えたくない。'


@pytest.mark.parametrize('action', [
    '子どもに答えを教えます。',
    '最初に答えだけを伝えてから、解き方を一緒に考えます。',
    'まず私が正解を言います。',
    '答えは私が先に教えます。',
    '正しい答えをノートに書いて見せます。',
    '宿題の答えをそのまま見せます。',
    '子どもと取り組んで、最後に解答を渡します。',
    '私が代わりに問題を解きます。',
    '答えを言わずに、同じ問題を解いて見せる。',
    'まずこの問題を解いてみせます。',
    '子どもの代わりに宿題を解き、やり方を伝えます。',
    '宿題を全部やってあげます。',
    '一緒に問題を読みます。最後は私が答えを出します。',
    '先に答えを教える自分',
])
def test_no_solution_or_takeover_in_the_action_or_its_heading(action):
    result = evaluate(WISH, LIMIT, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    question = result.clarification_request['prompt_private']
    assert '子ども' in question and '答え' in question and question.endswith('？')


@pytest.mark.parametrize('action', [
    '答えは教えません。',
    '答えを教えずに、考え方を尋ねます。',
    '子どもに答えを教えるのはやめます。',
    '答えを教えてはいけないと考えます。',
    '答えを言わずに見守ります。',
    '私が問題を解かずに、隣で待ちます。',
    '私が代わりに問題を解いてしまわないよう気をつけます。',
    'どこまで考えたかを子どもに聞きます。',
    '子どもが答えを出すまでそばにいます。',
    '子どもが自分で問題を解けるように、問題文を読みます。',
    '子どもに答えを確かめる方法を教えます。',
    'ヒントを一つだけ渡します。',
    '似た問題を解いて見せます。',
    '子どもと一緒に問題を解きます。',
    '私が自分の宿題を全部やります。',
])
def test_independent_work_and_limited_help_are_not_excluded(action):
    assert evaluate(WISH, LIMIT, action).status is EngineStatus.GENERATED


@pytest.mark.parametrize('limit', [
    '子供には正解を言いたくありません。',
    '私は子どもに解答を見せたくないです。',
    'こどもに答えは教えません。',
    '答えを教えたくない。',
])
def test_clear_negative_wish_may_be_written_differently(limit):
    result = evaluate(WISH, limit, '子どもに答えを教えます。')
    assert result.status is EngineStatus.QUESTION_PENDING


STEPS = (
    ('考える時間をとる自分', '子どもが考えている間はそばで見守ります。', '見守る'),
    ('自分の考えを聞く自分', 'どこまで考えたかを聞きます。', 'どこまで'),
    ('一緒に進める自分', '問題文を一緒に読みます。', '問題文'),
)


@pytest.mark.parametrize('learner', ['子ども', '妹', '生徒'])
def test_three_study_routes_preserve_the_question_and_source_on_reread(learner):
    def adapt(text):
        return text.replace('子ども', learner)
    prepared, value = _everyday_options(adapt(WISH), adapt(LIMIT), [
        (label, adapt(step), '子どもが満足する') for label, step, _ in STEPS])
    for row in value['scenarios']:
        row['edges'][0]['condition_refs'] = []
        row['unmodelled_factors'] = ['理解度が低い']
    value['scenarios'].reverse()
    raw = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert len({row['nodes'][1]['visible_label'].split('。')[-1] for row in rows}) == 3
    assert all(word not in str(rows) + stored['content_text'] for word in ('満足', '理解度'))
    for row, (_, _, focus) in zip(rows, reversed(STEPS), strict=True):
        step, unknown = row['nodes'][1]['visible_label'], row['nodes'][2]['visible_label']
        assert learner in step and focus in row['visible_label']
        assert step.count('？') == 1 and step.endswith('？')
        assert step in stored['content_text'] and unknown in stored['content_text']
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [adapt(LIMIT)]
        assert row['edges'][1]['visible_condition_labels'] == []
        assert row['frictions'] and row['unmodelled_factors']
    ref = rows[1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-15T15:20:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('extra', [
    dict(requested_candidate_count=1), dict(requested_candidate_count=2),
    dict(scenario_choices=(source('choice', '必要なものを一緒に用意します。'),)),
    dict(branch_intent=source('intent', '妹の宿題を手伝いたい。')),
    dict(branch_intent=source('intent', '子どもの宿題を手伝いたくない。')),
    dict(constraints=(source('constraint', LIMIT), source('other', 'そばで待ちたくない。'))),
    dict(constraints=(source('other', '聞かれるまでは答えを教えたくない。'),)),
])
def test_does_not_apply_to_another_person_or_override_a_personal_choice(extra):
    prepared = if_route.prepare_if_model_request(replace(_leave_choice_request(WISH, LIMIT), **extra))
    assert if_route._IF_STUDY_HELP not in prepared.messages()[0]['content']


@pytest.mark.parametrize('action', [
    '子どもが考えている間は見守りません。',
    '子どもが考えている間は見守らずに横で解き方を教えます。',
    '生徒にどこまで考えたかを聞きます。',
    'どこまで考えたかを聞き、問題文を一緒に読みます。',
    '問題文を読みません。',
    '問題文を読んだのは弟です。',
])
def test_no_substitution_of_an_action_not_offered(action):
    from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import proposal_in_context
    assert proposal_in_context(LIMIT, WISH, action, '') is None


def test_previous_prompt_can_be_resumed_and_same_problem_demo_does_not_hide_the_answer():
    current, data = _everyday_options(WISH, LIMIT, [(label, step, '時間がある') for label, step, _ in STEPS])
    messages = current.messages()
    assert messages[0]['content'].endswith(if_route._IF_STUDY_HELP)
    messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_STUDY_HELP)
    key = commitment([if_route.if_request_binding(current.request), json.loads(current.base_seed_json), messages])[7:]
    old = replace(current, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    data['scenarios'][0]['nodes'][1]['text'] = '答えを言わずに、同じ問題を解いて見せる。'
    raw = response(old, data)
    replay = if_route.prepare_if_model_request(old.request, response=raw)
    assert replay.messages() == messages
    result = if_route.admit_if_model_response(replay, raw)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('action', [
    '子どもが自分で考えている間は隣で待ちます。',
    '弟と問題文を一緒に読みます。',
    '問題文を一緒に読みます。子どもは納得します。',
])
def test_duplicate_help_or_another_person_requires_a_different_suggestion(action):
    prepared, value = _everyday_options(WISH, LIMIT, [
        (label, step, '時間がある') for label, step, _ in STEPS])
    value['scenarios'][2]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_situated_study_options_do_not_assume_the_learners_ability_or_adult_feelings():
    actions = (
        ('問いかけを待つ自分', '私は、答えを直接教えるのではなく、子どもがどこでつまずいているのかを一緒に確認する姿勢を選びます。'
                     'その上で、子どもが自分で考えられる時間を最大限に尊重します。', 'どこで手が止まったのか'),
        ('思考プロセスを共有する自分', '私は、問題文を一緒に読みながら「何を問われているか」を確かめる手伝いをします。'
                      'そして、子どもが考える間はそばで見守り、自分で試せる時間を確保します。', 'そばで見守ります'),
        ('考え方を振り返る自分', '私は、どこまで自分で考えたかを子どもに問いかけ、考えてきたことに目を向けるお手伝いをします。'
                   'その過程で、答えそのものではなく思考の軌跡を大切にします。', 'どう考えたのか'),
    )
    prepared, value = _everyday_options(WISH, LIMIT, [(label, step, '子どもが自力で解ける') for label, step, _ in actions])
    for row in value['scenarios']:
        row['frictions'] = ['私が誘惑に負けず、答えを言わない自制心を持つこと']
        row['unmodelled_factors'] = ['子どもの現在の理解度']
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert not any(x in stored['content_text'] for x in ('誘惑', '理解度', '自力で解ける', '思考プロセス', '思考の軌跡'))
    for row, (_, _, idea) in zip(stored['safe_projection']['scenarios'], actions, strict=True):
        assert idea in row['nodes'][1]['visible_label'] and idea in stored['content_text']
        assert row['nodes'][1]['visible_label'].endswith('？')
