"""Recompute the three synthetic worker scopes from a consistent input revision.

The snapshot and analysis workers see their usual read and write boundaries.
Only public snapshots, standard results and unexecuted successor requests
are returned. The caller owns version checking, invalidation and persistence.
"""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import httpx

import durable_daily as daily
import result_work

KINDS = {'daily': daily.DAY, 'weekly': daily.WEEK, 'monthly': daily.MONTH}
DAYS = {'daily': 1, 'weekly': 7, 'monthly': 28}
LABEL = {'喜び': 'joy', '悲しみ': 'sadness', '不安': 'anxiety', '怒り': 'anger', '平穏': 'calm'}
LEVEL = {'weak': 1, 'medium': 2, 'strong': 3}
END = datetime.fromisoformat(daily.STAMP)


def canonical(data):
    """Compare fresh executions only. Never use this in place of exact DB readback."""
    result = deepcopy(data)
    for kind in KINDS:
        entry = result[kind]
        if entry['snapshot'] is None:
            assert entry == {'snapshot': None, 'row': None, 'task': None}
            continue
        for part, key in ((entry['snapshot'], 'created_at'),
                          (entry['snapshot']['payload'], 'generated_at'),
                          (entry['row'], 'updated_at'),
                          (entry['task']['payload'], 'requested_at')):
            assert datetime.fromisoformat(part.pop(key)).utcoffset() is not None
    return result


def _expect(rows, kind):
    # Deliberately independent of the snapshot and standard-analysis builders.
    totals = dict.fromkeys(LABEL.values(), 0)
    count = events = 0
    for item in rows:
        if item['user_id'] != daily.OWNER or item['is_secret']:
            continue
        if not END - timedelta(days=DAYS[kind]) <= datetime.fromisoformat(item['created_at']) < END:
            continue
        marks = [m for m in item['emotion_details'] if m['type'] != '自己理解']
        count += bool(marks)
        for mark in marks:
            events += 1
            totals[LABEL[mark['type']]] += LEVEL[mark['strength']]
    return count, events, totals


async def _period(rows, kind, sid, materials, worker):
    scope = KINDS[kind]
    count, events, totals = _expect(rows, kind)
    snapshots, requests, results = {}, [], []
    analyzing = False

    async def read(path, *, params, **kw):
        query = dict(params)
        assert query['user_id'] == 'eq.' + daily.OWNER
        if path == '/rest/v1/material_snapshots':
            assert not analyzing and query['scope'] == 'eq.' + scope
            assert query['order'] == 'created_at.desc' and query['limit'] == '1'
            key = query['snapshot_type']
            assert key in ('eq.internal', 'eq.public')
            data = snapshots.get(key[3:])
            return [] if data is None else [{k: data[k] for k in query['select'].split(',')}]
        assert path == '/rest/v1/emotions' and kw['strict']
        assert query['order'] == 'created_at.asc,id.asc'
        assert query.get('is_secret') == ('eq.false' if analyzing else None)
        start, end = [v for k, v in params if k == 'created_at']
        assert start.startswith('gte.') and end.startswith('lte.')
        lo, hi = datetime.fromisoformat(start[4:]), datetime.fromisoformat(end[4:])
        offset = int(query['offset'])
        pairs = [r for r in rows if r['user_id'] == daily.OWNER
                 and lo <= datetime.fromisoformat(r['created_at']) <= hi
                 and (not analyzing or r['is_secret'] is False)]
        return [{k: deepcopy(r.get(k)) for k in query['select'].split(',')}
                for r in pairs[offset:offset + int(query['limit'])]]

    async def store(path, *, json_body, prefer, **kw):
        assert path == '/rest/v1/material_snapshots' and prefer == 'return=minimal'
        assert json_body['user_id'] == daily.OWNER and json_body['scope'] == scope
        variant = json_body['snapshot_type']
        assert variant in ('internal', 'public') and variant not in snapshots
        snapshots[variant] = dict(json_body)
        if variant == 'public':
            snapshots[variant]['id'] = sid
        return httpx.Response(201)

    async def queue(**kwargs):
        requests.append(kwargs)

    async def latest(path, *, params, **kw):
        assert path == '/rest/v1/material_snapshots' and params == {
            'select': 'id,user_id,scope,snapshot_type,source_hash,payload,created_at',
            'user_id': 'eq.' + daily.OWNER, 'scope': 'eq.' + scope, 'snapshot_type': 'eq.public',
            'order': 'created_at.desc', 'limit': '1'}
        return httpx.Response(200, json=[snapshots['public']])

    async def save(path, *, json, params, prefer, **kw):
        assert path == '/rest/v1/analysis_results' and not results
        assert params == {'on_conflict': 'target_user_id,snapshot_id,analysis_type,analysis_stage'}
        assert prefer == 'resolution=merge-duplicates,return=minimal'
        results.append(httpx.Request('POST', path, json=json).content)
        return httpx.Response(201)

    with patch.multiple(materials, _has_supabase_config=lambda: True, _sb_get_json=read,
                        _sb_post_json=store, enqueue_job=queue):
        aggregate = await materials._generate_and_store_emotion_period_snapshots(
            user_id=daily.OWNER, scope=scope, trigger='fixture')
        assert aggregate['counts']['public'] == count
        if count == 0:
            assert aggregate['status'] == 'skipped_no_input'
            assert aggregate['skip_reason'] == 'no_public_emotion_entries'
            assert not snapshots and not requests and not results
            return dict(snapshot=None, row=None, task=None)
        assert aggregate['status'] == 'ok' and set(snapshots) == {'internal', 'public'}
        snap = snapshots['public']
        sha = snap['source_hash']
        assert aggregate['public'] == dict(inserted=True, source_hash=sha)
        assert snap['payload']['summary']['emotions_public'] == count
        assert snap['payload']['views']['metrics']['totals'] == totals
        assert snap['payload']['views']['metrics']['totalAll'] == sum(totals.values())
        job, = requests
        assert job['user_id'] == daily.OWNER and job['job_type'] == 'analyze_emotion_structure_standard_v1'
        assert job['job_key'] == f'analysis_emotion_structure_standard:{daily.OWNER}:{scope}:{sha}'
        payload = job['payload']
        assert payload['scope'] == scope and payload['source_hash'] == sha and payload['snapshot_id'] == sid
        # Match the paired distribution context of the pinned verification fixture.
        payload.update(distribution_origin=True, distribution_key='2026-11-01')
        analyzing = True
        with patch.multiple(worker, sb_get=latest, sb_post=save):
            outcome = await worker._handle_analyze_emotion_structure_standard_v1(
                user_id=daily.OWNER, payload=payload)

    raw, = results
    row = json.loads(raw)
    assert outcome['status'] == 'ok' and outcome['entry_count'] == events
    assert row['target_user_id'] == daily.OWNER and row['scope'] == kind
    assert row['snapshot_id'] == sid and row['source_hash'] == sha
    assert row['analysis_stage'] == 'standard' and row['analysis_type'] == 'emotion_structure'
    body = row['payload']
    assert body['entry_count'] == events and body['source_hash'] == sha
    assert body['source_alignment'] == dict(profile='emotion_period.rows.v1', snapshot_id=sid,
        scope=scope, snapshot_type='public', source_hash=sha, row_count=count)
    assert body['narrative']['type'] == kind and body['narrative']['structural_comment'].strip()
    assert body['narrative']['evidence'] and body['narrative']['gentle_comment'].strip()
    if kind == 'weekly':
        assert body['weekly_snapshot']['n_events'] == events
    if kind == 'monthly':
        weeks = body['monthly_report']['weeks']
        assert len(weeks) == 4 and sum(w['n_events'] for w in weeks) == events
    task = await result_work.next_request(job, row)
    return dict(snapshot=snap, row=row, task=task)


def build(rows, ids):
    if not __debug__ or not os.getenv('EMLIS_CRON_CONTEXTS'):
        raise RuntimeError('isolated analysis trial required')
    import astor_material_snapshots as materials
    import astor_worker as worker

    staged = Path(os.environ['EMLIS_CRON_CONTEXTS']).resolve() / 'worker/ai/services/ai_inference'
    assert all(Path(m.__file__).resolve().parent == staged for m in (materials, worker))
    assert set(ids) == set(KINDS) and len(set(ids.values())) == 3
    assert all(str(UUID(v)) == v for v in ids.values())
    ordered = sorted(rows, key=lambda x: (datetime.fromisoformat(x['created_at']), x['id']))
    assert len(ordered) == len({r['id'] for r in ordered})

    async def run():
        return {k: await _period(ordered, k, ids[k], materials, worker) for k in KINDS}

    return json.loads(json.dumps(asyncio.run(run()), allow_nan=False))
