const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');

function setup({reject=false}={}){
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8'));
  const document=window.document;
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{
    get(){return ([...this.querySelectorAll('option')].find(o=>o.hasAttribute('selected'))||this.querySelector('option'))?.value||'';},
    set(value){for(const option of this.querySelectorAll('option'))option.toggleAttribute('selected',option.value===String(value));}
  });
  Object.defineProperty(window.HTMLOptionElement.prototype,'selected',{get(){return this.hasAttribute('selected');},set(value){this.toggleAttribute('selected',value);}});
  const el=id=>document.getElementById(id),calls=[],stored=new Map(),checklist=new Map(),opened=[];
  const roles={single:'Standalone',database:'Database','core-master':'Core master','core-slave':'Core slave','link-master':'DataLink master','link-slave':'DataLink slave'};
  const escapeHtml=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let active=null;
  window.open=(...args)=>opened.push(args);
  const context=vm.createContext({window,document,console,roles,escapeHtml,
    value:id=>el(id).value,targets:()=>[{host:'vm1',role:'single'}],
    setTimeout:()=>1,clearTimeout(){},sessionStorage:{getItem:k=>stored.get(k)||null,setItem:(k,v)=>stored.set(k,v),removeItem:k=>stored.delete(k)},
    api:async(url,body)=>{
      calls.push({url,body:body?JSON.parse(JSON.stringify(body)):null});
      if(url==='/api/vms')return{vms:[{host:'vm1',label:'Test VM'},{host:'vm2',last_deployment:{role:'database'}}]};
      if(url.startsWith('/api/manual/checklist')){
        if(body)checklist.set(body.host+body.item,body.status);
        const host=body?.host||new URL(url,'http://localhost').searchParams.get('host');
        return{items:[{id:'backup',label:'Confirm backup',section:'5.2',phase:'before',status:checklist.get(host+'backup')||'pending'},
          {id:'license',label:'Activate license',section:'7.2',phase:'after',status:checklist.get(host+'license')||'pending'}]};
      }
      if(url==='/api/manual/run'){
        if(reject)throw Error('A selected VM already has an operation queued or running.');
        active=body;return{id:'manual-batch'};
      }
      if(url.startsWith('/api/batches/'))return{jobs:active.targets.map((t,index)=>({id:'j'+index,host:t.host,role:t.role,operation:active.action,status:'complete',progress:100,steps:[],logs:['finished'],manual_report:{
        checks:[{name:'<img src=x onerror=evil()>',status:'pass',detail:'Result <script>evil()</script>'}],
        changes:active.action==='audit'?[{path:'C:\\SerphyDose\\standalone.xml',setting:'slaveServer',before:'false',after:'true'}]:[],
        plan_token:'a'.repeat(64),applied:active.apply,
        files:active.action==='checksengine'?[{name:'Report.html',kind:'html',content:'<table><tr><td>Passed</td></tr></table>'}]:[],
        manual_entry_port:active.action==='manualentry'?6080:null
      }}))};
      throw Error('Unexpected API: '+url);
    }});
  vm.runInContext(fs.readFileSync(__dirname+'/static/manual-workflows.js','utf8'),context);
  const flush=async()=>{for(let i=0;i<8;i++)await new Promise(resolve=>setImmediate(resolve));};
  const copy=async()=>{el('manualCopyTargets').click();await flush();};
  const action=name=>document.querySelector('[data-manual-action="'+name+'"]');
  return{document,window,el,calls,stored,opened,checklist,flush,copy,action};
}

test('before/after steps stay separate and saved VM IPs populate',async()=>{
  const s=setup();s.el('mainBefore').click();await s.flush();
  assert.ok(s.document.body.classList.contains('manual-view'));
  assert.equal(s.el('manualSavedVms').children.length,2);
  assert.equal(s.document.querySelector('[data-manual-phase="after"]').hidden,true);
  s.el('mainAfter').click();assert.equal(s.el('manualTitle').textContent,'After installation');
  assert.equal(s.document.querySelector('[data-manual-phase="before"]').hidden,true);
  s.el('mainInstall').click();assert.equal(s.el('manualWorkspace').hidden,true);
  assert.equal(s.el('mainVms').parentElement.className,'sidebar');
  assert.equal(s.el('installChrome').checked,false);
  assert.equal(s.el('installChrome').closest('.check-row,.grid').hidden,true);
});

test('readiness submits selected targets and clears passwords after acceptance',async()=>{
  const s=setup();await s.copy();s.el('manualPassword').value='transient-private';
  await s.action('readiness').onclick();
  const request=s.calls.find(c=>c.url==='/api/manual/run').body;
  assert.equal(request.action,'readiness');assert.equal(request.version,'3.4.3');assert.equal(request.targets[0].host,'vm1');
  assert.equal(request.password,'transient-private');assert.equal(s.el('manualPassword').value,'');
  assert.equal(s.stored.size,0);assert.match(s.el('manualStatus').textContent,/finished/);
  assert.equal(s.el('manualResults').querySelector('script'),null);
  assert.equal(s.el('manualResults').querySelector('img'),null);
});

test('preview enables apply only until configuration or targets change',async()=>{
  const s=setup();await s.copy();const button=s.document.querySelector('[data-manual-apply="audit"]');
  assert.equal(button.disabled,true);await s.action('audit').onclick();assert.equal(button.disabled,false);
  s.el('manualConfirmation').value='APPLY';await button.onclick();
  const request=s.calls.filter(c=>c.url==='/api/manual/run').at(-1).body;
  assert.equal(request.apply,true);assert.equal(request.plan_tokens.vm1,'a'.repeat(64));assert.equal(request.confirmation,'APPLY');
  assert.equal(button.disabled,true);
  await s.action('audit').onclick();assert.equal(button.disabled,false);
  s.el('manualRoot').dispatchEvent(new s.window.Event('input'));assert.equal(button.disabled,true);
});

test('vendor HTML is placed only in a sandboxed report frame',async()=>{
  const s=setup();await s.copy();await s.action('checksengine').onclick();
  const frame=s.el('manualResults').querySelector('iframe');assert.ok(frame);assert.equal(frame.getAttribute('sandbox'),'');
  assert.match(frame.srcdoc,/Passed/);assert.match(s.el('manualResults').querySelector('a').href,/report.zip$/);
});

test('checklist state saves separately for its selected VM',async()=>{
  const s=setup();s.el('mainBefore').click();await s.copy();await s.flush();
  const select=s.el('manualChecklist').querySelector('select');select.value='done';await select.onchange();
  assert.equal(s.checklist.get('vm1backup'),'done');assert.equal(s.checklist.get('vm2backup'),undefined);
});

test('Manual Entry uses the returned host and configured web port',async()=>{
  const s=setup();await s.copy();s.el('manualConfirmation').value='START';await s.action('manualentry').onclick();
  s.el('manualResults').querySelector('[data-open-manual-entry]').click();
  assert.equal(s.opened[0][0],'http://vm1:6080/manualentry');assert.match(s.opened[0][2],/noopener/);
});

test('server rejection stays visible and allows correction without losing the login',async()=>{
  const s=setup({reject:true});await s.copy();s.el('manualPassword').value='private';await s.action('readiness').onclick();
  assert.match(s.el('manualStatus').textContent,/already has an operation/);assert.equal(s.action('readiness').disabled,false);
  assert.equal(s.el('manualPassword').value,'private');
});
