"""Capture the real standard analysis write from a staged worker.

Use only after the isolated rejoin stage has installed its worker and
disabled external transports. Adapt reads to the synthetic PG17 source
and capture the outgoing analysis_results row before persistence.
"""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx

import durable_daily as daily
import rejoin_replay as replay

KINDS = {daily.DAY: 'daily', daily.WEEK: 'weekly', daily.MONTH: 'monthly'}
VERSION = 'emotion_structure.standard.v1'


def _inspect(row, response, job, period):
    request = job['payload']
    scope = request['scope']
    kind = KINDS[scope]
    identity = dict(snapshot_id=request['snapshot_id'], source_hash=request['source_hash'])
    expected = dict(analysis_stage='standard', analysis_version=VERSION)
    count = daily.EXPECTED[scope][1]
    # One public diary entry in this fixture has two emotions.
    events = count + 1
    assert response == dict(status='ok', user_id=daily.OWNER, scope=scope, scope_kind=kind,
                            entry_count=events, **identity, **expected)
    payload = row['payload']
    assert row == dict(target_user_id=daily.OWNER, scope=kind, analysis_type='emotion_structure',
                       updated_at=row['updated_at'], payload=payload, **identity, **expected)
    assert row['updated_at'] and payload['engine'] == 'analysis_engine'
    for key in ('analysis_type', 'scope', 'analysis_stage', 'analysis_version', 'source_hash'):
        assert payload[key] == row[key]
    assert payload['entry_count'] == events
    assert payload['snapshot_ref'] == dict(snapshot_id=row['snapshot_id'], scope=scope, snapshot_type='public')
    assert payload['source_alignment'] == dict(profile='emotion_period.rows.v1', scope=scope,
                                              row_count=count, snapshot_type='public', **identity)
    start, end = period['periodStartIso'], period['periodEndIso']
    assert payload['period'] == dict(start_iso=start, end_iso=end)
    story = payload['narrative']
    assert story['type'] == kind and story['period'] == f'{start}..{end}'
    assert story['structural_comment'].strip() and story['gentle_comment'].strip()
    assert story['evidence'] and story['next_points']
    assert ('weekly_snapshot' in payload) == (kind == 'weekly')
    assert ('monthly_report' in payload) == (kind == 'monthly')
    if kind == 'weekly':
        assert payload['weekly_snapshot']['n_events'] == events
    if kind == 'monthly':
        weeks = payload['monthly_report']['weeks']
        assert len(weeks) == 4 and sum(w['n_events'] for w in weeks) == events
    rendered = json.dumps(payload, allow_nan=False, ensure_ascii=False)
    for item in daily._inputs():
        if item['is_secret'] or item['user_id'] != daily.OWNER or '自己理解' in item['emotions']:
            assert all(item[key] not in rendered for key in ('id', 'memo', 'memo_action'))


def generate(source, job):
    if not __debug__ or not os.getenv('EMLIS_CRON_CONTEXTS'):
        raise RuntimeError('isolated analysis worker required')
    import astor_material_snapshots as materials
    import astor_worker as worker

    staged = Path(os.environ['EMLIS_CRON_CONTEXTS']).resolve() / 'worker/ai/services/ai_inference'
    assert all(Path(m.__file__).resolve().parent == staged for m in (materials, worker))
    assert job['user_id'] == daily.OWNER and job['job_type'] == 'analyze_emotion_structure_standard_v1'
    request = job['payload']
    scope, digest = request['scope'], request['source_hash']
    assert scope in KINDS and job['job_key'] == f'analysis_emotion_structure_standard:{daily.OWNER}:{scope}:{digest}'
    assert request['distribution_origin'] is True and request['distribution_key'] == '2026-11-01'
    snapshots, writes = [], []

    async def snapshot_get(path, *, params, **kwargs):
        assert path == '/rest/v1/material_snapshots' and params == {
            'select': 'id,user_id,scope,snapshot_type,source_hash,payload,created_at',
            'user_id': 'eq.' + daily.OWNER, 'scope': 'eq.' + scope,
            'snapshot_type': 'eq.public', 'order': 'created_at.desc', 'limit': '1'}
        sid, item = db.execute("""select id::text,item from resident.snapshots
            where scope=%s and variant='public' and item->>'user_id'=%s
            order by item->>'created_at' desc limit 1""", (scope, daily.OWNER)).fetchone()
        assert sid == request['snapshot_id'] and item['source_hash'] == digest
        assert item['scope'] == scope and item['snapshot_type'] == 'public'
        body = item['payload']
        assert body['scope'] == scope and body['snapshot_type'] == 'public' and body['source_hash'] == digest
        daily._check(scope, 'public', body)
        snapshots.append(body['period'])
        return httpx.Response(200, json=[dict(item, id=sid)])

    async def input_get(path, *, params, strict, **kwargs):
        query = dict(params)
        assert path == '/rest/v1/emotions' and strict and query['user_id'] == 'eq.' + daily.OWNER
        assert query['is_secret'] == 'eq.false' and query['order'] == 'created_at.asc,id.asc'
        start, end = [v for k, v in params if k == 'created_at']
        assert start.startswith('gte.') and end.startswith('lte.')
        return [row for row, in db.execute("""select item-'user_id' from resident.inputs
            where owner_id=%s and stamp between %s and %s and item->'is_secret'='false'::jsonb
            order by stamp,id limit %s offset %s""",
            (daily.OWNER, start[4:], end[4:], int(query['limit']), int(query['offset'])))]

    async def capture(path, *, json, params, prefer, **kwargs):
        assert path == '/rest/v1/analysis_results' and not writes
        assert params == {'on_conflict': 'target_user_id,snapshot_id,analysis_type,analysis_stage'}
        assert prefer == 'resolution=merge-duplicates,return=minimal'
        writes.append(httpx.Request('POST', path, json=json).content)
        return httpx.Response(201)

    with source() as db:
        replay._guard(db, {names[0] for names in replay.DATABASES.values()})
        with db.transaction(), patch.object(materials, '_sb_get_json', input_get), \
                patch.multiple(worker, sb_get=snapshot_get, sb_post=capture):
            db.execute('set transaction isolation level repeatable read, read only')
            result = asyncio.run(worker._handle_analyze_emotion_structure_standard_v1(
                user_id=daily.OWNER, payload=request))
    raw, = writes
    period, = snapshots
    row = json.loads(raw)
    _inspect(row, result, job, period)
    return row
