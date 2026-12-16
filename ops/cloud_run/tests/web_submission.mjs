// Node 24. Only run on the hash-checked Web fixture prepared by test_web_submission.py.
import assert from 'node:assert/strict';
import { storageMock } from './web_storage.mjs';
import { stripTypeScriptTypes } from 'node:module';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { webcrypto } from 'node:crypto';

const read = name => readFileSync('app/app/' + name, 'utf8');
const ui = read('records.tsx');
const start = ui.indexOf('  async function submit(event: FormEvent<HTMLFormElement>)');
const end = ui.indexOf('  async function reconcileSave()', start);
assert(start >= 0 && end > start);
const release = ui.slice(ui.indexOf('{possibleSave && checkedSave'));
assert.match(release, /rememberDraft\(owner, draft\);\s*setParkedDraft\(undefined\);\s*setPossibleSave\(null\)/);
const functions = [
  read('client.ts'), read('records-api.ts'), read('record-session.ts'), ui.slice(start, end),
].map(ts => stripTypeScriptTypes(ts.replace(/^import .*;$/gm, ''), {mode:'transform'})
  .replace(/^export /gm, '')).join('\n');

let now = Date.now();
class Clock extends Date {
  constructor(...args) { super(...(args.length ? args : [now])); }
  static now() { return now; }
}
const requests = [];
let confirmed = 0;
const none = () => {};
const apiOrigin = 'https://web-check.invalid';
let harness = {
    ...storageMock(), storage:'ready', retryOnly:false,
    setRetryOnly(value) { harness.retryOnly = value; },
  crypto: webcrypto, Date: Clock, URL, Headers, AbortController, clearTimeout, setTimeout,
  window: {clearTimeout, setTimeout}, process: {env: {NEXT_PUBLIC_EMLIS_API_URL: apiOrigin}},
  fetch: async (url, init) => {
    assert.equal(url.href, apiOrigin + '/emotion/submit');
    assert.equal(init.method, 'POST');
    assert.equal(init.redirect, 'error');
    assert.equal(init.cache, 'no-store');
    assert.equal(init.headers.get('X-Platform'), 'web');
    assert.equal(init.headers.get('Authorization'), 'Bearer synthetic');
    const key = init.headers.get('Idempotency-Key');
    assert.match(key, /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    requests.push({key, body: JSON.parse(init.body)});
    if (requests.length === 1) throw new Error('simulated lost response');
    return new Response(JSON.stringify({id:'synthetic'}));
  },
  request: {current:null}, owner: 'live:synthetic', demo: false, isValid:true,
  setPossibleSave(body) { harness.possibleSave = body; },
  setStatus:none, setBusy:none, setCheckedSave:none, recentHistory:{clear:none}, possibleSave:null,
  complete() { confirmed++; },
};
const code = functions + `
  ${stripTypeScriptTypes(ui.slice(ui.indexOf('  async function deleteRecord(row:'), ui.indexOf('  return <>', ui.indexOf('  async function deleteRecord(row:'))), {mode:'transform'})}
  const api = makeApiRequest(async () => 'synthetic');
  let draft = {...newDraft(), memo:'会議の資料を読み直した。終わって少し安心した。', memoAction:'資料を読み返した。',
    emotions:[{type:'平穏',strength:'medium'}], categories:['仕事'], notify:false};
  function confirmSaved() { clearRecordSession(); complete(); }
  ({submit, deleteRecord, get draft() { return draft; }, getDraft, rememberDraft, clearRecordSession, beginRecordSubmission,
    prepareRecordSubmission, recoverRecordSubmission, clearPendingRecord, forgetRecordSubmission,
    async restore() {
      const entry = await recoverRecordSubmission(owner);
      if (entry) { adoptPendingRecord(entry); draft = entry.value; setPossibleSave(entry.pending); }
    }});
`;
let flow = runInNewContext(code, harness);
const send = () => flow.submit({preventDefault:none});
await send();
assert(harness.possibleSave && flow.getDraft(harness.owner).pending);
await send();
assert.equal(requests.length, 1); // pending check blocks accidental repeated clicks
// Simulate a fresh JS realm. Only the browser storage transport survives.
const envelope = harness.indexedDB.snapshot();
assert.deepEqual(Object.keys(envelope).sort(), ['ciphertext','iv','secret']);
assert.equal(envelope.secret.extractable, false);
assert(!Buffer.from(envelope.ciphertext).includes(Buffer.from(flow.draft.memo)));
await assert.rejects(flow.recoverRecordSubmission('live:other'));
await assert.rejects(flow.prepareRecordSubmission(harness.owner, {...flow.draft, notify:true}, true));
await assert.rejects(flow.prepareRecordSubmission(harness.owner, flow.draft, false));
harness = {...harness, possibleSave:null, request:{current:null}};
flow = runInNewContext(code, harness);
assert(!flow.getDraft(harness.owner));
await flow.restore();
assert.equal(harness.possibleSave.created_at, requests[0].body.created_at);
assert.equal(flow.getDraft(harness.owner).attempt.key, requests[0].key);
await send();
assert.equal(requests.length, 1);
flow.rememberDraft(harness.owner, flow.draft);
harness.retryOnly = true;
harness.possibleSave = null;
now += 65000;
await send();
assert.equal(confirmed, 1);
assert.deepEqual(requests[0], requests[1]);
assert(!flow.getDraft(harness.owner));
assert.equal(harness.indexedDB.snapshot(), undefined);
const next = flow.beginRecordSubmission(harness.owner, flow.draft);
assert.notEqual(next.key, requests[0].key);
assert.notEqual(next.body.created_at, requests[0].body.created_at);
const edit = flow.beginRecordSubmission(harness.owner, {...flow.draft, memo:'変更'});
assert.notEqual(next.key, edit.key);
const other = flow.beginRecordSubmission('live:other', flow.draft);
assert.notEqual(edit.key, other.key);
now += 48*3600000;
assert.notEqual(flow.beginRecordSubmission('live:other', flow.draft).key, other.key);
// No fallback to a new key if an old tab races a confirmation or sign-out.
flow.clearRecordSession();
const pending = await flow.prepareRecordSubmission(harness.owner, flow.draft, false);
await flow.forgetRecordSubmission(harness.owner, requests[0].key);
assert.equal((await flow.recoverRecordSubmission(harness.owner)).attempt.key, pending.key);
now += 48*3600000;
await assert.rejects(flow.recoverRecordSubmission(harness.owner));
assert.equal(harness.indexedDB.snapshot(), undefined);
await assert.rejects(flow.prepareRecordSubmission(harness.owner, flow.draft, true));
await flow.prepareRecordSubmission(harness.owner, flow.draft, false);
await flow.clearPendingRecord();
assert.equal(harness.indexedDB.snapshot(), undefined);
assert(!flow.getDraft(harness.owner));
// A conflict after deletion or expiry must not silently start a new submission.
let attempts = 0, message = '', cleared = false;
Object.assign(harness, {
  setStatus(text) { message = text; }, setStorage(state) { harness.storage = state; },
  setDraft(value) { cleared = !value.memo && !value.emotions.length; },
  retryOnly:false, possibleSave:null,
  fetch: async (_, init) => {
    attempts++;
    assert(init.headers.has('Idempotency-Key'));
    return Response.json({}, {status:409});
  },
});
await send();
assert.equal(attempts, 1);
assert(cleared && !flow.getDraft(harness.owner) && !harness.indexedDB.snapshot());
assert.match(message, /再送を止め/);
const locks = harness.navigator.locks;
harness.navigator.locks = undefined;
await send();
assert.equal(attempts, 1);
assert.match(message, /送信していません/);
harness.navigator.locks = locks;

// Exercise the real delete-success branch. Unrelated deletions preserve the pending draft.
const before = await flow.prepareRecordSubmission(harness.owner, flow.draft, false);
const row = { ...before.body, id:'saved', memo:before.body.memo, memo_action:before.body.memo_action,
  created_at:before.body.created_at.slice(0,-1) };
Object.assign(harness, {
  userId:'synthetic', writeRequest:{current:null}, readRequest:{current:null}, selection:{},
  invalidatePieceReads:none, notifyAnalysisRecordsChanged:none, setPage:none, setMutating:none,
  setConfirmDelete:none, setError:none, setLoading:none, onDelete:none, load:none,
  fetch:async (url, init) => {
    assert.equal(init.method, 'DELETE');
    return Response.json({deleted:true, emotion_id:url.pathname.split('/').pop()});
  },
});
await flow.deleteRecord({...row, id:'unrelated', memo:'unrelated'});
assert(harness.indexedDB.snapshot());
for (const delta of [{is_secret:true}, {category:['生活']}, {emotions:[]},
    {emotions:[{type:'喜び',strength:'medium'}]}, {emotions:[{type:'平穏',strength:'strong'}]}]) {
  await flow.deleteRecord({...row, id:'different', ...delta});
  assert(harness.indexedDB.snapshot(), 'Deleting a different diary must preserve pending input');
}
await flow.deleteRecord(row);
assert(!harness.indexedDB.snapshot() && !flow.getDraft(harness.owner));
process.stdout.write(JSON.stringify(requests));
