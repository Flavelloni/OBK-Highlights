// Run against a local static export and an isolated headless Chrome CDP port.
// Uses built-in Node APIs only. No browser login/session data is accessed.
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
const base=process.env.PREVIEW_URL||'http://127.0.0.1:8775/OBK-Highlights/';
const debug=process.env.CHROME_DEBUG_URL||'http://127.0.0.1:9247';
const out=new URL('../../.work/share-browser-screens/',import.meta.url);await mkdir(out,{recursive:true});
const feed=await(await fetch('https://storage.googleapis.com/ballbuddy-97095-obk-highlights/feed.json')).json();
assert(feed.highlights.length>=3,'Need three real media examples for the smoke test');
const sample=(index,id,tournamentId,playedAt,startSeconds)=>({...feed.highlights[index],id,tournamentId,tournament:tournamentId==='latest'?'Oslo BK Klubbturnering - 24. desember 2026':'Older tournament',playedAt,startSeconds,tags:['bank','kick','long-pot','jump'],reviewWarnings:['Possible jump shot — please verify']});
const fixture={...feed,highlights:[sample(0,'share-old','old','2026-12-16T17:00:00Z',40),sample(1,'share-new-2','latest','2026-12-24T17:00:00Z',10),sample(2,'share-new-1','latest','2026-12-24T17:00:00Z',20)]};
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function page(width,height,query=''){
 const tab=await(await fetch(debug+'/json/new?about:blank',{method:'PUT'})).json();
 const ws=new WebSocket(tab.webSocketDebuggerUrl);await new Promise(r=>ws.addEventListener('open',r,{once:true}));
 let serial=0;const pending=new Map(),errors=[];
 const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++serial;const timer=setTimeout(()=>{pending.delete(id);reject(Error(method));},20000);timer.unref();pending.set(id,{resolve:r=>{clearTimeout(timer);resolve(r)},reject});ws.send(JSON.stringify({id,method,params}));});
 ws.addEventListener('message',({data})=>{const m=JSON.parse(data);if(m.id){const p=pending.get(m.id);if(!p)return;pending.delete(m.id);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result);}else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails);});
 await call('Page.enable');await call('Runtime.enable');await call('Page.bringToFront');
 await call('Emulation.setDeviceMetricsOverride',{width,height,screenWidth:width,screenHeight:height,deviceScaleFactor:1,mobile:width<800});
 if(width<800)await call('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:2});
 await call('Page.addScriptToEvaluateOnNewDocument',{source:`const fixture=${JSON.stringify(fixture)};const originalFetch=window.fetch;window.fetch=async(...args)=>String(args[0]).endsWith('/feed.json')?new Response(JSON.stringify(fixture),{status:200,headers:{'Content-Type':'application/json'}}):originalFetch(...args);Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.__copied=value;}}});Object.defineProperty(navigator,'share',{configurable:true,value:async payload=>{if(window.__cancelShare)throw new DOMException('Cancelled','AbortError');window.__shared=payload;}});`});
 const ev=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
 const until=async expression=>{for(let i=0;i<160;i++){if(await ev(expression))return;await pause(100);}throw Error(expression+'\n'+await ev('document.body.innerText'));};
 const click=async selector=>{const point=await ev(`(()=>{const r=document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect();return{x:r.left+r.width/2,y:r.top+r.height/2}})()`);for(const type of ['mousePressed','mouseReleased'])await call('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});};
 const capture=async name=>writeFile(new URL(name+'.png',out),Buffer.from((await call('Page.captureScreenshot',{format:'png'})).data,'base64'));
 const scroll=async slot=>ev(`(()=>{const r=document.getElementById('reels'),e=r.querySelector('[data-slot="${slot}"]');r.scrollTo({top:r.scrollTop+e.getBoundingClientRect().top-r.getBoundingClientRect().top,behavior:'instant'})})()`);
 await call('Page.navigate',{url:base+query});
 return {call,ev,until,click,capture,scroll,errors,close:async()=>{ws.close();await fetch(debug+'/json/close/'+tab.id);}};
}
const active="document.querySelector('.highlight-reel[data-active=\"true\"]')";
for(const [width,height] of [[1440,1000],[390,844],[320,568]]){
 const p=await page(width,height);
 try{
  await p.until(`${active}?.dataset.id==='share-new-1' && ${active}?.dataset.slot==='1'`);
  assert.deepEqual(await p.ev("[...document.querySelectorAll('.highlight-reel')].slice(1,-1).map(e=>e.dataset.id)"),['share-new-1','share-new-2','share-old']);
  assert.equal(await p.ev("new URLSearchParams(location.search).get('shot')"),'share-new-1');
  assert.equal(await p.ev("document.querySelectorAll('.shot-tags,.shot-tag,.category-list,.category').length"),0);
  assert(await p.ev("[...document.querySelectorAll('video')].every(v=>v.getAttribute('aria-label').startsWith('Highlight from '))"));
  assert(await p.ev("!/BANK SHOT|KICK SHOT|LONG POT|JUMP SHOT|please verify/i.test(document.body.innerText)"));
  const tournament=await p.ev(`(()=>{const reel=${active},title=reel.querySelector('.tournament-name'),players=reel.querySelector('.match-players'),r=title.getBoundingClientRect(),s=getComputedStyle(title);return{text:title.textContent,display:s.display,fontSize:parseFloat(s.fontSize),weight:parseInt(s.fontWeight),left:r.left,right:r.right,top:r.top,bottom:r.bottom,playersTop:players.getBoundingClientRect().top,clipped:title.scrollHeight>title.clientHeight+1,videoHeight:reel.querySelector('video').getBoundingClientRect().height}})()`);
  assert.equal(tournament.text,fixture.highlights[2].tournament);
  assert.notEqual(tournament.display,'none');assert(tournament.fontSize>=16 && tournament.weight>=600);
  assert(tournament.left>=0 && tournament.right<=width && tournament.top>=0 && tournament.bottom<=height);
  assert(tournament.bottom<=tournament.playersTop && !tournament.clipped);assert(tournament.videoHeight>150);
  await p.click('.highlight-reel[data-active="true"] .share-shot');await p.until("!!document.querySelector('.share-dialog')");
  await p.until("[...document.querySelectorAll('video')].every(v=>v.paused)");
  assert(await p.ev("document.querySelector('.app').hasAttribute('inert')"));
  await p.ev("[...document.querySelectorAll('.share-option')].find(e=>e.innerText.includes('Copy link')).click()");
  await p.until("document.querySelector('.share-status').textContent==='Link copied'");
  assert.equal(await p.ev('window.__copied'),base+'?shot=share-new-1');
  assert((await p.ev("document.querySelector('a[href^=\"https://wa.me\"]').href")).includes('shot%3Dshare-new-1'));
  await p.ev("window.__cancelShare=true;[...document.querySelectorAll('.share-option')].find(e=>e.innerText.includes('Share')).click()");await pause(200);
  assert.equal(await p.ev("document.querySelector('.share-status').textContent"),'Link copied');
  await p.ev("window.__cancelShare=false;[...document.querySelectorAll('.share-option')].find(e=>e.innerText.includes('Share')).click()");await p.until('!!window.__shared');
  assert.equal(await p.ev('window.__shared.url'),base+'?shot=share-new-1');
  assert(await p.ev("document.querySelector('.share-dialog').getBoundingClientRect().width<=innerWidth"));
  await p.capture('share-'+width);
  await p.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await p.call('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await p.until("!document.querySelector('.share-dialog') && !document.querySelector('.app').hasAttribute('inert')");
  await p.scroll(3);await p.until(`${active}?.dataset.id==='share-old'`);await pause(250);
  if(width>=800){await p.call('Input.dispatchMouseEvent',{type:'mouseWheel',x:width/2,y:height/2,deltaX:0,deltaY:height*.85});}
  else{
   const start=height*.84,end=height*.08,x=width/2;
   await p.call('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y:start,id:1}]});
   for(let i=1;i<=16;i++){await p.call('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x,y:start+(end-start)*i/16,id:1}]});await pause(30);}
   await pause(150);await p.call('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  }
  await p.until(`${active}?.dataset.id==='share-new-1' && ${active}?.dataset.slot==='1'`);
  await pause(300);assert(await p.ev("[...document.querySelectorAll('video')].filter(v=>!v.paused).length<=1"));
  if(width>=800){await p.click('[aria-label="Previous highlight"]');await p.until(`${active}?.dataset.id==='share-old' && ${active}?.dataset.slot==='3'`);}
  await p.click('.filter-button');await p.until("!!document.querySelector('.tournament-select')");
  assert.equal(await p.ev("document.querySelectorAll('.category-list,.category').length"),0);
  assert(await p.ev("!/Long pots|Banks|Kicks|Jump shots|shot type/i.test(document.querySelector('.filter-panel').innerText)"));
  await p.capture('filters-'+width);
  assert.deepEqual(await p.ev("[...document.querySelector('.tournament-select').options].map(o=>o.value)"),['','latest','old']);
  await p.ev("const s=document.querySelector('.tournament-select');s.value='old';s.dispatchEvent(new Event('change',{bubbles:true}))");
  await p.click('.apply-filter');await p.until(`document.querySelectorAll('.highlight-reel').length===1 && ${active}?.dataset.id==='share-old'`);
  assert.equal(await p.ev(`${active}.dataset.id`),'share-old');
  await p.click('[aria-label="OBK Highlights home"]');await p.until(`${active}?.dataset.id==='share-new-1' && document.querySelectorAll('.highlight-reel').length===5`);
  await p.capture('reel-'+width);assert.equal(p.errors.length,0,JSON.stringify(p.errors));
  console.log('PASS',width,'prominent tournament heading, ordering, URL, share/copy/cancel, modal pause/focus, native wraparound, tournament filter and Home');
 }catch(error){await p.capture('failure-'+width);console.log(JSON.stringify(p.errors));throw error;}finally{await p.close();}
}
for(const [query,expected] of [['?shot=share-old','share-old'],['?shot=removed-shot','share-new-1']]){
 const p=await page(390,844,query);
 try{await p.until(`${active}?.dataset.id===${JSON.stringify(expected)}`);assert.equal(await p.ev("new URLSearchParams(location.search).get('shot')"),expected);assert.equal(p.errors.length,0,JSON.stringify(p.errors));console.log('PASS direct link',query);}finally{await p.close();}
}
console.log('PASS browser navigation smoke tests');
