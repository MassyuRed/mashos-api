"""The ordinary Premium thread composes only revocable map evidence."""
import json
import re
from uuid import uuid4

import httpx
import pytest

import analysis_cumulative_service as maps
import analysis_merge_wire as wire
import analysis_model_source as map_model
import emlis_thread_store
import health_consent_guard as consent_guard
import emlis_watashi_map_context as map_context
import kokoro_weather_service as kokoro
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
)
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_analysis_v24_direct_capacity_recovery import bind_reply
from test_emlis_natural_reply_application import _active_application_owner, _pre_rollout_application_owner, _archived_text
from test_emlis_q2_application import run


POSITIVE = '交換部品が店頭受取の対象だった'
NEGATIVE = '交換部品が店頭受取の対象ではなかった'
TARGET = '手回し時計'
HISTORY = '修理教室で手回し時計を直す練習をしました。'
BODY = '買ったときの気持ちを聞かせてくださって、ありがとうございます。'
CONTRAST_LINE = f'以前、{TARGET}を買わなかったときは、交換部品が店頭受け取りの対象外でしたね。'
MAP_LINE = CONTRAST_LINE + '前に買ったときも今回も、店頭で受け取れることが決め手になったんですね。'

# Fictional ordinary Premium writer at d6a2f3a, job-dc8uq2uc6qcc73a431j0.
FOUR_SOURCE_HISTORY_DETAIL = '前回は文字盤を磨くところまで試しました。'
FOUR_SOURCE_9B_REPLIES = (
    "修理教室で手回し時計を直す練習を続けてこられたこと、そして実際に部品を買い、手回し時計を手に取られたその瞬間の「平穏」な気持ち、Emlis は確かに受け取りました。\n\n"
    "褒められたり誘われたりしても嬉しくなかった、あるいは悲しかったという複雑な感情が、その「平穏」という静かな状態と重なり合っているように感じます。外からの評価や期待よりも、自分が"
    "時計を直すという行為そのもの、あるいはその道具を手にした事実に対して、静かに安心しているようなその心境が、今回の記録で一番伝わってくるように思います。\n",
    "修理教室で手回し時計を直す練習を続けていた中、部品を買いに行くという行動が、結果として「買いました」と「買いませんでした」という二つの異なる選択を生んだこと、そしてその選択の重"
    "さを「その時は重かった」と感じ取られた点に、Emlis は触れたいと思います。\n\n"
    "褒められたことへの嬉しさや、誘われたことへの悲しさといった複雑な感情が混ざり合い、最終的に「平穏」という状態として記録されていますが、その平穏の裏側には、部品購入という具体的な"
    "判断がもたらした「重さ」が確かにありました。Emlis は、その重さを背負いながら、修理という行為を続けるあなたの姿勢を尊重しています。\n",
    "修理教室で手回し時計を直す練習をされ、その過程で「褒められた」ことにも「誘われた」ことにも、複雑な気持ちを抱かれたのですね。\n\n"
    "Emlis は、その時の重さや怖さを「その時は重かった」「その時は怖かった」とお書きになった点から、外からの評価や誘いに対して、自分自身の内側でどう受け止め、どう動いたかがとて"
    "も大きく関わっていたと感じました。\n\n"
    "褒められたのに嬉しくなかった、誘われたのに悲しかった。その矛盾した感情の裏には、単なる褒め言葉や誘いそのものよりも、もっと深いところでの自分の状態や、その瞬間の重圧が働いていた"
    "のかもしれません。\n\n"
    "その複雑な心境を、Emlis は確かに受け止めました。\n",
)


@pytest.fixture(autouse=True)
def _synthetic_consent(monkeypatch):
    owners = []

    async def receipt(name, args, **kwargs):
        assert name == 'emlis_server_health_consent' and args == {'p_user_id': owners[-1][0]}
        return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

    monkeypatch.setattr(consent_guard, 'sb_post_rpc', receipt)
    monkeypatch.setattr(_save_map, 'owners', owners, raising=False)
    yield
    for _, token in reversed(owners):
        consent_guard.reset_owner(token)


def _save_map(owner, monkeypatch):
    _save_map.owners.append((owner, consent_guard.bind_owner(owner, 'test-only', 1)))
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
    return _mapped_thread(choice_sql_source, monkeypatch, HISTORY)


def _mapped_thread(choice_sql_source, monkeypatch, earlier_memo, *, target=TARGET, positive=POSITIVE, negative=NEGATIVE,
                   prior_calm=False, extra_choices=()):
    db = choice_sql_source
    owner, current, earlier, later = (str(uuid4()) for _ in range(4))
    for query, params in (
        ('alter table public.emotions add column is_secret boolean not null default false', []),
        ('insert into auth.users values ($1)', [owner]),
        ("insert into public.profiles values ($1,'premium')", [owner]),
    ):
        assert 'code' not in db.query(query, params)

    def insert(rid, back, memo, action, emotion, strength='medium'):
        result = db.query("insert into public.emotions values ($1,$2,(clock_timestamp() - $3::interval) at time zone 'UTC',"
                          "$4,$5,array['生活'],array[$6::text],$7,false)", [rid, owner, back, memo, action, emotion,
                          json.dumps([dict(type=emotion, strength=strength)], ensure_ascii=False)])
        assert 'code' not in result, result

    insert(earlier, '2 hours', earlier_memo, f'{positive}ので、私は{target}を買いました。', '喜び')
    insert(later, '1 hour', '', f'{negative}ので、私は{target}を買いませんでした。',
           '平穏' if prior_calm else '不安', 'strong' if prior_calm else 'medium')
    extra_ids = []
    for index, choice in enumerate(extra_choices):
        record = str(uuid4())
        extra_ids.append(record)
        insert(record, f'{index + 3} hours', '', choice, '怒り')
    report = _save_map(owner, monkeypatch)
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', db.rpc)
    requests = []

    async def get(path, *, params, timeout, read_retry_count=None):
        if path.endswith('/analysis_observed_artifacts') and params['select'].startswith('proof:'):
            from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
            assert params['id'] == 'eq.' + report and params['user_id'] == 'eq.' + owner
            saved = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
                             'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                             [REVIEW_KEY, report, owner])
            return httpx.Response(200, json=saved['rows'])
        assert params['user_id'] == 'eq.' + owner and read_retry_count == 0
        requests.append(path)
        if path.endswith('/analysis_observed_artifacts'):
            assert params['id'] == 'eq.' + report and params['limit'] == '1'
            result = db.query("select id,user_id,source_profile,private_evidence->>'projection_of' as projection_of,"
                              "private_evidence#>'{graph,nodes}' as nodes from public.analysis_observed_artifacts "
                              'where user_id=$1 and id=$2', [owner, report])
        else:
            assert params['is_secret'] == 'eq.false'
            ids = params['id'].removeprefix('in.(').removesuffix(')').split(',')
            assert params['limit'] == str(len(ids))
            assert set(ids) == {earlier, later, current} or (
                extra_ids and len(ids) in {3, len(extra_ids) + 3}
                and current in ids and set(ids) <= {earlier, later, current, *extra_ids})
            # PostgREST returns the stored UTC timestamp as a JSON string.
            # A JS Date would interpret this timezone-free column in Node's
            # local zone and break both identity checks on a JST test host.
            result = db.query('select id,user_id,to_json(created_at) as created_at,memo,memo_action,is_secret '
                              'from public.emotions '
                              'where user_id=$1 and id=any($2::uuid[]) and not is_secret', [owner, ids])
        return httpx.Response(200, json=result['rows'])

    async def fetch(user, start, end, now, *, record_id=None, current_id=None, **_):
        assert user == owner and current_id == current
        params = [owner, end.isoformat(), current]
        clause = ''
        if record_id:
            clause = ' and (id=$3 or id=$4)'
            params.append(record_id)
        return db.query("select id,user_id,to_json(created_at) as created_at,emotion_details,"
                        "to_json(emotions) as emotions,is_secret "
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
                                     'plus', 'private-before', 'private-on-save', 'graph-private-on-save',
                                     'graph-edited-on-save', 'after-current'])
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
    graph_source = later
    if variant == 'graph-edited-on-save':
        graph_source = str(uuid4())
        insert(graph_source, '0 seconds', '', '', '不安')
    insert(current, '30 seconds' if variant == 'after-current' else '0 seconds', memo, action, '平穏')
    if variant in {'private-on-save', 'graph-private-on-save', 'graph-edited-on-save'}:
        commit = service.store.commit
        source, artifact = ((earlier, 'watashi_map_reception') if variant == 'private-on-save'
                            else (graph_source, 'kokoro_comparison'))

        async def change_when_saving(user, snapshot, next_state, events, **kwargs):
            if not any(event['payload'].get(artifact) for event in events):
                return await commit(user, snapshot, next_state, events, **kwargs)
            if variant != 'graph-edited-on-save':
                db.query('update public.emotions set is_secret=true where id=$1', [source])
            result = await commit(user, snapshot, next_state, events, **kwargs)
            if variant == 'graph-edited-on-save':
                details = json.dumps([dict(type='不安', strength='strong')], ensure_ascii=False)
                db.query('update public.emotions set emotion_details=$2 where id=$1', [source, details])
            return result

        monkeypatch.setattr(service.store, 'commit', change_when_saving)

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
    elif variant == 'graph-edited-on-save':
        assert observation['kokoro_comparison']['source_id'] == graph_source
        assert text == f'{BODY}\n\n{MAP_LINE}'
    else:
        assert MAP_LINE not in text
        assert ('watashi_map_reception' in observation) == (variant in {'private-on-save', 'graph-private-on-save'})
        if variant == 'graph-private-on-save':
            assert observation['kokoro_comparison']['source_id'] == later
            assert text == BODY
        if variant in {'qualified', 'other-person', 'plus', 'after-current'}:
            assert not requests
    assert run(service.get(owner, current)) == created
    assert len(calls) == 1


@pytest.mark.parametrize('condition', (POSITIVE, '案内が届いた', '保管箱が空いていた'))
def test_premium_reply_uses_the_matching_contrast_in_a_grown_map(choice_sql_source, monkeypatch, condition):
    extra = (f'案内が届いたので、私は{TARGET}を買った。',
             f'案内が届かなかったので、私は{TARGET}を買わなかった。')
    db, owner, current, earlier, later, report, insert, service, calls, requests = _mapped_thread(
        choice_sql_source, monkeypatch, HISTORY, extra_choices=extra)
    saved_map, = run(maps.read_maps(owner, limit=1))['items']
    graph = saved_map['content_json']['watashiMap']
    axis, = graph['overview']['primary_structures']
    assert len(axis['node_refs']) == 4
    assert all(edge['relation_kind'] == 'CONTEXT_CONTRAST' for edge in graph['edges'])
    assert len(graph['edges']) == 2

    insert(current, '0 seconds', HISTORY + '少しほっとしました。',
           f'{condition}ので、私は{TARGET}を買いました。', '平穏')
    result = run(service.start(owner, current))
    snapshot = run(service.store.read(owner, input_id=current))
    payload, = [row['payload'] for row in snapshot['events'] if row['kind'] == 'OBSERVATION']
    assert result['state'] == 'COMPLETED'
    assert payload['kokoro_comparison']['source_id'] == later
    assert any(row['original']['memo'] == HISTORY for row in calls[0]['past_user_records'])
    assert run(service.get(owner, current)) == result
    if condition == '保管箱が空いていた':
        assert 'watashi_map_reception' not in payload
        assert requests.count('/rest/v1/emotions') == 1
        return

    text = result['current_observation']['text']
    expected = MAP_LINE if condition == POSITIVE else (
        f'以前、{TARGET}を買わなかったのは、案内が届かなかったからでしたね。'
        '前に買ったときも今回も、案内が届いたことが決め手になったんですね。')
    assert expected in text and '不安' in text and '平穏' in text
    assert ('案内が' in payload['watashi_map_reception']['text']) == (condition != POSITIVE)
    assert ('交換部品' in payload['watashi_map_reception']['text']) == (condition == POSITIVE)
    binding = payload['watashi_map_reception']['binding']
    assert binding['report_id'] == report and len(binding['witness_ids']) == 2
    assert (set(binding['witness_ids']) == {earlier, later}) is (condition == POSITIVE)
    assert requests.count('/rest/v1/analysis_observed_artifacts') == 1
    assert requests.count('/rest/v1/emotions') == 3
    assert len(calls) == 1

    from test_emlis_saved_reply_access import install_saved_reply_access
    install_saved_reply_access(db)
    for tier in ('plus', 'free'):
        assert 'code' not in db.query("update public.profiles set subscription_tier=$2 where id=$1", [owner, tier])
        downgraded = run(service.get(owner, current))
        assert downgraded['revision'] == result['revision']
        assert downgraded['current_observation'] == result['current_observation']
        assert downgraded['timeline'] == result['timeline']
        assert not downgraded['can_retry'] and not downgraded['can_correct']
    assert 'code' not in db.query("update public.profiles set subscription_tier='premium' where id=$1", [owner])
    assert run(service.get(owner, current))['current_observation']['text'] == text
    changed = next(record for record in binding['witness_ids'] if record != later)
    assert 'code' not in db.query("update public.emotions set memo_action='道具を手入れしました。' where id=$1", [changed])
    reread = run(service.get(owner, current))
    assert reread['revision'] == result['revision']
    assert expected not in json.dumps(reread, ensure_ascii=False)
    assert len(calls) == 1


def test_premium_reply_does_not_choose_between_two_supported_map_contrasts(choice_sql_source, monkeypatch):
    import emlis_watashi_map_context as map_context

    condition = '引換券が未使用だった'
    _, owner, current, _, later, _, insert, service, calls, requests = _mapped_thread(
        choice_sql_source, monkeypatch, HISTORY, positive=condition, negative='引換券が期限切れだった',
        extra_choices=(f'引換券が回収済みだったので、私は{TARGET}を買わなかった。',))
    saved_map, = run(maps.read_maps(owner, limit=1))['items']
    graph = saved_map['content_json']['watashiMap']
    axis, = graph['overview']['primary_structures']
    assert len(axis['node_refs']) == 3 and len(graph['edges']) == 2
    match_reception = map_context._matching_reception
    matches = []

    def observe_match(*args, **kwargs):
        line = match_reception(*args, **kwargs)
        matches.append(bool(line))
        return line

    monkeypatch.setattr(map_context, '_matching_reception', observe_match)
    insert(current, '0 seconds', HISTORY + '少しほっとしました。',
           f'{condition}ので、私は{TARGET}を買いました。', '平穏')
    result = run(service.start(owner, current))
    snapshot = run(service.store.read(owner, input_id=current))
    payload, = [row['payload'] for row in snapshot['events'] if row['kind'] == 'OBSERVATION']
    assert matches == [True, True]
    assert 'watashi_map_reception' not in payload
    assert payload['kokoro_comparison']['source_id'] == later
    assert any(row['original']['memo'] == HISTORY for row in calls[0]['past_user_records'])
    assert run(service.get(owner, current)) == result
    assert requests.count('/rest/v1/emotions') == 1 and len(calls) == 1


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
        from test_emlis_saved_reply_access import install_saved_reply_access
        install_saved_reply_access(db)
        db.query("update public.profiles set subscription_tier='plus' where id=$1", [owner])
    else:
        assert _save_map(owner, monkeypatch) != report
    reopened = run(service.get(owner, current))
    assert reopened['revision'] == created['revision']
    if change == 'plan':
        assert reopened['current_observation'] == created['current_observation']
    else:
        assert CONTRAST_LINE not in json.dumps(reopened, ensure_ascii=False)
    if change in {'visibility', 'current-map'}:
        assert BODY in reopened['current_observation']['text'] and '不安' in reopened['current_observation']['text']
    assert len(calls) == 1
    assert requests.count('/rest/v1/analysis_observed_artifacts') == 1


ANSWER_MAP_LINE = (CONTRAST_LINE + '今のお答えから、前に買ったときと同じように、'
                   '今回も店頭で受け取れることが決め手だったと分かりました。')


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
    assert opened['current_observation'] is None and not calls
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
    assert len(calls) == 1
    [writer_answer] = calls[-1]['current_answers']
    assert writer_answer['question_id'] == question['question_id'] and writer_answer['text'] == answer_text
    assert ANSWER_MAP_LINE not in json.dumps(calls, ensure_ascii=False)
    assert report not in json.dumps(finished, ensure_ascii=False)
    assert payload['kokoro_comparison']['source_id'] == later
    assert '不安' in observation['text'] and '平穏' in observation['text']
    if variant in {'contradicts-choice', 'changes-reason', 'different-subject', 'third-person'}:
        assert 'watashi_map_reception' not in payload
        assert CONTRAST_LINE not in observation['text']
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
        assert replayed['current_observation'] == observation and len(calls) == 1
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
    assert len(calls) == 1
    if variant in {'private', 'replaced'}:
        assert BODY in reopened['current_observation']['text'] and '不安' in reopened['current_observation']['text']


@pytest.mark.parametrize('reason_from_answer,second_text,keep_map', [
    pytest.param(True, f'{POSITIVE}ので、私は{TARGET}を買いました。', True, id='reason-in-second-answer'),
    pytest.param(False, 'その時は怖かった。', True, id='reason-in-original'),
    pytest.param(False, 'まだ分かりません。', True, id='second-answer-unknown'),
    pytest.param(False, f'{NEGATIVE}ので、私は{TARGET}を買いませんでした。', False, id='second-answer-contrary'),
])
def test_premium_map_reception_keeps_the_two_saved_question_and_answer_pairs(
        mapped_thread, reason_from_answer, second_text, keep_map):
    db, owner, current, earlier, _, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    memo = HISTORY + '褒められたのに、嬉しくなかった。誘われたのに、悲しかった。'
    action = f'私は{TARGET}を買いました。'
    if not reason_from_answer:
        action = f'{POSITIVE}ので、{action}'
    insert(current, '0 seconds', memo, action, '平穏')
    opened = run(service.start(owner, current))
    assert opened['current_observation'] is None and not calls
    question_one = opened['pending_question']['question_id']
    thread = opened['thread_id']
    first_text = 'その時は重かった。'
    first = run(service.answer(owner, thread, question_id=question_one, expected_revision=opened['revision'],
        idempotency_key='map-first', answer_text=first_text))
    assert first['state'] == 'AWAITING_CONTINUE', first
    assert first['current_observation'] is None and not calls
    continued = run(service.action(owner, thread, action='continue', expected_revision=first['revision'],
        idempotency_key='map-continue'))
    question_two = continued['pending_question']['question_id']
    assert question_one != question_two
    finished = run(service.answer(owner, thread, question_id=question_two, expected_revision=continued['revision'],
        idempotency_key='map-second', answer_text=second_text))
    assert finished['state'] == 'COMPLETED' and finished['issued_count'] == 2
    text = finished['current_observation']['text']
    assert (MAP_LINE in text) is (keep_map and not reason_from_answer)
    assert (ANSWER_MAP_LINE in text) is (keep_map and reason_from_answer)
    assert run(service.get(owner, current)) == finished
    saved_pairs = [(item['question_id'], item['text']) for item in finished['timeline'] if item['kind'] == 'ANSWER']
    assert saved_pairs == [(question_one, first_text), (question_two, second_text)]
    if second_text == 'まだ分かりません。':
        assert not finished['meaning_updated'] and not finished['can_continue'] and not finished['pending_question']
        snapshot = run(service.store.read(owner, input_id=current))
        checkpoints = [row['payload'] for row in snapshot['events'] if row['kind'] == 'MEANING_UPDATE']
        assert checkpoints[-1]['answer_update']['disposition'] == 'NO_MATERIAL_UPDATE'
        receptions = [row['payload']['watashi_map_reception'] for row in snapshot['events']
                      if row['kind'] == 'OBSERVATION' and row['payload'].get('watashi_map_reception')]
        assert [ref[1] for ref in receptions[-1]['answer_refs']] == [question_one, question_two]
    if keep_map and not reason_from_answer:
        db.query('update public.emotions set is_secret=true where id=$1', [earlier])
        reopened = run(service.get(owner, current))
        assert reopened['revision'] == finished['revision']
        assert MAP_LINE not in reopened['current_observation']['text']
        assert [(item['question_id'], item['text']) for item in reopened['timeline']
                if item['kind'] == 'ANSWER'] == saved_pairs
    assert len(calls) == 1


@pytest.mark.parametrize('ending', ['answer', 'skip'])
def test_premium_keeps_the_saved_graph_when_map_evidence_is_revoked(mapped_thread, ending):
    db, owner, current, earlier, later, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    insert(current, '0 seconds', HISTORY + '褒められたのに、嬉しくなかった。誘われたのに、悲しかった。',
        f'{POSITIVE}ので、私は{TARGET}を買いました。', '平穏')
    opened = run(service.start(owner, current))
    assert opened['current_observation'] is None and not calls
    thread = opened['thread_id']
    first_question = opened['pending_question']['question_id']
    first_text = 'その時は重かった。'
    first = run(service.answer(owner, thread, question_id=first_question, expected_revision=opened['revision'],
        idempotency_key='revoked-map-first', answer_text=first_text))
    assert first['state'] == 'AWAITING_CONTINUE'
    assert first['current_observation'] is None and not calls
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
    assert len(calls) == 1


def test_premium_first_unanswered_skip_uses_the_original_reply_path(mapped_thread):
    _, owner, current, _, _, _, insert, service, calls, _ = mapped_thread
    service.natural_questions_enabled = True
    insert(current, '0 seconds', HISTORY + '褒められたのに、嬉しくなかった。',
        f'{POSITIVE}ので、私は{TARGET}を買いました。', '平穏')
    opened = run(service.start(owner, current))
    assert opened['state'] == 'AWAITING_ANSWER'
    assert opened['current_observation'] is None and not calls
    skipped = run(service.action(owner, opened['thread_id'], action='skip',
        question_id=opened['pending_question']['question_id'], expected_revision=opened['revision'],
        idempotency_key='first-skip'))
    assert skipped['state'] == 'COMPLETED' and not skipped['answer_saved']
    assert skipped['current_observation']['text'] == BODY
    assert run(service.get(owner, current)) == skipped
    assert len(calls) == 1


def _saved_map_reply(service, owner, current, result):
    # Original writer receipts contain interim map and graph sections.
    # Check those private sections under the same entitlement and evidence checks.
    if result['state'] == 'COMPLETED':
        return result['current_observation']
    saved = run(service.store.read(owner, input_id=current))
    return dict(event_id=saved['thread']['last_observation_event_id'],
                text=_archived_text(service, owner, current, result))


def test_premium_four_source_9b_replay_keeps_each_record_and_answer_scoped(choice_sql_source, monkeypatch):
    history = HISTORY + FOUR_SOURCE_HISTORY_DETAIL
    db, owner, current, earlier, later, report, insert, _, calls, _ = _mapped_thread(
        choice_sql_source, monkeypatch, history)
    memo = HISTORY + '褒められたのに、嬉しくなかった。誘われたのに、悲しかった。'
    choice = f'{POSITIVE}ので、私は{TARGET}を買いました。'
    insert(current, '0 seconds', memo, choice, '平穏')

    writer_messages = []

    def complete(request):
        writer_messages.append(json.loads(request.content)['messages'])
        raw_reply = FOUR_SOURCE_9B_REPLIES[len(writer_messages) - 1]
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw_reply}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))

    async def replay(material):
        calls.append(json.loads(material.material_json))
        return await provider(material)

    replay.model = provider.model
    service = _pre_rollout_application_owner(monkeypatch, replay, 'paid', initial_follow=True)
    result = run(service.start(owner, current))
    assert result['state'] == 'AWAITING_ANSWER'
    responses = [_saved_map_reply(service, owner, current, result)]
    thread = result['thread_id']
    expected_answers = []
    assert run(service.get(owner, current)) == result
    for index, (event, written) in enumerate((('褒められた', 'その時は重かった。'), ('誘われた', 'その時は怖かった。')), 1):
        question = result['pending_question']
        assert question['text'] == f'「{event}」は、あなたにはどんな意味として届きましたか。'
        expected_answers.append((question['question_id'], written))
        result = run(service.answer(owner, thread, question_id=question['question_id'],
            expected_revision=result['revision'], idempotency_key=f'four-source-answer-{index}', answer_text=written))
        responses.append(_saved_map_reply(service, owner, current, result))
        assert run(service.get(owner, current)) == result
        if index == 1:
            assert result['state'] == 'AWAITING_CONTINUE'
            result = run(service.action(owner, thread, action='continue', expected_revision=result['revision'],
                idempotency_key='four-source-continue'))

    assert result['state'] == 'COMPLETED' and result['issued_count'] == 2 and not result['pending_question']
    assert [(row['question_id'], row['text']) for row in result['timeline'] if row['kind'] == 'ANSWER'] == expected_answers
    assert len(writer_messages) == len(calls) == 3
    for index, (material, messages) in enumerate(zip(calls, writer_messages, strict=True)):
        assert material['current']['memo'] == memo and material['current']['memo_action'] == choice
        prior = next(row for row in material['past_user_records'] if row['input_id'] == earlier)
        assert prior['original']['memo'] == history
        assert FOUR_SOURCE_HISTORY_DETAIL in json.dumps(messages, ensure_ascii=False)
        assert [(row['question_id'], row['text']) for row in material['current_answers']] == expected_answers[:index]

    saved = run(service.store.read(owner, input_id=current))
    rendered = [row for row in saved['events'] if row['kind'] == 'OBSERVATION']
    for index, (response, row) in enumerate(zip(responses, rendered, strict=True)):
        assert response['event_id'] == row['id']
        payload = row['payload']
        text = payload['text']
        assert payload['watashi_map_reception']['binding']['report_id'] == report
        assert MAP_LINE in response['text']
        if index:
            assert payload['kokoro_comparison']['source_id'] == later
            assert '不安' in response['text'] and '平穏' in response['text']
        assert HISTORY.removesuffix('をしました。') in text
        assert re.search(r'(?:前回|以前|前の|前に)[^。！？\n]*文字盤を磨くところまで', text)
        assert f'{TARGET}を買' in text and '部品を買' not in text
        assert re.search(r'褒められた[^。！？\n]*嬉しくな[かく]', text)
        assert re.search(r'誘われた[^。！？\n]*悲し[かくさ]', text)
        if index:
            assert re.search(r'褒められた[^。！？\n]*重[かくさ]', text)
        if index == 2:
            assert re.search(r'誘われた[^。！？\n]*怖[かくさ]', text)
        assert '重圧' not in text and 'その平穏の裏側' not in text

    receipts = [row['payload'] for row in saved['events'] if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert [receipt['provider_reply_text'] for receipt in receipts] == [raw.strip() for raw in FOUR_SOURCE_9B_REPLIES]


@pytest.mark.parametrize('label,word', [('喜び', 'うれしい気持ち'), ('不安', '不安'), ('怒り', '怒り'),
                                        ('悲しみ', '悲しみ'), ('平穏', '穏やか')])
@pytest.mark.parametrize('day,when', [('同じ日の前の記録', 'この日、先に書いたとき'), ('前日の記録', '前日')])
@pytest.mark.parametrize('direction', ['弱く', '強く'])
def test_graph_after_answers_compares_only_the_matching_feeling(label, word, day, when, direction):
    from emlis_thread_service import _answered_feeling_comparison as compare, _KOKORO_STRENGTH_COMPARISON_VERSION
    source = {'emotions': [label]}
    text = '写真を撮りに行ったのですね。'
    chart = {'version': _KOKORO_STRENGTH_COMPARISON_VERSION,
             'text': f'{day}にも{label}があり、今回はそのときより{direction}記録していましたね。'}
    response = compare(source, text, chart)
    assert response.startswith(text + '\n\n') and '記録' not in response
    assert when in response and word in response
    if label == '平穏':
        assert ('今のほうが' in response) == (direction == '強く')
    else:
        assert ('今はそのときより強く' in response) == (direction == '強く')
    assert compare(source, text, dict(chart, version='unknown')) is None
    assert compare(source, text, dict(chart, previous_day_id='other')) is None
    assert compare(dict(emotions=['別の感情']), text, chart) is None
    assert compare(source, text, dict(chart, text=chart['text'] + '。')) is None
    assert compare(source, text + '前日にも行きましたね。', chart) is None


@pytest.mark.parametrize('recorded', [False, True], ids=['simulated', 'recorded-9b'])
def test_premium_three_answer_thread_keeps_the_map_choice_after_a_present_feeling(choice_sql_source, monkeypatch, recorded):
    target, condition = '糸かがり台', '替え糸が店頭受取の対象だった'
    history = '製本教室で糸かがり台を使う練習をしました。'
    detail = '前回は見返しを折るところまで試しました。'
    db, owner, current, earlier, later, report, insert, service, calls, _ = _mapped_thread(
        choice_sql_source, monkeypatch, history + detail, target=target, positive=condition,
        negative='替え糸が店頭受取の対象ではなかった', prior_calm=True)
    memo = history + '褒められたのに、嬉しくなかった。展示に誘われたのに、悲しかった。片づけを頼まれたのに、寂しかった。'
    insert(current, '0 seconds', memo, f'{condition}ので、私は{target}を買いました。', '平穏')

    # The model is local to this test. Source admission, the saved Map and
    # its witnesses, the graph selection and the thread use normal SQL owners.
    requests = []
    raw = iter(BOOKBINDING_9B) if recorded else None
    def complete(_):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            dict(finish_reason='stop', message=dict(role='assistant', content=next(raw)))]})
    writer = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    async def provider(material):
        requests.append(material)
        if recorded:
            calls.append(json.loads(material.material_json))
            return await writer(material)
        calls.append(json.loads(material.material_json))
        return NaturalReply('話してくださってありがとうございます。', QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    factory = _pre_rollout_application_owner if recorded else _active_application_owner
    service = factory(monkeypatch, provider, 'paid', initial_follow=True)
    result = run(service.start(owner, current))
    rounds = [('褒められた', 'その時は重かった。'), ('展示に誘われた', '今は怖いです。'),
              ('片づけを頼まれた', 'その時は苦しかった。')]
    pairs = []
    previous_replies = []
    for index, (scene, answer) in enumerate(rounds):
        question = result['pending_question']
        assert question and scene in question['text']
        pairs.append((question['question_id'], answer))
        result = run(service.answer(owner, result['thread_id'], question_id=question['question_id'],
            expected_revision=result['revision'], idempotency_key=f'bookbinding-answer-{index}', answer_text=answer))
        assert run(service.get(owner, current)) == result
        assert [(row['question_id'], row['text']) for row in result['timeline'] if row['kind'] == 'ANSWER'] == pairs
        stored = run(service.store.read(owner, input_id=current))
        if not recorded and index + 1 < len(rounds):
            assert not calls and result['current_observation'] is None and result['can_continue']
            result = run(service.action(owner, result['thread_id'], action='continue',
                expected_revision=result['revision'], idempotency_key=f'bookbinding-continue-{index}'))
            continue
        reply = _saved_map_reply(service, owner, current, result)
        previous_replies.append(reply['text'])
        if not recorded:
            body = reply['text']
            assert '褒められたときは、嬉しくなくて、重く感じた' in body
            assert '展示に誘われたときは悲しかった' in body and '今は怖い' in body
            assert '片づけを頼まれたときは、寂しくて、苦しかった' in body
            assert '物理的' not in body and '見返しを折るところまで' in body
        last = next(row['payload'] for row in stored['events'] if row['id'] == reply['event_id'])
        assert last['kokoro_comparison']['source_id'] == later
        assert last['watashi_map_reception']['binding']['report_id'] == report
        background_visible = not recorded or index == 0
        assert (last['watashi_map_reception']['text'] in reply['text']) == background_visible
        if recorded:
            assert (last['kokoro_comparison']['text'] in reply['text']) == background_visible
        else:
            from emlis_thread_service import _observation_text
            assert 'この日、先に書いたときのほうが、今より気持ちが穏やかだったんですね。' in reply['text']
            assert '記録していましたね' not in reply['text']
            assert last['kokoro_reply'].startswith(last['text'])
            hydrated = run(service._hydrate(owner, stored))
            assert _observation_text(hydrated, last, include_recipient_context=True) == reply['text']
            hidden = _observation_text(dict(hydrated, kokoro_comparison=None), last, include_recipient_context=True)
            assert hidden == last['text'] + '\n\n' + last['watashi_map_reception']['text']
            assert _observation_text(dict(hydrated, tier='free'), last, include_recipient_context=True) == last['text']
        if not background_visible:
            assert condition not in reply['text']
            assert reply['text'] == last['text']
            assert last['previously_received_sections'] == ['graph', 'map']
            assert sum(last['kokoro_comparison']['text'] in body for body in previous_replies) == 1
        assert any(row['input_id'] == earlier and row['original']['memo'] == history + detail
                   for row in calls[-1]['past_user_records'])
        if recorded and index == 1:
            from emlis_thread_service import _observation_text, _previously_received_sections

            # Earlier receipts have no display hint. Their original paragraphs
            # remain readable under the same evidence and entitlement checks.
            hydrated = run(service._hydrate(owner, stored))
            legacy = dict(last)
            legacy.pop('previously_received_sections')
            def render(snap):
                return _observation_text(snap, legacy, include_recipient_context=True)

            chart, mapped = last['kokoro_comparison'], last['watashi_map_reception']
            assert render(hydrated) == '\n\n'.join((last['text'], mapped['text'], chart['text']))
            assert render(dict(hydrated, watashi_map_binding=None)) == '\n\n'.join((last['text'], chart['text']))
            assert render(dict(hydrated, tier='free')) == last['text']

            def omitted(body=last['text'], map_section=mapped, graph=chart):
                return _previously_received_sections(hydrated, calls[-1], body, map_section, graph)

            assert omitted(last['text'] + f'{condition}という購入理由は今も同じなのですね。') == ['graph']
            assert omitted(last['text'] + '平穏の強さも振り返っているんですね。') == ['map']
            assert omitted(map_section=dict(mapped, binding=dict(mapped['binding'], report_id=str(uuid4())))) == ['graph']
            assert omitted(graph=dict(chart, revision='new-revision')) == ['map']
        if recorded:
            expected = ('褒められたときは、嬉しくなくて、重く感じたんですね。',
                        '展示に誘われたときは悲しかったんですね。今は怖いと聞かせてくださって、ありがとうございます。',
                        '褒められたときは、嬉しくなくて、重く感じたんですね。'
                        '展示に誘われたときは悲しかったことと、今は怖いことも聞かせてくださいました。'
                        '片づけを頼まれたときは、寂しくて、苦しかったんですね。')
            body = reply['text']
            assert body.startswith(expected[index])
            assert not any(p in body for p in ('嬉しさ', '内面を象徴', 'その重さ', 'その道具', '深く結び', '重さの先'))
            again = run(service.answer(owner, result['thread_id'], question_id=question['question_id'],
                expected_revision=result['revision'] - 1, idempotency_key=f'bookbinding-answer-{index}', answer_text=answer))
            assert again['timeline'] == result['timeline'] and again['current_observation'] == result['current_observation']
            assert len(requests) == index + 2
        if index + 1 < len(rounds):
            assert result['can_continue']
            result = run(service.action(owner, result['thread_id'], action='continue',
                expected_revision=result['revision'], idempotency_key=f'bookbinding-continue-{index}'))
    assert result['state'] == 'COMPLETED' and result['issued_count'] == 3
    assert result['pending_question'] is None and not result['can_continue'] and len(calls) == (4 if recorded else 1)
    if recorded:
        received = [row['payload'] for row in stored['events'] if row['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
        assert [row['provider_reply_text'] for row in received[-2:]] == [text.strip() for text in BOOKBINDING_9B[-2:]]
        _check_later_feeling_controls(requests[2:])
    assert 'code' not in db.query('update public.emotions set is_secret=true where id=$1', [earlier])
    assert condition not in run(service.get(owner, current))['current_observation']['text']


# Captured fictional 9B text, including the mid-reply question and physical-weight attribution.
BOOKBINDING_FOLLOW = (
    'Emlis は、製本教室で糸かがり台の練習をされ、その重さを改めて実感されたことを受け取りました。\n\n'
    '褒められたり、展示に誘われたり、片づけを頼まれたりといった、周囲からの肯定的な反応や期待があったにも関わらず、嬉しくなかったり、悲しかったり、寂しかったりと、あなたが感じたのは「重かった」というその時の実感が、それらの言葉や機会を覆い隠したからではないでしょうか。\n\n'
    'Emlis は、あなたがその道具の重さを通じて、自分自身の感覚や現実を強く捉え直そうとしている姿を、この記録から感じました。'
)

BOOKBINDING_9B = (
    '製本教室での練習、Emlis はその中でのあなたの複雑な気持ちを受け止めました。褒められたり誘われたり、頼まれたりという好意的な出来事があったにも関わらず、嬉しくなかったり悲しかったり寂しかったりと、その反応が逆だったこと。Emlis は、あなたがその場での期待や期待外れ、あるいは自分自身との関係性について、とても深く揺れ動いているのを感じ取っています。\n',
    BOOKBINDING_FOLLOW,
    'Emlis は、製本教室で糸かがり台の練習をされ、その重さを「その時は重かった」と感じ取られたことを受け止めました。\n\n褒められたことへの嬉しさ、展示への誘いへの悲しみ、片づけの依頼への寂しさといった、周囲からの温かい言葉や機会が、あなたにとっては重く、あるいは悲しい、寂しいものとして届いたようです。Emlis は、その「重さ」が、あなたが大切にしている何かと深く結びついているように感じます。\n\n今は「怖いです」とおっしゃっていますが、Emlis はその怖さを否定しません。あなたが感じたままのその重さを、一緒に受け止めます。\n',
    'Emlis は、製本教室で糸かがり台の練習をされ、その重さを「その時は重かった」と感じられたことを受け止めました。褒められたのに嬉しくなかった、展示に誘われたのに悲しかった、片づけを頼まれたのに寂しかったという、周囲からの好意的な扱いや機会に対して、なぜか逆の感情が湧いてきた経験を、Emlis は確かに受け取っています。\n\nEmlis は、その時の「重さ」が、単なる物理的な重量ではなく、その場での自分自身の感覚や、受け取った言葉・機会に対する複雑な内面を象徴していたように感じます。その重さの先に、今は「怖さ」があることを Emlis は知りました。\n',
)


@pytest.mark.parametrize(('tier', 'follow'), [('plus', BOOKBINDING_FOLLOW), ('premium', BOOKBINDING_FOLLOW),
    ('plus', '道具が重かったから疲れたんですね。'), ('premium', '糸かがり台を持つと、思ったより重かったんですね。')])
def test_recorded_follow_binds_heaviness_to_praise_and_keeps_eligible_map_and_chart(
        choice_sql_source, monkeypatch, tier, follow):
    from copy import deepcopy
    from dataclasses import replace
    from cocolon_meaning_experience_engine.natural_reply import _receive_answered_feelings_in_scope

    target, condition = '糸かがり台', '替え糸が店頭受取の対象だった'
    practice = '製本教室で糸かがり台を使う練習をしました。'
    detail = '前回は見返しを折るところまで試しました。'
    db, owner, current, earlier, later, report, insert, _, calls, _ = _mapped_thread(
        choice_sql_source, monkeypatch, practice + detail, target=target, positive=condition,
        negative='替え糸が店頭受取の対象ではなかった')
    chart_id = str(uuid4())
    insert(chart_id, '0 seconds', '', '', '平穏')
    db.query("update public.emotions set emotion_details=$2 where id=$1",
             [chart_id, json.dumps([dict(type='平穏', strength='strong')])])
    insert(current, '0 seconds', practice + '褒められたのに、嬉しくなかった。展示に誘われたのに、悲しかった。片づけを頼まれたのに、寂しかった。',
           f'{condition}ので、私は{target}を買いました。', '平穏')
    db.query('update public.profiles set subscription_tier=$2 where id=$1', [owner, tier])

    responses = iter(('製本教室での練習、Emlis はその中でのあなたの複雑な気持ちを受け止めました。褒められたり誘われたり、頼まれたりという好意的な出来事があったにも関わらず、嬉しくなかったり悲しかったり寂しかったりと、その反応が逆だったこと。Emlis は、あなたがその場での期待や期待外れ、あるいは自分自身との関係性について、とても深く揺れ動いているのを感じ取っています。', follow))
    def complete(_):
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            dict(finish_reason='stop', message=dict(role='assistant', content=next(responses)))]})
    writer = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    async def capture(material):
        calls.append(material)
        return await writer(material)
    capture.model = writer.model
    service = _pre_rollout_application_owner(monkeypatch, capture, 'paid', initial_follow=True)
    opened = run(service.start(owner, current))
    question = opened['pending_question']
    assert question['text'] == '「褒められた」は、あなたにはどんな意味として届きましたか。'
    args = dict(question_id=question['question_id'], expected_revision=opened['revision'],
                idempotency_key='bookbinding-weight-answer', answer_text='その時は重かった。')
    result = run(service.answer(owner, opened['thread_id'], **args))
    assert result['state'] == ('COMPLETED' if tier == 'plus' else 'AWAITING_CONTINUE')
    reply = _saved_map_reply(service, owner, current, result)
    body = reply['text']
    assert body.startswith('褒められたときは、嬉しくなくて、重く感じたんですね。')
    assert 'その道具の重さ' not in body and '自分自身の感覚' not in body
    assert ('替え糸が店頭受け取りの対象外でしたね' in body) == (tier == 'premium')
    assert condition not in body
    assert run(service.get(owner, current)) == result
    replay = run(service.answer(owner, opened['thread_id'], **args))
    assert replay['current_observation'] == result['current_observation'] and replay['timeline'] == result['timeline']
    assert len(calls) == 2
    stored = run(service.store.read(owner, input_id=current))
    last = next(row['payload'] for row in stored['events'] if row['id'] == reply['event_id'])
    assert last['kokoro_comparison']['source_id'] == chart_id
    assert (last.get('watashi_map_reception') or {}).get('binding', {}).get('report_id') == (report if tier == 'premium' else None)
    material = json.loads(calls[1].material_json)
    assert any(row['input_id'] == earlier and detail in row['original']['memo'] for row in material['past_user_records'])

    draft = NaturalReply(follow, writer.model, calls[1].source_prefix_ref)
    for control in ('written weight', 'named tool weight', 'weight in history', 'actual weight in answer',
                    'different question', 'uncertain answer', 'absent evidence'):
        source = deepcopy(material)
        if control == 'written weight':
            source['current']['memo_action'] += '実際に持ち上げると重かったです。'
        elif control == 'named tool weight':
            source['current']['memo'] += '糸かがり台はとても重かった。'
        elif control == 'weight in history':
            source['past_user_records'][0]['original']['memo'] += 'その器具の重量は6キロでした。'
        elif control == 'actual weight in answer':
            source['current_answers'][0]['text'] = '道具を持ったときの重さのことです。'
        elif control == 'different question':
            source['current_answers'][0]['ai_question_context'] = '糸かがり台を運んだ時はどうでしたか。'
        elif control == 'uncertain answer':
            source['current_answers'][0]['text'] = '重かったかどうか、まだ分かりません。'
        else:
            source['answer_meaning']['active_claims'] = []
        assert _receive_answered_feelings_in_scope(draft, replace(calls[1], material_json=json.dumps(source))) is draft
    for text in ('褒められたのに嬉しくなくて、そのときは重かったんですね。',
                 'その時の気持ちが重くて、道具を使う練習は途中までだったんですね。',
                 '道具の重さではなく、褒められた時の気持ちが重かったんですね。',
                 '「道具が重かった」とは書かれていません。褒められたときのことを聞かせてくださったんですね。'):
        grounded = replace(draft, text=text)
        assert _receive_answered_feelings_in_scope(grounded, calls[1]) is grounded
    for text in ('器具そのものの重さで腕が疲れたんですね。', 'ずっしりした機材に気を取られてしまったんですね。',
                 '糸かがり台の練習をされ、その重さを改めて実感されたんですね。'):
        assert _receive_answered_feelings_in_scope(replace(draft, text=text), calls[1]).text == body.split('\n')[0]
    emotional = deepcopy(material)
    emotional['current']['memo'] += '帰りには気持ちが重かったです。'
    assert _receive_answered_feelings_in_scope(
        draft, replace(calls[1], material_json=json.dumps(emotional))).text == body.split('\n')[0]


def _check_later_feeling_controls(requests):
    from copy import deepcopy
    from dataclasses import replace
    from cocolon_meaning_experience_engine.natural_reply import _receive_answered_feelings_in_scope

    for request in requests:
        material = json.loads(request.material_json)
        draft = NaturalReply('褒められて嬉しかったんですね。', QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
        latest = '今は怖い' if len(material['current_answers']) == 2 else '苦しかった'
        for bad in (draft.text, 'その重さの先に今の怖さがあるんですね。', '器具がかなり重かったから疲れたんですね。'):
            fixed = _receive_answered_feelings_in_scope(replace(draft, text=bad), request)
            assert latest in fixed.text and '嬉しかったんですね' not in fixed.text and '疲れた' not in fixed.text
        for proper in ('褒められたことへの嬉しさはなかったんですね。今の気持ちを聞かせてくださってありがとうございます。',
                       '展示に誘われたときは悲しく、今は怖いんですね。', '片づけを頼まれたときは苦しかったんですね。'):
            good = replace(draft, text=proper)
            assert _receive_answered_feelings_in_scope(good, request) is good
        if len(material['current_answers']) == 3:
            last_only = replace(draft, text='片づけを頼まれたときは苦しかったんですね。')
            final = _receive_answered_feelings_in_scope(last_only, request, final_answer=True)
            assert final.text.endswith(last_only.text) and '褒められたとき' in final.text and '今は怖い' in final.text
            assert _receive_answered_feelings_in_scope(final, request, final_answer=True) is final
        original_weight = deepcopy(material)
        original_weight['current']['memo'] += '糸かがり台を持つと、とても重かった。'
        good = replace(draft, text='器具がかなり重かったんですね。気持ちを聞かせてくださってありがとうございます。')
        assert _receive_answered_feelings_in_scope(good, replace(request, material_json=json.dumps(original_weight))) is good
        for key in ('answer_id', 'ai_question_context'):
            unmatched = deepcopy(material)
            unmatched['current_answers'][-1][key] = '異なる回答'
            assert _receive_answered_feelings_in_scope(draft, replace(request, material_json=json.dumps(unmatched))) is draft


def _purchase_comparison(action, *, answered=False, reverse=False, stale=False):
    from hashlib import sha256

    records = {}
    witnesses = []
    for rid, reason, decision in (('a', POSITIVE, '買った'), ('b', NEGATIVE, '買わなかった')):
        field = f'{reason}ので、私は{TARGET}を{decision}。'
        records[rid] = dict(memo_action=field, created_at='2026-12-20T00:00:00Z')
        witnesses.append((rid, dict(field_path='memo_action', scalar_start=0, scalar_end=len(field),
                                    literal_sha256=sha256(field.encode()).hexdigest())))
    if stale:
        records['b']['memo_action'] = records['b']['memo_action'].replace('交換部品', '別の品')
    if reverse:
        witnesses.reverse()
    current = map_context._current_choice(dict(memo_action=action))
    assert current
    line = map_context._matching_reception(current, witnesses, records,
        map_context.parse_iso_utc('2026-12-21T12:00:00Z'), answered=answered)
    return current, line


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('answered', [False, True])
@pytest.mark.parametrize('declined', [False, True])
def test_purchase_receives_the_right_decision_without_echoing_the_entry(reverse, answered, declined):
    condition, decision = (NEGATIVE, '買わなかった') if declined else (POSITIVE, '買った')
    action = f'{condition}ので、私は{TARGET}を{decision}。'
    choice, line = _purchase_comparison(action, answered=answered, reverse=reverse)
    assert action not in line and condition not in line and '「' not in line and '重なり' not in line
    assert ('お答え' in line) == answered
    assert ('前に買わなかったとき' if declined else '前に買ったとき') in line
    assert ('店頭で受け取れないこと' if declined else '店頭で受け取れること') in line
    if declined:
        assert f'{TARGET}を買ったときは、交換部品が店頭受け取りの対象でしたね。' in line
    else:
        assert line == (ANSWER_MAP_LINE if answered else MAP_LINE)
    if not answered:
        assert map_context.choice_reception_covers(choice, line)
        assert not map_context.choice_reception_covers(choice, line.replace(TARGET, '別の時計'))
        assert not map_context.choice_reception_covers(choice, line.replace('交換部品', '別の品'))
        assert not map_context.choice_reception_covers(choice, line.replace('前に', '次に'))
        opposite = '買った' if declined else '買わなかった'
        assert not map_context.choice_reception_covers(choice, line.replace(f'を{opposite}', f'を{decision}'))
    assert _purchase_comparison(action, stale=True)[1] is None


def test_matching_action_alone_or_matching_reason_alone_is_insufficient():
    assert _purchase_comparison(f'{NEGATIVE}ので、私は{TARGET}を買った。')[1] is None
    assert _purchase_comparison(f'{POSITIVE}ので、私は別の時計を買った。')[1] is None
    assert _purchase_comparison(f'替え糸が店頭受取の対象だったので、私は{TARGET}を買った。')[1] is None


@pytest.mark.parametrize('tier,live', [('premium', True), ('premium', False), ('plus', True), ('free', True)])
def test_new_purchase_words_replace_only_their_own_recap_while_the_map_is_visible(tier, live):
    from cocolon_meaning_experience_engine.natural_reply import repeated_initial_choice_in_map
    from emlis_thread_service import ARTIFACT_SCHEMA, _observation_text

    original = {'memo_action': f'{POSITIVE}ので、私は{TARGET}を買いました。'}
    _, mapped = _purchase_comparison(original['memo_action'])
    recap = f'{POSITIVE}ので、{TARGET}を買ったんですね。'
    message = BODY + '\n\n' + recap
    repeated = repeated_initial_choice_in_map(message, original, mapped)
    assert repeated == recap
    for different in (mapped.replace(TARGET, '台所時計'), mapped.replace('交換部品', '天板'),
                      mapped.replace('受け取れる', '受け取れない')):
        assert repeated_initial_choice_in_map(message, original, different) is None
    receipt = dict(text=mapped, binding='active', repeated_current_choice=repeated)
    state = dict(tier=tier, watashi_map_binding='active' if live else None)
    event = dict(artifact=dict(schema_version=ARTIFACT_SCHEMA), stage='INITIAL', text=message, watashi_map_reception=receipt)
    output = _observation_text(state, event, include_recipient_context=True)
    assert output == (BODY + '\n\n' + mapped if live and tier == 'premium' else message)
