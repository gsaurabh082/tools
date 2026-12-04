const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
async function setup(){
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8')),document=window.document;
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{
    get(){const options=[...this.querySelectorAll('option')];return (options.find(o=>o.hasAttribute('selected'))||options[0])?.value||'';},
    set(value){for(const option of this.querySelectorAll('option'))option.toggleAttribute('selected',option.value===String(value));}
  });
  window.HTMLElement.prototype.scrollIntoView=function(){};
  window.HTMLElement.prototype.showModal=function(){this.setAttribute('open','');};
  window.HTMLElement.prototype.close=function(){this.removeAttribute('open');};
  window.confirm=()=>true;
  const id='a'.repeat(12),batchId='b'.repeat(12),calls=[],storage=new Map();
  const job={id,host:'10.12.132.24',operation:'install',role:'single',status:'failed',progress:56,controlled:true,
    windows_username:'VM\\Administrator',logs:[],steps:[{id:'connect',label:'Connect',status:'complete'},{id:'tools',label:'Prepare',status:'complete'},{id:'download',label:'Download',status:'failed'}],
    resume_settings:{zip_url:'https://original.test/package.zip',install_root:'D:\\SerphyDose',apply_root_grant:false},artifacts:{secrets_file:'D:\\DWInstall\\original\\package\\secrets.json'}};
  let batch={id:batchId,operation:'install',jobs:[job]},active=[],terminateError=false,starts=0;
  const context=vm.createContext({window,document,console:{...console,error:error=>{throw error;}},CSS:{escape:value=>String(value)},URL,URLSearchParams,Blob,crypto:require('node:crypto').webcrypto,
    navigator:{clipboard:{writeText:async()=>{}}},setTimeout:()=>1,clearTimeout(){},
    sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    fetch:async(url,options={})=>{
      const body=options.body?JSON.parse(options.body):undefined;calls.push({url,body});
      let data={},status=200;
      if(url==='/api/credentials')data={logins:[]};
      else if(url==='/api/installer-metadata')data={version:'3.4.3',manual:{revision:'7'}};
      else if(url==='/api/operations?active_only=true')data={jobs:active};
      else if(url==='/api/operations')data={jobs:batch.jobs.map(j=>({...j,batch_id:batch.id}))};
      else if(url.endsWith('/terminate')){
        if(terminateError){job.status='termination_failed';status=409;data={detail:'VM termination could not be confirmed'};}
        else{job.status='cancelled';data={job};}
      }else if(url.endsWith('/resume')){
        batch={id:'c'.repeat(12),operation:'install',jobs:[{...job,id:'d'.repeat(12),status:'running',resume_step:body.step}]};data={id:batch.id};
      }else if(url.endsWith('/refresh'))data={...batch,jobs:batch.jobs.map(j=>({...j,live_state:{services:[{Name:'GE_DoseWatch',State:'Stopped'}],listeners:[3306]},refreshed_at:'2026-12-02T01:00:00Z'}))};
      else if(url.startsWith('/api/batches/'))data=batch;
      return {ok:status<400,status,json:async()=>JSON.parse(JSON.stringify(data))};
    }
  });
  vm.runInContext(fs.readFileSync(__dirname+'/static/app.js','utf8'),context);
  await tick();
  context.baseStartFixture=()=>{starts++;};vm.runInContext('startBatch=baseStartFixture',context);
  vm.runInContext(fs.readFileSync(__dirname+'/static/job-controls.js','utf8'),context);
  context.fixtureBatch=batch;vm.runInContext('renderBatch(fixtureBatch)',context);
  return {window,document,context,job,batch,calls,storage,get:id=>document.getElementById(id),
    render(){context.fixtureBatch=batch;vm.runInContext('renderBatch(fixtureBatch)',context);},
    setActive(){vm.runInContext("activeBatch='"+batchId+"'",context);},
    setTerminateError(){terminateError=true;},getStarts:()=>starts};
}

test('completed installation steps offer resume after the checkpoint',async()=>{
  const h=await setup(),buttons=[...h.document.querySelectorAll('.resume-step-button')];
  assert.equal(buttons.length,3);assert.equal(buttons[1].textContent,'Resume after this step');
  buttons[1].onclick();
  assert.ok(h.get('resumeOperationDialog').hasAttribute('open'));
  assert.equal(h.get('resumeOperationStep').value,'download');
  assert.equal(h.get('resumeOperationUrl').value,'https://original.test/package.zip');
});
test('resume preserves original paths and clears the fresh Windows password',async()=>{
  const h=await setup();h.document.querySelector('.resume-step-button').onclick();
  h.get('resumeOperationStep').value='database';h.get('resumeOperationPassword').value='fixture-Windows';
  await h.get('submitResumeOperation').onclick();
  const request=h.calls.find(c=>c.url.endsWith('/resume'));
  assert.equal(request.body.step,'database');assert.equal(request.body.settings.install_root,'D:\\SerphyDose');
  assert.equal(request.body.targets[0].host,'10.12.132.24');assert.equal(request.body.password,'fixture-Windows');
  assert.equal(h.get('resumeOperationPassword').value,'');assert.equal(h.storage.get('dw-batch-id'),'c'.repeat(12));
});
test('refresh clears a stale browser lock and displays live VM observations',async()=>{
  const h=await setup();h.setActive();await h.get('refreshCurrentOperation').onclick();
  assert.equal(vm.runInContext('activeBatch',h.context),null);
  assert.equal(h.get('startOperation').disabled,false);
  assert.match(h.document.querySelector('.job-control-details').textContent,/GE_DoseWatch: Stopped/);
  assert.ok(h.calls.some(c=>c.url.endsWith('/refresh')));
});
test('new actions reconcile a stale saved operation before blocking',async()=>{
  const h=await setup();h.setActive();await vm.runInContext("startBatch('install')",h.context);
  assert.equal(h.getStarts(),1);assert.equal(vm.runInContext('activeBatch',h.context),null);
});
test('terminate requires confirmation and unlocks only after server confirmation',async()=>{
  const h=await setup();h.job.status='running';h.setActive();h.render();
  h.window.confirm=()=>false;await h.get('terminateCurrentOperation').onclick();
  assert.ok(!h.calls.some(c=>c.url.endsWith('/terminate')));
  h.window.confirm=()=>true;await h.get('terminateCurrentOperation').onclick();
  assert.equal(vm.runInContext('activeBatch',h.context),null);assert.match(h.get('operationControlStatus').textContent,/terminated/);
});
test('unconfirmed termination keeps new VM writes locked',async()=>{
  const h=await setup();h.job.status='running';h.setActive();h.render();h.setTerminateError();
  await h.get('terminateCurrentOperation').onclick();
  assert.notEqual(vm.runInContext('activeBatch',h.context),null);assert.equal(h.get('startOperation').disabled,true);
  assert.match(h.get('operationControlStatus').textContent,/could not be confirmed/);
});
