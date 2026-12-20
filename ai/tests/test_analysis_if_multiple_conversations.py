"""Several people can ask about the same thing. Keep the last direction and partner."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source

PAST = ('最初は母が私に町内会の花壇の植え替えを相談した。次は父も私に同じ植え替えのことを相談し、私の意見を聞きたいと言った。'
        '花壇の話に戻って、どの花を残すか迷っている。')
WISH = PAST + '最後は私が母に自分の話だけ聞いてほしい。'
LIMITS = ('母に助言を求めない。', '母に判断を任せない。')
STEPS = (
    ('希望を伝える自分', '話を聞いてほしいという希望を母に伝えます。', '希望'),
    ('気持ちを書き出す自分', '話す前に自分の気持ちを書き出します。', '気持ち'),
    ('都合を確かめる自分', '母に今話せるかどうか、都合を確かめます。', '都合'),
)


@pytest.mark.parametrize('suffix', [
    '前の話題に戻り、話を聞きたい。', '今度は話だけ聞いてほしい。', '今は私が話を聞きたい。', 'もう一度、相談したい。', '母の話を聞きたい。',
    '最後は私が相手の話を聞きたい。', '今度は私がその人に自分の話を聞いてほしい。', 'また母に相談したい。',
])
def test_clarify_an_omitted_participant_before_requesting_any_suggestions(suffix):
    out = if_route.prepare_if_model_request(scenario(PAST + suffix, LIMITS))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert out.reason_codes == ('analysis_if_intent_required',)
    assert out.clarification_request['prompt_private'] == '今回は、誰が話す側で、誰が聞く側ですか？'


@pytest.mark.parametrize('past', [
    '母が私に相談した。母親も同じ話をした。', '母が私に相談した。「父も相談したい」と母が言った。',
    '母に相談した。父は水をやった。',
])
def test_an_alias_a_quote_or_a_different_activity_is_not_another_consultation(past):
    assert if_route.prepare_if_model_request(scenario(past + '話を聞きたい。', LIMITS)).messages()


@pytest.mark.parametrize('field,value', [
    ('action', '父に話を聞いてもらいます。'), ('second', '父に意見を求めます。'),
    ('second', '父の意見を聞きます。'), ('action', '父と話し合います。'),
    ('second', '父に「話を聞いてほしい」と伝えます。'), ('label', '父の話を聞く自分'),
    ('unknown', '父と話せる時間があるかは分かりません。'), ('frictions', '父に相談すること'),
    ('unmodelled_factors', '父の都合'),
])
def test_check_the_partner_in_each_proposed_field(field, value):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    row = data['scenarios'][1]
    if field in ('action', 'unknown'):
        row['nodes'][1 if field == 'action' else 2]['text'] = value
    elif field == 'second':
        row['nodes'][1]['text'] += value
    else:
        row[field] = value if field == 'label' else [value]
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert '母' in out.clarification_request['prompt_private']


@pytest.mark.parametrize('extra', [
    '父に相談したことを振り返ります。', '父に意見を求めません。', '母親に話を聞いてもらいます。',
    '父に相談したことを母に話します。', '父に話を聞いてもらうのではなく、母に希望を伝えます。',
])
def test_earlier_participants_can_be_mentioned_without_becoming_the_listener(extra):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += extra
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.GENERATED


def test_returning_to_listen_to_the_first_speaker_after_a_second_person_has_asked():
    past = '先輩が私に交代当番について相談した。同僚からも交代当番の相談を受けた。'
    limits = ('先輩に求められるまで助言をしない。', '先輩の話を遮らない。')
    prepared = if_route.prepare_if_model_request(scenario(past + '今度は私が先輩の話を聞きたい。', limits))
    data = options(prepared, (
        ('都合を確かめる自分', '先輩に今話せるかどうかを尋ねます。', ''),
        ('少し待つ自分', '先輩の話が途切れたら静かに待ちます。', ''),
        ('次の機会を残す自分', '後でも話を聞くと先輩に伝えます。', ''),
    ))
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert '先輩' in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T10:19:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    data['scenarios'][2]['nodes'][1]['text'] += '同僚の話を聞きます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and '先輩' in result.clarification_request['prompt_private']


def test_same_subject_and_named_people_do_not_make_either_name_an_implicit_listener():
    past = '最初は坂口さんから席替えの相談を受けた。次は森さんからも同じ相談を受けた。'
    limits = ('自分で考える時間を残す。', '自分で判断する。')
    out = if_route.prepare_if_model_request(scenario(past + '席替えの話に戻って、私が話を聞きたい。', limits))
    assert out.status is EngineStatus.QUESTION_PENDING
    prepared = if_route.prepare_if_model_request(scenario(past + '席替えの話に戻って、最後に私は森さんに相談したい。', limits))
    data = options(prepared, tuple((title, action.replace('母', '森さん'), term) for title, action, term in STEPS))
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.GENERATED
    data['scenarios'][1]['nodes'][1]['text'] += '坂口さんの話を聞きます。'
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and '森さん' in out.clarification_request['prompt_private']


def test_a_quoted_plan_with_a_full_stop_is_still_a_choice_not_a_script():
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, (
        ('希望を先に伝える自分', '母に「自分の話だけ最後まで聞いてほしい」と伝えます。', ''),
        ('気持ちを書き出す自分', '母に「残したい花の理由を短く書き出して、何から話そうか考えます。」と伝えます。', ''),
        ('都合を確かめる自分', '母に「落ち着いて話せる時間があるか、あなたの都合を先に尋ねます。」と伝えます。', ''),
    ))
    data['scenarios'][1]['frictions'] = ['自分の気持ちを整理して書き出す']
    raw = response(prepared, data)
    out = if_route.admit_if_model_response(prepared, raw)
    assert out.status is EngineStatus.GENERATED
    stored = out.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        step = row['nodes'][1]['visible_label']
        assert step.endswith('？') and '母' in step and '「' not in step and step in stored['content_text']
    data['scenarios'][2]['unmodelled_factors'] = ['父の都合']
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING
