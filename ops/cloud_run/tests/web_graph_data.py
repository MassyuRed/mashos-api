"""Replay the October refresh trial through the real FastAPI chart and PDF reads.

EMLIS_TEST_PG_BIN=/path/to/postgresql/17/bin python -B ops/cloud_run/tests/web_graph_data.py graphs.json [past.json]
Only the fixture identity, clock and the owner's PostgREST read are substituted.
The output is a set of synthetic API responses, for offline browser replay.
"""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from unittest.mock import AsyncMock, patch

import httpx
import psycopg
from fastapi import FastAPI

OPS = Path(__file__).resolve().parents[1]
ROOT = OPS.parents[1]
DB = 'emlis_disposable_control'
PERIODS = ('today', 'week', 'month')
LAST = '2026-10-31'
LATER = datetime.fromisoformat('2026-11-02T12:00:00+09:00')


@contextmanager
def isolated_pg(binaries):
    """Use a separate reader so only committed edits reach the app."""
    with tempfile.TemporaryDirectory(prefix='emlis-graph-', dir='/tmp') as folder:
        data = Path(folder) / 'data'
        def run(exe, *args):
            subprocess.run([binaries / exe, '-D', data, *args], check=True, cwd=folder,
                           stdout=subprocess.DEVNULL, timeout=30)
        password = secrets.token_hex(28)
        key = Path(folder) / 'key'
        key.write_text(password + '\n')
        run('initdb', '-U', 'fixture', '--no-locale', '-E', 'UTF8',
            '--auth-local=reject', '--auth-host=scram-sha-256', '--pwfile=' + str(key))
        key.unlink()
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]

        def connect(database, role):
            return psycopg.connect(hostaddr='127.0.0.1', port=port, dbname=database, user='fixture',
                                   password=password, autocommit=True, application_name='emlis-resident-' + role)
        try:
            run('pg_ctl', 'start', '-l', 'postgres.log', '-w', '-o',
                f"-k '' -p {port} -h 127.0.0.1 -c jit=off")
            with connect('postgres', 'prepare') as admin:
                assert admin.info.server_version // 10000 == 17
                assert admin.execute('show data_directory').fetchone() == (str(data),)
                assert admin.execute('show listen_addresses').fetchone() == ('127.0.0.1',)
                admin.execute('create database ' + DB)
            with connect(DB, 'prepare') as writer, connect(DB, 'reader') as reader:
                reader.execute('set default_transaction_read_only=on')
                yield writer, reader
        finally:
            if (data / 'postmaster.pid').exists():
                run('pg_ctl', 'stop', '-m', 'fast', '-w')


async def capture(client, db, case, *, past=False):
    import api_analysis_reads as routes
    import kokoro_weather_service as weather
    from refresh_store import daily, graph, inputs

    async def fetch(owner, start, end, now):
        assert owner == daily.OWNER
        rows = db.execute("""
            select item from refresh.inputs
            where scenario=%s and item->>'user_id'=%s and item->>'is_secret'='false'
              and (item->>'created_at')::timestamptz >= %s
              and (item->>'created_at')::timestamptz < %s
              and (item->>'created_at')::timestamptz <= %s
            order by (item->>'created_at')::timestamptz,id
        """, (case, owner, start, end, now))
        return [{k: r[k] for k in ('id', 'user_id', 'created_at', 'emotions', 'emotion_details', 'is_secret')}
                for r, in rows]

    async def read(**params):
        response = await client.get('/analysis/kokoro-weather', params=params)
        response.raise_for_status()
        assert response.headers['cache-control'] == 'private, no-store'
        return response.json()

    clock = LATER if past else graph.AS_OF
    cutoff = clock.date().isoformat()
    with patch.object(weather, '_fetch_live_weather_rows', fetch), \
            patch.object(routes, '_now_utc', return_value=clock.astimezone(timezone.utc)):
        result = {period: await read(period=period) for period in PERIODS}
        result['revisions'] = await read(revisions_only=True)
        calendar = result['month']['items']
        if past:
            result['previous'] = {p: await read(period=p, anchor=LAST) for p in ('week', 'month')}
            calendar = result['previous']['month']['items'] + calendar
        result['days'] = {day['date']: await read(period='today', anchor=day['date'])
                          for day in calendar}
        ranges = [(start.isoformat(), LAST) for _, start, _ in graph.WINDOWS.values()]
        if past:
            ranges += [(s, e) for e in ('2026-11-01', cutoff)
                       for s in ('2026-10-26', LAST, '2026-11-01', cutoff) if s <= e]
        result['exports'] = {}
        for start, end in ranges:
            export = await read(period='month', start_date=start, end_date=end, include_records=True)
            result['exports'][start + ':' + end] = export
            for item in export['items']:
                details = result['days'][item['date']]['time_buckets']
                records = [r for bucket in details for r in bucket['records']]
                assert len(records) == len(item['records']) == item['input_count']
                for row, saved in zip(records, item['records']):
                    assert row['created_at'] == saved['created_at']
                    assert {e['key']: e['weight'] for e in row['emotions']} == {
                        e['key']: graph.SCORE[e['strength']] for e in saved['emotions']}
    for period in PERIODS:
        badge, view = result['revisions']['periods'][period], result[period]
        assert badge['revision'] == view['revision']
        assert badge['has_records'] == bool(view['summary']['input_count'])
    for view in [*(result[p] for p in PERIODS), *result.get('previous', {}).values()]:
        export = result['exports'][view['start_date'] + ':' + min(view['end_date'], cutoff)]
        assert view['revision'] == export['revision'] and view['summary'] == export['summary']
    if not past:
        # Independent oracle from the preceding Tokyo trial.
        assert graph.check(inputs(db, case), {key: graph._project(result[p])
                                             for key, (p, _, _) in graph.WINDOWS.items()})
    assert result['days'][cutoff] == result['today']
    assert 'memo' not in json.dumps(result)
    return result


async def exercise(writer, reader, include_past):
    import api_analysis_reads as routes
    import refresh_work as work
    store = work.store
    store.install(writer, 'web-graph')
    app = FastAPI()
    routes.register_analysis_read_routes(app)
    result, past = {}, {}
    with patch.multiple(routes, _require_user_id=AsyncMock(return_value=store.daily.OWNER),
                        _resolve_viewer_tier=AsyncMock(return_value='free')):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://fixture') as client:
            result['before'] = await capture(client, reader, 'edit')
            if include_past:
                past['before'] = await capture(client, reader, 'edit', past=True)
            for case in work.CASES:
                assert store.inputs(reader, case) == work.expected(case, 1)
                for version in range(2, work.LAST[case]+1):
                    work.change(writer, case, version)
                assert store.inputs(reader, case) == work.expected(case, work.LAST[case])
                state = 'private' if case == 'secret' else case
                result[state] = await capture(client, reader, case)
                for period in PERIODS:
                    assert result[state][period]['revision'] != result['before'][period]['revision']
                if include_past:
                    old = past[state] = await capture(client, reader, case, past=True)
                    # No change to the current three badges or charts. The previous
                    # week includes Nov 1. October and the Oct 31 details do not.
                    assert all(old[p] == past['before'][p] for p in (*PERIODS, 'revisions'))
                    for p in ('week', 'month'):
                        assert old['previous'][p]['revision'] != past['before']['previous'][p]['revision']
                    assert old['previous']['month']['revision'] == result[state]['month']['revision']
                    assert old['days'][LAST]['revision'] == result[state]['today']['revision']
                    assert old['previous']['week']['summary']['input_count'] == \
                        result[state]['week']['summary']['input_count'] + 1
            assert result['delete'] == result['private']
            writer.execute("""update refresh.inputs set item=jsonb_set(item,'{is_secret}','true')
                              where scenario='secret' and item->>'user_id'=%s""", (store.daily.OWNER,))
            result['empty'] = await capture(client, reader, 'secret')
            assert all(result['empty'][period]['summary']['input_count'] == 0 for period in PERIODS)
    return (result, past) if include_past else (result,)


def main():
    if not __debug__ or os.geteuid() == 0 or len(sys.argv) not in (2, 3) or 'K_SERVICE' in os.environ:
        raise RuntimeError('local isolated trial only')
    binaries = Path(os.environ['EMLIS_TEST_PG_BIN']).resolve(strict=True)
    os.environ.clear()
    os.environ.update(PATH=os.defpath, HOME='/tmp', LC_ALL='C', PYTHON_DOTENV_DISABLED='1')
    sys.path[:0] = [str(OPS), str(ROOT / 'ai/services/ai_inference'), str(ROOT)]
    from durable_entry import offline_transports
    sys.addaudithook(offline_transports)
    with isolated_pg(binaries) as (writer, reader):
        results = asyncio.run(exercise(writer, reader, len(sys.argv) == 3))
    print('LOCAL_PG_REMOVED')
    for name, result in zip(sys.argv[1:], results):
        with Path(name).open('x', encoding='utf-8') as out:
            json.dump(result, out, allow_nan=False, ensure_ascii=False, separators=(',', ':'))
        print(name, {k: [v[p]['summary']['input_count'] for p in PERIODS] for k, v in result.items()})


if __name__ == '__main__':
    main()
