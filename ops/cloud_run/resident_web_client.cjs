const {chromium}=require('playwright')
const ts=require('typescript'),fs=require('fs'),assert=require('node:assert/strict')
const files=['client.ts','records-api.ts','progress.tsx','emotion-log-labels.tsx','piece-stream.tsx','piece-unread.ts','emotion-log.tsx']
const modsrc=['react','scheduler','react-dom','react-dom-client'].map(name=>{
  let path='node_modules/'+(name==='react-dom-client'?'react-dom':name)+'/cjs/'+name+'.production.js';
  return 'mods["'+name+'"]={};((exports)=>{'+fs.readFileSync(path,'utf8')+'})(mods["'+name+'"]);';
}).join('\n')
const script=files.map(file=>{
 let text=fs.readFileSync('app/app/'+file,'utf8')
 if(file==='piece-stream.tsx')text=text.slice(text.indexOf('export function PieceOrderControls'),text.indexOf('type Props ='))
 let output=ts.transpileModule(text,{fileName:file,compilerOptions:{jsx:ts.JsxEmit.React,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText
 return 'mods["./'+file.split('.')[0]+'"]={}; ((exports)=>{'+output+'})(mods["./'+file.split('.')[0]+'"]);';
}).join('\n')
;(async()=>{
 let browser=await chromium.launch({executablePath:process.env.EMLIS_CHROMIUM,headless:true,env:{PATH:process.env.PATH,HOME:process.cwd(),TMPDIR:process.cwd()},args:['--disable-gpu','--disable-background-networking','--disable-component-update','--host-resolver-rules=MAP * ~NOTFOUND','--disable-sync']})
 try{
  let page=await browser.newPage({offline:true,serviceWorkers:'block',timezoneId:'Asia/Tokyo'})
  let errors=[];page.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
  await page.route(/^https?:/,route=>route.abort())
  const sp=require("node:child_process"),rl=require("node:readline")
  const py=sp.spawn(process.env.FIXTURE_PY,["-B",process.env.FIXTURE_DB,"bridge"],{stdio:["pipe","pipe","inherit"]})
  const closed=new Promise(done=>py.on("exit",code=>done(code)))
  const waiting=[]
  let exited=false,reads=0,statusReads=0,posts=0
  const lines=rl.createInterface({input:py.stdout})
  lines.on("line",raw=>{
    if(raw[0]!=="{"){console.error("Fixture:",raw.slice(0,80));return}
    const recipient=waiting.shift();recipient.resolve(JSON.parse(raw))
  })
  py.on("exit",()=>{exited=true;while(waiting.length)waiting.shift().reject(Error("bridge exited"))})
  async function send(value){
    if(exited)throw Error("fixture not active")
    return new Promise((resolve,reject)=>{waiting.push({resolve,reject});py.stdin.write(JSON.stringify(value)+"\n")})
  }
  page.setDefaultTimeout(13000)
  await page.exposeFunction("callApi",async input=>{
    const answer=await send(input)
    if(input.path==="/emotion-log/feed")reads++
    else if(input.path==="/emotion-log/unread-status")statusReads++
    else if(input.path==="/emotion-log/unread/read-feed")posts++
    else throw Error("unexpected path")
    return answer
  })
  try {
  await page.setContent('<div id="root"></div>')
  await page.addScriptTag({content:'const mods={};function require(name){return mods[name]||{}}'+modsrc+
   'const React=mods.react;const process={env:{NEXT_PUBLIC_EMLIS_API_URL:"https://app.invalid"}};'+script+
   'const root=mods["react-dom-client"].createRoot(document.getElementById("root"));'+
   'window.fetch=async (target,init)=>{ if(target.origin!=="https://app.invalid"||init.cache!=="no-store"||init.redirect!=="error"||init.headers.get("Authorization")!=="Bearer before")throw Error();const answer=await window.callApi({path:target.pathname,method:init.method||"GET",body:init.body,headers:Object.fromEntries(init.headers)});return new Response(answer.response,{status:answer.code})};'+
   'const api=mods["./client"].makeApiRequest(async()=>"before");'+
   'window.reset=()=>root.render(null);window.mount=(key,push)=>root.render(React.createElement(mods["./emotion-log"].EmotionLog,{key,api,userId:key,demo:false,pushTarget:push,onRead:()=>{window.confirmed++}}));'})

  const btn=page.getByRole("button",{name:"一覧を既読にする"})
  async function state(count, expectedPosts, mounts){
    await page.waitForFunction(n=>document.querySelectorAll(".emotion-log-card").length===20&&document.querySelectorAll(".emotion-log-new").length===n,count)
    if(count)await page.waitForFunction(()=>[...document.querySelectorAll("button")].some(b=>b.textContent==="一覧を既読にする"&&!b.disabled))
    else await btn.waitFor({state:"hidden"})
    const deadline=Date.now()+12500
    while(reads<mounts||statusReads<mounts){if(Date.now()>deadline)throw Error("refresh timeout");await page.waitForTimeout(20)}
    assert.equal(await page.getByRole("alert").count(),0)
    assert.equal(posts,expectedPosts)
    assert.equal(await page.evaluate(()=>window.confirmed),expectedPosts)
    assert.deepEqual(errors,[])
  }
  await page.evaluate(()=>{window.confirmed=0;window.mount("before")})
  await state(20,0,1)
  await page.evaluate(()=>window.reset())
  await page.locator(".emotion-log-card").first().waitFor({state:"hidden"})
  await page.evaluate(()=>window.mount("before"))
  await state(20,0,2)
  const next=[20,20,4,0]
  for(const [index,n] of next.entries()){
    if(index===1)await page.getByRole("button",{name:"古い順"}).click()
    await btn.click()
    await page.waitForFunction(x=>window.confirmed===x,index+1)
    await state(n,index+1,index+3)
    console.log("DOM_OK",index+1,"unread on page",n)
  }
  await page.evaluate(()=>window.reset())
  await page.locator(".emotion-log-card").first().waitFor({state:"hidden"})
  await page.evaluate(()=>window.mount("before"))
  await state(0,4,7)
  assert.deepEqual(await send({finish:true}),{complete:true})
  assert.equal(await closed,0)
  assert.equal(reads,7);assert.equal(statusReads,7);assert.equal(posts,4)
  console.log("CHROMIUM_ASGI_PG17_OK",{reads,statusReads,posts})
  } finally {
    py.stdin.end()
    if(!exited)py.kill("SIGTERM")
    await closed
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
