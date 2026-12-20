"""Keep the writer's decisions about two different requests separate in IF."""
import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import OWNER, EngineStatus, if_route, packet, response, source


AGREED = ('上司から発表会の司会と受付を頼まれました。私は司会を引き受けました。受付は断りました。'
          '司会の準備をどう進めるか考えたい。')
OPEN = ('同僚から展示会の案内役と会計を頼まれた。私は会計を引き受けた。案内役の返事は保留した。'
        '案内役を引き受けるか決める前に何を確かめたいか考えたい。')
DECLINE = ('先輩から説明会の受付と司会を頼まれた。私は受付を引き受けた。司会は断ると決めた。'
           'まだ司会の返事はしていない。司会をどう断るか考えたい。')
PLANS = {
    'prepare': (
        ('木曜日の午前の予定は変えない。', '準備を同僚に任せない。'),
        (('仕事の範囲を確かめる自分', '司会の仕事の範囲を上司に確かめます。', '担当する範囲'),
         ('時間を見積もる自分', '司会の準備にかかる時間を見積もり、予定と照らし合わせます。', '必要な時間'),
         ('実際に試す自分', '司会の原稿を声に出して練習します。', '練習できる時間')),
    ),
    'decide': (
        ('明日までに自分から返事をする。', '今夜の予定は変えない。'),
        (('仕事の内容を尋ねる自分', '案内役に必要な準備を同僚に尋ねて、明日までに返事をします。', '事前の準備'),
         ('時間を確かめる自分', '予定表で案内役に使える時間を確かめて、明日までに返事をします。', '使える時間'),
         ('希望を考える自分', '案内役の仕事で何をやってみたいか考えて、明日までに返事をします。', '選べる範囲')),
    ),
    'decline': (
        ('今日中に自分から返事をする。', '先約の内容は伝えない。'),
        (('結論から伝える自分', '今日中に先輩に司会は引き受けられないと伝えます。', '連絡できる時間'),
         ('お礼を伝える自分', '今日中に先輩に声をかけてくれたお礼を伝えて、司会を断ります。', '話せる時間'),
         ('別の形で協力する自分', '今日中に司会を断り、事前の準備で手伝えることがあるか尋ねます。', '必要な作業')),
    ),
}


def options(intent, stage, *, constraints=True):
    limits, actions = PLANS[stage]
    prepared = if_route.prepare_if_model_request(scenario(intent, limits if constraints else (), constraints_confirmed=True))
    data = packet(prepared)
    for row, (title, step, point) in zip(data['scenarios'], actions, strict=True):
        row.update(label=title, frictions=['考える時間を取ること'], unmodelled_factors=[point])
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = f'{point}はまだ分かりません。'
    return prepared, data


@pytest.mark.parametrize('intent,stage,role', [
    (AGREED, 'prepare', '司会'), (OPEN, 'decide', '案内役'), (DECLINE, 'decline', '司会'),
    (AGREED.replace('司会を引き受けました。受付は断りました', '受付を断り、司会を引き受けました'), 'prepare', '司会'),
    (AGREED.replace('司会を引き受けました。', '司会の返事を保留しました。翌日、司会を引き受けました。'), 'prepare', '司会'),
    (OPEN.replace('展示会の案内役と会計', '案内役を頼まれた。先輩から会計'), 'decide', '案内役'),
    (DECLINE.replace('司会は断ると決めた。', '司会は保留した。訂正、司会は断ると決めた。'), 'decline', '司会'),
])
@pytest.mark.parametrize('constraints', [True, False])
def test_only_the_named_job_in_each_choice_question_and_reread(intent, stage, role, constraints):
    prepared, data = options(intent, stage, constraints=constraints)
    assert if_route._IF_TWO_JOBS in prepared.messages()[0]['content']
    data['scenarios'].reverse()
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw and stored['session_sources'][0]['text'] == intent
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    questions = set()
    for row in stored['safe_projection']['scenarios']:
        text = row['nodes'][1]['visible_label']
        assert text in stored['content_text'] and row['nodes'][2]['visible_label'] in stored['content_text']
        assert role in text and text.endswith('？') and text.count('？') == 1
        questions.add(text.split('。', 1)[1])
        expected = list(PLANS[stage][0]) if constraints else []
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [expected, []]
        ref = row['scenario_ref']
        selected = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T14:48:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    assert len(questions) == 3


@pytest.mark.parametrize('intent,stage,role,other', [
    (AGREED, 'prepare', '司会', '受付'), (OPEN, 'decide', '案内役', '会計'), (DECLINE, 'decline', '司会', '受付'),
])
@pytest.mark.parametrize('violation', ['switch', 'conflict', 'other person', 'both', 'outside', 'unspecified'])
def test_incorrect_request_or_undoing_a_decision_requires_one_focused_clarification(intent, stage, role, other, violation):
    prepared, data = options(intent, stage)
    row = data['scenarios'][1]
    node = row['nodes'][1]
    if violation == 'switch':
        node['text'] = node['text'].replace(role, other)
    elif violation == 'conflict':
        node['text'] += role + ('を断ります。' if stage == 'prepare' else 'を引き受けます。')
    elif violation == 'other person':
        node['text'] += '店長に返事をします。'
    elif violation == 'both':
        node['text'] += '両方を引き受けます。'
    elif violation == 'unspecified':
        node['text'] = node['text'].replace(role, '仕事')
    else:
        row['unmodelled_factors'] = [other + 'を担当する時間']
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    question = out.clarification_request
    assert question['max_answer_count'] == 1 and question['skip_allowed']
    assert role in question['prompt_private'] and other not in question['prompt_private']


@pytest.mark.parametrize('bad', [
    '後輩が司会を引き受けました。受付は断りました。',
    '「司会を引き受けました」と同僚が言いました。受付は断りました。',
    '私が断ったのは司会です。受付は引き受けました。',
    '私は司会を引き受けました。司会は断りました。',
    '私は司会を引き受けました。受付は断りました。訂正、司会は断りました。',
    '私は司会を引き受けました。受付は断りました。訂正、それは保留しました。',
    '私は司会を引き受けたいです。受付は断りました。',
    '私は司会を引き受けました。受付は断りました。司会も断りました。',
])
def test_cannot_treat_a_mention_of_the_other_role_as_the_writers_decision(bad):
    text = AGREED.replace('私は司会を引き受けました。受付は断りました。', bad)
    assert if_route.work_reply_stage(text) is None


@pytest.mark.parametrize('changed', [None, 'different job', 'different effort', 'opposite heading', 'repeated'])
def test_a_role_name_needs_agreeing_actions_in_the_other_fields(changed):
    prepared, data = options(OPEN, 'decide')
    rows = data['scenarios']
    for row, (label, effort, factor) in zip(rows, [
        ('仕事の内容を確かめる自分', '確認したいことをまとめる時間', '事前に必要な作業'),
        ('自分の予定を大切にする自分', '予定表を見直すこと', '使える時間'),
        ('自分の希望を確かめる自分', '自分の考えを整理する時間', '自由に決められる範囲'),
    ], strict=True):
        row.update(label=label, frictions=[effort], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = '案内役'
        row['nodes'][2]['text'] = '返事までに準備の内容を聞けるかは分かりません。'
    if changed == 'different job':
        rows[0]['nodes'][1]['text'] = '会計'
    elif changed == 'different effort':
        rows[0]['frictions'] = rows[1]['frictions']
    elif changed == 'opposite heading':
        rows[1]['label'] = '予定を気にしない自分'
    elif changed == 'repeated':
        for key in ('label', 'frictions', 'unmodelled_factors'):
            rows[2][key] = rows[1][key]
    rows.reverse()
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    if changed:
        assert out.artifact is None
        return
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, verb in zip(stored['safe_projection']['scenarios'], ('やってみたい', '予定表', '尋ねます'), strict=True):
        step = row['nodes'][1]['visible_label']
        assert verb in step and '明日までに' in step and '案内役' in step and step.endswith('？')
    assert stored['content_text'].count('返事までに準備の内容を聞けるかは分かりません。') == 1


def test_preparing_to_prepare_and_a_repeated_detail_do_not_obscure_the_first_step():
    prepared, data = options(AGREED, 'prepare')
    first, second, third = data['scenarios']
    first['nodes'][1]['text'] = '司会の担当する範囲を上司に確かめる準備をする'
    second['nodes'][1]['text'] = '司会の準備に必要な作業ごとの時間を見積もる準備をする'
    second['nodes'][2]['text'] = '準備にかかる時間は分かりません。一度練習する時間'
    third['frictions'] = ['一度練習する時間']
    third['nodes'][1]['text'] = '司会の当日の流れを想像して通して練習する準備をする'
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert '準備をする' not in stored['content_text'] and stored['content_text'].count('一度練習する時間') == 1
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('role,expected', [('司会役', True), ('受付役', False)])
def test_compact_decline_keeps_the_deadline_and_the_correct_role(role, expected):
    prepared, data = options(DECLINE, 'decline')
    for row, (label, effort, factor) in zip(data['scenarios'], [
        ('率直に伝える自分', '短い返事を考えること', '話せる時間'),
        ('感謝も伝える自分', 'お礼と返事を言葉にすること', '話せる時間'),
        ('別の形で協力を申し出る自分', '準備の内容を尋ねること', '準備に必要な作業'),
    ], strict=True):
        row.update(label=label, frictions=[effort], unmodelled_factors=[factor])
        row['nodes'][1]['text'] = role
        row['nodes'][2]['text'] = 'いつ連絡が取れるかは分かりません。'
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    if not expected:
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        return
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, word in zip(stored['safe_projection']['scenarios'], ('簡潔', 'お礼', '準備'), strict=True):
        text = row['nodes'][1]['visible_label']
        assert word in text and role in text and '今日中に' in text and text.endswith('？')
