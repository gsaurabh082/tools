const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');
function setup(){
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8')),document=window.document;
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{get(){return ([...this.querySelectorAll('option')].find(o=>o.hasAttribute('selected'))||this.querySelector('option'))?.value||'';},set(value){for(const option of this.querySelectorAll('option'))option.toggleAttribute('selected',option.value===String(value));}});
  for(const input of document.querySelectorAll('[type="checkbox"],[type="radio"]'))input.checked=input.hasAttribute('checked');
  const el=id=>document.getElementById(id),messages=[],starts=[],inspections=[];
  let list=[{host:'vm1',role:'single',username:'VM\\Admin',password:'private'}],versions=['3.4.3'];
  const context=vm.createContext({window,document,console,operation:'install',installerMetadata:null,
    targets:()=>list,topology:()=> 'independent',validateTargets(){assert.ok(list.length);},message:text=>messages.push(text),
    installOptions:()=>({force_download:el('forceDownload').checked,unattended:el('unattended').checked}),
    navigate(){},selectOperation(){},showInstallerMetadata(){},startBatch:async which=>starts.push(which),
    renderReview(){el('review').innerHTML='<div class="review-meta"><span>Operation<strong>Install</strong></span><span>Data<strong>C:</strong></span></div>';},
    api:async(url,body)=>{assert.equal(url,'/api/vm/installation');inspections.push(body);return{version:versions[inspections.length-1]||versions[0]};}});
  vm.runInContext(fs.readFileSync(__dirname+'/static/upgrade.js','utf8'),context);
  const mode=value=>{el('installationMode').value=value;el('installationMode').dispatchEvent(new window.Event('change'));};
  const ready=async()=>{mode('upgrade');el('upgradeTargetVersion').value='3.4.4';el('packageMd5').value='a'.repeat(32);el('upgradeBackupReference').value='snapshot-current';await el('inspectUpgrade').onclick();};
  return {window,document,el,context,messages,starts,inspections,mode,ready,setTargets:value=>{list=value;},setVersions:value=>{versions=value;}};
}
test('upgrade shows three guided sections and switching back restores installation choices and fields',()=>{
  const s=setup(),originalParent=s.el('zipUrl').closest('.field').parentNode;
  s.el('rootGrant').checked=true;s.el('cleanupStage').checked=true;s.el('unattended').checked=true;
  s.mode('upgrade');assert.equal(s.el('upgradeFields').hidden,false);
  assert.equal(s.el('upgradeFields').querySelectorAll('.upgrade-step').length,3);
  assert.equal(s.el('rootGrant').checked,false);assert.equal(s.el('unattended').disabled,true);
  assert.match(s.el('zipUrl').closest('.upgrade-step').textContent,/2\. Choose/);
  s.mode('install');assert.equal(s.el('rootGrant').checked,true);assert.equal(s.el('cleanupStage').checked,true);
  assert.equal(s.el('unattended').checked,true);assert.equal(s.el('unattended').disabled,false);
  assert.equal(s.el('zipUrl').closest('.field').parentNode,originalParent);
});
test('upgrade requires a current inspection and retains an explicit fresh-download selection',async()=>{
  const s=setup();s.mode('upgrade');s.el('upgradeTargetVersion').value='3.4.4';
  await s.context.startBatch('install');assert.equal(s.starts.length,0);assert.match(s.messages.at(-1),/Step 1/);
  s.context.navigate(2);assert.match(s.messages.at(-1),/Step 1/);
  await s.ready();s.el('forceDownload').checked=true;
  assert.equal(s.context.installOptions().force_download,true);
  await s.context.startBatch('install');assert.deepEqual(s.starts,['install']);
  s.setTargets([{host:'vm2',role:'single',username:'VM\\Admin',password:'private'}]);
  await s.context.startBatch('install');assert.equal(s.starts.length,1);assert.match(s.messages.at(-1),/Step 1/);
});
test('shared credentials and root changes invalidate inspection',async()=>{
  const s=setup();await s.ready();
  s.el('password').dispatchEvent(new s.window.Event('input'));
  await s.context.startBatch('install');assert.equal(s.starts.length,0);assert.match(s.messages.at(-1),/Step 1/);
  await s.el('inspectUpgrade').onclick();s.el('installRoot').value='D:\\SerphyDose';
  await s.context.startBatch('install');assert.equal(s.starts.length,0);
});
test('different installed versions and non-newer targets cannot start an upgrade',async()=>{
  const s=setup();s.setTargets([{host:'vm1',role:'single'},{host:'vm2',role:'single'}]);s.setVersions(['3.4.2','3.4.3']);await s.ready();
  await s.context.startBatch('install');assert.equal(s.starts.length,0);assert.match(s.messages.at(-1),/different installed versions/);
  const t=setup();await t.ready();t.el('upgradeTargetVersion').value='3.4.3';
  await t.context.startBatch('install');assert.equal(t.starts.length,0);assert.match(t.messages.at(-1),/newer/);
});
test('metadata suggests a product version, never a release build, and preserves typed target versions',()=>{
  const s=setup();s.context.showInstallerMetadata({version:'2026.3.0',source:'package filename'});assert.equal(s.el('upgradeTargetVersion').value,'');
  s.context.showInstallerMetadata({version:'3.4.4',source:'installer executable'});assert.equal(s.el('upgradeTargetVersion').value,'3.4.4');
  s.el('upgradeTargetVersion').value='3.5.0';s.el('upgradeTargetVersion').dispatchEvent(new s.window.Event('input'));
  s.context.showInstallerMetadata({version:'3.4.5',source:'installer executable'});assert.equal(s.el('upgradeTargetVersion').value,'3.5.0');
});
test('review shows per-VM source, target, retained settings and backup',async()=>{
  const s=setup();await s.ready();s.context.renderReview();
  assert.match(s.el('review').textContent,/vm1: 3\.4\.3 → 3\.4\.4/);
  assert.match(s.el('review').textContent,/snapshot-current/);assert.match(s.el('review').textContent,/Retain existing data and settings/);
});
test('upgrade retains per-VM install overrides for later installs without submitting them to the upgrade',()=>{
  const s=setup();s.setTargets([{host:'vm1',role:'single',system_id:'site-one',varfile_overrides:'custom=value'}]);
  s.mode('upgrade');assert.equal(s.context.targets()[0].varfile_overrides,'');
  s.mode('install');assert.equal(s.context.targets()[0].varfile_overrides,'custom=value');
});
