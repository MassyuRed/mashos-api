"""Compare ways to help another person without doing their whole project."""
import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus
from test_analysis_if_routes import if_route, OWNER, _everyday_options, response, source


WISH = '後輩に資料作りを手伝ってほしいと頼まれたので、自分の仕事も進めながら手伝いたい。'
LIMIT = '後輩の代わりに資料を全部作りたくない。'


@pytest.mark.parametrize('action', [
    '後輩の代わりに資料を全部作ります。',
    '自分が資料を最後まで仕上げます。',
    '後輩の資料を私がすべて作成します。',
    '私が資料作りを丸ごと引き受けます。',
    '資料の作成を全部引き受けます。',
    '資料は私が一人で完成させます。',
    '後輩の代わりに私が資料を作成します。',
    '後輩の資料を引き受けて、最後まで進めます。',
    '資料を最初から最後まで作る自分',
])
def test_taking_over_the_whole_document_is_not_partial_help(action):
    result = evaluate(WISH, LIMIT, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '資料のどの部分' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('action', [
    '後輩の代わりに資料を全部作るのはやめます。',
    '後輩と資料を最後まで見直します。',
    '自分の資料を全部仕上げます。',
    '私が自分の資料をすべて作ります。',
    '後輩が資料を最後まで仕上げます。',
    '資料の一部だけを作ります。',
    '資料の見出しを全部確認します。',
    '後輩の代わりに資料は作りません。',
    '資料を全部作らず、構成だけを一緒に考えます。',
    '資料作りを全部引き受けてはいけないと考えます。',
    '後輩と一緒に資料を作ります。',
    '自分の仕事を後回しにしてはいけないと考えます。',
    '資料を全部見てから気になるところを伝えます。',
])
def test_help_review_and_own_work_are_still_possible(action):
    assert evaluate(WISH, LIMIT, action).status is EngineStatus.GENERATED


@pytest.mark.parametrize('action', [
    '自分の仕事を後回しにして、後輩の資料作りを手伝います。',
    '後輩に断って、自分の仕事だけを進めます。',
    '後輩の手伝いを断ります。',
    '後輩は私の提案に納得します。',
    '先輩と分担します。',
])
def test_both_goals_and_the_same_person_matter(action):
    result = evaluate(WISH, LIMIT, action)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('action', [
    '手伝う時間を決めないことにします。',
    '手伝う時間を決めずに後輩のそばにいます。',
    'どこで困っているかを聞きません。',
    '同僚の手伝いの時間を決めます。',
    '手伝う時間を決め、どこで困っているかを聞きます。',
])
def test_a_negative_or_ambiguous_action_is_not_replaced_with_a_different_role(action):
    from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import proposal_in_context
    assert proposal_in_context(LIMIT, WISH, action, '') is None


STEPS = (
    ('時間を区切る自分', '手伝う時間を決めてから、後輩の資料作りを手伝います。', '時間を確保できる', '時間を区切って'),
    ('分担する自分', 'お互いがどの部分を担当するか、後輩と相談します。', '分担できる部分がある', '相手に任せたいこと'),
    ('困っている点を聞く自分', '後輩にどこで困っているかを聞き、一緒に考えます。', '話す時間がある', 'どう進めたいか'),
)

OFFERS = (
    ('後輩の視点で確認する自分', '後輩に「まずは骨子だけ作って、ここは私が補足します」と伝え、自分のタスクの優先順位を整理する。',
     '後輩が自分のペースで進められる', '案を読んでから'),
    ('自分のペースを守る自分', '後輩に「今日は私の仕事が終わってから、一緒に箇条書きだけ進めます」と約束し、自分のタスクを先に完了させる。',
     '後輩が待機できる', '箇条書き'),
    ('具体的な手順を教える自分', '後輩に「資料の構成案だけ一緒に考え、残りは各自で進めます」と提案し、自分の作業時間を確保する。',
     '後輩が構成案だけで満足できる', 'どんな順番'),
)

PARAPHRASES = (
    ('案に加える自分', '後輩にまず構成案を考えて、こちらが後で補足すると伝え、自分の仕事の順番を決めます。',
     '時間を確保できる', '案を読んでから'),
    ('終えた後に手伝う自分', '後輩に私の仕事が済んでから、一緒に項目の書き出しだけ進めようと提案し、自分の仕事を先に終えます。',
     '一緒に書ける', '箇条書き'),
    ('先に構成を決める自分', '後輩に構成だけを一緒に決め、続きはそれぞれで進めようと伝え、自分の仕事の時間を残します。',
     '一緒に相談できる', 'どんな順番'),
)


@pytest.mark.parametrize('peer, work', [('後輩', '資料'), ('同僚', '報告書')])
@pytest.mark.parametrize('steps', [STEPS, OFFERS, PARAPHRASES])
def test_three_distinct_ways_to_help_keep_their_conditions_and_save_independently(peer, work, steps):
    def adapt(text):
        return text.replace('後輩', peer).replace('資料作り', work + 'の作成').replace('資料', work)

    prepared, data = _everyday_options(adapt(WISH), adapt(LIMIT), [
        (title, adapt(action), adapt(unknown)) for title, action, unknown, _ in steps])
    data['scenarios'].reverse()
    for row in data['scenarios']:
        row['edges'][0]['condition_refs'] = []
        row['frictions'] = [adapt('後輩が「全部作ってほしい」と再主張するかもしれない')]
        row['unmodelled_factors'] = [adapt('後輩のスキルレベルが想定より低い可能性')]
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert all(word not in str(rows) + stored['content_text']
               for word in ('スキルレベル', '再主張', '満足できる', '今日は', '待機'))
    for row, (_, _, _, decision) in zip(rows, reversed(steps), strict=True):
        step, unknown = row['nodes'][1]['visible_label'], row['nodes'][2]['visible_label']
        assert all(word in step for word in (peer, work, '自分の仕事', decision))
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
