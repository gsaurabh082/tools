const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
function setup({reject=false,savedVms=[]}={}) {
  const nodes=new Map();
  function element(id){if(!nodes.has(id))nodes.set(id,{id,value:'',checked:false,disabled:false,textContent:'',innerHTML:'',selectedOptions:[],classList:{toggle(){},add(){},remove(){}},querySelectorAll(){return[]},focus(){},scrollIntoView(){},setAttribute(){},removeAttribute(){},addEventListener(name,handler){this['on'+name]=handler;}});return nodes.get(id);}
  const controls=['quickChrome','quickHeidi','quickNotepad','quickVmHosts','quickVmUsername','quickVmPassword','quickToolsTimeout','quickToolsParallel','quickInstallTools'].map(element);
  element('quickToolsForm').querySelectorAll=()=>controls;
  element('quickChrome').checked=true;element('quickVmHosts').value='10.0.0.1';element('quickVmUsername').value='.\\Administrator';element('quickVmPassword').value='transient-password';element('quickToolsTimeout').value='1800';element('quickToolsParallel').value='1';
  const calls=[],storage=new Map();
  const bodyClasses=new Set();
  const context={document:{getElementById:element,body:{classList:{add:name=>bodyClasses.add(name),remove:name=>bodyClasses.delete(name)}}},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},setTimeout(){return 1;},clearTimeout(){},fetch:async(url,options)=>{
    if(url==='/api/vms')return{ok:true,json:async()=>({vms:savedVms})};
    calls.push({url,options});
    if(reject)return{ok:false,json:async()=>({detail:'VM already has an operation running.'})};
    return{ok:true,json:async()=>url==='/api/batches'?{id:'batch1'}:{jobs:[{id:'job1',host:'10.0.0.1',status:'complete',progress:100,steps:[],logs:['Installed Chrome']}]}};
  }};
  vm.runInNewContext(fs.readFileSync(__dirname+'/static/quick-tools.js','utf8'),context);
  return{element,calls,storage,bodyClasses,submit:()=>element('quickToolsForm').onsubmit({preventDefault(){}})};
}
test('side panel installs tools directly without any wizard state',async()=>{
  const s=setup();s.element('quickHeidi').checked=true;await s.submit();
  const body=JSON.parse(s.calls[0].options.body);
  assert.equal(body.operation,'tools');assert.equal(body.topology,'independent');
  assert.deepEqual(body.tools.packages,['chrome','heidisql']);assert.equal(body.targets[0].host,'10.0.0.1');
  assert.equal(body.targets[0].password,'transient-password');assert.equal(s.element('quickVmPassword').value,'');
  assert.match(s.element('quickToolsStatus').textContent,/1 of 1 VMs completed/);
  assert.equal(s.element('quickInstallTools').disabled,false);
  assert.equal(s.storage.size,0);
});
test('multiple IPs become separate VM targets',async()=>{
  const s=setup();s.element('quickVmHosts').value='10.0.0.1\n10.0.0.2';await s.submit();
  assert.equal(JSON.parse(s.calls[0].options.body).targets.length,2);
});

test('WinRAR can be installed on its own from the sidebar',async()=>{
  const s=setup();s.element('quickChrome').checked=false;s.element('quickWinrar').checked=true;
  await s.submit();
  assert.deepEqual(JSON.parse(s.calls[0].options.body).tools.packages,['winrar']);
});
test('duplicate hosts do not dispatch an installation',async()=>{
  const s=setup();s.element('quickVmHosts').value='vm-host\nVM-HOST';await s.submit();
  assert.equal(s.calls.length,0);assert.match(s.element('quickToolsStatus').textContent,/only once/);
});
test('empty tool selection does not dispatch an installation',async()=>{
  const s=setup();s.element('quickChrome').checked=false;await s.submit();
  assert.equal(s.calls.length,0);assert.match(s.element('quickToolsStatus').textContent,/Select Chrome/);
});
test('server rejection remains visible and permits correction',async()=>{
  const s=setup({reject:true});await s.submit();
  assert.match(s.element('quickToolsStatus').textContent,/already has an operation/);
  assert.equal(s.element('quickInstallTools').disabled,false);
  assert.equal(s.element('quickVmPassword').value,'transient-password');
});
test('VM setup click opens its own view and fills saved IPs',async()=>{
  const s=setup({savedVms:[{host:'10.0.0.1'},{host:'10.0.0.2',label:'QA'}]});
  s.element('quickVmHosts').value='';await s.element('navVmTools').onclick();
  assert.equal(s.bodyClasses.has('vm-tools-view'),true);
  assert.equal(s.element('quickVmHosts').value,'10.0.0.1\n10.0.0.2');
  assert.match(s.element('quickKnownVms').innerHTML,/10.0.0.2 · QA/);
  s.element('mainInstall').onclick();assert.equal(s.bodyClasses.has('vm-tools-view'),false);
});
test('saved IP refresh preserves manually entered targets',async()=>{
  const s=setup({savedVms:[{host:'10.0.0.2'}]});await s.element('openVmTools').onclick();
  assert.equal(s.element('quickVmHosts').value,'10.0.0.1');
  s.element('quickUseAll').onclick();assert.equal(s.element('quickVmHosts').value,'10.0.0.2');
});
