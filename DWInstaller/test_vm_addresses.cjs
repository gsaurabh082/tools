const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');

async function setup(hosts=[]){
  const {window}=parseHTML('<body><button id="navDeploy"></button><input name="topology" type="radio" value="independent" checked><div id="servers"><input data-key="host"></div><input id="accessHost"><input id="accessDbHost"><input id="manualNewHost"><input id="savedVmHost"></body>');
  const document=window.document;
  let inventory=hosts.map(host=>({host}));
  const context=vm.createContext({window,document,api:async()=>({vms:inventory})});
  vm.runInContext(fs.readFileSync(__dirname+'/static/vm-addresses.js','utf8'),context);
  const flush=async()=>{await new Promise(resolve=>setImmediate(resolve));};
  await flush();
  return {window,document,flush,target:document.querySelector('[data-key="host"]'),update:async hosts=>{
    inventory=hosts.map(host=>({host}));document.dispatchEvent(new window.Event('dw-vms-changed'));await flush();
  }};
}
test('first saved VM fills blank fields even when inventory was initially empty',async()=>{
  const s=await setup();await s.update(['192.0.2.1']);
  assert.equal(s.target.value,'192.0.2.1');assert.equal(s.document.getElementById('accessHost').value,'192.0.2.1');
});
test('multiple saved VMs provide suggestions on existing and newly added target rows',async()=>{
  const s=await setup(['192.0.2.1','192.0.2.2']);
  assert.equal(s.target.value,'');assert.equal(s.document.getElementById('savedVmAddresses').children.length,2);
  const row=s.document.createElement('div');row.innerHTML='<input data-key="host">';s.document.getElementById('servers').append(row);await s.flush();
  assert.equal(row.firstElementChild.getAttribute('list'),'savedVmAddresses');
});
test('inventory refresh preserves a typed address or a deliberately cleared field',async()=>{
  const s=await setup(['192.0.2.1']);
  s.target.value='192.0.2.55';s.target.dispatchEvent(new s.window.Event('input',{bubbles:true}));
  await s.update(['192.0.2.2']);assert.equal(s.target.value,'192.0.2.55');
  s.target.value='';s.target.dispatchEvent(new s.window.Event('input',{bubbles:true}));
  await s.update(['192.0.2.3']);assert.equal(s.target.value,'');
});
