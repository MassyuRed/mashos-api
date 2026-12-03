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
