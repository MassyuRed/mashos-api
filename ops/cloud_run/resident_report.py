"""Exercise the existing saved-map routes even when a report push is lost.

Only the prior synthetic family points at this fixture. No disabled family
is enabled. Provider, authentication and database HTTP are offline adapters.
"""
import asyncio
import os
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi import FastAPI
import httpx
from psycopg.types.json import Jsonb

import cron_candidate
import failover_report as prior
from durable_push import NAMES, USERS, _load


PUSH = "bf0beaa64af7722979d6f492593bd52fdd6eda551310cd609fbb4bb568ccc272"
API = "9be0ba0bce20d974a8c041bbc0673b04fe342f25f98980d10da259be2a124941"
OWNER, OTHER = USERS["missing"], USERS["normal"]
TICK = "2026-10-31T15:00:00Z"  # JST month boundary
FLAG = "offline-private-evidence"


class Scheduled(prior.Transport):
    async def rpc(self, fn, payload, *, timeout):
        if (fn == "emlis_report_prepare" and self.step == "primary"
                and payload["p_request"]["user_id"] == str(USERS["before"])):
            # Continue beyond the old stop point into the actual local
            # preparation in the transport. No provider permission here.
            k, = self.conn.execute("select trial_push.emlis_report_prepare(%s)",
                                   (Jsonb(payload["p_request"]),)).fetchone()
            assert k is not None
            return httpx.Response(200, json=str(k))
        return await super().rpc(fn, payload, timeout=timeout)

    async def send(self, *, tokens, title, body, data, report_permit):
        import api_emotion_submit as sender
        token, = tokens
        uid = UUID(token.removeprefix("offline-"))
        local_failure = self.step == "primary" and NAMES[uid] == "before"
        legacy = NAMES[uid] == "later"
        proof = None
        calls = 0

        def credentials():
            if local_failure:
                raise ValueError("offline authorization unavailable")
            return "fixture", None, "fixture", ""

        async def post(url, *, headers, json):
            nonlocal proof, calls
            calls += 1
            msg = json if legacy else json["message"]
            assert (msg["registration_ids"] if legacy else [msg["token"]]) == tokens
            assert msg["notification"]["title"] == title and msg["notification"]["body"] == body
            assert msg["data"] == data
            result = await super(Scheduled, self).send(tokens=tokens, title=title, body=body, data=data)
            proof = result["provider_id"]
            return httpx.Response(200, json={"success": 1, "failure": 0})

        def offline_client(*, timeout):
            return nullcontext(SimpleNamespace(post=post))

        with patch.multiple(sender, FCM_PUSH_ENABLED=True, FCM_SERVER_KEY="fixture",
                _is_fcm_enabled=lambda: True, _has_fcm_v1_credentials=lambda: True,
                _get_fcm_oauth_access_token=credentials), patch.object(sender.logger, "disabled", True), \
                patch.object(httpx, "AsyncClient", offline_client):
            send = sender._send_fcm_push_legacy if legacy else sender._send_fcm_push
            result = await send(tokens=tokens, title=title, body=body, data=data, report_permit=report_permit)
        if local_failure:
            assert result["status"] == "oauth_error" and not calls and uid not in self.permits
            raise prior.PreparedStop
        assert calls <= 1
        if result["status"] == "sent":
            assert calls == 1 and proof
            result["provider_id"] = proof  # available only from the synthetic provider
        return result


def _seed(conn, cases):
    original_seed(conn, cases)
    if "missing" in cases:
        conn.execute("""alter table trial_push.candidates add column report_id uuid,
            add column report_table text, add column report_type text,
            add foreign key (user_id,report_id) references trial_reader.analysis_observed_artifacts(user_id,id)""")
        assert conn.execute("""update trial_push.candidates c set report_id=m.artifact_id,
                report_table='analysis_observed_artifacts',report_type='monthly'
            from trial_reader.analysis_cumulative_months m where m.user_id=c.user_id
            and c.user_id=%s and c.report_family='fixture_eligible'
            and m.snapshot_month=c.distribution_key::date""", (OWNER,)).rowcount == 1


original_seed = prior._seed


def _save(db, maps):
    db.execute(Path(__file__).with_suffix(".sql").read_text())
    db.execute("insert into trial_reader.profiles values(%s,'plus'),(%s,'plus')", (OWNER, OTHER))
    end = "2026-10-30T03:00:00+00:00"
    start = "2026-10-01T01:00:00+00:00"
    source = dict(tier="plus", now=end, period_start=start, period_end=end,
                  guard="analysis-db-cumulative-v1:" + "a" * 64,
                  members=[dict(original=dict(id=str(UUID(int=101)), created_at=start,
                      memo="私は考えをノートに書いた。私は仕事を続けたい。", memo_action="",
                      category=["仕事"], emotions=["平穏"], emotion_details=[]), thread=None, events=[])])
    artifact, coverage = maps.build_cumulative_map(str(OWNER), source)
    assert artifact and coverage["mapped_count"] == 1
    projection = artifact.safe_projection(authenticated_owner_scope=str(OWNER))
    text = artifact.safe_text_projection(authenticated_owner_scope=str(OWNER))["text"]
    db.execute("""insert into trial_reader.analysis_observed_artifacts values
        (%s,%s,'cumulative.v1','latest',%s,%s,%s,%s,%s,%s)""", (
            UUID(artifact.artifact_id[9:]), OWNER, start, end, end, Jsonb(projection),
            text, Jsonb({"coverage": coverage, "private": FLAG})))
    assert db.execute("select trial_reader.capture(%s,%s)", (OWNER, "2026-10-31T14:59:59Z")).fetchone() == (0,)
    for expected in (1, 0):
        assert db.execute("select trial_reader.capture(%s,%s)", (OWNER, TICK)).fetchone() == (expected,)


async def _reads(db, routes):
    import api_account_visibility as auth
    import analysis_observed_service as observed
    import report_artifact_read_service as store

    async def authenticate(token):
        return str({"fixture-owner": OWNER, "fixture-other": OTHER}[token])

    async def rpc(name, payload, *, timeout):
        assert name == "analysis_cumulative_read" and payload["p_user_id"] in (str(OWNER), str(OTHER))
        args = tuple(payload[k] for k in ("p_user_id", "p_id", "p_history", "p_limit",
                                          "p_offset", "p_month", "p_metadata_only"))
        data, = db.execute("select trial_reader.read_month(%s,%s,%s,%s,%s,%s,%s)", args).fetchone()
        return httpx.Response(200, json=data)

    async def no_legacy_row(path, *, params, timeout):
        assert path == "/rest/v1/self_structure_reports"
        assert params["user_id"] in (f"eq.{OWNER}", f"eq.{OTHER}") and params["id"].startswith("eq.")
        return httpx.Response(200, json=[])

    app = FastAPI()
    routes.register_self_structure_report_routes(app)
    rid, body, projection = db.execute("""select id,content_text,safe_projection
        from trial_reader.analysis_observed_artifacts where user_id=%s""", (OWNER,)).fetchone()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.invalid") as client:
        async def get(path, *, who="owner", status=200):
            headers = {"Authorization": "Bearer fixture-" + who} if who else {}
            result = await client.get("/self-structure/reports/" + path, headers=headers)
            assert result.status_code == status and FLAG not in result.text
            if status == 200:
                assert result.headers["cache-control"] == "private, no-store"
            else:
                assert body not in result.text
            return result.json()

        with patch.object(auth, "_resolve_user_id_from_token", authenticate), \
                patch.object(observed, "sb_post_rpc", rpc), patch.object(store, "sb_get", no_legacy_row), \
                patch.object(store, "resolve_report_view_context", AsyncMock(return_value=None)):
            detail = f"{rid}?month=2026-11"
            await get(detail, who="", status=401)
            await get(detail, who="other", status=404)
            await get(f"{UUID(int=42)}?month=2026-11", status=404)
            await get(f"{rid}?month=2026-12", status=404)
            assert not (await get("history", who="other"))["items"]
            history = await get("history")
            item, = history["items"]
            assert item["id"] == str(rid) and item["snapshot_month"] == "2026-11-01"
            assert not history["has_more"] and "content_text" not in item and "content_json" not in item
            first = await get(detail)
            assert first["item"]["content_text"] == body and first["item"]["content_json"]["watashiMap"] == projection
            assert first == await get(detail) and history == await get("history")
            with db.transaction(force_rollback=True):
                assert db.execute("update trial_reader.profiles set effective_tier='free' where id=%s",
                                  (OWNER,)).rowcount == 1
                await get(detail, status=403)
                assert not (await get("history"))["items"]
            assert first == await get(detail)


def _reader_process(open_same, phase):
    # The push and API deployments use different revisions of modules with
    # identical names. Import the API in its own child before loading push.
    pid = os.fork()
    if pid == 0:
        try:
            os.closerange(3, 1048576)
            with open_same() as db, patch.dict(cron_candidate.DIGESTS, api=API), \
                    patch.dict(os.environ, COCOLON_ANALYSIS_OBSERVED_MODE="read_only"):
                assert db.info.dbname == "emlis_disposable_report" and db.autocommit
                db.execute("set time zone 'UTC'")
                routes = _load("api", "api_self_structure_reports")
                import analysis_cumulative_service as maps
                if phase == "prepare":
                    _save(db, maps)
                with patch.object(maps, "build_cumulative_map", side_effect=AssertionError("unexpected regeneration")):
                    asyncio.run(_reads(db, routes))
            os._exit(0)
        except BaseException as exc:
            trace = exc.__traceback__
            while trace:
                if trace.tb_frame.f_code.co_filename == __file__:
                    print("REPORT_READ_STOP", type(exc).__name__, trace.tb_lineno, flush=True)
                trace = trace.tb_next
            os._exit(92)
    child, status = os.waitpid(pid, 0)
    assert child == pid and os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0


def run(conn, phase, *, open_same):
    if (not __debug__ or phase not in ("prepare", "primary", "standby", "verify")
            or conn.info.dbname != "emlis_disposable_report" or not conn.autocommit
            or conn.info.server_version // 10000 != 17):
        raise RuntimeError("isolated report rehearsal required")
    _reader_process(open_same, phase)
    with patch.multiple(prior, STAGE=PUSH, Transport=Scheduled, _seed=_seed):
        prior.run(conn, phase, open_same=open_same)
    assert conn.execute("""select c.user_id,a.state,c.delivered_at,r.attempt,d.send_status
        from trial_push.candidates c join trial_reader.analysis_cumulative_months m
          on c.user_id=m.user_id and c.report_id=m.artifact_id and c.distribution_key::date=m.snapshot_month
        join trial_push.attempts a on a.user_id=c.user_id and a.distribution_key=c.distribution_key
        left join trial_provider.receipts r on r.attempt=a.attempt
        left join trial_push.deliveries d on d.user_id=c.user_id and d.distribution_key=c.distribution_key
        where c.report_family='fixture_eligible'""").fetchall() == [
            (OWNER, "hold" if phase in ("standby", "verify") else "sending", None, None, None)]
