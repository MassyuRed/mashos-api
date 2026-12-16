// Run from the isolated patched Web checkout. Only file:// and synthetic data.
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { stripTypeScriptTypes, createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const { chromium } = createRequire(import.meta.url)(process.env.EMLIS_PLAYWRIGHT || 'playwright');
const source = ['client.ts', 'records-api.ts', 'record-session.ts'].map(name =>
  stripTypeScriptTypes(readFileSync('app/app/' + name, 'utf8').replace(/^import .*;$/gm, ''), {mode:'transform'})
    .replace(/^export /gm, '')).join('\n');
const checks = `
let authChanged;
function createClient() { return {auth:{onAuthStateChange(callback){authChanged = callback;}}}; }
getEmlisClient();
authChanged('INITIAL_SESSION',{user:{id:'synthetic'}});
const owner = 'live:synthetic';
const value = {...newDraft(), memo:'synthetic-7216', emotions:[{type:'平穏',strength:'medium'}],
  categories:['仕事'], notify:false};
(async () => {
  if (location.hash === '#first') {
    const both = await Promise.allSettled([
      prepareRecordSubmission(owner, value, false),
      prepareRecordSubmission(owner, {...value, memo:'another'}, false),
    ]);
    if (both[0].status !== 'fulfilled' || both[1].status !== 'rejected') throw Error('concurrent');
    if ((await storedRecord()).secret.extractable) throw Error('key');
    return both[0].value.key;
  }
  const entry = await recoverRecordSubmission(owner);
  if (entry.value.memo !== value.memo || entry.value.notify) throw Error('record');
  let refused = false;
  try { await recoverRecordSubmission('live:other'); } catch { refused = true; }
  if (!refused) throw Error('owner');
  adoptPendingRecord(entry);
  const retry = await prepareRecordSubmission(owner, entry.value, true);
  if (retry.key !== entry.attempt.key || retry.body.created_at !== entry.attempt.time) throw Error('retry');
  await forgetRecordSubmission(owner, retry.key);
  if (await recoverRecordSubmission(owner)) throw Error('deleted');
  clearRecordSession();
  await prepareRecordSubmission(owner, value, false);
  authChanged('SIGNED_IN',{user:{id:'different'}});
  if (await recoverRecordSubmission(owner)) throw Error('switch');
  await prepareRecordSubmission('live:different', value, false);
  authChanged('SIGNED_OUT',null);
  if (await recoverRecordSubmission('live:different')) throw Error('logout');
  return retry.key;
})().then(id => { window.testResult = id; }).catch(() => { window.testResult = 'failed'; });
`;

const temp = mkdtempSync(join(tmpdir(), 'emlis-web-restart-'));
try {
  const target = join(temp, 'check.html');
  const config = 'const process={env:{NEXT_PUBLIC_EMLIS_LIVE_ENABLED:"true",NEXT_PUBLIC_EMLIS_API_URL:"https://app.invalid",NEXT_PUBLIC_EMLIS_SUPABASE_URL:"https://store.invalid",NEXT_PUBLIC_EMLIS_SUPABASE_PUBLISHABLE_KEY:"synthetic"}};';
  writeFileSync(target, '<!doctype html><meta charset=utf-8><body><script>' + config + source + checks + '</script>');
  const keys = [];
  for (const step of ['first', 'second']) {
    const context = await chromium.launchPersistentContext(join(temp, 'profile'), {
      executablePath: process.env.EMLIS_CHROMIUM || undefined,
      env: {PATH:process.env.PATH, HOME:temp, TMPDIR:temp}, headless:true, offline:true,
      serviceWorkers:'block', args:['--disable-gpu', '--disable-background-networking',
        '--disable-component-update', '--host-resolver-rules=MAP * ~NOTFOUND', '--disable-sync'],
    });
    try {
      await context.route(/^https?:/, route => route.abort());
      const page = await context.newPage();
      await page.goto(pathToFileURL(target).href + '#' + step);
      await page.waitForFunction(() => window.testResult, null, {timeout:12000});
      keys.push(await page.evaluate(() => window.testResult));
    } finally { await context.close(); }
  }
  assert.match(keys[0], /^[0-9a-f-]{36}$/);
  assert.equal(keys[0], keys[1]);
  console.log('Offline Chromium restart, owner, lock, deletion and sign-out checks passed');
} finally {
  rmSync(temp, {recursive:true, force:true});
}
