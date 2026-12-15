"""An alternative day can be suggested without having been agreed."""
import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus
from test_analysis_if_routes import if_route, OWNER, _everyday_options, response, source


INTENT = '友人と会う日に仕事が入ったので、別の日に会えないか相談したい。'
LIMIT = '友人の都合を聞くまでは、次に会う日を決めたくない。'


@pytest.mark.parametrize('action', [
    '自分の都合だけで次に会う日を決めます。',
    '友人の都合を聞く前に、次に会う日を決めます。',
    '来週の土曜日に決めてから、友人に連絡します。',
    '日程を先に確定します。',
    '友人の返事を待たずに日程を決めます。',
    '友人と会う日を日曜日に決めます。',
    '同僚の都合を聞いてから日程を決めます。',
    '友人の都合を聞いていないまま日程を決めます。',
    '先に日程を決め、友人に都合を聞きます。',
])
def test_a_confirmed_date_requires_the_right_person_and_sequence(action):
    result = evaluate(INTENT, LIMIT, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    prompt = result.clarification_request['prompt_private']
    assert '友人の都合を聞いてから' in prompt and prompt.endswith('？')


@pytest.mark.parametrize('action', [
    '候補日を二つ挙げて友人の都合を聞きます。',
    '会う日を決めずに、友人の予定を尋ねます。',
    '友人の都合を聞いてから日程を決めます。',
    '友だちの予定を確認した上で、次に会う日を決めます。',
    '相手の都合を聞きます。その後で日程を決めます。',
    '友人の返事が来たら日曜日に決めます。',
    '日程を先に決めるのはやめます。',
    '会う日をまだ決めません。',
    '仕事の日程を決めてから、友人の予定を確認します。',
    '土曜日に会えそうか聞きます。',
    '候補の日程を決めます。',
    '一緒に会う日を決めます。',
])
def test_negation_provisional_dates_and_consultation_are_allowed(action):
    result = evaluate(INTENT, LIMIT, action)
    assert result.status is EngineStatus.GENERATED, result.reason_codes


@pytest.mark.parametrize('action', [
    '同僚の希望日を確認します。',
    '上司の返事を待って日程を確定します。',
    '友人がこちらの予定に合わせてくれます。',
])
def test_a_friend_cannot_be_replaced_or_assumed_to_accept(action):
    result = evaluate(INTENT, LIMIT, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


STEPS = (
    ('希望を先に聞く自分', '友人に都合のいい日を先に聞きます。', '連絡できる'),
    ('候補日を挙げる自分', '自分が空いている日をいくつか提案します。', '予定を確認できる'),
    ('予定を見比べる自分', 'お互いの予定を見比べて、会える日を相談します。', '予定が合う'),
)

QUOTED = (
    ('相手の優先度を優先する自分', '友人に「仕事が入ったので、あなたの都合の良い日はありますか？」と丁寧に尋ねます。'
     'その返答を待って、提案する日を選びます。', '友人がすぐに返事をくれる'),
    ('選択肢を広げる自分', '友人に「仕事が入ったので、来週はどの日曜日が空いていますか？」と具体的な候補を提示します。'
     'その中から友人が選べるようにします。', '友人が提示した候補の中で空いている'),
    ('相手の空いた隙間を探す自分', '友人の予定を確認するアプリを開いて、空いている時間帯を探します。'
     'その中で、二人とも都合の良い日を選びます。', '友人のスケジュールが正確に分かる'),
)


@pytest.mark.parametrize('steps', [STEPS, QUOTED])
@pytest.mark.parametrize('preserve_links', [True, False])
def test_text_graph_and_saved_choice_keep_the_same_unconfirmed_condition(steps, preserve_links):
    prepared, draft = _everyday_options(INTENT, LIMIT, steps)
    draft['scenarios'].reverse()
    for row in draft['scenarios']:
        links = row['edges'][0]['condition_refs']
        row['edges'][0]['condition_refs'] = []
        if preserve_links:
            row['edges'][1]['condition_refs'] = links
    raw = response(prepared, draft)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert all(word not in str(rows) + stored['content_text'] for word in ('優先度', 'アプリ', '来週', '日曜日', '隙間'))
    for row, topic in zip(rows, ('見比べ', '候補', '先に聞'), strict=True):
        assert topic in row['visible_label']
        step = row['nodes'][1]['visible_label']
        assert topic in step and '友人' in step and step.endswith('？') and step.count('？') == 1
        assert step in stored['content_text'] and row['nodes'][2]['visible_label'] in stored['content_text']
        assert row['required_conditions'] == [LIMIT]
        assert [e['visible_condition_labels'] for e in row['edges']] == (
            [[], [LIMIT]] if preserve_links else [[LIMIT], []])
        assert row['frictions'] and row['unmodelled_factors']
    ref = rows[1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-15T15:20:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('step', [
    '友人に都合のいい日を聞くのはやめます。',
    '友人に「予定を聞きます。」と伝えます。',
    '同僚に予定を聞きます。',
    '友人に都合を聞きます。自分の都合だけで会う日を決めます。',
    '候補日を二つ挙げ、友人の都合を聞きます。',
    '友人に都合を聞いてから候補日を提案します。',
])
def test_ambiguous_or_conflicting_options_are_not_turning_into_new_proposals(step):
    from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import proposal_in_context
    assert proposal_in_context(LIMIT, INTENT, step, '') is None
