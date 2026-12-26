"""The person who asked for an opinion earlier may be the listener now."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, commitment, if_route, response, source


WISH = ('最初は私が姉に転職のことを相談した。私は姉の意見を聞きたかった。途中から姉が私に引っ越しのことを相談した。'
        '姉は「今は話だけ聞いてほしい」と言った。今度は私が姉の話を聞きたい。')
LIMITS = ('姉に求められるまで助言をしない。', '姉の話を遮らない。')
STEPS = (
    ('時間を確かめる自分', '姉に今話せるかどうかを尋ねます。', '都合を先に確かめる'),
    ('続きを待つ自分', '姉の話が途切れたら静かに待ちます。', '相手の言葉に耳を傾ける'),
    ('また話せるようにする自分', '後で話したくなったら聞くと姉に伝えます。', '機会を残しておく'),
)


@pytest.mark.parametrize('other', [
    '今度は友人が姉の話を聞きたい。', '今度は私が弟の話を聞きたい。', '姉は「今度は私が姉の話を聞きたい」と話した。',
    '今度は私が姉の話を聞きたかった。', '今度は私が姉の話を聞きたくない。', '今度は私が姉に話を聞いてほしい。',
    '私が姉の話を聞きたい。今は私のことを相談したい。',
])
def test_do_not_infer_a_current_listening_wish_from_a_quote_or_an_earlier_turn(other):
    prepared = if_route.prepare_if_model_request(scenario(WISH.rsplit('今度', 1)[0] + other, LIMITS))
    assert not prepared.messages()[0]['content'].endswith(if_route._IF_LISTENING)


@pytest.mark.parametrize('extra', [
    '姉に私の話を聞いてもらいます。', '自分の話を聞いてもらいます。', '姉に助言を求めます。',
    '姉が私の話を聞きます。', '姉に相談します。', '私から姉に意見を求めます。',
    '姉が意見を求めています。', '姉にアドバイスをお願いします。',
])
def test_do_not_restore_the_previous_speakers_role_in_a_second_sentence(extra):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += extra
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '姉' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('valid', [
    '姉に助言を求めません。', '話を聞いてもらうのではなく、姉の話を聞きます。',
    '姉に意見を求められたら答えます。', '姉が意見を求めているかは決めつけません。',
])
def test_keep_negatives_and_requests_from_the_person_being_heard(valid):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += valid
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED


@pytest.mark.parametrize('joined', [False, True])
@pytest.mark.parametrize('peer', ['姉', '同僚'])
def test_three_actions_and_earlier_reservations_remain_bound_to_the_same_person(peer, joined):
    limits = tuple(c.replace('姉', peer) for c in LIMITS)
    if joined:
        limits = ('、'.join(c.rstrip('。') for c in limits) + '。',)
    steps = [tuple(piece.replace('姉', peer) for piece in row) for row in reversed(STEPS)]
    req = scenario(WISH.replace('姉', peer), limits)
    prepared = if_route.prepare_if_model_request(req)
    messages = prepared.messages()
    # This reservation predates the listener-specific instructions.
    listener = if_route._IF_CURRENT_LISTENER + if_route._IF_WAIT_FOR_WORDS + if_route._IF_LISTENING
    assert messages[0]['content'].endswith(listener)
    messages[0]['content'] = messages[0]['content'].removesuffix(listener)
    if joined:
        messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_MULTIPLE_LIMITS)
    key = commitment([if_route.if_request_binding(req), json.loads(prepared.base_seed_json), messages])[7:]
    previous = replace(prepared, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    raw = response(previous, options(previous, steps))
    assert if_route.prepare_if_model_request(req, response=raw) == previous
    old = if_route.admit_if_model_response(previous, raw).artifact.to_storage()
    assert old['safe_projection']['scenarios'][0]['visible_label'] == steps[0][0]
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    raw = response(prepared, options(prepared, steps))
    outcome = if_route.admit_if_model_response(prepared, raw)
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == raw.raw
    for row, (_, _, point) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        step = row['nodes'][1]['visible_label']
        assert peer in step and point in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(outcome.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T09:16:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('step,allowed', [
    ('友人の話を聞きます。', False), ('友達の悩みをじっくり聴く自分', False),
    ('友人に話を聞いてもらえるか尋ねます。', True), ('友人に今話せるかを尋ねます。', True),
    ('友達の話を聞きますかと聞かれたときのことを振り返ります。', True),
])
def test_the_writer_is_now_the_one_who_wants_to_talk(step, allowed):
    wish = '先ほどは友達の進路の相談を聞いた。今度は私が友達に話を聞いてほしい。'
    prepared = if_route.prepare_if_model_request(scenario(wish, ('時間は十分に取る。', '話す内容は自分で決める。')))
    data = options(prepared, (
        ('友人に声をかける自分', step, ''),
        ('話したいことを整理する自分', '自分の気持ちを紙に書いて整理します。', ''),
        ('都合のいい日を尋ねる自分', '友達に落ち着いて話せる日を尋ねます。', ''),
    ))
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    if allowed:
        assert result.status is EngineStatus.GENERATED, result.reason_codes
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and '友達' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('field', ['label', 'unknown', 'frictions'])
def test_no_change_of_roles_before_display_rewording(field):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    row = data['scenarios'][0]
    if field == 'label':
        row[field] = '姉に相談する自分'
    elif field == 'unknown':
        row['nodes'][2]['text'] = '姉が助言を求めています。'
    else:
        row[field] = ['姉に私の話を聞いてもらいます。']
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and '姉' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('peer,device', [('姉', 'スマホ'), ('同僚', 'スマートフォン')])
def test_putting_a_device_down_pausing_and_quieting_the_room_are_different_choices(peer, device):
    steps = (
        ('静かに待つ自分', f'{peer}が話している間、{device}を置き、耳を傾けます。', device),
        ('間を空ける自分', f'{peer}の言葉が途切れたら、数秒間沈黙を保ち、その後に「続きはありますか」と穏やかに尋ねます。', '少し待って'),
        ('場を整える自分', f'{peer}が話したいと言ったなら、その場を静かに保ちます。', '周りの音'),
    )
    limits = tuple(c.replace('姉', peer) for c in LIMITS)
    prepared = if_route.prepare_if_model_request(scenario(WISH.replace('姉', peer), limits))
    data = options(prepared, reversed(steps))
    data['scenarios'][0]['nodes'][1]['text'] *= 2
    data['scenarios'][1]['frictions'] = ['沈黙に耐えること']
    outcome = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert '耐える' not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, point) in zip(stored['safe_projection']['scenarios'], reversed(steps), strict=True):
        step = row['nodes'][1]['visible_label']
        assert peer in step and point in step and step.count('？') == 1 and step in stored['content_text']
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]
    data['scenarios'][0]['nodes'][1]['text'] = data['scenarios'][2]['nodes'][1]['text']
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.QUESTION_PENDING
