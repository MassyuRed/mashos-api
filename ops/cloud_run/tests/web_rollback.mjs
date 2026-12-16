// Node 24. Pinned + patched Web inputs only. No browser or network.
import assert from 'node:assert/strict';
import { storageMock } from './web_storage.mjs';
import { webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { runInNewContext } from 'node:vm';

const read = name => readFileSync('app/app/' + name, 'utf8');
const ui = read('records.tsx');
const start = ui.indexOf('  async function submit(event: FormEvent<HTMLFormElement>)');
const end = ui.indexOf('  const historyLink = ', start);
assert(start >= 0 && end > start);
assert.match(ui.slice(ui.indexOf('{possibleSave && checkedSave')),
  /rememberDraft\(owner, draft\);\s*setParkedDraft\(undefined\);\s*setPossibleSave\(null\)/);
const source = [
  read('client.ts'), read('records-api.ts'), read('record-session.ts'), ui.slice(start, end),
].map(ts => stripTypeScriptTypes(ts.replace(/^import .*;$/gm, ''), {mode:'transform'})
  .replace(/^export /gm, '')).join('\n');

async function exercise(zone, sent, stored) {
  const calls = [];
  let confirmed = null, checked = false, status = '', history = [];
  let owner = 'synthetic', next = null, posts = 0;
  let now = Date.parse(sent);
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  const noop = () => {};
  const harness = {
    ...storageMock(), storage:'ready', retryOnly:false,
    setRetryOnly(value) { harness.retryOnly = value; },
    crypto: webcrypto, Date: Clock, URL, Headers, AbortController, clearTimeout, setTimeout,
    window: {clearTimeout, setTimeout},
    process: {env: {NEXT_PUBLIC_EMLIS_API_URL:'https://web-check.invalid'}},
    fetch: async (url, init) => {
      assert.equal(init.method, 'POST');
      if (url.pathname === '/emotion/history/search') {
        return Response.json({user_id:owner, items:history, meta:{next_offset:next}});
      }
      posts++;
      assert.equal(url.pathname, '/emotion/submit');
      const key = init.headers.get('Idempotency-Key');
      assert.match(key, /^[0-9a-f-]{36}$/);
      calls.push({key, body:JSON.parse(init.body)});
      return Response.json({detail:'Submission receipt unavailable'}, {status:503});
    },
    request:{current:null}, owner:'live:synthetic', userId:'synthetic', demo:false, isValid:true,
    setPossibleSave(body) { harness.possibleSave = body; },
    setCheckedSave(value) { checked = value; },
    setStatus(value) { status = value; },
    setBusy:noop, recentHistory:{clear:noop}, possibleSave:null,
    confirmSaved(record) { confirmed = record.id; },
  };
  const flow = runInNewContext(source + `
    const api = makeApiRequest(async () => 'synthetic');
    const draft = {...newDraft(), memo:'会議の資料を読み直した。', memoAction:'',
      emotions:[{type:'平穏',strength:'medium'}], categories:['仕事'], notify:false};
    ({submit, reconcileSave, draft, getDraft, rememberDraft});
  `, harness);
  const send = () => flow.submit({preventDefault:noop});
  await send();
  assert(!confirmed && !checked && harness.possibleSave && flow.getDraft(harness.owner).pending);
  assert.match(status, /保存を確認できませんでした/);
  await send();
  assert.equal(calls.length, 1);
  await flow.reconcileSave();
  assert(!confirmed && checked && harness.possibleSave && calls.length === 1);
  flow.rememberDraft(harness.owner, flow.draft);
  harness.retryOnly = true;
  harness.possibleSave = null;
  now += 65_000;
  await send(); // Explicit manual retry still sends the original key and time.
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[0], calls[1]);
  assert(!confirmed && harness.possibleSave);

  assert.equal(calls[0].body.created_at, sent);
  // 840c2559 returns raw Supabase rows, with text tags separate from JSON details.
  const row = {
    id:'saved', created_at:stored, emotions:['平穏'], emotion_details:[{type:'平穏',strength:'medium'}],
    memo:'会議の資料を読み直した。', memo_action:null, category:['仕事'], is_secret:false,
  };
  async function check(entries, expected, label, account='synthetic', nextOffset=null) {
    history = entries;
    owner = account;
    next = nextOffset;
    confirmed = null;
    checked = false;
    status = '';
    await flow.reconcileSave();
    assert.equal(confirmed, expected, zone + ' ' + label);
    if (expected === null) {
      assert(harness.possibleSave && flow.getDraft(harness.owner).pending);
      if (owner === 'synthetic') assert(checked, zone + ' ' + label);
      else assert.match(status, /保存状態を読み込めませんでした/);
    }
    assert.equal(posts, 2);
    assert.equal(calls.length, 2);
  }
  await check([row], 'saved', 'timestamp without time zone');
  await check([{...row, created_at:sent}], 'saved', 'explicit UTC');
  if (!stored.endsWith('.123')) return;
  for (const stamp of ['2026-12-15 14:59:59.123000', '2026-12-15T23:59:59.123+09:00',
    '2026-12-15T06:59:59.123-08:00']) {
    await check([{...row, created_at:stamp}], 'saved', stamp);
  }
  for (const stamp of ['2026-12-15T14:59:59.124', '2026-12-15T14:59:59.123001',
    '2026-12-15T14:59:59.123001Z', '2026-12-15T14:59:59.123+09:00',
    '2026-12-15T23:59:59.123', '2026-12-15T06:59:59.123', 'bad']) {
    await check([{...row, created_at:stamp}], null, stamp);
  }
  for (const change of [{memo:'別の記録'}, {memo_action:'別の行動'}, {is_secret:true},
    {category:['生活']}, {category:['仕事','生活']}, {emotion_details:null},
    {emotion_details:[{type:'平穏', strength:'weak'}]},
    {emotions:['喜び'], emotion_details:[{type:'喜び', strength:'medium'}]}]) {
    await check([{...row, ...change}], null, Object.keys(change).join('/'));
  }
  await check([row, {...row, id:'another', created_at:sent}], null, 'two matching rows');
  await check([row, {...row, id:'another', category:['生活']}], null, 'ambiguous text and time');
  await check([row], null, 'different account', 'someone-else');
  const newer = Array.from({length:49}, (_, i) => ({...row, id:'newer'+i, created_at:'2026-12-15T15:00:00'}));
  await check([...newer, row], null, 'possible duplicate on next page', 'synthetic', 50);
  await check([...newer.slice(1), row, {...row, id:'older', created_at:'2026-12-15T14:59:59'}],
    'saved', 'tie excluded by older last row', 'synthetic', 50);
}

for (const [zone, offset] of [['Asia/Tokyo',-540], ['America/Los_Angeles',480], ['UTC',0]]) {
  process.env.TZ = zone;
  assert.equal(new Date('2026-12-15T14:59:59').getTimezoneOffset(), offset);
  // to_jsonb(timestamp without time zone) trims the fractional part.
  await exercise(zone, '2026-12-15T14:59:59.123Z', '2026-12-15T14:59:59.123');
  await exercise(zone, '2026-12-15T14:59:59.120Z', '2026-12-15T14:59:59.12');
  await exercise(zone, '2026-12-15T14:59:59.000Z', '2026-12-15T14:59:59');
}
