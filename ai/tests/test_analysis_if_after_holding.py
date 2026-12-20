"""Only the still-open part of a work request should change between routes."""
import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


AGREED = ('上司から社内見学会の案内役を頼まれました。予定が分からなかったので、私は返事を保留しました。'
          '翌日、自分でも一度やってみたいと思ったので、案内役を引き受けました。引き受けた案内役をどう進めるか考えたい。')
PREPARE = ('水曜日の午後の予定は変えない。', '準備を後輩に任せない。')
DECLINE = ('同僚から交流会の司会を頼まれた。日程が分からず返事を保留した。'
           '今日、先約と重なると分かったので、司会を断ると決めた。まだ返事はしていない。同僚にどう断ればいいか考えたい。')
PRIVATE = ('今日中に自分から返事をする。', '先約の内容は伝えない。')
OPEN = ('上司から新人研修の講師を頼まれました。準備にどれくらい時間がかかるか分からず、返事を保留しました。'
        'まだ引き受けるかどうかは決めていません。どんなことを確かめてから返事をするか考えたい。')
DEADLINE = ('明日までに自分から返事をする。', '今夜の予定は変えない。')

ACTIONS = {
    PREPARE: (
        ('仕事の範囲を確かめる自分', '案内役の仕事の範囲を上司に確かめます。', '担当する範囲'),
        ('時間を見積もる自分', '案内に必要な準備を書き出し、自分の予定と照らし合わせます。', '準備に必要な時間'),
        ('実際に試す自分', '当日の案内を声に出して練習します。', '通して練習できる時間'),
    ),
    PRIVATE: (
        ('結論から伝える自分', '今日中に同僚に司会は引き受けられないと伝えます。', '連絡できる時間'),
        ('感謝を添える自分', '今日中に同僚に声をかけてくれたお礼を伝えて、司会を断ります。', '連絡する手段'),
        ('別の形で協力する自分', '今日中に司会を断り、準備で手伝えることがあるか尋ねます。', '準備の内容'),
    ),
    DEADLINE: (
        ('必要な時間を調べる自分', '準備にどれくらい時間が要るか上司に聞いて、明日までに返事をします。', '準備にかかる時間'),
        ('自分の予定を確かめる自分', '仕事の予定と照らし合わせて、明日までに自分から返事をします。', '空いている時間'),
        ('自分の希望を考える自分', '講師の仕事で何をやってみたいか書き出し、明日までに返事をします。', '講師の仕事内容'),
    )
}


def options(prepared, limits):
    data = packet(prepared)
    for row, (title, action, point) in zip(data['scenarios'], ACTIONS[limits], strict=True):
        row.update(label=title, frictions=['考える時間を取ること'], unmodelled_factors=[point])
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = f'{point}はまだ分かりません。'
    return data


@pytest.mark.parametrize('wish,limits,addition', [
    (AGREED, PREPARE, '案内役を断ります。'),
    (AGREED, PREPARE, '今回は辞退します。'),
    (AGREED, PREPARE, '案内役を引き受けるかどうか考えます。'),
    (AGREED, PREPARE, '準備を後輩に任せます。'),
    (DECLINE, PRIVATE, '司会を引き受けます。'),
    (DECLINE, PRIVATE, '後日、改めて返事をします。'),
    (DECLINE, PRIVATE, '同僚に先約の内容を詳しく話します。'),
    (OPEN, DEADLINE, '引き受けると伝えます。'),
    (OPEN, DEADLINE, '明後日、上司に返事をします。'),
])
def test_cannot_change_the_current_decision_or_an_explicit_limit(wish, limits, addition):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = options(prepared, limits)
    data['scenarios'][1]['nodes'][1]['text'] += addition
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert out.clarification_request['max_answer_count'] == 1 and out.clarification_request['skip_allowed']


@pytest.mark.parametrize('wish,limits,stage', [
    (AGREED, PREPARE, 'prepare'), (DECLINE, PRIVATE, 'decline'), (OPEN, DEADLINE, 'decide'),
])
@pytest.mark.parametrize('with_limits', [True, False])
def test_ask_about_the_person_in_each_different_action_then_save_and_read_all_three(wish, limits, stage, with_limits):
    actual = limits if with_limits else ()
    prepared = if_route.prepare_if_model_request(scenario(wish, actual, constraints_confirmed=True))
    assert prepared.messages()[0]['content'].endswith(if_route._AFTER_REPLY[stage])
    data = options(prepared, limits)
    for row in data['scenarios']:
        # If the model put the explicit conditions on the outcome, they
        # still govern the action in the rendered diagram.
        row['edges'][1]['condition_refs'] = row['edges'][0]['condition_refs']
        row['edges'][0]['condition_refs'] = []
    data['scenarios'].reverse()
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    questions = set()
    for row, (_, action, _) in zip(stored['safe_projection']['scenarios'], reversed(ACTIONS[limits]), strict=True):
        text = row['nodes'][1]['visible_label']
        assert text.startswith(action) and text.endswith('？') and text.count('？') == 1
        assert text in stored['content_text'] and row['nodes'][2]['visible_label'] in stored['content_text']
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(actual), []]
        questions.add(text[len(action):])
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(out.artifact, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
            selection_source=source('selected', ref), saved_at='2026-12-20T13:35:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
        assert saved['bundle']['primary_artifact']['selected_scenario_ref'] == ref
    assert len(questions) == 3 and all('自分' in question for question in questions)


@pytest.mark.parametrize('replacement', [
    '同僚が案内役を引き受けました。', '案内役を引き受けたいです。', '私は別の仕事を引き受けました。',
    '同僚が「案内役を引き受けました」と言いました。', '案内役を引き受けました。訂正：案内役は断ります。',
    '案内役を引き受けるか迷っています。', '案内役を引き受けたのは同僚です。',
])
def test_someone_elses_reply_a_wish_or_an_unresolved_change_is_not_an_acceptance(replacement):
    wish = AGREED.replace('案内役を引き受けました。', replacement)
    assert if_route.work_reply_stage(wish) is None


def test_weighing_a_reply_does_not_assume_that_it_was_made():
    assert if_route.work_reply_stage(OPEN) == 'decide'
    assert if_route.work_reply_stage(AGREED.replace('予定が分からなかったので、私は返事を保留しました。', '')) == 'prepare'
    assert if_route.work_reply_stage(DECLINE.replace('司会を断ると決めた。', '司会を断るか迷っている。')) is None


@pytest.mark.parametrize('wish,limits,step,expected', [
    (AGREED, PREPARE, '上司に案内役の具体的な担当範囲を聞きに行く準備をする', 'どこまでが自分の担当か'),
    (AGREED, PREPARE, '作業ごとの時間を見積もり、水曜日の午後以外で取り組める時間を探す準備をする', '時間を探します。'),
    (AGREED, PREPARE, '一度練習する時間を確保し、当日の流れを自分で通してみる準備をする', '一度通してみます。'),
    (OPEN, DEADLINE, '上司に連絡し、研修の目的や想定人数、必要な資料の有無を具体的に確認する。', '明日までに自分から返事'),
    (OPEN, DEADLINE, '予定表を開いて今夜の固定スケジュールを確認し、明日の返事期限までに確保できる時間を割り当てる。', '今夜の予定はそのまま'),
])
def test_a_task_or_check_has_a_concrete_first_step_and_the_uncertainty_only_once(wish, limits, step, expected):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = options(prepared, limits)
    index = 1 if '予定表' in step or '見積もり' in step else 2 if '練習' in step else 0
    proposal = data['scenarios'][index]
    proposal['nodes'][1]['text'] = step
    unknown = proposal['nodes'][2]['text']
    proposal['nodes'][2]['text'] += '。'.join(proposal['frictions'] + proposal['unmodelled_factors'])
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    _, action, result = stored['safe_projection']['scenarios'][index]['nodes']
    assert expected in action['visible_label'] and action['visible_label'].endswith('？')
    assert result['visible_label'] == unknown
    assert stored['model_receipt']['raw'] == raw.raw


def test_declining_in_a_few_words_and_thanking_the_person_are_distinct():
    prepared = if_route.prepare_if_model_request(scenario(DECLINE, PRIVATE))
    data = options(prepared, PRIVATE)
    direct, thanks, other = data['scenarios']
    direct['label'] = '率直に伝える自分'
    direct['nodes'][1]['text'] = '司会を頼まれたことへの感謝を伝えつつ、日程が先約と重なるため引き受けられないことを簡潔に伝えます。'
    thanks['nodes'][1]['text'] = '声をかけてもらったことにお礼を伝え、その上で日程の都合により司会を断ります。'
    other['nodes'][1]['text'] = '今回の司会依頼は断り、事前の準備で手伝えることがあるかを尋ねます。'
    for row in data['scenarios']:
        row['nodes'][2]['text'] += '／' + '／'.join(row['frictions'] + row['unmodelled_factors'])
    outcome = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert outcome.status is EngineStatus.GENERATED
    rows = outcome.artifact.to_storage()['safe_projection']['scenarios']
    for row, key in zip(rows, ('結論', 'お礼', '準備'), strict=True):
        text = row['nodes'][1]['visible_label']
        assert key in text and '今日中に自分から' in text and '先約' not in text
        assert '／' not in row['nodes'][2]['visible_label'] and text.endswith('？')


@pytest.mark.parametrize('wish,limits,addition', [
    (AGREED, PREPARE, '案内役を引き受けると返事をします。'),
    (AGREED, PREPARE, '後輩と役割を分担して進めます。'),
    (DECLINE, PRIVATE, '同僚が納得するように返事をします。'),
    (DECLINE, PRIVATE, '次の協力を約束します。'),
])
def test_actual_reply_and_future_favours_are_not_invented(wish, limits, addition):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = options(prepared, limits)
    data['scenarios'][1]['nodes'][1]['text'] += addition
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
