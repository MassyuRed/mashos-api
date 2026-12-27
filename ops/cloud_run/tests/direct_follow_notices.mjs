// Isolated PostgreSQL. No external connections, notification queues or real accounts.
// Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite node ops/cloud_run/tests/direct_follow_notices.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const { PGlite } = await import(pathToFileURL(join(process.env.Q2_PGLITE_MODULE, "dist/index.js")).href);
const file = name => readFileSync(new URL("../../../supabase/migrations/" + name, import.meta.url), "utf8");
const migration = file("20261227113100_emlis_direct_follow_notices.sql");
const targetMigration = file("20261227114300_follow_notice_profile_target.sql");
const moderation = file("20261202083058_content_moderation.sql");
function section(start, end) {
  const a = moderation.indexOf(start), b = moderation.indexOf(end, a);
  assert.ok(a >= 0 && b > a);
  return moderation.slice(a, b);
}
const db = new PGlite();
const users = Array.from({ length: 8 }, (_, i) => "00000000-0000-4000-8000-00000000000" + (i + 1));
const [owner, other, old, approved, one, two, three, four] = users;
const direct = "select public.emlis_direct_follow($1,$2) as result";
const history = "select public.emlis_follow_notice_page($1,$2,$3) as result";
const receipt = "select public.emlis_read_follow_notices($1,$2) as result";
async function call(sql, args, role = "service_role") {
  assert.ok(["anon", "authenticated", "service_role"].includes(role));
  await db.exec("set role " + role);
  try {
    return (await db.query(sql, args)).rows[0].result;
  } finally {
    await db.exec("reset role");
  }
}
const follow = (who, to = owner) => call(direct, [who, to]);
const page = (to = owner, offset = 0, limit = 20) => call(history, [to, offset, limit]);
const mark = (to, ...ids) => call(receipt, [to, "{" + ids.join(",") + "}"]);
const linked = async (who, to = owner) => (await db.query(
  "select 1 from public.myprofile_links where viewer_user_id=$1 and owner_user_id=$2", [who, to])).rows.length === 1;
const empty = { unread_count: 0, items: [] };

try {
  await db.exec(`
    create role anon;
    create role authenticated;
    create role service_role bypassrls;
    create table public.profiles(id uuid primary key, display_name text);
    create table public.account_visibility_settings(
      user_id uuid primary key, is_private_account boolean, requires_follow_approval boolean);
    create table public.myprofile_links(
      viewer_user_id uuid references public.profiles(id) on delete cascade,
      owner_user_id uuid references public.profiles(id) on delete cascade,
      created_at timestamptz not null default now(), primary key(viewer_user_id, owner_user_id));
    alter table public.myprofile_links enable row level security;
    create table public.user_blocks(blocker_user_id uuid, blocked_user_id uuid, primary key(blocker_user_id, blocked_user_id));
    create table public.follow_requests(requester_user_id uuid, target_user_id uuid);
    create table public.myprofile_requests(requester_user_id uuid, requested_user_id uuid, status text);
    create table public.friend_requests(like public.myprofile_requests);
    create table public.friend_links(user_id uuid, friend_user_id uuid);
    create table public.friendships(like public.friend_links);
    grant select, insert, update, delete on all tables in schema public to service_role;
    ${section("CREATE SCHEMA moderation_internal", "CREATE TRIGGER moderation_keep_blocks_on_follow_requests")}
    ${section("CREATE FUNCTION public.moderation_set_user_block_v1(", "CREATE FUNCTION public.moderation_read_user_blocks_v1(")}
  `);
  for (const [i, id] of users.entries()) {
    await db.query("insert into profiles values ($1,$2)", [id, "テスト" + i]);
  }
  await db.query("insert into myprofile_links(viewer_user_id,owner_user_id) values ($1,$2)", [old, owner]);
  await db.exec("begin;\n" + migration + "\ncommit;");
  for (const role of ["anon", "authenticated"]) {
    for (const [sql, args] of [
      [direct, [one, owner]], [history, [owner, 0, 20]], [receipt, [owner, "{}"]],
      ["select * from emlis_follow_inbox.notices", []],
    ]) {
      await assert.rejects(call(sql, args, role), { code: "42501" });
    }
  }
  await assert.rejects(follow(owner), { code: "22023" });
  await assert.rejects(follow(null), { code: "22023" });
  assert.equal(await follow(old), true);
  assert.deepEqual(await page(), empty);

  // A setting change between the API's first check and the DB write must win.
  await db.query("insert into account_visibility_settings values ($1,false,true)", [owner]);
  assert.equal(await follow(approved), false);
  assert.equal(await linked(approved), false);
  await db.query("insert into myprofile_links(viewer_user_id,owner_user_id) values ($1,$2)", [approved, owner]);
  await db.exec("update account_visibility_settings set is_private_account=true,requires_follow_approval=null");
  assert.equal(await follow(one), false);
  assert.equal(await linked(one), false);
  await db.exec("update account_visibility_settings set requires_follow_approval=false");
  assert.equal(await follow(approved), true);
  assert.deepEqual(await page(), empty);

  // Even a failure after link insertion rolls back both operations.
  await db.exec("revoke insert on emlis_follow_inbox.notices from service_role");
  await assert.rejects(follow(one), { code: "42501" });
  assert.equal(await linked(one), false);
  await db.exec("grant insert on emlis_follow_inbox.notices to service_role");
  assert.equal(await follow(one), true);
  const original = (await page()).items[0];
  await db.exec("begin;\n" + targetMigration + "\ncommit;");
  const first = (await page()).items[0];
  assert.deepEqual(first, { ...original, follower_user_id: one });
  assert.equal((await page(other)).items.length, 0);
  for (const role of ["anon", "authenticated"]) {
    await assert.rejects(call(history, [owner, 0, 20], role), { code: "42501" });
  }
  assert.deepEqual(Object.keys(first).sort(), ["display_name", "follower_user_id", "id", "published_at", "read_at"]);
  assert.equal(first.display_name, "テスト4");
  assert.equal(first.read_at, null);
  assert.equal(Date.parse(first.published_at), (await db.query(
    "select created_at from myprofile_links where viewer_user_id=$1", [one])).rows[0].created_at.getTime());
  assert.equal(await follow(one), true);
  assert.deepEqual(await page(), { unread_count: 1, items: [first] });
  assert.deepEqual(await page(one), empty);
  assert.equal(await follow(one, other), true); // No settings row.
  const foreign = (await page(other)).items[0];
  await db.exec("update account_visibility_settings set is_private_account=false,requires_follow_approval=null");
  assert.equal(await follow(two), true);
  assert.equal(await follow(three), true);
  await db.query(`update emlis_follow_inbox.notices set created_at=case when viewer_user_id=$1
    then '2026-12-26 14:59:59Z'::timestamptz else '2026-12-26 15:00:00Z'::timestamptz end where owner_user_id=$2`,
    [one, owner]);
  const all = await page();
  assert.deepEqual(await page(owner, 0, 0), { unread_count: 3, items: [] });
  assert.equal(all.items.length, 3);
  assert.equal(all.items[2].id, first.id);
  assert.ok(all.items[0].id > all.items[1].id);
  assert.deepEqual([...(await page(owner, 0, 1)).items, ...(await page(owner, 1, 2)).items], all.items);
  assert.equal(await mark(other, first.id), 0);
  assert.equal(await mark(owner, first.id, first.id, foreign.id, all.items[0].id), 2);
  const read = await page();
  assert.equal(read.unread_count, 1);
  assert.deepEqual(read.items.map(item => !!item.read_at), [true, false, true]);
  assert.equal(await mark(owner, first.id), 0);
  assert.equal(await follow(one), true);
  assert.deepEqual(await page(), read);
  assert.deepEqual(await page(other), { unread_count: 1, items: [foreign] });

  await db.query("delete from myprofile_links where viewer_user_id=$1 and owner_user_id=$2", [one, owner]);
  assert.equal((await page()).items.length, 2);
  assert.equal(await follow(one), true);
  const replacement = (await page()).items.find(item => item.display_name === first.display_name);
  assert.notEqual(replacement.id, first.id);
  assert.equal(replacement.read_at, null);
  assert.equal(await mark(owner, first.id), 0);
  assert.equal((await page()).unread_count, 2);
  await db.query("update profiles set display_name='改名後' where id=$1", [one]);
  assert.equal((await page()).items.find(item => item.id === replacement.id).display_name, "改名後");

  // Use the deployed block function and relationship trigger, including both directions.
  assert.equal(await follow(owner, one), true);
  await call("select public.moderation_set_user_block_v1($1,$2,true) as result", [owner, one]);
  assert.deepEqual(await page(one), empty);
  assert.equal((await page()).unread_count, 1);
  assert.equal((await page()).items.length, 2);
  await assert.rejects(follow(one), { code: "42501", message: "relationship_unavailable" });
  await assert.rejects(follow(owner, one), { code: "42501" });
  assert.equal((await page(other)).unread_count, 1);
  await db.query("delete from profiles where id=$1", [one]);
  assert.deepEqual(await page(other), empty);
  assert.equal(await follow(four), true);
  await db.query("delete from profiles where id=$1", [owner]);
  assert.deepEqual(await page(), empty);
  assert.equal((await db.query("select 1 from emlis_follow_inbox.notices")).rows.length, 0);
  console.log("PASS: direct-only, approval, legacy, rollback, no delivery dependency, ACL, pages, receipts, retries, blocks and deletion");
} finally {
  await db.close();
}
