"""The ordinary Premium thread composes only revocable map evidence."""
import json
from uuid import uuid4

import httpx
import pytest

import analysis_cumulative_service as maps
import analysis_merge_wire as wire
import analysis_model_source as map_model
import emlis_thread_store
import emlis_watashi_map_context as map_context
import kokoro_weather_service as kokoro
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_analysis_v24_direct_capacity_recovery import bind_reply
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import run


POSITIVE = '交換部品が店頭受取の対象だった'
NEGATIVE = '交換部品が店頭受取の対象ではなかった'
TARGET = '手回し時計'
HISTORY = '修理教室で手回し時計を直す練習をしました。'
BODY = '買ったときの気持ちを聞かせてくださって、ありがとうございます。'
MAP_LINE = (f'今回の「{POSITIVE}」という理由は、前に{TARGET}を買ったときの記録にもありましたね。'
            '今回も、その条件が選ぶときに大事だったことがEmlisに伝わってきました。')


def _save_map(owner, monkeypatch):
    def complete(request):
        body = json.loads(request.content)
        _, phase, packet = bind_reply(body['messages'])
        if phase == 'PLAN':
            from analysis_plan_source_choices import restore_view
            messages = body['messages']
            expanded = wire.legacy_messages(messages) if wire.is_compact(messages) else messages
            restored, _, _ = restore_view(json.loads(expanded[1]['content']))
            selected = [node for node, field in zip(packet['nodes'], restored['fields'], strict=True)
                        if field['field_path'] == 'memo_action']
            packet['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(selected, 1)]
        elif phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role="assistant", content=wire.compact_json(packet)))]))

    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')

    async def no_notice(*args, **kwargs):
        pass

    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', no_notice)
    source = map_model.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=map_model.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, transport=httpx.MockTransport(complete))
    report = run(maps.ensure_map(owner, model_source=source))
    assert report['report_id'], report
    return report['report_id']


@pytest.fixture
def mapped_thread(choice_sql_source, monkeypatch):
    db = choice_sql_source
    owner, current, earlier, later = (str(uuid4()) for _ in range(4))
    for query, params in (
        ('alter table public.emotions add column is_secret boolean not null default false', []),
        ('insert into auth.users values ($1)', [owner]),
        ("insert into public.profiles values ($1,'premium')", [owner]),
    ):
        assert 'code' not in db.query(query, params)

    def insert(rid, back, memo, action, emotion):
        result = db.query("insert into public.emotions values ($1,$2,(clock_timestamp() - $3::interval) at time zone 'UTC',"
                          "$4,$5,array['生活'],array[$6::text],$7,false)", [rid, owner, back, memo, action, emotion,
                          json.dumps([dict(type=emotion, strength='medium')], ensure_ascii=False)])
        assert 'code' not in result, result

    insert(earlier, '2 hours', HISTORY, f'{POSITIVE}ので、私は{TARGET}を買いました。', '喜び')
    insert(later, '1 hour', '', f'{NEGATIVE}ので、私は{TARGET}を買いませんでした。', '不安')
    report = _save_map(owner, monkeypatch)
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', db.rpc)
    requests = []

    async def get(path, *, params, timeout, read_retry_count):
        assert params['user_id'] == 'eq.' + owner and read_retry_count == 0
        requests.append(path)
        if path.endswith('/analysis_observed_artifacts'):
            assert params['id'] == 'eq.' + report and params['limit'] == '1'
            result = db.query("select id,user_id,source_profile,private_evidence->>'projection_of' as projection_of,"
                              "private_evidence#>'{graph,nodes}' as nodes from public.analysis_observed_artifacts "
                              'where user_id=$1 and id=$2', [owner, report])
        else:
            assert params['is_secret'] == 'eq.false' and params['limit'] == '3'
            ids = params['id'].removeprefix('in.(').removesuffix(')').split(',')
            assert set(ids) == {earlier, later, current}
            result = db.query('select id,user_id,created_at,memo,memo_action,is_secret from public.emotions '
                              'where user_id=$1 and id=any($2::uuid[]) and not is_secret', [owner, ids])
        return httpx.Response(200, json=result['rows'])

    async def fetch(user, start, end, now, *, record_id=None, current_id=None, **_):
        assert user == owner and current_id == current
        params = [owner, end.isoformat(), current]
        clause = ''
        if record_id:
            assert record_id == later
            clause = ' and (id=$3 or id=$4)'
            params.append(record_id)
        return db.query("select id,user_id,created_at,emotion_details,to_json(emotions) as emotions,is_secret "
                        "from public.emotions where user_id=$1 and (created_at < $2::timestamptz at time zone 'UTC' or id=$3) "
                        'and not is_secret' + clause, params)['rows']

    monkeypatch.setattr('supabase_client.sb_get', get)
    monkeypatch.setattr(map_context, 'sb_get', get)
    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        return NaturalReply(BODY, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    service = _active_application_owner(monkeypatch, provider, None)
    service.natural_questions_enabled = False
    service.natural_meaning_profile = None
    return db, owner, current, earlier, later, report, insert, service, calls, requests


@pytest.mark.parametrize('variant', ['matched', 'opposite-choice', 'different-condition', 'qualified', 'other-person',
                                     'plus', 'private-before', 'private-on-save', 'after-current'])
def test_initial_premium_reply_uses_only_the_matching_preexisting_map(mapped_thread, monkeypatch, variant):
    db, owner, current, earlier, later, report, insert, service, calls, requests = mapped_thread
    action = f'{POSITIVE}ので、私は{TARGET}を買った。'
    memo = HISTORY + '少しほっとしました。'
    if variant == 'opposite-choice':
        action = action.replace('買った', '買わなかった')
    if variant == 'different-condition':
        action = action.replace(POSITIVE, '箱に収まった')
    if variant == 'qualified':
        memo = '交換部品が理由だったわけではない。'
    if variant == 'other-person':
        action = action.replace('私は', '姉は')
    if variant == 'plus':
        db.query("update public.profiles set subscription_tier='plus' where id=$1", [owner])
    if variant == 'private-before':
        db.query('update public.emotions set is_secret=true where id=$1', [earlier])
    insert(current, '30 seconds' if variant == 'after-current' else '0 seconds', memo, action, '平穏')
    if variant == 'private-on-save':
        commit = service.store.commit

        async def hide_when_saving(user, snapshot, next_state, events, **kwargs):
            if any(event['payload'].get('watashi_map_reception') for event in events):
                db.query('update public.emotions set is_secret=true where id=$1', [earlier])
            return await commit(user, snapshot, next_state, events, **kwargs)

        monkeypatch.setattr(service.store, 'commit', hide_when_saving)

    created = run(service.start(owner, current))
    assert created['state'] == 'COMPLETED', created
    saved = run(service.store.read(owner, input_id=current))
    observation = next(event['payload'] for event in saved['events'] if event['kind'] == 'OBSERVATION')
    assert len(calls) == 1 and observation['text'] == BODY
    assert 'watashi_map' not in json.dumps(calls, ensure_ascii=False)
    text = created['current_observation']['text']
    if variant == 'matched':
        assert MAP_LINE in text and MAP_LINE in created['timeline'][0]['text']
        assert report == observation['watashi_map_reception']['binding']['report_id']
        assert observation['kokoro_comparison']['source_id'] == later
        assert '不安' in text and '平穏' in text
        prior = next(record for record in calls[0]['past_user_records'] if record['input_id'] == earlier)
        assert prior['original']['memo'] == HISTORY
        assert report not in json.dumps(created, ensure_ascii=False)
    else:
        assert MAP_LINE not in text
        assert ('watashi_map_reception' in observation) == (variant == 'private-on-save')
        if variant in {'qualified', 'other-person', 'plus', 'after-current'}:
            assert not requests
    assert run(service.get(owner, current)) == created
    assert len(calls) == 1


@pytest.mark.parametrize('change', ['visibility', 'edit', 'delete', 'plan', 'current-map'])
def test_saved_map_reception_is_revoked_without_regeneration(mapped_thread, monkeypatch, change):
    db, owner, current, earlier, _, report, insert, service, calls, requests = mapped_thread
    insert(current, '0 seconds', HISTORY, f'{POSITIVE}ので、私は{TARGET}を買った。', '平穏')
    created = run(service.start(owner, current))
    assert MAP_LINE in created['current_observation']['text']
    assert run(service.get(owner, current)) == created
    if change == 'visibility':
        db.query('update public.emotions set is_secret=true where id=$1', [earlier])
    elif change == 'edit':
        db.query("update public.emotions set memo_action='窓を閉めた。' where id=$1", [earlier])
    elif change == 'delete':
        db.query('delete from public.emotions where id=$1', [earlier])
    elif change == 'plan':
        db.query("update public.profiles set subscription_tier='plus' where id=$1", [owner])
    else:
        assert _save_map(owner, monkeypatch) != report
    reopened = run(service.get(owner, current))
    assert reopened['revision'] == created['revision']
    assert MAP_LINE not in json.dumps(reopened, ensure_ascii=False)
    if change in {'visibility', 'current-map'}:
        assert BODY in reopened['current_observation']['text'] and '不安' in reopened['current_observation']['text']
    assert len(calls) == 1
    assert requests.count('/rest/v1/analysis_observed_artifacts') == 1


ANSWER_MAP_LINE = (f'「{POSITIVE}」と答えてくれて、今回の理由がEmlisにも伝わりました。'
                   f'前に{TARGET}を買ったときの記録にも、同じ条件が選ぶ理由として残っていましたね。')


@pytest.mark.parametrize('variant', ['matches-new-reason', 'matches-original', 'contradicts-choice',
    'changes-reason', 'different-subject', 'third-person', 'edited', 'deleted', 'private', 'replaced', 'other-owner'])
def test_premium_saved_answer_uses_only_bound_current_map_evidence(mapped_thread, monkeypatch, variant):
    db, owner, current, earlier, later, report, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    action = f'私は{TARGET}を買いました。'
    answer_text = f'{POSITIVE}ので、私は{TARGET}を買いました。'
    if variant in {'matches-original', 'changes-reason'}:
        action = f'{POSITIVE}ので、私は{TARGET}を買った。'
    if variant == 'contradicts-choice':
        answer_text = f'{NEGATIVE}ので、私は{TARGET}を買いませんでした。'
    if variant == 'changes-reason':
        answer_text = answer_text.replace(POSITIVE, '棚に入った')
    if variant == 'different-subject':
        answer_text = answer_text.replace(TARGET, '修理の工具')
    if variant == 'third-person':
        answer_text = answer_text.replace('私は', '姉は')
    insert(current, '0 seconds', HISTORY + '褒められたのに、嬉しくなかった。', action, '平穏')
    opened = run(service.start(owner, current))
    assert opened['state'] == 'AWAITING_ANSWER', opened
    question = opened['pending_question']
    finished = run(service.answer(owner, opened['thread_id'], question_id=question['question_id'],
        expected_revision=opened['revision'], idempotency_key='map-answer', answer_text=answer_text))
    assert finished['state'] == 'COMPLETED', finished
    assert finished['answer_saved'] and finished['issued_count'] == 1 and not finished['pending_question']
    assert run(service.get(owner, current)) == finished
    observation = finished['current_observation']
    stored = run(service.store.read(owner, input_id=current))
    payload = next(event['payload'] for event in stored['events'] if event['id'] == observation['event_id'])
    [saved_answer] = (event for event in finished['timeline'] if event['kind'] == 'ANSWER')
    assert saved_answer['question_id'] == question['question_id']
    assert saved_answer['text'] == answer_text
    assert len(calls) == 2
    [writer_answer] = calls[-1]['current_answers']
    assert writer_answer['question_id'] == question['question_id'] and writer_answer['text'] == answer_text
    assert ANSWER_MAP_LINE not in json.dumps(calls, ensure_ascii=False)
    assert report not in json.dumps(finished, ensure_ascii=False)
    assert payload['kokoro_comparison']['source_id'] == later
    assert '不安' in observation['text'] and '平穏' in observation['text']
    if variant in {'contradicts-choice', 'changes-reason', 'different-subject', 'third-person'}:
        assert 'watashi_map_reception' not in payload
        assert '同じ条件が選ぶ理由として残っていましたね' not in observation['text']
        return

    assert ANSWER_MAP_LINE in observation['text'], payload
    assert payload['text'] == BODY
    [answer_ref] = payload['watashi_map_reception']['answer_refs']
    assert answer_ref[:2] == [saved_answer['event_id'], question['question_id']]
    prior = next(row for row in calls[-1]['past_user_records'] if row['input_id'] == earlier)
    assert prior['original']['memo'] == HISTORY

    if variant in {'matches-new-reason', 'matches-original'}:
        replayed = run(service.answer(owner, opened['thread_id'], question_id=question['question_id'],
            expected_revision=opened['revision'], idempotency_key='map-answer', answer_text=answer_text))
        assert replayed['current_observation'] == observation and len(calls) == 2
        return
    if variant == 'edited':
        assert 'code' not in db.query("update public.emotions set memo_action='手を洗った。' where id=$1", [earlier])
    elif variant == 'deleted':
        assert 'code' not in db.query('delete from public.emotions where id=$1', [earlier])
    elif variant == 'private':
        assert 'code' not in db.query('update public.emotions set is_secret=true where id=$1', [earlier])
    elif variant == 'replaced':
        assert _save_map(owner, monkeypatch) != report
    else:
        stranger = str(uuid4())
        assert 'code' not in db.query('insert into auth.users values ($1)', [stranger])
        assert 'code' not in db.query('update public.emotions set user_id=$2 where id=$1', [earlier, stranger])
    reopened = run(service.get(owner, current))
    assert reopened['revision'] == finished['revision']
    assert ANSWER_MAP_LINE not in json.dumps(reopened, ensure_ascii=False)
    assert len(calls) == 2
    if variant in {'private', 'replaced'}:
        assert BODY in reopened['current_observation']['text'] and '不安' in reopened['current_observation']['text']


@pytest.mark.parametrize('reason_from_answer', [True, False], ids=['reason-in-second-answer', 'reason-in-original'])
def test_premium_map_reception_keeps_the_two_saved_question_and_answer_pairs(mapped_thread, reason_from_answer):
    db, owner, current, earlier, _, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    memo = HISTORY + '褒められたのに、嬉しくなかった。誘われたのに、悲しかった。'
    action = f'私は{TARGET}を買いました。'
    if not reason_from_answer:
        action = f'{POSITIVE}ので、{action}'
    insert(current, '0 seconds', memo, action, '平穏')
    opened = run(service.start(owner, current))
    question_one = opened['pending_question']['question_id']
    thread = opened['thread_id']
    first_text = 'その時は重かった。'
    first = run(service.answer(owner, thread, question_id=question_one, expected_revision=opened['revision'],
        idempotency_key='map-first', answer_text=first_text))
    assert first['state'] == 'AWAITING_CONTINUE', first
    assert ANSWER_MAP_LINE not in first['current_observation']['text']
    assert (MAP_LINE in first['current_observation']['text']) is not reason_from_answer
    continued = run(service.action(owner, thread, action='continue', expected_revision=first['revision'],
        idempotency_key='map-continue'))
    question_two = continued['pending_question']['question_id']
    assert question_one != question_two
    second_text = f'{POSITIVE}ので、私は{TARGET}を買いました。' if reason_from_answer else 'その時は怖かった。'
    finished = run(service.answer(owner, thread, question_id=question_two, expected_revision=continued['revision'],
        idempotency_key='map-second', answer_text=second_text))
    assert finished['state'] == 'COMPLETED' and finished['issued_count'] == 2
    text = finished['current_observation']['text']
    assert (ANSWER_MAP_LINE if reason_from_answer else MAP_LINE) in text
    if not reason_from_answer:
        assert ANSWER_MAP_LINE not in text
    assert run(service.get(owner, current)) == finished
    saved_pairs = [(item['question_id'], item['text']) for item in finished['timeline'] if item['kind'] == 'ANSWER']
    assert saved_pairs == [(question_one, first_text), (question_two, second_text)]
    if not reason_from_answer:
        db.query('update public.emotions set is_secret=true where id=$1', [earlier])
        reopened = run(service.get(owner, current))
        assert reopened['revision'] == finished['revision']
        assert MAP_LINE not in reopened['current_observation']['text']
        assert [(item['question_id'], item['text']) for item in reopened['timeline']
                if item['kind'] == 'ANSWER'] == saved_pairs
    assert len(calls) == 3


@pytest.mark.parametrize('ending', ['answer', 'skip'])
def test_premium_keeps_the_saved_graph_when_map_evidence_is_revoked(mapped_thread, ending):
    db, owner, current, earlier, later, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    insert(current, '0 seconds', HISTORY + '褒められたのに、嬉しくなかった。誘われたのに、悲しかった。',
        f'{POSITIVE}ので、私は{TARGET}を買いました。', '平穏')
    opened = run(service.start(owner, current))
    thread = opened['thread_id']
    first_question = opened['pending_question']['question_id']
    first_text = 'その時は重かった。'
    first = run(service.answer(owner, thread, question_id=first_question, expected_revision=opened['revision'],
        idempotency_key='revoked-map-first', answer_text=first_text))
    assert first['state'] == 'AWAITING_CONTINUE'
    assert MAP_LINE in first['current_observation']['text'] and '不安' in first['current_observation']['text']
    continued = run(service.action(owner, thread, action='continue', expected_revision=first['revision'],
        idempotency_key='revoked-map-continue'))
    second_question = continued['pending_question']['question_id']
    assert 'code' not in db.query('update public.emotions set is_secret=true where id=$1', [earlier])
    expected_answers = [(first_question, first_text)]
    if ending == 'answer':
        second_text = 'その時は怖かった。'
        finished = run(service.answer(owner, thread, question_id=second_question, expected_revision=continued['revision'],
            idempotency_key='revoked-map-second', answer_text=second_text))
        expected_answers.append((second_question, second_text))
    else:
        finished = run(service.action(owner, thread, action='skip', question_id=second_question,
            expected_revision=continued['revision'], idempotency_key='revoked-map-skip'))

    assert finished['state'] == 'COMPLETED' and finished['issued_count'] == 2
    assert [(event['question_id'], event['text']) for event in finished['timeline']
            if event['kind'] == 'ANSWER'] == expected_answers
    assert MAP_LINE not in finished['current_observation']['text']
    assert '不安' in finished['current_observation']['text'] and '平穏' in finished['current_observation']['text']
    snapshot = run(service.store.read(owner, input_id=current))
    observation_id = finished['current_observation']['event_id']
    payload = next(event['payload'] for event in snapshot['events'] if event['id'] == observation_id)
    assert 'watashi_map_reception' not in payload
    assert payload['kokoro_comparison']['source_id'] == later
    assert run(service.get(owner, current)) == finished
    assert len(calls) == 3


def test_premium_first_unanswered_skip_uses_the_original_reply_path(mapped_thread):
    _, owner, current, _, _, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    insert(current, '0 seconds', HISTORY + '褒められたのに、嬉しくなかった。',
        f'{POSITIVE}ので、私は{TARGET}を買いました。', '平穏')
    opened = run(service.start(owner, current))
    assert opened['state'] == 'AWAITING_ANSWER'
    skipped = run(service.action(owner, opened['thread_id'], action='skip',
        question_id=opened['pending_question']['question_id'], expected_revision=opened['revision'],
        idempotency_key='first-skip'))
    assert skipped['state'] == 'COMPLETED' and not skipped['answer_saved']
    assert skipped['current_observation']['text'] == BODY
    assert run(service.get(owner, current)) == skipped
    assert len(calls) == 2
