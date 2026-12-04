// Runs the real frontend controllers in an isolated DOM against read-only live APIs.
// This is not a visual/browser test. It never sends installation or launch requests.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');

test('all sidebar controllers and saved-IP population against the restarted server',async()=>{
  const origin=process.env.DW_UI_TEST_URL||'http://127.0.0.1:59614';
  assert.equal(new URL(origin).hostname,'127.0.0.1');
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8'));
  const document=window.document;
  window.location=new URL(origin);window.postMessage=()=>{};
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{
    get(){const options=[...this.querySelectorAll('option')];return (options.find(o=>o.hasAttribute('selected'))||options[0])?.value||'';},
    set(value){for(const option of this.querySelectorAll('option')){if(option.value===String(value))option.setAttribute('selected','');else option.removeAttribute('selected');}}
  });
  window.HTMLElement.prototype.scrollIntoView=function(){};
  window.HTMLElement.prototype.focus=function(){};
  window.HTMLElement.prototype.showModal=function(){this.setAttribute('open','');};
  window.HTMLElement.prototype.close=function(){this.removeAttribute('open');this.dispatchEvent(new window.Event('close'));};
  const storage=new Map(),errors=[],requests=[];
  const context=vm.createContext({window,document,crypto:require('node:crypto').webcrypto,URL,URLSearchParams,Blob,
    navigator:{clipboard:{writeText:async()=>{}}},console:{...console,error:error=>errors.push(String(error))},
    sessionStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
    setTimeout:()=>1,clearTimeout(){},
    fetch:async(path,options={})=>{
      const url=new URL(path,origin),method=options.method||'GET';requests.push(method+' '+url.pathname);
      assert.equal(url.origin,new URL(origin).origin);
      assert.ok(method==='GET'||(method==='POST'&&url.pathname==='/api/installer-metadata'),'Unexpected modifying request: '+method+' '+url.pathname);
      return fetch(url,options);
    }});
  for(const file of ['app.js','quick-tools.js','vm-manager.js','vm-access.js','components.js','manual-workflows.js','ui-cleanup.js','vm-addresses.js','job-controls.js','defaults.js','upgrade.js']){
    vm.runInContext(fs.readFileSync(__dirname+'/static/'+file,'utf8'),context,{filename:file});
  }
  const get=id=>document.getElementById(id);
  await window.dwDefaultsReady;
  assert.equal(get('mainStatus').parentElement.className,'sidebar');
  assert.equal(get('statusDetails').open,false);
  assert.equal(get('manualChecklistTitle').closest('details').open,false);
  get('installationMode').value='upgrade';get('uninstallFirst').checked=true;
  get('installationMode').dispatchEvent(new window.Event('change'));
  assert.equal(get('uninstallFirst').checked,false);assert.equal(get('uninstallFirst').disabled,true);
  assert.equal(get('upgradeFields').hidden,false);
  get('installationMode').value='install';get('installationMode').dispatchEvent(new window.Event('change'));
  const wait=async(predicate,label)=>{
    const deadline=Date.now()+20000;
    while(!predicate()){if(Date.now()>deadline)throw Error('Timed out: '+label);await new Promise(resolve=>setTimeout(resolve,20));}
  };
  await wait(()=>get('quickKnownVms').querySelectorAll('option').length>0,'saved VM inventory');
  const saved=await (await fetch(origin+'/api/vms')).json();
  await wait(()=>get('savedVmAddresses').children.length===saved.vms.length,'deployment saved-IP suggestions');
  const target=document.querySelector('#servers input[data-key="host"]');
  assert.equal(target.getAttribute('list'),'savedVmAddresses');
  if(saved.vms.length===1){assert.equal(target.value,saved.vms[0].host);assert.equal(get('accessHost').value,saved.vms[0].host);}
  assert.equal(get('quickKnownVms').querySelectorAll('option').length,saved.vms.length);
  assert.deepEqual(get('quickVmHosts').value.split('\n').sort(),saved.vms.map(v=>v.host).sort());
  get('mainBefore').click();await wait(()=>get('manualSavedVms').children.length===saved.vms.length,'manual workflow saved VMs');
  assert.equal(document.body.dataset.workspaceView,'manual');
  assert.equal(get('manualWorkspace').hidden,false);
  get('manualNewHost').value=saved.vms[0].host;get('manualAddHost').click();
  await wait(()=>get('manualChecklist').children.length>0,'saved before-install checklist');
  get('mainAfter').click();await wait(()=>get('manualChecklist').children.length>4,'saved after-install checklist');
  assert.equal(get('manualTitle').textContent,'After installation');
  get('navVmTools').click();assert.ok(document.body.classList.contains('vm-tools-view'));
  assert.equal(document.body.dataset.workspaceView,'tools');
  get('otherComponents').click();assert.equal(get('componentToolsSection').hidden,false);
  await wait(()=>get('componentKind').querySelectorAll('option').length>0,'component catalog');
  await wait(()=>get('accessKnownHosts').children.length===saved.vms.length,'component saved VM IPs');
  if(saved.vms.length===1)assert.equal(get('componentVm').value,saved.vms[0].host);
  get('otherUtilities').click();assert.equal(get('utilityToolsSection').hidden,false);
  assert.equal(get('componentInstall').disabled,true,'installation requires a verified package');
  const unavailableRemoval=get('componentToolsSection').querySelector('.tools-actions .secondary');
  assert.equal(unavailableRemoval.disabled,true,'unverified removal stays disabled');
  assert.equal(get('componentRdpReady').parentElement.querySelector('span').textContent,'Active RDP login is ready for the vendor wizard');
  assert.equal(get('componentToolsSection').querySelectorAll('.tools-field-grid').length,2);
  for(const id of ['quickUseSelected','quickUseAll','quickRefreshVms','quickInstallTools'])assert.equal(get(id).disabled,false,id+' enabled');
  get('quickVmHosts').value='';get('quickUseAll').click();
  assert.deepEqual(get('quickVmHosts').value.split('\n').sort(),saved.vms.map(v=>v.host).sort());
  Object.defineProperty(get('quickKnownVms'),'selectedOptions',{configurable:true,get:()=>[get('quickKnownVms').querySelector('option')]});
  get('quickVmHosts').value='';get('quickUseSelected').click();assert.equal(get('quickVmHosts').value,saved.vms[0].host);
  get('quickRefreshVms').click();
  get('quickAction').value='command';get('quickAction').dispatchEvent(new window.Event('change'));
  assert.equal(get('commandFields').hidden,false);assert.equal(document.querySelector('.quick-packages').hidden,true);
  assert.equal(get('quickInstallTools').textContent,'Run command on selected VMs');
  get('quickAction').value='tools';get('quickAction').dispatchEvent(new window.Event('change'));
  assert.equal(get('commandFields').hidden,true);assert.equal(document.querySelector('.quick-packages').hidden,false);

  get('navDeploy').click();assert.equal(document.body.classList.contains('vm-tools-view'),false);
  target.value='192.0.2.55';target.dispatchEvent(new window.Event('input',{bubbles:true}));
  get('navDeploy').click();await new Promise(resolve=>setTimeout(resolve,100));
  assert.equal(target.value,'192.0.2.55','keep manually entered VM addresses');
  assert.equal(document.querySelector('[data-panel="0"]').hidden,false);
  get('navHistory').click();await wait(()=>get('historyLoadStatus').textContent&&!get('historyLoadStatus').textContent.startsWith('Loading'),'operation history');
  const history=await (await fetch(origin+'/api/history')).json();
  assert.equal(get('operationHistoryRows').children.length,history.jobs.length);
  assert.equal(get('operationHistory').hidden,false);
  assert.equal(get('historyVmFilter').querySelectorAll('option').length,saved.vms.length+1);
  assert.equal(document.body.dataset.workspaceView,'history');
  assert.equal(get('workspaceContextHeading').hidden,false);
  get('mainVms').click();assert.equal(document.body.dataset.workspaceView,'vms');
  get('mainStatus').click();assert.equal(document.body.dataset.workspaceView,'status');
  get('navGuide').click();assert.ok(get('guideDialog').hasAttribute('open'));get('closeGuide').click();
  get('navVmAccess').click();assert.equal(document.body.dataset.workspaceView,'access');
  assert.equal(get('vmAccessDialog').tagName,'SECTION');
  assert.equal(get('vmAccessDialog').hidden,false);
  assert.equal(get('navVmAccess').getAttribute('aria-current'),'page');
  await wait(()=>get('accessKnownHosts').children.length===saved.vms.length,'VM access IP list');
  assert.equal(get('savedVmAddresses').children.length,saved.vms.length);
  assert.equal(document.querySelector('#servers input[data-key=host]').getAttribute('list'),'savedVmAddresses');
  assert.equal(target.value,'192.0.2.55');
  if(saved.vms.length===1)assert.equal(get('accessHost').value,saved.vms[0].host);
  get('accessWindowsPassword').value='temporary-test';get('accessDbPassword').value='temporary-test';
  get('navDeploy').click();assert.equal(get('vmAccessDialog').hidden,true);
  assert.equal(get('accessWindowsPassword').value,'');assert.equal(get('accessDbPassword').value,'');
  get('navVmTools').click();get('navVmAccess').click();
  assert.equal(document.body.dataset.workspaceView,'access');assert.equal(document.body.classList.contains('vm-tools-view'),false);
  get('mainVms').click();assert.equal(get('vmAccessDialog').hidden,true);
  assert.equal(errors.length,0,errors.join('\n'));
  console.log('PASS: Before/After installation, Deployments, VM access, Operation History, Other tool installation, Installation guide; '+saved.vms.length+' saved VM IPs populated.');
  assert.ok(requests.every(r=>r.startsWith('GET ')||r==='POST /api/installer-metadata'));
});
