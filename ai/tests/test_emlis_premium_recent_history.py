import json

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import THREE, _question_only, natural_questions
from test_emlis_natural_reply_application import _active_application_owner, insert_past
from test_emlis_q2_application import answer, run
from test_emlis_q3_application import qdb


@pytest.mark.parametrize('elapsed', [0, 1])
def test_premium_reply_uses_only_strictly_earlier_related_records(natural_questions, qdb, monkeypatch, elapsed):
    event = '班の案内図を作って、入口に置くことになった'
    current = event + 'ので、初めての人が迷わず入れるといいなと思いました。'
    other = event + 'と聞いて、取り替えの負担が大きくなりそうで不安でした。'
    user, draft, _, _ = natural_questions(tier='premium', memo=current)
    other_id = insert_past(qdb, user, other)
    ordered_id = '00000000-0000-0000-0001-' + other_id[-12:]
    current_at = qdb.query('select created_at::text from public.emotions where id=$1', [draft])['rows'][0]['created_at']
    assert 'code' not in qdb.query(
        "update public.emotions set id=$2,created_at=$3::timestamp-($4::int*interval '1 second') where id=$1",
        [other_id, ordered_id, current_at, elapsed])
    neutral = '入口の案内図が、初めて来る方の助けになるといいですね。'
    with_history = ('前の記録では案内図の取り替えに不安もありましたね。'
                    '今回は初めての方が迷わずに入れることを願っているのですね。')
    calls = []

    def provider(request):
        writer = json.loads(request.content)['messages'][-1]['content']
        calls.append(writer)
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': with_history if other in writer else neutral}},
        ]})

    source = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(provider))
    owner = _active_application_owner(monkeypatch, source, 'paid')
    owner.kokoro_comparison_source = None
    result = run(owner.start(user, draft))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 0
    writer, = calls
    assert current in writer
    assert (other in writer) == bool(elapsed)
    saved = run(owner.store.read(user, input_id=draft))
    assert [guard[0] for guard in saved['thread']['data']['context_guards']] == ([ordered_id] if elapsed else [])
    assert result['current_observation']['text'] == (with_history if elapsed else neutral)
    if not elapsed:
        assert 'code' not in qdb.query('update public.emotions set memo=$2 where id=$1', [ordered_id, other+'追記。'])
    assert run(owner.get(user, draft))['current_observation'] == result['current_observation']
    assert len(calls) == 1


def test_premium_stop_after_an_answer_reloads_only_strictly_earlier_records(natural_questions, qdb):
    user, draft, service, writes = natural_questions(tier='premium', memo=THREE)
    service.paid_question_policy = True
    other = '褒められた。入口に置く案内図について、昨日説明を聞いた。'
    other_id = insert_past(qdb, user, other)
    ordered_id = '00000000-0000-0000-0001-' + other_id[-12:]
    assert 'code' not in qdb.query('update public.emotions set id=$2 where id=$1', [other_id, ordered_id])

    initial = run(service.start(user, draft))
    _question_only(initial)
    answered = run(answer(service, user, initial, 'その時は重かった。'))
    assert answered['state'] == 'AWAITING_CONTINUE' and answered['current_observation'] is None
    assert not writes
    assert 'code' not in qdb.query('update public.emotions set created_at=(select created_at '
        'from public.emotions where id=$1) where id=$2', [draft, ordered_id])

    finished = run(service.action(user, answered['thread_id'], action='stop',
        expected_revision=answered['revision'], idempotency_key='stop-after-prior-timestamp-change'))
    assert finished['state'] == 'COMPLETED' and finished['issued_count'] == 1
    assert finished['current_observation']['text'] == 'その時は重かったのですね。'
    assert len(writes) == 1 and writes[-1]['past_user_records'] == []
    assert writes[-1]['current_answers'][0]['text'] == 'その時は重かった。'
    assert run(service.get(user, draft))['current_observation'] == finished['current_observation']
