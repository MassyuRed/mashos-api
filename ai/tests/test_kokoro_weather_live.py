"""Input -> live read -> period projection; synthetic rows and authenticated API transport."""
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

import api_analysis_reads as reads
import kokoro_weather_service as weather
from publish_governance import history_material_window_utc

NOW = datetime.fromisoformat("2026-11-08T21:40:00+09:00")


def row(at, *emotions, secret=False, uid="owner", id="1"):
    return dict(id=id, user_id=uid, created_at=at, is_secret=secret,
                emotions=[key for key, _ in emotions],
                emotion_details=[dict(type=key, strength=level) for key, level in emotions])


def example_rows():
    return [
        row("2026-11-08T08:10:00+09:00", ("喜び", "medium"), ("不安", "weak")),
        row("2026-11-08T09:45:00+09:00", ("不安", "medium")),
        row("2026-11-08T12:30:00+09:00", ("怒り", "weak"), ("不安", "medium")),
        row("2026-11-08T15:20:00+09:00", ("平穏", "medium")),
        row("2026-11-08T18:40:00+09:00", ("喜び", "medium"), ("平穏", "strong")),
        row("2026-11-08T21:10:00+09:00", ("平穏", "medium")),
    ]


def build(rows, **kwargs):
    return weather.build_live_kokoro_weather_from_rows(rows, now_utc=NOW, **kwargs)


def test_actual_input_shape_counts_records_once_and_strength_weights_sum_to_100():
    rows = example_rows() + [
        row("2026-11-08T13:00:00+09:00", ("自己理解", "strong")),
        row("2026-11-08T13:00:00+09:00", ("喜び", "strong"), secret=True),
        row("invalid", ("喜び", "strong")),
        row("2026-11-08T22:00:00+09:00", ("喜び", "strong")),
        row("2026-11-07T23:59:59+09:00", ("喜び", "strong")),
    ]
    result = build(rows)
    summary = result["summary"]
    assert summary["input_count"] == 6
    assert summary["recorded_days"] == 1
    assert summary["emotion_weights"] == dict(joy=4, sadness=0, anger=1, anxiety=5, calm=7)
    assert summary["emotion_share_pct"] == dict(joy=24, sadness=0, anger=6, anxiety=29, calm=41)
    assert [x["input_count"] for x in result["time_buckets"]] == [0, 2, 2, 2]
    assert result["time_buckets"][0]["status"] == "no_observation"
    assert result["time_buckets"][1]["records"][0]["created_at"][11:16] == "08:10"
    assert "memo" not in str(result)


def test_export_uses_same_observed_emotions_and_their_recorded_strengths():
    rows = [
        dict(row("2026-11-08T08:10:00+09:00", ("喜び", "weak"), ("不安", "strong")), memo="private"),
        row("2026-11-08T09:45:00+09:00", ("平穏", "medium"), id="medium"),
        dict(row("2026-11-08T10:00:00+09:00", id="tags-only"), emotions=["喜び"]),
        row("2026-11-08T11:00:00+09:00", ("悲しみ", None)),
        row("2026-11-08T12:00:00+09:00", ("怒り", "strong"), secret=True),
        row("2026-11-08T13:00:00+09:00", ("自己理解", "medium")),
        row("2026-11-08T22:00:00+09:00", ("怒り", "medium")),
        row("2026-11-07T17:30:00+09:00", ("怒り", "medium")),
    ]
    start = datetime.fromisoformat("2026-11-08T07:00:00+09:00")
    exported = build(rows, period="month", history_start_utc=start, include_records=True)
    ordinary = build(rows, period="month", history_start_utc=start)
    assert exported["summary"] == ordinary["summary"]
    assert exported["revision"] == ordinary["revision"]
    assert all("records" not in item for item in ordinary["items"])
    for item in exported["items"][:-1]:
        assert item["status"] == "outside_history"
        assert item["records"] == []
    last_day = exported["items"][-1]
    assert last_day["partial_history"]
    assert last_day["input_count"] == len(last_day["records"]) == 2
    first, second = last_day["records"]
    assert first["created_at"][11:16] == "08:10"
    assert first["emotions"] == [
        {"key": "joy", "weight": 1, "strength": "weak"},
        {"key": "anxiety", "weight": 3, "strength": "strong"},
    ]
    assert second["emotions"] == [{"key": "calm", "weight": 2, "strength": "medium"}]
    assert "memo" not in str(exported)


def test_selected_export_spans_months_and_keeps_both_jst_boundary_dates():
    rows = [
        row("2026-10-31T14:59:59Z", ("喜び", "strong"), id="before"),
        row("2026-10-31T15:00:00Z", ("不安", "weak"), id="first"),
        row("2026-11-02T14:59:59Z", ("平穏", "medium"), id="last"),
        row("2026-11-02T15:00:00Z", ("怒り", "strong"), id="after"),
    ]
    result = build(rows, period="month", include_records=True,
                   selected_range=(date(2026, 11, 1), date(2026, 11, 2)))
    assert result["previous_anchor"] is result["next_anchor"] is None
    assert result["start_date"] == "2026-11-01"
    assert result["end_date"] == "2026-11-02"
    assert [item["records"][0]["emotions"][0]["key"] for item in result["items"]] == ["anxiety", "calm"]

    across = build(rows, period="month", include_records=True,
                   selected_range=(date(2026, 10, 31), date(2026, 11, 2)),
                   history_start_utc=datetime.fromisoformat("2026-10-31T23:59:59+09:00"))
    assert [item["date"] for item in across["items"]] == ["2026-10-31", "2026-11-01", "2026-11-02"]
    assert across["available_start_date"] == "2026-10-31"
    assert across["available_end_date"] == "2026-11-08"
    assert across["items"][0]["partial_history"]
    assert across["summary"]["input_count"] == 3


@pytest.mark.parametrize("details,weight,strength", [
    ([{"type": "喜び", "strength": "weak"}, {"type": "joy", "strength": "strong"}], 3, "strong"),
    ([{"type": "喜び", "strength": "weak"}, {"type": "joy", "strength": "unknown"}], 1, "weak"),
])
def test_chart_counts_one_strength_per_emotion_per_record(details, weight, strength):
    duplicate = dict(row("2026-11-08T09:10:00+09:00", id="duplicate"),
                     emotion_details=details)
    another = row("2026-11-08T10:10:00+09:00", ("喜び", "weak"), ("不安", "medium"), id="another")

    for period in ("today", "week", "month"):
        result = build([duplicate, another], period=period)
        assert result["summary"]["input_count"] == 2
        assert result["summary"]["emotion_weights"]["joy"] == weight + 1
        assert result["summary"]["emotion_weights"]["anxiety"] == 2
    records = build([duplicate, another])["time_buckets"][1]["records"]
    assert records[0]["emotions"] == [{"key": "joy", "weight": weight}]
    exported = build([duplicate, another], include_records=True)["items"][0]["records"]
    assert exported[0]["emotions"] == [{"key": "joy", "weight": weight, "strength": strength}]


def test_today_bands_are_JST_and_future_slots_are_separate_from_missing():
    result = weather.build_live_kokoro_weather_from_rows([
        row("2026-11-07T14:59:59Z", ("喜び", "strong")),
        row("2026-11-07T15:00:00Z", ("平穏", "weak")),
        row("2026-11-07T21:00:00Z", ("不安", "strong")),
    ], now_utc=datetime.fromisoformat("2026-11-08T10:00:00+09:00"))
    assert result["summary"]["input_count"] == 2
    assert [x["status"] for x in result["time_buckets"]] == ["ok", "ok", "future", "future"]
    assert result["next_anchor"] is None


@pytest.mark.parametrize("period,anchor,start,end,size", [
    ("week", None, "2026-11-02", "2026-11-08", 7),
    ("month", None, "2026-11-01", "2026-11-08", 8),
    ("month", "2026-10-31", "2026-10-01", "2026-10-31", 31),
    ("month", "2024-02-20", "2024-02-01", "2024-02-29", 29),
    ("week", "2026-01-01", "2025-12-29", "2026-01-04", 7),
])
def test_calendar_ranges_and_month_days_are_not_four_week_buckets(period, anchor, start, end, size):
    result = build([], period=period, anchor=anchor)
    assert (result["start_date"], result["end_date"]) == (start, end)
    assert len(result["items"]) == size
    assert all(x["input_count"] == 0 and not any(x["emotion_weights"].values()) for x in result["items"])


def test_week_keeps_unrecorded_gap_and_never_imputes_calm_or_future():
    result = weather.build_live_kokoro_weather_from_rows([
        row("2026-11-02T12:00:00+09:00", ("喜び", "strong")),
        row("2026-11-04T12:00:00+09:00", ("不安", "strong")),
    ], period="week", now_utc=datetime.fromisoformat("2026-11-04T13:00:00+09:00"))
    assert result["summary"]["recorded_days"] == 2
    assert [x["status"] for x in result["items"]] == ["ok", "no_observation", "ok", "future", "future", "future", "future"]


def test_existing_history_retention_clamps_partial_period_and_navigation():
    cutoff = NOW - timedelta(days=365)
    result = build([
        row("2025-11-08T21:39:59+09:00", ("喜び", "strong")),
        row("2025-11-08T21:40:00+09:00", ("不安", "medium")),
    ], period="month", anchor="2025-11-01", history_start_utc=cutoff)
    assert result["partial_history"] is True
    assert result["summary"]["input_count"] == 1
    assert result["items"][0]["status"] == "outside_history"
    assert result["items"][7]["partial_history"] is True
    assert result["previous_anchor"] is None
    free = history_material_window_utc("free", now_utc=NOW)
    with pytest.raises(PermissionError):
        build([], period="month", anchor="2026-09-01", history_start_utc=free["start_utc"])


@pytest.mark.asyncio
async def test_paginated_owner_only_read_handles_short_server_pages_and_more_than_1000(monkeypatch):
    source = [row(f"2026-11-08T12:00:00+09:00", ("喜び", "weak"), id=f"{i:06}") for i in range(1101)]
    calls = []
    async def get(path, *, params, timeout):
        calls.append(params)
        assert path == "/rest/v1/emotions" and params["user_id"] == "eq.owner"
        assert "memo" not in params["select"]
        if len(calls) > 1:
            cursor = min((len(calls) - 1) * 400, len(source)) - 1
            assert f"id.gt.{cursor:06}" in params["and"]
        index = (len(calls) - 1) * 400
        return httpx.Response(200, json=source[index:index+400])
    monkeypatch.setattr(weather, "sb_get", get)
    result = await weather.build_live_kokoro_weather("owner", now_utc=NOW)
    assert result["summary"]["input_count"] == 1101
    assert len(calls) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["json", "status", "owner", "cursor"])
async def test_bad_or_failed_later_page_never_returns_partial_success(monkeypatch, bad):
    first = row("2026-11-08T12:00:00+09:00", ("平穏", "medium"))
    responses = [httpx.Response(200, json=[first])]
    responses.append({
        "json": httpx.Response(200, text="not-json"),
        "status": httpx.Response(503),
        "owner": httpx.Response(200, json=[dict(first, user_id="other")]),
        "cursor": httpx.Response(200, json=[first]),
    }[bad])
    monkeypatch.setattr(weather, "sb_get", AsyncMock(side_effect=responses))
    with pytest.raises(RuntimeError):
        await weather.build_live_kokoro_weather("owner", now_utc=NOW)


@pytest.mark.asyncio
async def test_chart_and_emlis_share_the_recorded_selection_and_its_visibility(monkeypatch):
    prior = dict(row("2026-11-08T09:00:00+09:00", id="prior"), memo="Private",
                 emotion_details=[{"type": "喜び", "strength": "weak"},
                                  {"key": "joy", "level": "strong"}])
    current = row("2026-11-08T21:40:00+09:00", ("喜び", "medium"), id="current")
    calls = []

    async def get(path, *, params, timeout):
        assert path == "/rest/v1/emotions" and params["user_id"] == "eq.owner"
        assert "memo" not in params["select"] and "is_secret.eq.false" in params["and"]
        calls.append(params)
        return httpx.Response(200, json=[] if "id.gt." in params["and"] else [
            record for record in (prior, current) if not record["is_secret"]])

    monkeypatch.setattr(weather, "sb_get", get)

    async def observe():
        graph = await weather.build_live_kokoro_weather("owner", now_utc=NOW, include_records=True)
        compare = await weather.build_emlis_kokoro_comparison(
            "owner", NOW, current_record=current, history_start_utc=None, source_id=prior["id"])
        return graph, compare

    original, previous = await observe()
    assert original["items"][0]["records"][0] == {
        "created_at": prior["created_at"],
        "emotions": [{"key": "joy", "weight": 3, "strength": "strong"}],
    }
    assert previous["source_id"] == prior["id"]
    assert previous["previous"] == {"喜び": "strong"} and previous["current"] == {"喜び": "medium"}
    assert calls[-1]["id"] == "in.(prior,current)"

    prior["memo"] = "Changed private note"
    assert (await observe()) == (original, previous)
    prior["emotion_details"][1]["level"] = "medium"
    changed, updated = await observe()
    assert changed["revision"] != original["revision"] and updated["revision"] != previous["revision"]
    assert changed["items"][0]["records"][0]["emotions"] == [{"key": "joy", "weight": 2, "strength": "medium"}]
    assert updated["previous"] == {"喜び": "medium"}

    prior["is_secret"] = True
    visible, comparison = await observe()
    assert visible["summary"]["input_count"] == 1 and visible["revision"] != changed["revision"]
    assert comparison is None


@pytest.mark.asyncio
async def test_authenticated_route_allows_historical_free_reads_and_rereads_new_save_or_deletion(monkeypatch):
    source, calls = [], []
    async def require(authorization):
        if authorization != "Bearer valid":
            raise HTTPException(status_code=401)
        return "owner"
    async def get(path, *, params, timeout):
        calls.append(params)
        return httpx.Response(200, json=[] if "id.gt." in params["and"] else source.copy())
    monkeypatch.setattr(reads, "_require_user_id", require)
    monkeypatch.setattr(reads, "_resolve_viewer_tier", AsyncMock(return_value="free"))
    monkeypatch.setattr(reads, "_now_utc", lambda: NOW)
    monkeypatch.setattr(weather, "sb_get", get)
    app = FastAPI()
    reads.register_analysis_read_routes(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
        assert (await client.get("/analysis/kokoro-weather")).status_code == 401
        async def get_weather(query=""):
            return await client.get("/analysis/kokoro-weather" + query, headers={"Authorization": "Bearer valid"})
        assert (await get_weather()).json()["summary"]["input_count"] == 0
        source.extend(example_rows())
        revisions = (await get_weather("?revisions_only=true&user_id=other")).json()
        assert revisions["version"] == "kokoro.weather.revisions.v1"
        for period in ("today", "week", "month"):
            result = await get_weather(f"?period={period}&user_id=other")
            assert result.status_code == 200
            assert result.headers["cache-control"] == "private, no-store"
            assert result.json()["summary"]["input_count"] == 6
            assert revisions["periods"][period] == {
                "start_date": result.json()["start_date"],
                "revision": result.json()["revision"],
                "has_records": True,
            }
        exported = await get_weather("?period=month&include_records=true&user_id=other")
        assert exported.status_code == 200
        assert exported.headers["cache-control"] == "private, no-store"
        assert len(exported.json()["items"][-1]["records"]) == 6
        source.append(row("2026-11-08T21:20:00+09:00", ("SelfInsight", "strong")))
        assert (await get_weather("?revisions_only=true")).json()["periods"] == revisions["periods"]
        source[0]["emotion_details"][0]["strength"] = "weak"
        corrected = (await get_weather("?revisions_only=true")).json()["periods"]
        assert all(corrected[p]["revision"] != revisions["periods"][p]["revision"] for p in corrected)
        source.clear()
        removed = (await get_weather("?revisions_only=true")).json()["periods"]
        assert all(not removed[p]["has_records"] and removed[p]["revision"] != corrected[p]["revision"] for p in removed)
        assert (await get_weather()).json()["summary"]["input_count"] == 0
        source.append(row("2024-09-30T22:10:00+09:00", ("喜び", "strong")))
        older = await get_weather("?period=month&anchor=2024-09-01")
        assert older.status_code == 200
        assert older.json()["summary"]["input_count"] == 1
        ranged = "?period=month&include_records=true"
        report = await get_weather(ranged + "&start_date=2026-10-09&end_date=2026-11-08")
        assert report.status_code == 200
        assert len(report.json()["items"]) == 31
        assert report.json()["available_start_date"] is None
        old_export = await get_weather(ranged + "&start_date=2024-09-30&end_date=2024-10-02")
        assert old_export.status_code == 200
        assert old_export.json()["items"][0]["records"][0]["emotions"] == [
            {"key": "joy", "weight": 3, "strength": "strong"},
        ]
        for query in ("?period=year", "?anchor=2026-11-09", "?anchor=2026-02-30", "?anchor=0001-01-01",
                      "?revisions_only=true&anchor=2026-11-08", "?revisions_only=true&include_records=true",
                      ranged + "&start_date=2026-11-01", ranged + "&start_date=2026-11-03&end_date=2026-11-02",
                      ranged + "&start_date=2026-10-08&end_date=2026-11-08",
                      ranged + "&start_date=2026-11-08&end_date=2026-11-09",
                      ranged + "&start_date=2026-11-08&end_date=2026-11-08&anchor=2026-11-01",
                      "?period=month&start_date=2026-11-01&end_date=2026-11-08"):
            assert (await get_weather(query)).status_code == 422
        monkeypatch.setattr(weather, "sb_get", AsyncMock(return_value=httpx.Response(200, text="bad-json")))
        assert (await get_weather()).status_code == 503
    assert all(params["user_id"] == "eq.owner" for params in calls)
