"""Only prepare the role still accepted, including when a choice echoes a heading."""

import pytest

from test_analysis_if_routes import OWNER, EngineStatus, if_route, response, source
from test_analysis_if_two_requests import options


_WISH = (
    '上司から交流会の司会と受付を頼まれた。私はどちらも引き受けた。'
    '翌日、受付だけ辞退した。司会の準備をどう進めるか考えたい。'
)
_ACTIONS = (
    (
        '範囲を明確にする自分',
        '担当する範囲を確かめる自分',
        'どこまでが担当かは分かりません。',
        '担当の範囲を尋ねること',
        '担当する範囲',
    ),
    (
        '時間を確保する自分',
        '自分の予定と両立させる自分',
        '準備にかかる時間は分かりません。',
        '作業ごとの時間を見積もること',
        '準備に必要な時間',
    ),
    (
        '練習する自分',
        '事前に試してみる自分',
        '通して練習できる時間があるかは分かりません。',
        '一度練習する時間',
        '練習に使える時間',
    ),
)


def _responses(wish, role):
    prepared, data = options(wish, 'prepare')
    for row, (name, title, point, effort, factor) in zip(data['scenarios'], _ACTIONS, strict=True):
        row.update(label=name, frictions=[effort], unmodelled_factors=[factor])
        row['nodes'][-2]['text'] = role + 'の' + title
        row['nodes'][-1].update(text=point + effort + '。' + factor, unknown_reasons=[factor])
    return prepared, data


@pytest.mark.parametrize(
    'target,declined,reply',
    [
        ('司会', '受付', '翌日、受付だけ辞退した'),
        ('司会', '会計', 'その後、会計だけ断った'),
        ('発表', '案内役', '後日、案内役だけを辞退しました'),
    ],
)
def test_the_retained_job_is_the_only_target_of_the_three_routes(target, declined, reply):
    wish = _WISH.replace('翌日、受付だけ辞退した', reply).replace('受付', declined).replace('司会', target)
    prepared, rows = _responses(wish, target)
    assert if_route.work_reply_stage(wish) == 'prepare'
    rows['scenarios'].reverse()
    receipt = response(prepared, rows)
    result = if_route.admit_if_model_response(prepared, receipt)
    assert result.status is EngineStatus.GENERATED
    data = result.artifact.to_storage()
    assert data['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(data, authenticated_owner_scope=OWNER).to_storage() == data
    questions = set()
    for row in data['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert target in step and declined not in step and step.count('？') == 1
        assert step in data['content_text'] and row['nodes'][2]['visible_label'].endswith('分かりません。')
        assert 'の自分の' not in step and 'の事前に' not in step
        assert (
            row['required_conditions']
            == row['edges'][0]['visible_condition_labels']
            == ['木曜日の午前の予定は変えない。', '準備を同僚に任せない。']
        )
        questions.add(step.partition('。')[2])
        ref = row['scenario_ref']
        selection = if_route.save_route_intent(
            result.artifact,
            authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref,
            selection_source=source('selected', ref),
            saved_at='2026-12-29T10:00:00+00:00',
        ).to_storage()
        assert if_route.from_storage(selection, authenticated_owner_scope=OWNER).to_storage() == selection
    assert len(questions) == 3


@pytest.mark.parametrize(
    'change',
    [
        ('受付だけ辞退した', '受付だけ辞退したい'),
        ('受付だけ辞退した', 'どちらかを辞退した'),
        ('受付だけ辞退した', '会計だけ辞退した'),
        ('受付だけ辞退した', '受付だけ辞退したと聞いた'),
        ('受付だけ辞退した', '姉は受付だけ辞退した'),
        ('司会の準備', '受付の準備'),
        ('どちらも引き受けた', '両方とも引き受けたかった'),
        ('私は', '友人は'),
        ('受付だけ辞退した', '受付だけ辞退した。司会も辞退した'),
        ('司会と受付', '司会と会計と受付'),
        ('司会の準備', '同僚から頼まれた司会の準備'),
    ],
)
def test_a_mention_of_the_job_does_not_prove_a_retained_commitment(change):
    assert if_route.work_reply_stage(_WISH.replace(*change)) is None


@pytest.mark.parametrize('alter', ['factor', 'actor', 'role', 'unknown'])
def test_ambiguous_action_needs_clarification(alter):
    prepared, rows = _responses(_WISH, '司会')
    row = rows['scenarios'][0]
    if alter == 'factor':
        row['unmodelled_factors'] = ['試す時間']
    if alter == 'unknown':
        row['nodes'][-1]['text'] += '。この準備は他人に任せる'
    if alter == 'actor':
        row['nodes'][-2]['text'] = '司会の担当する範囲を先輩に確かめる自分'
    if alter == 'role':
        row['nodes'][-2]['text'] = '受付の担当する範囲を確かめる自分'
    result = if_route.admit_if_model_response(prepared, response(prepared, rows))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
