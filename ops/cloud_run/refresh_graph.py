"""Current live graph over the isolated owner's records, independent of report windows."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path

from durable_daily import OWNER

JST = timezone(timedelta(hours=9))
AS_OF = datetime(2026, 10, 31, 23, 59, 59, 999999, tzinfo=JST)
WINDOWS = {
    'daily': ('today', date(2026, 10, 31), date(2026, 10, 31)),
    'weekly': ('week', date(2026, 10, 26), date(2026, 11, 1)),
    'monthly': ('month', date(2026, 10, 1), date(2026, 10, 31)),
}
EMOTIONS = {'喜び': 'joy', '悲しみ': 'sadness', '不安': 'anxiety', '怒り': 'anger', '平穏': 'calm'}
SCORE = {'weak': 1, 'medium': 2, 'strong': 3}
BUCKETS = ('late_night', 'morning', 'daytime', 'night')
TOTALS = ('status', 'input_count', 'emotion_weights', 'emotion_share_pct')
FIELDS = ('version', 'period', 'start_date', 'end_date', 'revision')


def _project(view):
    # Persist only chart aggregates and the live revision, never individual
    # observations, timestamps, source identifiers or derived prose.
    out = {key: view[key] for key in FIELDS}
    out['summary'] = {k: view['summary'][k] for k in (*TOTALS, 'recorded_days')}
    for group, label in (('items', 'date'), ('time_buckets', 'key')):
        out[group] = [{k: row[k] for k in (*TOTALS, label)} for row in view[group]]
    return out


def build(rows):
    from kokoro_weather_service import build_live_kokoro_weather_from_rows as live

    staged = Path(os.environ['EMLIS_CRON_CONTEXTS']).resolve() / 'worker/ai/services/ai_inference'
    assert Path(live.__code__.co_filename).resolve() == staged / 'kokoro_weather_service.py'
    # Stand in for the owner-scoped database read. Leave visibility, strength
    # admission, bucket boundaries and calendar calculations to the live code.
    own = [{key: r[key] for key in ('id', 'user_id', 'created_at', 'is_secret', 'emotion_details')}
           for r in rows if r['user_id'] == OWNER]
    return {scope: _project(live(own, period=period, now_utc=AS_OF.astimezone(timezone.utc)))
            for scope, (period, _, _) in WINDOWS.items()}


def _records(rows):
    # Separate oracle for the synthetic fixture. No service helpers, inferred
    # intensities, memo content, averaged strengths or report snapshots.
    events = []
    for r in rows:
        if r['user_id'] != OWNER or r['is_secret'] is not False:
            continue
        stamp = datetime.fromisoformat(r['created_at'])
        assert stamp.tzinfo is not None
        if stamp > AS_OF:
            continue
        scores = dict.fromkeys(EMOTIONS.values(), 0)
        for detail in r['emotion_details']:
            label = detail['type']
            if label == '自己理解':
                continue
            key = EMOTIONS[label] if label in EMOTIONS else label
            scores[key] = max(scores[key], SCORE[detail['strength']])
        if sum(scores.values()):
            events.append((stamp.astimezone(JST), r['id'], scores))
    return sorted(events, key=lambda e: e[:2])


def _aggregate(events):
    weights = {k: sum(e[2][k] for e in events) for k in EMOTIONS.values()}
    total = sum(weights.values())
    shares = dict.fromkeys(weights, 0)
    if total:
        # Resolve equal percentage remainders using the fixed emotion order.
        remaining = []
        for pos, (key, n) in enumerate(weights.items()):
            shares[key], rem = divmod(100 * n, total)
            remaining.append((-rem, pos, key))
        for _, _, key in sorted(remaining)[:100 - sum(shares.values())]:
            shares[key] += 1
    return dict(status='ok' if events else 'no_observation', input_count=len(events),
                emotion_weights=weights, emotion_share_pct=shares)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def check(rows, graph):
    events = _records(rows)
    expected = {}
    for scope, (period, start, end) in WINDOWS.items():
        active = [e for e in events if start <= e[0].date() <= end]
        encoded = [(rid, stamp.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z'), scores)
                   for stamp, rid, scores in active]
        summary = _aggregate(active)
        summary['recorded_days'] = len({e[0].date() for e in active})
        items, buckets = [], []
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            item = _aggregate([e for e in active if e[0].date() == day])
            if day > AS_OF.date():
                item['status'] = 'future'
            items.append(dict(item, date=day.isoformat()))
        if scope == 'daily':
            for i, key in enumerate(BUCKETS):
                bucket = _aggregate([e for e in active if e[0].hour // 6 == i])
                buckets.append(dict(bucket, key=key))
        expected[scope] = dict(version='kokoro.weather.live.v1', period=period,
                               start_date=start.isoformat(), end_date=end.isoformat(),
                               revision=sha256(_json(encoded).encode()).hexdigest(),
                               summary=summary, items=items, time_buckets=buckets)
    if _json(graph) != _json(expected):
        raise AssertionError('live chart differs from owner records')
    return True
