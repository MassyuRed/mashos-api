"""Do not assign a quotation to either the preceding speaker or the writer."""
import json

import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import OWNER, EngineStatus, if_route, packet, response, source
from test_analysis_if_two_requests import PLANS


PREPARE = ('先輩から発表と会計を頼まれた。「発表は断った」。'
           '後輩が「会計を引き受けた」と言った。私は会計を断ると決めた。私は発表の返事を保留した。'
           '「会計を引き受けた」という声があった。昼休みに郵便局に寄った。私は考え直して会計を引き受けた。'
           '「発表を引き受けた」。最後に、私は発表を引き受けた。発表の準備を何から始めるか考えたい。')
DECIDE = ('同僚から発表と記録係を頼まれた。私は発表を断ると決めた。私は記録係を引き受けた。'
          '同僚が「記録係は断った」と言った。「発表を引き受けた」。手帳を開いた。'
          '私は考え直して発表を引き受けた。「発表は保留した」と聞こえた。帰りに薬局に寄った。'
          '私はもう一度考え直して発表の返事を保留した。発表の返事をする前に、何を確かめるか考えたい。')
DECLINE = ('先輩から発表と司会を頼まれた。私は司会を引き受けた。私は発表の返事を保留した。'
           '「発表を断った」という声がした。後輩が「発表を引き受けた」と言った。'
           '昼休みに本屋に寄った。私は考え直して発表を引き受けた。'
           '「発表を引き受けた」。資料を印刷した。最終的に、私は発表を断ると決めた。'
           'まだ発表の返事はしていない。発表をどう断るか考えたい。')
LIMITS = {'prepare': ['今回は準備に使える時間がある。', '火曜日の夜の予定は変えない。'],
          'decide': ['明日までに自分から返事をする。', '日曜日の予定は変えない。'],
          'decline': ['今日中に自分から返事をする。', '先約の内容は伝えない。']}
CASES = [(PREPARE, 'prepare', '会計', '先輩'), (DECIDE, 'decide', '記録係', '同僚'),
         (DECLINE, 'decline', '司会', '先輩')]


def _options(intent, stage):
    prepared = if_route.prepare_if_model_request(scenario(intent, LIMITS[stage], constraints_confirmed=True))
    data = packet(prepared)
    for row, (title, action, factor) in zip(data['scenarios'], PLANS[stage][1], strict=True):
        row.update(label=title, frictions=['確認する時間'], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = action.replace('上司', '先輩').replace('司会', '発表').replace('案内役', '発表')
        row['nodes'][2]['text'] = factor + 'は分かりません。'
    data['scenarios'].reverse()
    return prepared, data


@pytest.mark.parametrize('intent,stage,other,person', CASES)
def test_explicit_reversal_after_a_break_survives_the_map_and_every_saved_direction(intent, stage, other, person):
    job = if_route.paired_job(intent)
    assert (job.stage, job.role, job.others, job.person) == (stage, '発表', (other,), person)
    prepared, data = _options(intent, stage)
    assert json.loads(prepared.messages()[1]['content'])['fields'][0]['text'] == intent
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['session_sources'][0]['text'] == intent and stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    questions = set()
    for row in stored['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert '発表' in step and other not in step and step in stored['content_text']
        assert '後輩' not in step and step.count('？') == 1 and step.endswith('？')
        questions.add(step.rsplit('。', 1)[-1])
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [LIMITS[stage], []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T02:40:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert len(questions) == 3 and all('自分' in q for q in questions)
    assert any('自分でいたいですか' in q for q in questions)
    assert any('どう感じますか' in q for q in questions)


@pytest.mark.parametrize('intent,stage,other,person', CASES)
@pytest.mark.parametrize('wrong', ['role', 'person', 'other label'])
def test_proposals_cannot_switch_to_a_different_role_or_address_a_bystander(intent, stage, other, person, wrong):
    prepared, data = _options(intent, stage)
    row = data['scenarios'][1]
    action = row['nodes'][1]
    if wrong == 'role':
        action['text'] = action['text'].replace('発表', other)
    elif wrong == 'person':
        action['text'] += '後輩に返事をします。'
    else:
        row['label'] = other + 'の準備をする自分'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    prompt = result.clarification_request['prompt_private']
    assert '発表' in prompt and other not in prompt


@pytest.mark.parametrize('writer', ['私', 'わたし', '僕', 'ぼく', '自分'])
def test_writer_must_resume_the_topic_explicitly(writer):
    intent = DECIDE.replace('私は', writer + 'は')
    assert if_route.work_reply_stage(intent) == 'decide'


@pytest.mark.parametrize('intent', [
    PREPARE.replace('最後に、私は発表を引き受けた。', ''),
    PREPARE.replace('最後に、私は', '最後に、'),
    PREPARE.replace('最後に、私は発表を引き受けた。', '「私は発表を引き受けた」。'),
    PREPARE.replace('最後に、私は発表を引き受けた。', '「発表を引き受けた」と先輩が言った。'),
    PREPARE.replace('最後に、私は', '訂正：発言者は先輩ではなく私だった。最後に、私は'),
    DECLINE.replace('まだ発表の返事は', '「発表を引き受けた」。まだ発表の返事は'),
    DECIDE.replace('私はもう一度', 'もう一度'),
])
def test_incomplete_or_ambiguous_confirmation_asks_before_generation(intent):
    assert if_route.work_reply_stage(intent) is None
    out = if_route.prepare_if_model_request(scenario(intent, (), constraints_confirmed=True))
    assert out.status is EngineStatus.QUESTION_PENDING
    assert '発表' in out.clarification_request['prompt_private']
    assert out.clarification_request['max_answer_count'] == 1 and out.clarification_request['skip_allowed']


def test_an_unidentified_voice_about_another_task_does_not_cancel_my_own_decision():
    intent = PREPARE.replace('私は考え直して会計を引き受けた。', '')
    job = if_route.paired_job(intent)
    assert (job.stage, job.role, job.others) == ('prepare', '発表', ('会計',))
    assert if_route.paired_job(intent.replace('発表の準備を', '会計の準備を')) is None


@pytest.mark.parametrize('defect', [None, 'person', 'role', 'effort', 'factor', 'suffix', 'title'])
def test_prepare_repeats_the_effort_after_the_unknown_and_leaves_a_fragment_in_the_action(defect):
    prepared, data = _options(PREPARE, 'prepare')
    examples = [
        ('範囲を確かめる自分', '発表の担当する範囲を先輩に確かめる', '担当する範囲', '担当の範囲を尋ねること', 'どこまでが担当か'),
        ('予定を両立させる自分', '発表の自分の予定と両立させる', '準備に必要な時間', '作業ごとの時間を見積もること', '準備にかかる時間'),
        ('事前に試してみる自分', '発表の事前に試してみる', '練習に使える時間', '一度練習する時間', '通して練習できる時間があるか'),
    ]
    for row, (title, action, factor, effort, point) in zip(data['scenarios'], examples, strict=True):
        row.update(label=title, frictions=[effort], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = action
        row['nodes'][2].update(text=point + 'は分かりません。' + effort, unknown_reasons=[factor])
    first = data['scenarios'][0]
    if defect == 'person':
        first['nodes'][1]['text'] = first['nodes'][1]['text'].replace('先輩', '友人')
    elif defect == 'role':
        first['nodes'][1]['text'] = first['nodes'][1]['text'].replace('発表', '研究発表')
    elif defect == 'effort':
        first['frictions'] = ['練習の時間']
    elif defect == 'factor':
        first['nodes'][2]['unknown_reasons'] = ['締切']
    elif defect == 'suffix':
        first['nodes'][2]['text'] += 'と練習'
    elif defect == 'title':
        first['label'] = '準備を急ぐ自分'
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    if defect:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        return
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    actions = ('先輩に尋ねます。', '時間を見積もり', '通して練習します。')
    for row, expected, example in zip(stored['safe_projection']['scenarios'], actions, examples, strict=True):
        assert expected in row['nodes'][1]['visible_label']
        assert row['nodes'][2]['visible_label'] == example[-1] + 'は分かりません。'
