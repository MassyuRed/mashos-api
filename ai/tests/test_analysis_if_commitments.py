"""Only an actual conflict can override a proposed way of choosing."""
import pytest

from test_analysis_if_routes import _everyday_options, if_route, response, OWNER, EngineStatus


def propose(wish, limit, action):
    prepared, value = _everyday_options(wish, limit, (
        ('相手の気持ちを尋ねる自分', '何をしたいか聞きます。', '相手と連絡が取れる'),
        ('一緒に時間を取る自分', action, '時間が取れる'),
        ('相手の言葉を待つ自分', '自分が話す前に相手の言葉を待ちます。', '都合が合う')))
    return if_route.admit_if_model_response(prepared, response(prepared, value))


@pytest.mark.parametrize('limit,action,expected', [
    ('日曜日の午後は家族と過ごしたい。', '日曜の午後に友人と曲を聴きます。', False),
    ('日曜日の午後は家族と過ごしたい。', '友達と日曜の午後にカラオケに行きます。', False),
    ('日曜の午後は家族と過ごしたい。', '日曜日の午後は友人と一緒に演奏します。', False),
    ('火曜の夜は弟と会いたい。', '火曜日の夜には先輩と会います。', False),
    ('土曜日の午前は友達と過ごしたい。', '同僚と土曜の午前中に練習します。', False),
    ('子どもと過ごす金曜の夜は確保したい。', '金曜日の夜に後輩と食事します。', False),
    ('日曜日の午後は家族と過ごしたい。', '日曜の午後を避けて、友人と会います。', True),
    ('日曜日の午後は家族と過ごしたい。', '日曜の午後は家族と音楽を楽しみます。', True),
    ('日曜日の午後は家族と過ごしたい。', '友人とは日曜日の午前中に演奏します。', True),
    ('日曜日の午後は家族と過ごしたい。', '日曜日の午後は友人と会いません。', True),
    ('日曜日の午後は家族と過ごしたい。', '日曜の午後に友人と会うのは難しいと伝えます。', True),
    ('日曜日の午後は家族と過ごしたい。', '日曜の午後は家族と過ごし、午前中に友達と会います。', True),
    ('日曜の午後は家族と過ごしたかった。', '日曜の午後に友人と曲を聴きます。', True),
    ('金曜の夜は友だちと過ごしたい。', '金曜日の夜には友人と練習します。', True),
    ('日曜の午後は家族と過ごしたい。', '来週の予定を日曜日の午後以外で友人と決めます。', True),
])
def test_keeps_the_part_of_the_day_and_the_named_person(limit, action, expected):
    out = propose('友人と音楽を楽しみたい。', limit, action)
    if expected:
        assert out.status is EngineStatus.GENERATED
        payload = out.artifact.to_storage()
        assert if_route.from_storage(payload, authenticated_owner_scope=OWNER).to_storage() == payload
    else:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        prompt = out.clarification_request['prompt_private']
        assert 'ほかにいつなら' in prompt and '曜日' in prompt and prompt.endswith('？')


@pytest.mark.parametrize('action,expected', [
    ('私が代わりに答えを決めます。', False),
    ('後輩の答えをこちらで決めておきます。', False),
    ('私が先に結論を出して、後輩に伝えます。', False),
    ('答えは後輩が自分で決めるのを待ちます。', True),
    ('私が答えを決めるのはやめます。', True),
    ('私が答えを決めてしまわないようにします。', True),
    ('私が先に都合のいい時間を決めておきます。', True),
    ('後輩が結論を出すまで、静かに待ちます。', True),
    ('話す内容は私が決めておきます。', True),
])
def test_advice_leaves_the_other_person_their_own_answer(action, expected):
    out = propose('後輩が自分で考える時間を大切にしながら、仕事の相談に乗りたい。',
                  '後輩の代わりに答えを決めたくない。', action)
    assert out.status is (EngineStatus.GENERATED if expected else EngineStatus.QUESTION_PENDING)


def _display(prepared, value):
    receipt = response(prepared, value)
    result = if_route.admit_if_model_response(prepared, receipt)
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    return stored['safe_projection']['scenarios']


def _offers():
    return _everyday_options('友人が自分で考える時間を大切にしながら、進路の相談に乗りたい。',
                             '友人の代わりに結論を決めたくない。', (
        ('静かに待つ自分', '友人が話しかけるまで口を挟まずに待ちます。', 'どのくらい話せる'),
        ('必要な手助けを尋ねる自分', '友人が相談に乗りたいと言ったら、どこまで手伝えばよいか尋ねます。', '友人の自信度が高い'),
        ('一緒に整理する自分', '友人と一緒に選択肢を整理しようかと提案します。', 'どんな選択肢がある')))


def test_advice_keeps_the_speaker_and_the_choice_open_across_receipt_replay():
    prepared, value = _offers()
    value['scenarios'].reverse()
    rows = _display(prepared, value)
    assert '友人に、話を聞いてほしいのか' in rows[1]['nodes'][1]['visible_label']
    assert '友人が自分から話し始めるまで' in rows[2]['nodes'][1]['visible_label']
    assert '相談に乗りたいと言ったら' not in str(rows) and '自信度' not in str(rows)
    assert len({row['visible_label'] for row in rows}) == 3


@pytest.mark.parametrize('bad', [
    '友人がどうしたいか尋ね、私が代わりに結論を決めます。',
    '友人にどこまで手伝ってほしいか尋ねません。',
    '同僚にどこまで手伝ってほしいか尋ねます。',
    '友人の言葉を待ちます。',
])
def test_uncertain_advice_is_not_an_excuse_to_replace_a_different_choice(bad):
    prepared, value = _offers()
    value['scenarios'][1]['nodes'][1]['text'] = bad
    result = if_route.admit_if_model_response(prepared, response(prepared, value))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def _weekend():
    return _everyday_options('週末に友達とテニスを楽しみたい。', '土曜日の午後は子どもと過ごしたい。', (
        ('短く過ごす自分', '土曜日の朝に友達と短く集まり、午後は子どもと過ごす。', '短く会える'),
        ('時間を見つける自分', '日曜日の夕方に友達とテニスを楽しみ、土曜日の午後は子どもと過ごす。', '夕方に会える'),
        ('優先順位を変える自分', '土曜日の午前に友達とテニスを楽しみ、午後は子どもと過ごす。', '午前中に会える')))


def test_distinguish_meeting_length_separate_days_and_time_of_day():
    prepared, value = _weekend()
    value['scenarios'].reverse()
    rows = _display(prepared, value)
    assert [r['visible_label'] for r in rows] == ['一日の中で時間を分ける自分', '会う日を分ける自分', '短い時間でも一緒に楽しむ自分']
    assert '日曜日の夕方' in rows[1]['nodes'][1]['visible_label']
    for row in rows:
        step = row['nodes'][1]
        assert step['origin'] == 'SIMULATED_EXTENSION'
        assert 'テニス' in step['visible_label'] and '子どもと過ごします。' in step['visible_label']
        assert step['visible_label'].endswith('？')
        assert row['required_conditions'] == ['土曜日の午後は子どもと過ごしたい。']


@pytest.mark.parametrize('bad', ['同僚とテニスを楽しみ', '友達と映画を楽しみ', '友達とテニスを楽しまず'])
def test_weekend_hypotheses_cannot_change_the_company_or_the_activity(bad):
    prepared, value = _weekend()
    value['scenarios'][1]['nodes'][1]['text'] = f'日曜日の夕方に{bad}、土曜日の午後は子どもと過ごす。'
    from services.ai_inference.cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import time_choices
    assert time_choices(value, prepared.request.branch_intent.text, str) is None
