const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');
function setup(){
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8')),document=window.document;
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{get(){return ([...this.querySelectorAll('option')].find(o=>o.hasAttribute('selected'))||this.querySelector('option'))?.value||'';},set(value){for(const option of this.querySelectorAll('option'))option.toggleAttribute('selected',option.value===String(value));}});
  window.HTMLElement.prototype.scrollIntoView=function(){};
  const calls=[],storage=new Map(),el=id=>document.getElementById(id);
  vm.runInNewContext(fs.readFileSync(__dirname+'/static/quick-tools.js','utf8'),{document,console,setTimeout:()=>1,clearTimeout(){},
    sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    fetch:async(url,options={})=>{
      calls.push({url,body:options.body?JSON.parse(options.body):null});
      return{ok:true,json:async()=>url==='/api/vms'?{vms:[]}:url==='/api/batches'?{id:'command1'}:{operation:'command',jobs:[{id:'j',host:'vm1',operation:'command',status:'complete',progress:100,steps:[],logs:['command result']}]}};
    }});
  el('quickVmHosts').value='vm1';el('quickVmUsername').value='Admin';el('quickVmPassword').value='private-login';
  el('quickAction').value='command';el('quickAction').onchange();
  return{document,el,calls,storage};
}
test('command runner is independent under Other tool installation',async()=>{
  const s=setup();
  assert.equal(s.el('commandFields').closest('form').id,'quickToolsForm');
  assert.equal(s.el('commandFields').hidden,false);assert.equal(s.document.querySelector('.quick-packages').hidden,true);
  assert.equal(s.el('chooseCommand').hidden,true);
  s.el('vmCommand').value='Get-Date';s.el('commandRedactions').value='confidential';
  await s.el('quickToolsForm').onsubmit({preventDefault(){}});
  const body=s.calls.find(c=>c.url==='/api/batches').body;
  assert.equal(body.operation,'command');assert.equal(body.command.command,'Get-Date');assert.equal(body.tools,undefined);
  assert.equal(body.targets[0].host,'vm1');assert.equal(body.targets[0].password,'private-login');
  assert.equal(s.el('quickVmPassword').value,'');assert.equal(s.el('vmCommand').value,'');assert.equal(s.el('commandRedactions').value,'');
  assert.equal(s.storage.size,0);assert.match(s.el('quickToolsStatus').textContent,/Command finished/);
});
test('empty command never dispatches a VM request',async()=>{
  const s=setup();s.el('vmCommand').value='';await s.el('quickToolsForm').onsubmit({preventDefault(){}});
  assert.equal(s.calls.filter(c=>c.url==='/api/batches').length,0);assert.match(s.el('quickToolsStatus').textContent,/Enter a command/);
});
