// Node 24. Only run on the hash-checked Web fixture prepared by test_web_submission.py.
import assert from 'node:assert/strict';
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
const harness = {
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
    assert.match(key, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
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
  const api = makeApiRequest(async () => 'synthetic');
  const draft = {...newDraft(), memo:'会議の資料を読み直した。終わって少し安心した。', memoAction:'資料を読み返した。',
    emotions:[{type:'平穏',strength:'medium'}], categories:['仕事'], notify:false};
  function confirmSaved() { clearRecordSession(); complete(); }
  ({submit, draft, getDraft, rememberDraft, clearRecordSession, beginRecordSubmission});
`;
const flow = runInNewContext(code, harness);
const send = () => flow.submit({preventDefault:none});
await send();
assert(harness.possibleSave && flow.getDraft(harness.owner).pending);
await send();
assert.equal(requests.length, 1); // pending check blocks accidental repeated clicks
flow.rememberDraft(harness.owner, flow.draft);
harness.possibleSave = null;
now += 65000;
await send();
assert.equal(confirmed, 1);
assert.deepEqual(requests[0], requests[1]);
assert(!flow.getDraft(harness.owner));
const next = flow.beginRecordSubmission(harness.owner, flow.draft);
assert.notEqual(next.key, requests[0].key);
assert.notEqual(next.body.created_at, requests[0].body.created_at);
const edit = flow.beginRecordSubmission(harness.owner, {...flow.draft, memo:'変更'});
assert.notEqual(next.key, edit.key);
const other = flow.beginRecordSubmission('live:other', flow.draft);
assert.notEqual(edit.key, other.key);
now += 48*3600000;
assert.notEqual(flow.beginRecordSubmission('live:other', flow.draft).key, other.key);
process.stdout.write(JSON.stringify(requests));
