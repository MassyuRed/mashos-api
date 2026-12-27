// In-memory PostgreSQL only. No credentials, external requests or live notifications.
// Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite node ops/cloud_run/tests/visible_emotion_receipts.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const { PGlite } = await import(pathToFileURL(join(process.env.Q2_PGLITE_MODULE, "dist/index.js")).href);
const sql = readFileSync(new URL("../../../supabase/migrations/20261227111000_emlis_visible_emotion_receipts.sql", import.meta.url), "utf8");
const db = new PGlite();
const [viewer, other, author, second] = [1, 2, 3, 4].map(n => "00000000-0000-4000-8000-00000000000" + n);
const readSQL = "select public.emlis_notice_read($1::uuid,$2::bigint[]) as result";
const pageSQL = "select public.emlis_notice_page($1::uuid,$2::bigint) as result";

async function call(query, args, role = "service_role") {
  assert.ok(["anon", "authenticated", "service_role"].includes(role));
  await db.exec("set role " + role);
  try {
    const { rows } = await db.query(query, args);
    return rows[0].result;
  } finally {
    await db.exec("reset role");
  }
}

const mark = (user, ids) => call(readSQL, [user, Array.isArray(ids) ? "{" + ids.join(",") + "}" : ids]);
const page = (user, before) => call(pageSQL, [user, before]);
const idsOf = rows => rows.map(row => row.id);
const descending = head => Array.from({ length: 20 }, (_, i) => head - i);
const receipts = async () => (await db.query(`
  select id::int, web_push_read_at::text as stamp from public.friend_emotion_feed
  where web_push_read_at is not null order by id`)).rows;
const cursors = async () => (await db.query("select user_id,last_read_at::text from public.friend_feed_reads order by user_id")).rows;
const consent = (user, allowed) => db.query("update fixture_consent set allowed=$2 where uid=$1", [user, allowed]);

try {
  await db.exec(`
    create role anon;
    create role authenticated;
    create role service_role;
    create schema emlis_health_consent;
    create table fixture_consent(uid uuid primary key, allowed boolean);
    create function emlis_health_consent.server_status(uuid) returns jsonb language sql stable as $$
      select jsonb_build_object('granted',allowed) from public.fixture_consent where uid=$1
    $$;
    create table public.friend_emotion_feed(
      id bigint primary key, viewer_user_id uuid not null, owner_user_id uuid not null,
      owner_name text not null default 'fixture', items jsonb not null default '[]',
      created_at timestamptz not null, web_push_read_at timestamptz);
    alter table public.friend_emotion_feed enable row level security;
    create table public.friend_feed_reads(user_id uuid primary key,last_read_at timestamptz);
    create table public.follow_author_visibility_effective_v1(
      follower_user_id uuid, author_user_id uuid, can_receive_emotion_notifications boolean,
      primary key(follower_user_id,author_user_id));
    insert into fixture_consent values ('${viewer}',true), ('${other}',true), ('${author}',true), ('${second}',true);
    insert into public.follow_author_visibility_effective_v1 values
      ('${viewer}','${author}',true), ('${viewer}','${second}',true), ('${other}','${author}',true);
    insert into public.friend_feed_reads values ('${viewer}','2026-12-25 11:00:00+00');
    insert into public.friend_emotion_feed(id,viewer_user_id,owner_user_id,created_at)
      select n,'${viewer}','${author}',timestamptz '2026-12-25 12:00:00+00'
        - case when n<=3 then interval '1 hour' else interval '0' end
      from generate_series(1,45) n;
    insert into public.friend_emotion_feed(id,viewer_user_id,owner_user_id,created_at) values
      (82,'${viewer}','${second}','2026-12-25 11:30:00+00'),
      (99,'${other}','${author}','2026-12-25 11:45:00+00');
    update public.friend_emotion_feed set web_push_read_at='2026-12-26 10:00:00+00' where id=13;
  `);
  await db.exec(sql);
  const baseline = await receipts();
  const legacy = await cursors();
  for (const role of ["anon", "authenticated", "service_role"]) {
    for (const signature of ["emlis_notice_read(uuid,bigint[])", "emlis_notice_page(uuid,bigint)"]) {
      const result = await db.query("select has_function_privilege($1::name,$2::text,'execute') as allowed",
        [role, "public." + signature]);
      assert.equal(result.rows[0].allowed, role === "service_role");
    }
    if (role !== "service_role") {
      await assert.rejects(call(readSQL, [viewer, "{44}"], role), { code: "42501" });
      await assert.rejects(call(pageSQL, [viewer, 45], role), { code: "42501" });
    }
  }

  // A timestamp tie crosses both page boundaries. ID 82 is older despite its larger ID.
  const first = await page(viewer, 45);
  const next = await page(viewer, 25);
  const tail = await page(viewer, 5);
  assert.deepEqual(idsOf(first), descending(44));
  assert.deepEqual(idsOf(next), descending(24));
  assert.deepEqual(idsOf(tail), [4, 82, 3, 2, 1]);
  assert.ok([...first, ...next, ...tail].every(row => row.viewer_user_id === viewer && !("web_push_read_at" in row)));
  assert.deepEqual(idsOf([...first, ...next, ...tail].filter(row => row.is_read)), [13, 3, 2, 1]);
  assert.deepEqual(await page(viewer, 1), []);
  assert.equal(await page(viewer, 99), null);
  assert.equal(await page(other, 45), null);
  assert.equal(await page(viewer, 12345), null);
  assert.equal(await page(null, 45), null);
  assert.equal(await mark(null, [44]), false);
  assert.equal(await mark(other, [44]), false);
  for (const invalid of [null, [], [0], [-1], [44, 44], "{44,NULL}", "{{44,43},{42,41}}",
    [44, 99], [44, 12345], [...descending(44), 24]]) {
    assert.equal(await mark(viewer, invalid), false);
    assert.deepEqual(await receipts(), baseline);
  }

  // Revoke after rendering. One invalid entry must prevent the whole batch.
  const blocked = async () => {
    assert.equal(await mark(viewer, [4, 82]), false);
    assert.deepEqual(await receipts(), baseline);
    assert.equal(await page(viewer, 82), null);
    assert.deepEqual(idsOf(await page(viewer, 5)), [4, 3, 2, 1]);
  };
  await db.query("update public.follow_author_visibility_effective_v1 set can_receive_emotion_notifications=false where author_user_id=$1", [second]);
  await blocked();
  await db.query("update public.follow_author_visibility_effective_v1 set can_receive_emotion_notifications=true where author_user_id=$1", [second]);
  await consent(second, false);
  await blocked();
  await consent(second, null);
  await blocked();
  await consent(second, true);
  await consent(viewer, false);
  assert.equal(await page(viewer, 45), null);
  assert.equal(await mark(viewer, [4, 82]), false);
  assert.deepEqual(await receipts(), baseline);
  await consent(viewer, true);

  assert.equal(await mark(viewer, [44, 13]), true);
  assert.deepEqual(idsOf((await page(viewer, 45)).filter(row => row.is_read)), [44]);
  const committed = await receipts();
  assert.deepEqual(idsOf(committed), [13, 44]);
  assert.deepEqual(committed[0], baseline[0]);
  assert.equal(await mark(viewer, [13, 44]), true);
  assert.deepEqual(await receipts(), committed);
  assert.equal(await mark(viewer, descending(44)), true);
  assert.ok((await page(viewer, 45)).every(row => row.is_read));
  assert.deepEqual(idsOf(await page(viewer, 25)), descending(24));
  assert.equal(await mark(viewer, [4, 82]), true);
  assert.ok((await page(viewer, 5)).every(row => row.is_read));
  assert.equal(await mark(other, [99]), true);
  assert.deepEqual(idsOf(await receipts()), [4, 13, ...descending(44).reverse(), 82, 99]);
  assert.deepEqual(await cursors(), legacy);
  console.log("PASS: ACL, viewer isolation, pagination, mixed batches, consent, sharing, retries and legacy cursor");
} finally {
  await db.close();
}
