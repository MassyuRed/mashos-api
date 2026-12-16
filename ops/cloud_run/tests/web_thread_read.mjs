// Exercise the pinned reader's actual DTO validation, pending state and rendered text decisions.
// No JSX or browser. Input consists exclusively of synthetic replies from the isolated API.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { stripTypeScriptTypes } from 'node:module';

const screen = readFileSync('records.tsx','utf8');
const api = readFileSync('records-api.ts','utf8');
function part(source, first, last) {
  const start = source.indexOf(first);
  const end = source.indexOf(last, start);
  assert(start >= 0 && end > start);
  return source.slice(start,end);
}
const script = [
  part(api,'export async function readThread','export function responseStatus').replace(/^export /gm,''),
  part(screen,'const activeThread =','type PollBudget'),
  'async function display(fetch, id) {',
  'const thread=await readThread(fetch,id,new AbortController().signal);',
  'const target={id,waitForInitial:true,fallback:"missing"}, error="",busy=false,readStopped=false,waitingCheck=false,questionStep=false;',
  part(screen,'const working = activeThread','useEffect(()'),
  part(screen,'const body = thread?.current_observation','const salutation'),
  part(screen,'const generating = working','const writeLocked'),
  'return {waiting, notice, body, retry:thread.can_retry}; } display'
].join('\n');
const display = runInNewContext(stripTypeScriptTypes(script, {mode:'transform'}), {AbortController,encodeURIComponent});
const fixtures = JSON.parse(readFileSync(0,'utf8'));
for(const {dto,expected} of fixtures) {
  let reads=0;
  const id=dto.original.id;
  const render=await display(async (url,options)=>{
    reads++;
    assert.equal(url,'/emlis/threads/by-input/'+id);
    assert.equal(options.method ?? 'GET','GET');
    assert.equal(options.cache,'no-store');
    return dto;
  },id);
  assert.equal(reads,1);
  assert.equal(render.waiting,expected==='pending');
  if(expected==='pending') {
    assert.equal(render.notice,'応答を生成中。');
    assert(!render.body);
  } else if(expected==='saved') {
    assert.equal(render.body,dto.current_observation.text);
    assert(!render.retry);
  } else {
    assert.equal(render.notice,'処理の完了を確認できません。「応答を確認する」から保存状態を確認できます。');
    assert(!render.body && !render.retry);
  }
}
