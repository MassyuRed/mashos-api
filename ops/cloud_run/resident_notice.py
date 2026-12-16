"""Isolated PostgreSQL 17 + staged FastAPI read path. No external notices."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

import failover_notice as early
from durable_emotion import HERE, ROOT, WORKER, _one, _rows
from recover_db import Db

FEED = "/emotion-log/feed"
READ = "/emotion-log/unread/read-feed"
STATUS = "/emotion-log/unread-status"
WEB = "/account/web-push/notices/"
PAGE = FEED + "?catch_up_after="
READ_SOURCE = "20261211104000_emotion_log_notification_read.sql"
READ_SHA = "11755d3ef65b73def7a13bb7ba7f792180f084eaa1f3232fd5193a4c1d76e329"


def _install(db):
    source = (ROOT / "supabase/migrations" / READ_SOURCE).read_bytes()
    assert sha256(source).hexdigest() == READ_SHA
    # This disposable fixture already has web_push_read_at. Add the existing
    # timestamp cursor table and retain the original Web single-item reader.
    db.script("""
        create table public.friend_feed_reads(user_id uuid primary key references auth.users,
            last_read_at timestamptz not null);
        alter table public.friend_feed_reads enable row level security;
        create policy trial_reads on public.friend_feed_reads to service_role using(true) with check(true);
        revoke all on public.friend_feed_reads from public,anon,authenticated;
        grant select,insert,update on public.friend_feed_reads to service_role;
    """)
    sql = source.decode()
    sql = "begin;\n" + sql[sql.index("create function public.emotion_log_feed_with_read_state"):]
    db.script(sql)
    db.script((HERE / "resident_notice.sql").read_text())
    # A Web click must apply the same source check and not inherit a blanket
    # timestamp acknowledgement for an unresolved individual item.
    web = sql[sql.index("create function public.web_push_emotion_feed_item"):sql.index("revoke all")]
    web = web.replace("create function", "create or replace function")
    web = web.replace("f.created_at, f.web_push_read_at", "f.created_at, f.web_push_read_at, f.catch_up_input")
    web = web.replace("where e.event->>'type' = 'emotion_log'", """where e.event->>'type' = 'emotion_log'
            and (f.catch_up_input is null or f.catch_up_input=i.id)
            and recovery_model.notice_visible(i.user_id,p_owner,f.created_at,f.items)""")
    web = web.replace("coalesce(t.created_at <= r.last_read_at, false)",
                      "coalesce(t.catch_up_input is null and t.created_at <= r.last_read_at, false)")
    db.script(web)
    for role in ("anon","authenticated"):
        for query in ("emlis_notice_page(null,0)", "emlis_notice_read(null,null)",
                      "emotion_log_feed_with_read_state(null,1)", "web_push_emotion_feed_item(null,null,true)"):
            assert db.query("select public." + query, role=role).get("code") == "42501"


def _cases(db):
    return {r["scenario"]:r for r in _rows(db, """
        select c.*,e.id as event,f.id as feed from recovery_model.emo_cases c
        join public.friend_emotion_feed f on f.viewer_user_id=c.viewer
        left join public.web_push_events e on e.owner_id=c.viewer where f.owner_user_id=c.sender""")}


def _backlog(db):
    # A full queue behind a tied timestamp: 42 additional unconfirmed native
    # entries plus 21 ordinary entries. Real save and fanout, simulated job
    # outcomes, no provider requests. Different authors share this timestamp.
    db.script("""
    do $fixture$
    declare
        viewer_id uuid := (select viewer from recovery_model.emo_cases where scenario='before');
        author uuid;
        input uuid;
        task jsonb;
        moment timestamptz := clock_timestamp();
    begin
      for n in 1..63 loop
        author := gen_random_uuid(); input := gen_random_uuid();
        insert into auth.users values(author);
        insert into public.profiles(id,display_name,subscription_tier) values(author,'架空','plus');
        insert into public.myprofile_links values(viewer_id,author);
        perform public.emlis_save_with_initial(author,input,jsonb_build_object(
            'created_at',moment,'is_secret',true,'notify_followers',true,'receive_emlis_questions',false,
            'emotions',jsonb_build_array('平穏'),'memo','synthetic_private_739',
            'emotion_details','[{"type":"平穏","strength":"medium"}]'::jsonb));
        update recovery_model.effects set available_at=now()+interval '1 day'
            where input_id=input and kind<>'notify';
        task := public.emlis_effect_take();
        if (task->>'p_input_id')::uuid is distinct from input
            or public.emlis_effect_begin_atomic(input,'notify',(task->>'p_token')::uuid) is null
            then raise exception 'Backlog claim failed'; end if;
        if public.emlis_queue_notification(input,(task->>'p_token')::uuid,
                jsonb_build_array(jsonb_build_object('viewer_user_id',viewer_id,'push_enabled',n<=42))) is not true
            then raise exception 'Backlog reservation failed'; end if;
        if n<=42 then
          update public.astor_jobs set status='running',worker_id='offline',attempts=1,
            started_at=clock_timestamp(),updated_at=clock_timestamp()
            where job_type='send_fcm_push_v1' and user_id=author and status='queued';
          update public.astor_jobs set status='failed',last_error='emotion_delivery_unconfirmed',
             finished_at=clock_timestamp() where user_id=author and notice_phase='prepared';
          if not found then raise exception 'Missing backlog claim'; end if;
        end if;
      end loop;
    end $fixture$;
    """)


class Offline:
    """Staged routes and validators. Only the auth endpoint, follow-request
    counter, and PostgREST transport are replaced with disposable adapters."""
    def __init__(self, db):
        self.db = db
        self.cases = _cases(db)
        self.app = FastAPI()
        self.down = False

    def bind(self, patch):
        import api_emotion_log as log
        import api_emotion_submit as submit
        import api_follow as follow
        import api_web_push as web
        import emotion_follower_visibility as visibility
        import web_push
        for module in (log, follow, web, visibility, web_push):
            assert Path(module.__file__).parent == WORKER

        async def resolve(token):
            if token not in self.cases:
                raise HTTPException(401, "Offline account required")
            return self.cases[token]["viewer"]

        async def owner(authorization):
            return {"id":await resolve((authorization or "").removeprefix("Bearer "))}

        async def read(table, uid):
            if table == "friend_request_reads":
                return None
            assert table == "friend_feed_reads"
            return _one(self.db, """select (select last_read_at from public.friend_feed_reads
                    where user_id=$1)""", uid, service=True)

        async def update(table, uid, stamp):
            assert table == "friend_feed_reads"
            _rows(self.db, """insert into public.friend_feed_reads values($1,$2)
                on conflict(user_id) do update set last_read_at=greatest(
                    public.friend_feed_reads.last_read_at,excluded.last_read_at)""", uid, stamp, service=True)
            return True

        patch.setattr(submit, "_ensure_supabase_config", lambda: None)
        patch.setattr(submit, "_sb_get_shared", early._Bridge(self.db, "before").get)
        patch.setattr(log, "_resolve_user_id_from_token", resolve)
        patch.setattr(web, "_fetch_auth_user", owner)
        patch.setattr(follow, "_fetch_latest_pending_request_head_and_count", AsyncMock(return_value=(None,0)))
        patch.setattr(follow, "_fetch_last_read_at", read)
        patch.setattr(log, "_fetch_last_read_at", read)
        patch.setattr(log, "_upsert_last_read_at", update)
        patch.setattr(visibility, "sb_post_rpc", self.rpc)
        patch.setattr(web_push, "sb_post_rpc", self.rpc)
        log.register_emotion_log_routes(self.app)
        web.register_web_push_routes(self.app)

    async def rpc(self, name, body, **kw):
        if self.down:
            return httpx.Response(503, text="offline")
        names = {
            "emotion_log_feed_with_read_state":"viewer_user_id limit",
            "emotion_log_feed_for_viewer":"viewer_user_id limit",
            "emlis_notice_page":"viewer after",
            "emlis_notice_read":"viewer ids",
            "web_push_event_metadata":"event owner",
            "web_push_emotion_feed_item":"event owner mark_read",
            "emotion_notification_recipients_allowed":"owner_user_id viewer_user_ids",
        }[name].split()
        keys = ["p_"+n for n in names]
        assert set(keys) == set(body)
        args = ["$"+str(i) for i in range(1,len(names)+1)]
        if name == "emlis_notice_read":
            args[-1] += "::bigint[]"
        sql = "select public."+name+"("+",".join(args)+")"
        value = _one(self.db,sql,*(body[k] for k in keys),service=True)
        return httpx.Response(200, content=json.dumps(value))

    async def call(self, path=FEED, account="before", *, data=None, code=200):
        headers = {"Authorization":"Bearer "+account} if account else {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                     base_url="https://offline.invalid",trust_env=False) as http:
            reply = await http.request("GET" if data is None else "POST",path,json=data,headers=headers)
        assert reply.status_code == code and "synthetic_private" not in reply.text
        if code != 200:
            return
        if data is None:
            assert reply.headers["cache-control"] == "private, no-store"
        result = reply.json()
        if path.startswith(FEED):
            assert result["supports_displayed_ids"] is True and result["status"] == "ok"
            assert len(result["items"])<=20
            for item in result["items"]:
                assert set(item)=={"id","ownerName","items","timeLabel","createdAt","created_at","is_read"}
                assert item["items"] == [{"type":"平穏","strength":"medium"}]
                assert item["ownerName"] == "架空"
            return result["items"]
        return result

    async def ack(self, ids, *, code=200, account="before"):
        return await self.call(READ,account,data={"displayed_ids":ids,"last_seen_created_at":"displayed_ids_only"},
                               code=code)


async def _open(client):
    for scenario in early.AMBIGUOUS:
        item, = await client.call(PAGE+"0",scenario)
        assert item["id"]==client.cases[scenario]["feed"] and not item["is_read"]
        assert (await client.call(STATUS,scenario))["feed_unread"]
    for scenario in ("revoked","mute","hidden"):
        assert await client.call(FEED,scenario)==[] and await client.call(PAGE+"0",scenario)==[]
        assert not (await client.call(STATUS,scenario))["feed_unread"]
    # The caller may lose this entire response. There is still no read receipt.
    assert (await client.call())[0]["is_read"] is False


async def _check(client):
    db = client.db
    before = client.cases["before"]
    initial = before["feed"]
    other = client.cases["after"]["feed"]
    url = WEB+before["event"]
    await client.call(account=None,code=401)
    await client.call(url,account="after",code=404)
    await client.call(PAGE+"-1",code=422)
    for bad in ([],[initial,initial],[True],[0],None,list(range(1,22))):
        await client.ack(bad,code=422)
    await client.ack([initial,other],code=409)
    client.down = True
    for target in (FEED,STATUS,PAGE+"0"):
        await client.call(target,code=503)
    await client.ack([initial],code=503)
    client.down = False
    await _open(client)
    # Normal individual reads are idempotent, including an opted-in private
    # emotion with no Web event. No global read cursor is manufactured.
    for key in ("private","ready"):
        item, = await client.call(FEED,key)
        assert not item["is_read"]
        assert (await client.ack([item["id"]],account=key))["last_read_at"] is None
        assert not (await client.call(STATUS,key))["feed_unread"]
    # Catch-up also works after a Web event has expired.
    _rows(db,"update public.web_push_events set expires_at=now() where id=$1",client.cases["after"]["event"])
    await client.call(WEB+client.cases["after"]["event"],"after",code=404)
    assert (await client.call(PAGE+"0","after"))[0]["id"]==other

    _backlog(db)
    first = await client.call()
    assert len(first)==20 and initial in [r["id"] for r in first]
    assert all(not r["is_read"] for r in first)
    assert _one(db,"""select count(*)=63 from public.friend_emotion_feed
        where viewer_user_id=$1 and created_at>$2""",before["viewer"],first[-1]["created_at"])
    pages = []
    for n in (20,20,3,0):
        page = await client.call(PAGE+str(pages[-1] if pages else 0))
        assert len(page)==n and all(not item["is_read"] for item in page)
        pages.extend(r["id"] for r in page)
    assert pages[0]==initial and pages==sorted(set(pages))
    assert pages[:20]==[r["id"] for r in await client.call(PAGE+"0")]

    # Distinct item receipts do not falsely clear tied or later items. The
    # timestamp-only compatibility path may clear ordinary entries only.
    ordinary = [r["id"] for r in first if r["id"] not in pages]
    assert len(ordinary)==15
    await client.ack(ordinary)
    next_page = await client.call()
    assert not set(ordinary).intersection(r["id"] for r in next_page)
    assert sum(r["id"] not in pages for r in next_page)==6
    await client.call(READ,data={"last_seen_created_at":first[0]["created_at"]})
    assert (await client.call(STATUS))["feed_unread"]
    assert (await client.call(url))["feed_item"]["is_read"] is False
    assert len(await client.call(PAGE+"0"))==20
    # Permissions are checked after listing, again on click and on read.
    _rows(db,"insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled) values($1,$2,false)",
          before["viewer"],before["sender"])
    assert initial not in [r["id"] for r in await client.call()]
    assert initial not in [r["id"] for r in await client.call(PAGE+"0")]
    await client.ack(pages[:2],code=409)
    await client.call(url,code=404)
    await client.call(url+"/read",data={},code=404)
    _rows(db,"delete from public.friend_notification_settings where viewer_user_id=$1 and owner_user_id=$2",
          before["viewer"],before["sender"])
    assert [r["id"] for r in await client.call(PAGE+"0")]==pages[:20]
    assert (await client.call(url+"/read",data={}))["read"] is True
    assert (await client.call(url))["feed_item"]["is_read"]
    assert (await client.call(PAGE+"0"))[0]["id"]==pages[1]
    stamp = _one(db,"select web_push_read_at::text from public.friend_emotion_feed where id=$1",initial)
    for _ in range(2):
        await client.ack([initial])
        await client.call(url+"/read",data={})
    assert _one(db,"select web_push_read_at::text from public.friend_emotion_feed where id=$1",initial)==stamp
    for offset in (1,21,41):
        ids = pages[offset:offset+20]
        assert [r["id"] for r in await client.call(PAGE+"0")]==ids
        assert (await client.call(STATUS))["feed_unread"]
        await client.ack(ids)
        await client.ack(ids)
    assert not (await client.call(STATUS))["feed_unread"]
    assert await client.call(PAGE+"0")==[]
    assert all(r["is_read"] for r in await client.call())
    assert _one(db,"""select count(*)=12 and count(*) filter(where not accepted)=2
         from recovery_model.emo_boundary""")
    assert _one(db,"""select count(*)=6 from public.astor_jobs j join recovery_model.emo_cases c
        on j.user_id in (c.viewer,c.sender) where c.scenario in ('before','after','timeout')
          and j.status='failed' and j.last_error='emotion_delivery_unconfirmed'""")


def run(conn, phase, *, open_same):
    assert __debug__ and conn.info.dbname=="emlis_disposable_notice"
    early.run(conn,phase)
    db = Db(conn)
    if phase=="prepare":
        _install(db)
        return
    if phase=="primary":
        return
    assert _one(db,"""select count(*)=3 from public.friend_emotion_feed
        where catch_up_input is not null and web_push_read_at is null""")
    with open_same() as fresh, pytest.MonkeyPatch.context() as patch:
        assert fresh.info.dbname==conn.info.dbname and fresh.info.backend_pid!=conn.info.backend_pid
        patch.syspath_prepend(str(WORKER))
        other = Db(fresh)
        other.prepare(first=False)
        client = Offline(other)
        client.bind(patch)
        asyncio.run(_open(client) if phase=="standby" else _check(client))
    if phase=="verify":
        assert _one(db,"""select count(*)=43 and bool_and(web_push_read_at is not null)
            from public.friend_emotion_feed where catch_up_input is not null and viewer_user_id=(
              select viewer from recovery_model.emo_cases where scenario='before')""")
