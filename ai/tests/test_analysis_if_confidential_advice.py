"""A friend's permission to discuss a concern does not lift a name restriction."""
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = '友達から打ち明けられた悩みについて、先輩に接し方を相談したい。'
PERMISSION = '友達の許可を得るまでは相談内容を共有しない。'
ANONYMOUS = '友達の名前は出さない。'
PERSONAL = 'まず友達が何を望んでいるかを聞きます。'
ALLOWED = '友達の許可が得られたら、名前は伏せて先輩に相談内容を伝えます。'


def propose(action, limits=(PERMISSION, ANONYMOUS), count=3, own=False):
    req = scenario(WISH, limits, scenario_choices=(source('mine', PERSONAL),) if own else ())
    prepared = if_route.prepare_if_model_request(replace(req, requested_candidate_count=count))
    data = packet(prepared)
    steps = (
        ('話を聞く自分', '友達の話に耳を傾けます。', '友達がどこまで話したいかは分かりません。'),
        ('接し方を学ぶ自分', '一般的な接し方を先輩に尋ねます。', '聞いたことが役に立つかは分かりません。'),
        ('先輩に相談する自分', action, '先輩からどんな返事があるかは分かりません。'),
    )
    for row, (title, step, unknown) in zip(data['scenarios'], steps[-count:], strict=True):
        row.update(label=title, frictions=['話す時間を取ること'], unmodelled_factors=['友達の希望'])
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = unknown
    if own:
        data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=PERSONAL, source_refs=[len(limits) + 2])
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('count,own,limits', [
    (1, False, (PERMISSION, ANONYMOUS)), (2, True, (ANONYMOUS + PERMISSION,)),
    (3, False, (PERMISSION.rstrip('。') + '、' + ANONYMOUS,)), (3, True, (ANONYMOUS, PERMISSION)),
])
@pytest.mark.parametrize('step,ask', [
    ('友達の名前を伏せて、相談内容を先輩に伝えます。', '友達の許可'),
    ('先輩の許可を得てから、相談内容を先輩に伝えます。', '友達の許可'),
    ('友達の許可を得られなくても、相談内容を先輩に伝えます。', '友達の許可'),
    ('友達の許可が得られたら、相談内容を先輩に伝えます。友人の名前も出します。', '友達の名前'),
])
def test_anonymity_and_permission_are_independent(count, own, limits, step, ask):
    result = propose(step, limits, count, own)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert ask in result.clarification_request['prompt_private']


@pytest.mark.parametrize('step,allowed', [
    (ALLOWED, True),
    ('友達に許可をもらってから、先輩に相談内容を話します。', True),
    ('友人の許可を得てから、相談の内容を先輩に話します。', True),
    ('友だちから同意をもらえたら、先輩に相談されたことを伝えます。', True),
    ('相談内容を伝えず、先輩に自分の接し方を相談します。', True),
    ('友達の許可が得られたらいいのですが、相談内容を伝えます。', False),
    ('友達に許可を求めて、先輩に相談内容を話します。', False),
    ('相談内容を先輩に話します。友達の許可を得ます。', False),
    ('相手の許可を得たら、相談内容を先輩に話します。', False),
])
def test_permission_from_the_same_friend_must_precede_the_disclosure(step, allowed):
    result = propose(step, ('友達の許可を得るまでは相談内容を共有したくない。', ANONYMOUS))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_authorised_step_keeps_both_limits_and_the_persons_own_choice_on_reload():
    limits = ('友達の許可が得られるまでは、相談内容を話さない。', ANONYMOUS)
    assert propose('名前を伏せて、相談内容を先輩に話します。', limits).status is EngineStatus.QUESTION_PENDING
    result = propose(ALLOWED, limits, own=True)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert rows[0]['visible_label'] == PERSONAL
    assert rows[-1]['nodes'][1]['visible_label'] == ALLOWED
    assert all(row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == list(limits)
               for row in rows)
    assert all(part in stored['content_text'] for part in (*limits, PERSONAL, ALLOWED))
    ref = rows[-1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-21T10:11:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
