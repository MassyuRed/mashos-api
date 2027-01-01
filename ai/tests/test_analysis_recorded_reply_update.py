"""Read the whole current history when an earlier reply comparison may survive an append."""
import asyncio
import json
from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_initial_reply_plan import ACCEPT, DECLINE, _model, _read
from test_analysis_v24_direct_capacity_recovery import stage_resume_storage
from test_analysis_original_history import choice_sql_source, sql_script, sql_source  # noqa: F401
from test_analysis_reply_anchors import (_prepare, _synthetic_provider_consent, core,
                                         prepared, reader, receipt)

FIRST = '花壇に水をやった。'
NEXT = '駅で新聞を買った。'


def _seed(choice_sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261201061302_analysis_capture_saved_map_month.sql')
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    def sql(query, *params):
        data = db.query(query, list(params))
        assert 'code' not in data
        return data.get('rows')

    async def previous(path, *, params, timeout):
        assert path == '/rest/v1/analysis_observed_artifacts'
        assert params['user_id'] == 'eq.' + OWNER
        proof = sql("select private_evidence->'graph'->'meaning_review'->$1 as proof,"
                    "private_evidence->'source_members' as members,"
                    "private_evidence->'graph'->'meaning_review'->'original_scoped_commitment_roots' as scoped "
                    'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                    REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER)
        return httpx.Response(200, json=proof)

    monkeypatch.setattr('supabase_client.sb_get', previous)
    sql('insert into auth.users values ($1)', OWNER)
    sql("insert into public.profiles values ($1,'free')", OWNER)
    return sql


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_rejoin_then_append_uses_one_witness_for_every_record(choice_sql_source, monkeypatch, tier):
    sql = _seed(choice_sql_source, monkeypatch)
    calls = []
    model = _model(calls)

    async def check():
        old = None
        for i, memo in enumerate((DECLINE, ACCEPT, FIRST, NEXT), 1):
            if i == 3:
                sql("update public.profiles set subscription_tier='free' where id=$1", OWNER)
            row = source_snapshot(4)['members'][i-1]['original']
            sql('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
                row['id'], OWNER, f'2026-11-{10+i}T01:00:00', memo, '', row['category'], row['emotions'], '[]')
            if i < 2:
                continue
            if i < 4:
                sql("update public.profiles set subscription_tier=$2 where id=$1", OWNER, tier)
            current = await service.ensure_map(OWNER, model_source=model, paid_only=True)
            assert current['refreshed'] and current['report_id']
            assert current['map_context']['source_count'] == i
            assert len(calls) == i - 1
            assert len(json.loads(calls[-1][1]['content'])['fields']) == i
            review, = sql("select private_evidence->'graph'->'meaning_review' as item "
                          'from public.analysis_observed_artifacts where user_id=$1 and id=$2',
                          OWNER, current['report_id'])
            evidence = review['item']['original_history']
            assert evidence['reviewed_count'] == i
            assert evidence['provider_phase'] == ('DIRECT_REPLY_PLAN' if i == 2 else 'DIRECT_REPLY_UPDATE')
            assert len(current['meta']['nodes']) == 2 and len(current['meta']['edges']) == 1
            assert '当直' in current['content_text'] and '休日' in current['content_text']
            if old:
                assert old['content_text'] == current['content_text'] and old['report_id'] != current['report_id']
            latest = await service.ensure_map(OWNER, ensure=False, paid_only=True)
            for key in ('report_id', 'content_text', 'meta'):
                assert latest[key] == current[key]
            old = current

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())


def _saved():
    p = prepared(ACCEPT, DECLINE)
    artifact, _ = read_original_history(p, selection=receipt(p))
    source = artifact.private_evidence()
    return dict(proof=source['graph']['meaning_review'][REVIEW_KEY], members=source['source_members'])


@pytest.mark.parametrize('suffix', [
    '予約が重なったので私は断った。', '前の返事を取り消した。', 'あれは姉の判断だった。',
    '今度は同じ係を引き受けた。', '担当を変更した。', '映画を見た。翌日は断った。',
    '友人に言われて靴を洗った。', '晴れたから公園で新聞を読んだ。', '母が駅で本を買った。',
    '誰かが言ったことを私は自分の言葉で書いた。', 'これは弟のメモ。', '申請書を出すことにした。',
    '「庭で花を見た」と聞いた。', '断った理由を書いた。', '庭で花を見た。訂正します。',
])
def test_additional_explanation_or_choice_stays_with_full_reader(monkeypatch, suffix):
    parent = prepared(ACCEPT, DECLINE, suffix)
    assert not reader.focused_reply_history(parent)
    ordinary = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', ordinary)
    calls = []
    assert _read(monkeypatch, parent, calls) == ordinary.return_value
    ordinary.assert_awaited_once()
    service.read_maps.assert_not_awaited()
    assert not calls


def test_append_checks_both_fields_every_record_and_active_updates():
    both = [(ACCEPT, ''), (DECLINE, '')]
    assert reader.focused_reply_history(_prepare(both + [(FIRST, ''), (NEXT, '')]))
    assert not reader.focused_reply_history(_prepare(both + [(FIRST, '返事を撤回した。')]))
    assert not reader.focused_reply_history(_prepare(both + [('先週、予約を取り消した。', ''), (NEXT, '')]))
    assert not reader.focused_reply_history(_prepare([(FIRST, '')] + both))
    parent = _prepare(both + [(FIRST, '')])
    for edit in (dict(active_source_updates=True), dict(map_correction_sources_json='{}')):
        assert not reader.focused_reply_history(replace(parent, **edit))
    assert not reader.focused_reply_history(_prepare(both + [(NEXT, '')] * 5))


@pytest.mark.parametrize('fault', [
    'withdrawn', 'wrong-record', 'changed', 'scoped', 'second-proof', 'empty-proof', 'lost',
    'withheld', 'disproven', 'missing', 'transposed', 'wrong-quote', 'bad-response',
])
def test_only_a_current_single_comparison_with_the_very_same_roots_can_return(monkeypatch, fault):
    parent = prepared(ACCEPT, DECLINE, FIRST)
    saved = _saved()
    prior = dict(items=[{'id': OWNER}])
    if fault == 'withdrawn':
        saved['members'].pop()
    elif fault == 'wrong-record':
        saved['proof'][0]['records'][0] = OWNER
    elif fault == 'changed':
        saved['members'][0]['source_commitment'] = 'changed'
    elif fault == 'scoped':
        saved['scoped'] = [['unrelated']]
    elif fault == 'second-proof':
        saved['proof'] *= 2
    elif fault == 'empty-proof':
        saved['proof'] = []
    elif fault == 'lost':
        saved = None
    elif fault == 'withheld':
        prior['withheld'] = True
    elif fault == 'disproven':
        prior['prior_disproven'] = True
    elif fault == 'missing':
        prior['items'].clear()
    elif fault == 'transposed':
        saved['members'].reverse()
    elif fault == 'wrong-quote':
        witness = saved['proof'][0]
        witness['roots'][next(i for i, root in enumerate(witness['roots'])
                              if root not in witness['contrasts'][0]['roots'])] = 'not-the-same-wording'
    fallback = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', fallback)
    monkeypatch.setattr(service, '_retained_map_evidence', AsyncMock(return_value=saved))
    calls = []
    reply = 503 if fault == 'bad-response' else 200
    assert _read(monkeypatch, parent, calls, prior=prior, reply=reply) == fallback.return_value
    assert len(calls) == int(fault in ('bad-response', 'wrong-quote'))
    fallback.assert_awaited_once()
    assert fallback.await_args.args[1] is parent


@pytest.mark.parametrize('addition', ['夕方、庭で花を見た。', '公園で写真を撮った。', '駅で雑誌を買った。'])
def test_receipt_must_include_the_added_record(monkeypatch, addition):
    parent = prepared(ACCEPT, DECLINE, addition)
    saved = _saved()
    monkeypatch.setattr(service, '_retained_map_evidence', AsyncMock(return_value=saved))
    calls = []
    prior = dict(items=[{'id': OWNER}])
    artifact, coverage = _read(monkeypatch, parent, calls, prior=prior)
    assert calls == [reader.selection_messages(parent, core.semantic_node_local_v4_wire_messages(parent, 'PLAN'))]
    assert coverage['processed_count'] == 3 and coverage['mapped_count'] == 2
    projection = artifact.safe_projection(authenticated_owner_scope=OWNER)
    assert addition not in str(projection)
    fallback = AsyncMock(return_value=(None, {}))
    monkeypatch.setattr(service, '_semantic_history_map', fallback)
    monkeypatch.setattr(service, '_model_response', AsyncMock(return_value=receipt(prepared(ACCEPT, DECLINE))))
    assert _read(monkeypatch, parent, [], prior=prior) == fallback.return_value
    fallback.assert_awaited_once()


ASK = '吉川さんから花屋の店番を頼まれた。'
QUOTED = '山下さんに「地図の目印を描いてくれる？」と聞かれた。'
ASSIGNED = [('私は休日なので引き受けた。吉川さんは喜んだ。', ASK), ('私は当直なので断った。', ASK)]
SPOKEN = [(QUOTED + '私は「今週は描けない」と返した。', ''), (QUOTED + '私は「描くよ」と答えた。', '')]
OTHER = ('以前「私は休日なので引き受けた」と書いたけど、あれは弟の言葉だった。私は引き受けていない。',
         '吉川さんから頼まれた花屋の店番の話。')
REVOKED = ('昨日、山下さんに「描くよ」と答えた地図の目印のこと。引き受けたのを取り消して、今朝、私は断った。', '')


@pytest.mark.parametrize('original,change,tier', [(ASSIGNED, OTHER, 'plus'), (SPOKEN, REVOKED, 'premium')])
@pytest.mark.parametrize('intervening', [(), (FIRST, NEXT)])
def test_later_correction_removes_only_current_comparison_without_another_inference(
        choice_sql_source, monkeypatch, original, change, tier, intervening):
    db = choice_sql_source
    sql = _seed(db, monkeypatch)
    stage_resume_storage(db)
    for migration in ('20261201233408_analysis_disproven_retained_map.sql',
                      '20261204142649_analysis_retained_disproven_paid_plans.sql',
                      '20261212084000_analysis_paid_comparison_continuity.sql'):
        sql_script(db, migration)
    sql("update public.profiles set subscription_tier=$2 where id=$1", OWNER, tier)
    last = 2 + len(intervening)
    ids = [row['original']['id'] for row in source_snapshot(last + 2)['members']]

    def insert(i, note):
        day, hour = (12, i) if 2 <= i < last else (11 + i if i < 2 else 13 + i - last, 1)
        sql('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            ids[i], OWNER, f'2026-11-{day}T{hour:02d}:00:00', *note, ['生活'], ['平穏'], '[]')

    def choose_memo(messages, part):
        from test_analysis_reply_anchors import answer
        data = json.loads(messages[1]['content'])
        data['fields'] = [f for f in data['fields'] if f['field_path'] == 'memo']
        return answer([messages[0], dict(messages[1], content=json.dumps(data))], 0 if change == OTHER else -1)

    monkeypatch.setattr('test_analysis_initial_reply_plan.answer', choose_memo)
    calls = []
    model = _model(calls)
    insert(0, original[0])
    insert(1, original[1])

    async def check():
        initial = await service.ensure_map(OWNER, model_source=model, paid_only=True)
        assert initial['report_id'] and len(calls) == 1
        for i, memo in enumerate(intervening, 2):
            insert(i, (memo, ''))
        if intervening and tier == 'premium':
            # The earlier comparison can itself be a successful refresh.
            current = await service.ensure_map(OWNER, model_source=model, paid_only=True)
            assert current['report_id'] != initial['report_id'] and current['report_id']
            assert current['content_text'] == initial['content_text'] and len(calls) == 2
            initial = current
        month = await service.ensure_map(OWNER, monthly=True, ensure=False)
        before = len(calls)
        insert(last, change)
        updated = await service.ensure_map(OWNER, model_source=_model(calls, 503), paid_only=True)
        assert not updated['report_id'] and updated['skip_reason'] == service.INSUFFICIENT_MAP_INPUT
        assert len(calls) == before
        retained = await service.read_maps(OWNER, retained=True, retained_latest_only=True)
        assert retained['prior_disproven'] and retained['items'][0]['id'] == initial['report_id']
        read = await service.ensure_map(OWNER, ensure=False, paid_only=True, retained_read=True)
        assert not read['report_id'] and not read['content_text'] and not read['meta']
        assert await service.ensure_map(OWNER, monthly=True, ensure=False) == month
        marker, = sql("select prior_id, source_refs from analysis_history_internal.disproven_retained_map where user_id=$1", OWNER)
        assert marker['prior_id'] == initial['report_id'] and set(marker['source_refs']) == {*ids[:2], ids[last]}
        insert(last + 1, (FIRST, ''))
        assert (await service.read_maps(OWNER, retained=True, retained_latest_only=True))['prior_disproven']
        if intervening:
            def marked():
                row, = sql('select public.analysis_cumulative_retained_map_disproven('
                           '$1,$2,public.analysis_cumulative_source_snapshot($1)) as applies',
                           OWNER, initial['report_id'])
                return row['applies']

            sql('update public.emotions set memo=$1 where id=$2', '駅で雑誌を買った。', ids[2])
            assert marked()
            for i in (0, 1):
                sql('update public.emotions set memo=$1 where id=$2', '別の記録に変更した。', ids[i])
                assert not marked()
                sql('update public.emotions set memo=$1 where id=$2', original[i][0], ids[i])
                assert marked()
        sql("update public.emotions set memo=$1 where id=$2", '別の件について話した。', ids[last])
        assert not (await service.read_maps(OWNER, retained=True, retained_latest_only=True)).get('prior_disproven')

    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())


def test_reassignment_needs_same_requester_task_exact_accepted_reply_and_self_denial():
    assert reader.retracted_reply_roots(_prepare(ASSIGNED + [OTHER]))
    for old, replacement in [('以前', '昨日'), ('休日', '休校日'), ('弟の', '本人の'), ('弟の', '私の'),
                             ('言葉だった', '言葉かもしれない'), ('私は引き受けていない。', ''),
                             ('私は', '妹は')]:
        assert not reader.retracted_reply_roots(_prepare(ASSIGNED + [(OTHER[0].replace(old, replacement), OTHER[1])]))
    for event in ('', '別の話。', OTHER[1].replace('吉川', '大川'), OTHER[1].replace('花屋', '書店')):
        assert not reader.retracted_reply_roots(_prepare(ASSIGNED + [(OTHER[0], event)]))
    for memo in ('というのは想像だ。', 'でも実際には私が引き受けた。'):
        assert not reader.retracted_reply_roots(_prepare(ASSIGNED + [(OTHER[0] + memo, OTHER[1])]))
    p = _prepare(ASSIGNED + [OTHER])
    assert not reader.retracted_reply_roots(replace(p, active_source_updates=True))
    assert not reader.retracted_reply_roots(replace(p, map_correction_sources_json='{}'))


def test_late_reassignment_requires_every_intervening_record_to_be_unrelated():
    neutral = [(FIRST, ''), ('', NEXT), ('庭で花を見た。', ''), ('夕方、鏡を磨いた。', '')]
    for count in range(1, 5):
        assert reader.retracted_reply_roots(_prepare(ASSIGNED + neutral[:count] + [OTHER]))
    for other in [(FIRST, '私は別の依頼を引き受けた。'), ('同じ依頼を引き受けた。', ''),
                  ('弟が店番を引き受けた。', ''), ('明日の予定を聞いた。', ''), ('私は断るつもりだ。', ''),
                  ('店番をやった。', ''), ('訂正を聞いた。', ''), ('返事を読んだ。', ''), OTHER]:
        assert not reader.retracted_reply_roots(_prepare(ASSIGNED + [neutral[0], other, OTHER]))
    assert not reader.retracted_reply_roots(_prepare(ASSIGNED + neutral + [neutral[0], OTHER]))
    assert not reader.retracted_reply_roots(_prepare(ASSIGNED + [neutral[0], OTHER, ASSIGNED[0]]))
    for memo, action in [(OTHER[0], OTHER[1].replace('吉川', '森田')),
                         (OTHER[0].replace('休日', '休校日'), OTHER[1]),
                         (OTHER[0].replace('言葉だった', '言葉かもしれない'), OTHER[1]),
                         (OTHER[0] + 'でも、もう一度引き受けた。', OTHER[1])]:
        assert not reader.retracted_reply_roots(_prepare(ASSIGNED + [neutral[0], (memo, action)]))


def test_reversal_requires_the_same_reply_to_the_same_person_on_the_recorded_day():
    import analysis_semantic_map as maps

    def parent(change=REVOKED, when='2026-10-01T16:00:00', earlier=SPOKEN):
        snapshot = source_snapshot(len(earlier) + 1, tier='plus')
        for row, (memo, action) in zip(snapshot['members'], earlier + [change], strict=True):
            row['original'].update(memo=memo, memo_action=action, category=['生活'],
                                   emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
        snapshot['members'][-1]['original']['created_at'] = when
        return maps.prepare_semantic_map(OWNER, snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')

    assert reader.retracted_reply_roots(parent())
    assert not reader.retracted_reply_roots(parent(when='2026-10-01T12:00:00'))
    assert not reader.retracted_reply_roots(parent(when='2026-10-03T09:00:00'))
    delayed = SPOKEN + [(NEXT, ''), (FIRST, '')]
    assert reader.retracted_reply_roots(parent(earlier=delayed))
    assert not reader.retracted_reply_roots(parent(earlier=delayed, when='2026-10-01T14:59:59'))
    assert not reader.retracted_reply_roots(parent(earlier=delayed, when='2026-10-02T15:00:00'))
    assert not reader.retracted_reply_roots(parent(earlier=delayed + [SPOKEN[1]]))
    assert not reader.retracted_reply_roots(parent(earlier=delayed + [REVOKED, SPOKEN[1]]))
    assert not reader.retracted_reply_roots(parent((REVOKED[0] + 'その後やっぱり引き受けた。', ''), earlier=delayed))
    for old, replacement in [('山下', '山本'), ('目印', '記号'), ('描くよ', '書くよ'), ('私は', '弟は'),
                             ('断った', '断るつもりだ'), ('取り消して', '取り消さずに')]:
        assert not reader.retracted_reply_roots(parent((REVOKED[0].replace(old, replacement), '')))
    assert not reader.retracted_reply_roots(parent((REVOKED[0], '書き間違いだった。')))

    tasks = [(s.replace('地図の目印', '文化祭で似顔絵'), a) for s, a in SPOKEN]
    def revised(topic):
        return parent((REVOKED[0].replace('地図の目印', topic), ''), earlier=tasks)
    assert reader.retracted_reply_roots(revised('文化祭の似顔絵'))
    for other in ('運動会の似顔絵', '文化祭の看板', '似顔絵'):
        assert not reader.retracted_reply_roots(revised(other))


@pytest.mark.parametrize('last', ['今回は夜勤でも昼に寄れるので私は引き受けた。', '私は打ち合わせがあるので断った。'])
def test_new_reason_needs_all_three_replies_with_original_proof_and_distinct_reasons(last):
    task = '担当者に駅の案内を頼まれた。'
    one = task + '私は夜勤なので断った。'
    two = task + '私は休みなので引き受けた。'
    base = prepared(one, two)
    artifact, _ = read_original_history(base, selection=receipt(base))
    source = artifact.private_evidence()
    saved = dict(proof=source['graph']['meaning_review'][REVIEW_KEY], members=source['source_members'])
    parent = prepared(one, two, task + last)
    assert reader.focused_reply_history(parent)
    artifact, coverage = read_original_history(parent, saved, selection=receipt(parent), phase='DIRECT_REPLY_UPDATE')
    assert coverage['mapped_count'] == coverage['processed_count'] == 3
    axes = artifact.safe_projection(authenticated_owner_scope=parent.frozen.owner_scope)['overview']['primary_structures']
    assert len(axes) == 2 and last[:-1] in axes[1]['description'] and last[:-1] not in axes[0]['description']
    primary, secondary = artifact.private_evidence()['graph']['meaning_review'][REVIEW_KEY]
    assert primary == saved['proof'][0] and secondary['contrasts'] == []
    assert set(primary['records']).isdisjoint(secondary['records'])
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import reconcile_admitted_structure_order
    current = reconcile_admitted_structure_order(artifact, axes[:1], [primary], prepared=parent)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(current.safe_projection(authenticated_owner_scope=parent.frozen.owner_scope), tier)
        assert '別の日' not in text and 'その後' not in text
        assert last[:-1] in text and len(graph['nodes']) == 4 and len(graph['edges']) == 2
        assert graph['nodes'][-1]['explanation'] == last
        assert graph['edges'][-1]['relation_kind'] == 'SHARED_MEANING'
    assert read_original_history(parent, saved, selection=receipt(parent, 0), phase='DIRECT_REPLY_UPDATE') is None
    assert read_original_history(parent, selection=receipt(parent), phase='DIRECT_REPLY_UPDATE') is None
    assert read_original_history(parent, saved, selection=receipt(parent)) is None
    for new in (one, two, task + last.replace('私は', '母は'), task + last + '私は訂正した。',
                task.replace('駅', '空港') + last, task.replace('担当者', '田中さん') + last):
        assert not reader.focused_reply_history(prepared(one, two, new))


def test_exact_event_with_short_object_still_requires_the_whole_event_name():
    tasks = [(s.replace('地図の目印', '演奏会で絵'), a) for s, a in SPOKEN]
    snapshot = source_snapshot(3, tier='plus')
    import analysis_semantic_map as maps
    def dated(name):
        for row, (memo, _) in zip(snapshot['members'], tasks + [(REVOKED[0].replace('地図の目印', name), '')], strict=True):
            row['original'].update(memo=memo, memo_action='', category=['生活'],
                                   emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
        snapshot['members'][2]['original']['created_at'] = '2026-10-01T16:00:00'
        return maps.prepare_semantic_map(OWNER, snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    assert reader.retracted_reply_roots(dated('演奏会の絵'))
    assert not reader.retracted_reply_roots(dated('演奏会の詩'))
    assert not reader.retracted_reply_roots(dated('絵'))
