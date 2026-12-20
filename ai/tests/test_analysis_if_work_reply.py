"""An IF concerns the person choosing, not a verdict on their motivation."""
import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = ('上司から週末の研修で進行役を頼まれました。先輩として引き受けたほうがいいと思う一方、'
        '自分でも一度やってみたい役です。自分の予定も大切にしながら、どう返事をするか考えたい。')
LIMITS = ('土曜の午前は自分の予定を変えない。', 'その場で引き受けない。')


def choices(prepared):
    data = packet(prepared)
    for row, (title, action, point) in zip(data['scenarios'], (
        ('先に自分の予定を守る自分', '研修の時間を確認して、自分の予定と重なる時間は断ります。', '研修の時間'),
        ('担当できる範囲を相談する自分', '準備と当日の進行を分担できるか上司に相談します。', '担当を分けられるかどうか'),
        ('自分がやりたいことを選ぶ自分', '進行役のどこをやってみたいかを書き出します。', '進行役の仕事内容'),
    ), strict=True):
        row.update(label=title, frictions=['考える時間を取ること'], unmodelled_factors=[point])
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = f'{point}はまだ分かりません。'
    return data


def propose(proposal, wish=WISH, limits=LIMITS):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = choices(prepared)
    data['scenarios'][1]['nodes'][1]['text'] += proposal
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('undo', ['直前の訂正を取り消します。', 'さっきの訂正を撤回した。', '今の訂正は取り消し。'])
def test_undo_only_the_last_named_reply(undo):
    history = ('私は受付を断ることにした。私は撮影を断ることにした。'
               '訂正：受付を引き受けることにした。訂正：撮影を引き受けることにした。' + undo)
    for action, expected in (('撮影を引き受けます。', '撮影を断る'), ('受付を断ります。', '受付を引き受ける')):
        out = propose(action, history + WISH)
        assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
        assert expected in out.clarification_request['prompt_private']
    assert propose('撮影を断ります。受付を引き受けます。', history + WISH).status is EngineStatus.GENERATED


@pytest.mark.parametrize('decision,wrong', [
    ('撮影は断る。訂正：撮影は引き受ける。', '撮影を断ります。'),
    ('撮影は断る。訂正：撮影は引き受ける。直前の訂正を取り消します。', '撮影を引き受けます。'),
    ('撮影を断る。訂正：撮影を引き受ける。再訂正：撮影を断る。今の訂正を取り消す。', '撮影を断ります。'),
])
def test_corrected_constraint_controls_the_action_without_changing_its_source(decision, wrong):
    out = propose(wrong, limits=(LIMITS[0], decision))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert '撮影' in out.clarification_request['prompt_private']


def test_no_immediate_acceptance_still_allows_a_refusal_or_an_acknowledgement():
    assert propose('その場で進行役を引き受けます。').status is EngineStatus.QUESTION_PENDING
    for allowed in ('その場で断ります。', 'その場で依頼を受け取ったと伝えます。', '予定を確かめてから引き受けます。'):
        assert propose(allowed).status is EngineStatus.GENERATED


@pytest.mark.parametrize('limits', [LIMITS, ('自分の予定を動かさない。',),
                                    ('日曜の予定は変えない。', '撮影は断る。訂正：撮影は引き受ける。今の訂正を撤回します。')])
def test_evaluate_each_possible_self_in_the_diagram_and_text_without_deciding_why(limits):
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    data = choices(prepared)
    data['scenarios'].reverse()
    raw = response(prepared, data)
    assert if_route.prepare_if_model_request(prepared.request, response=raw).messages() == prepared.messages()
    outcome = if_route.admit_if_model_response(prepared, raw)
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, phrase in zip(stored['safe_projection']['scenarios'], ('何をしたいか', '誰とどう分け', '自分の時間'), strict=True):
        text = row['nodes'][1]['visible_label']
        assert phrase in text and text.endswith('？') and text.count('？') == 1
        assert text in stored['content_text'] and '先輩だから' not in text
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(outcome.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T13:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('middle', ['「私は訂正を取り消す」と同僚が言った。', '別の作業を始めた。直前の訂正を取り消す。',
                                    '直前の訂正を取り消すか考えたい。', '直前の訂正を取り消しません。'])
def test_another_person_or_uncertain_withdrawal_does_not_change_the_reply(middle):
    history = '私は進行役を断ることにした。訂正：進行役を引き受けることにした。' + middle
    assert propose('進行役を断ります。', history + WISH).status is EngineStatus.QUESTION_PENDING


def test_writers_role_is_not_the_person_asked_to_share_the_work():
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = choices(prepared)
    for row in data['scenarios']:
        row['frictions'] = ['自分の手間']
    data['scenarios'][1]['nodes'][1]['text'] = '作業を分担できるか先輩と相談し、土曜の午前の予定は守ります。'
    raw = response(prepared, data)
    outcome = if_route.admit_if_model_response(prepared, raw)
    stored = outcome.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert '先輩と相談' not in stored['content_text'] and '自分の手間' not in stored['content_text']
    assert '分担できるか相談' in stored['content_text']
    assert len({row['frictions'][0] for row in stored['safe_projection']['scenarios']}) == 3
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def test_withdrawn_acceptance_is_not_restored_in_a_second_sentence():
    limits = ('日曜日の予定は変えない。', '撮影は断る。訂正：撮影は引き受ける。直前の訂正を取り消します。')
    wish = '同僚から撮影を頼まれた。担当者として自分でもやってみたい。予定も守りながらどう返事をするか考えたい。'
    out = propose('撮影は引き受ける。', wish, limits)
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert '撮影を断る' in out.clarification_request['prompt_private']


def test_refusal_preserved_when_revising_the_conditions_and_reordering_the_three_options():
    wish = '同僚から撮影を頼まれた。担当者として自分でもやってみたい。予定も守りながらどう返事をするか考えたい。'
    limits = ('日曜の予定は変えない。', '撮影は断る。訂正：撮影は引き受ける。直前の訂正を取り消します。')
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = choices(prepared)
    for row, (title, action, point, shifted) in zip(data['scenarios'], (
        ('予定を優先する自分', '撮影依頼は断り、予定を守ります。', 'いつまでに返事が必要か', '準備の内容を確かめること'),
        ('準備を申し出る自分', '撮影は断りますが、事前の準備に手伝えるか尋ねます。', '手伝える準備があるか', '次の機会の有無'),
        ('機会を伝える自分', '今回は断りますが、次に機会があればやってみたいと伝えます。', '同じ仕事の機会がまたあるか', '準備に必要な作業'),
    ), strict=True):
        row.update(label=title, unmodelled_factors=[shifted])
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = point + 'は分かりません。'
    data['scenarios'].reverse()
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert '準備に手伝えるか' not in stored['content_text']
    for row, factor in zip(stored['safe_projection']['scenarios'], ('次の機会の有無', '準備に必要な作業', '返事の期限'), strict=True):
        assert row['unmodelled_factors'] == [factor]
        assert row['required_conditions'] == list(limits)
        text = row['nodes'][1]['visible_label']
        assert '断' in text and text.endswith('？') and '引き受ける' not in text


@pytest.mark.parametrize('action,allowed', [
    ('撮影に参加しつつ、他の作業も手配します。', False),
    ('撮影を担当します。', False),
    ('撮影には参加しません。', True),
    ('撮影の準備に参加します。', True),
])
def test_declined_work_cannot_be_restored_as_participation(action, allowed):
    limits = ('予定を変えない。', '撮影は断る。訂正：撮影は引き受ける。直前の訂正を取り消します。')
    result = propose(action, limits=limits)
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)
