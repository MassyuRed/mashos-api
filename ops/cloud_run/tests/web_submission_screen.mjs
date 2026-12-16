// Render the actual HomeRecords and MemoField in Chromium. Use the staged Web
// project's React and TypeScript. No live authentication, API, fonts or CSS.
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const require = createRequire(join(process.cwd(), 'package.json'));
const ts = require('typescript');
const { chromium } = require(process.env.EMLIS_PLAYWRIGHT || 'playwright');
const modules = ['react', 'scheduler', 'react-dom', 'react-dom-client'].map(name => {
  const folder = name === 'react-dom-client' ? 'react-dom' : name;
  const code = readFileSync('node_modules/' + folder + '/cjs/' + name + '.production.js', 'utf8');
  return `modules['${name}'] = {}; ((exports) => { ${code} })(modules['${name}']);`;
}).join('\n');
const source = name => readFileSync('app/app/' + name,'utf8');
const ui = source('records.tsx');
const home = ui.slice(ui.indexOf('const emotionLabels ='), ui.indexOf('type HistorySelection ='));
assert(home.includes('function HomeRecords(') && home.includes('prepareRecordSubmission'));
const js = ['client.ts','records-api.ts','record-session.ts','records.tsx'].map(fileName => {
  const raw = (fileName === 'records.tsx' ? home : source(fileName))
    .replace(/^import .*;$/gm, '').replace(/^export /gm, '');
  return ts.transpileModule(raw, {fileName, compilerOptions:{
    jsx:ts.JsxEmit.React, target:ts.ScriptTarget.ES2022, module:ts.ModuleKind.None,
  }}).outputText;
}).join('\n');
const shell = `
const modules = {};
function require(name) { return modules[name]; }
${modules}
const React = modules.react;
const { useEffect, useState, useRef, useSyncExternalStore } = React;
const process = {env:{NEXT_PUBLIC_EMLIS_API_URL:'https://app.invalid'}};
const Link = 'a', LoadingIndicator = ({children}) => children;
const recentHistory = {clear(){}}, notifyAnalysisRecordsChanged = () => {};
${js}
const api = makeApiRequest(async () => 'synthetic');
modules['react-dom-client'].createRoot(document.getElementById('root')).render(
  React.createElement(HomeRecords, {context:{api,demo:false,userId:'synthetic',tier:'free'},
    openReader: t => { window.confirmed = t.id; }}));
`;

const temp = mkdtempSync(join(tmpdir(), 'emlis-screen-'));
let browser;
try {
  const html = join(temp,'input.html');
  writeFileSync(html, '<!doctype html><meta charset=utf-8><div id="root"></div><script src="input.js"></script>');
  writeFileSync(join(temp,'input.js'), shell);
  browser = await chromium.launch({executablePath:process.env.EMLIS_CHROMIUM || undefined, headless:true,
    env:{PATH:process.env.PATH, HOME:temp, TMPDIR:temp}, args:['--disable-gpu', '--disable-background-networking',
      '--disable-component-update', '--host-resolver-rules=MAP * ~NOTFOUND', '--disable-sync']});
  const page = await browser.newPage({offline:true, serviceWorkers:'block', timezoneId:'Asia/Tokyo'});
  page.setDefaultTimeout(7500);
  const failures = [];
  page.on('pageerror', e => failures.push(e.message));
  const sent = [];
  let mode = 'lost', searches = 0;
  await page.route(/^https?:/, route => route.abort());
  await page.exposeFunction('fakeRequest', async (path,key,body) => {
    if (path === '/emotion/history/search') {
      searches++;
      const raw = sent.at(-1).body;
      const items = mode === 'history' ? [{...raw, id:'saved', created_at:raw.created_at.slice(0,-1),
        emotions:raw.emotions.map(item => item.type), emotion_details:raw.emotions}] : [];
      return [200, {user_id:'synthetic', items, meta:{next_offset:null}}];
    }
    assert.equal(path,'/emotion/submit');
    assert.match(key,/^[0-9a-f]{8}-[0-9a-f]{4}-7/);
    sent.push({key,body});
    return mode === 'accepted' ? [200,{id:'retry'}] : [mode === 'deleted' ? 409 : 503,{}];
  });
  await page.addInitScript(() => {
    window.fetch = async (target, options) => {
      const [status, result] = await window.fakeRequest(target.pathname,
        options.headers.get('Idempotency-Key'), JSON.parse(options.body));
      return Response.json(result, {status});
    };
  });
  const button = name => page.getByRole('button',{name, exact:true});
  const memo = page.locator('#record-memo');
  const save = async () => {
    await memo.fill('合成した記録です。');
    await page.locator('[data-emotion="calm"]').click();
    await button('仕事カテゴリを選択する').click();
    await page.getByRole('switch').click();
    await button('この内容でOK').click();
  };
  const check = button('保存状態を確認する');
  await page.goto(pathToFileURL(html).href);
  await save();
  await check.waitFor();
  assert.equal(sent.length,1);
  assert.equal(sent[0].body.send_friend_notification,false);
  await page.reload();
  await check.waitFor();
  assert.equal(sent.length,1);
  assert.equal(searches,0);
  assert.equal(await memo.inputValue(), sent[0].body.memo);
  assert(await memo.isDisabled());
  await check.click();
  await button('再送前に内容を確認する').click();
  assert(await memo.isDisabled());
  mode = 'accepted';
  await button('同じ番号で再送する').click();
  await page.waitForFunction(() => window.confirmed === 'retry');
  assert.deepEqual(sent[0],sent[1]);
  await page.reload();
  mode = 'lost';
  await save();
  await check.waitFor();
  mode = 'history';
  await check.click();
  await page.waitForFunction(() => window.confirmed === 'saved');
  assert.equal(sent.length,3);
  assert.notEqual(sent[2].key,sent[0].key);
  mode = 'deleted';
  await save();
  await page.getByText(/再送を止めました/).waitFor();
  assert.equal(await memo.inputValue(),'');
  await page.reload();
  await button('この内容でOK').waitFor();
  assert.equal(await memo.inputValue(),'');
  assert.equal(sent.length,4);
  assert.deepEqual(failures,[]);
  console.log('Offline Chromium HomeRecords reload, retry, history and conflict checks passed');
} finally {
  await browser?.close();
  rmSync(temp,{recursive:true,force:true});
}
