const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');
function setup({matches=true,reject=false,targets,realStart=false}={}){
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8')),document=window.document;
  window.HTMLElement.prototype.showModal=function(){this.setAttribute('open','');};
  window.HTMLElement.prototype.close=function(){this.removeAttribute('open');this.dispatchEvent(new window.Event('close'));};
  window.HTMLElement.prototype.focus=function(){};
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{get(){return ([...this.querySelectorAll('option')].find(o=>o.hasAttribute('selected'))||this.querySelector('option'))?.value||'';},set(value){for(const option of this.querySelectorAll('option'))option.toggleAttribute('selected',option.value===String(value));}});
  const el=id=>document.getElementById(id),requests=[],starts=[],messages=[];
  const list=targets||[{host:'vm1',role:'single',username:'VM1\\Admin',password:'fixture-private'}];
  el('prerequisites').checked=true;el('forceDownload').checked=false;el('zipUrl').value='https://example/installer.zip';
  const context=vm.createContext({window,document,console,packageChoiceBusy:false,submitting:false,activeBatch:null,
    $:el,value:id=>el(id).value.trim(),checked:id=>!!el(id).checked,
    escapeHtml:value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
    targets:()=>list,validateTargets(){if(!list.every(t=>t.host))throw Error('Invalid VM');},
    message:message=>messages.push(message),lockSubmission(){},
    startBatch:async which=>starts.push(which),setTimeout:fn=>{fn();return 1;},jenkinsBusy:false,selectedArtifactUrl:'',topology:()=> 'independent',
    installOptions:()=>({host:'options',force_download:el('forceDownload').checked}),planVerify(){},navigate(){},pollBatch:async()=>{},rows:()=>[],sessionStorage:{setItem(){}},
    api:async(url,body)=>{
      requests.push({url,body:body?JSON.parse(JSON.stringify(body)):undefined});
      if(reject)throw Error('Package check failed');
      if(url==='/api/batches')return{id:'new-install'};
      if(body)return{batch_id:body.host};
      return{status:'done',match:matches?{folder:'DoseWatch-'+'a'.repeat(32),zip_bytes:5000000000,created:'2026-11-30'}:null};
    }});
  const source=fs.readFileSync(__dirname+'/static/app.js','utf8');
  if(realStart)vm.runInContext(source.slice(source.indexOf('async function startBatch(which)'),source.indexOf('function renderBatch(batch)')),context);
  vm.runInContext(source.slice(source.indexOf('/* Before an install:')),context);
  const flush=async()=>{for(let i=0;i<10;i++)await new Promise(resolve=>setImmediate(resolve));};
  return{window,document,context,el,requests,starts,messages,list,flush,start:()=>context.startBatch('install')};
}
test('existing package choice reuses it and forwards the typed VM login',async()=>{
  const s=setup(),running=s.start();await s.flush();
  assert.ok(s.el('pkgDialog'));assert.equal(s.requests[0].body.password,'fixture-private');
  assert.match(s.el('pkgDialog').textContent,/4.66 GB/);
  s.el('pkgReuse').click();await running;
  assert.equal(s.el('forceDownload').checked,false);assert.deepEqual(s.starts,['install']);assert.equal(s.el('pkgDialog'),null);
});
test('fresh package choice requests a fresh download',async()=>{
  const s=setup(),running=s.start();await s.flush();s.el('pkgFresh').click();await running;
  assert.equal(s.el('forceDownload').checked,true);assert.equal(s.starts.length,1);
});
test('Escape cancels installation instead of silently choosing reuse',async()=>{
  const s=setup(),running=s.start();await s.flush();
  s.el('pkgDialog').dispatchEvent(new s.window.Event('cancel',{cancelable:true}));await running;
  assert.equal(s.starts.length,0);assert.match(s.messages.at(-1),/cancelled/);
});
test('matching packages are checked for every VM and duplicate starts are blocked',async()=>{
  const s=setup({targets:[{host:'vm1',username:'A',password:'one'},{host:'vm2',username:'B',password:'two'}]});
  const running=s.start();await s.flush();await s.start();
  assert.equal(s.requests.filter(r=>r.body).length,2);
  assert.match(s.el('pkgDialog').textContent,/vm1/);assert.match(s.el('pkgDialog').textContent,/vm2/);
  s.el('pkgCancel').click();await running;assert.equal(s.starts.length,0);
});
test('no cached match proceeds normally; an explicit fresh choice skips lookup',async()=>{
  const s=setup({matches:false});await s.start();assert.equal(s.starts.length,1);assert.equal(s.el('pkgDialog'),null);
  const fresh=setup();fresh.el('forceDownload').checked=true;await fresh.start();
  assert.equal(fresh.requests.length,0);assert.equal(fresh.starts.length,1);assert.equal(fresh.el('forceDownload').checked,true);
});
test('failed lookup requires a fresh-download choice or cancellation',async()=>{
  const s=setup({reject:true}),running=s.start();await s.flush();
  assert.ok(s.el('pkgReuse').disabled);assert.equal(s.starts.length,0);
  s.el('pkgCancel').click();await running;assert.equal(s.starts.length,0);
});
test('changing a target while the prompt is open requires a new review',async()=>{
  const s=setup(),running=s.start();await s.flush();s.list[0].host='different-vm';
  s.el('pkgReuse').click();await running;assert.equal(s.starts.length,0);assert.match(s.messages.at(-1),/changed/);
});
test('fresh download is one-shot and a later retry can ask to reuse again',async()=>{
  const s=setup({realStart:true}),running=s.start();await s.flush();s.el('pkgFresh').click();await running;
  const install=s.requests.find(r=>r.url==='/api/batches');assert.equal(install.body.install.force_download,true);
  assert.equal(s.el('forceDownload').checked,false);
  s.context.activeBatch=null;
  const retry=s.start();await s.flush();assert.ok(s.el('pkgDialog'));s.el('pkgCancel').click();await retry;
  assert.equal(s.requests.filter(r=>r.url==='/api/batches').length,1);
});
