const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync(__dirname+'/static/app.js','utf8');
const code=source.slice(source.indexOf('function showInstallerMetadata('),source.indexOf('async function refreshInstallerMetadata('));
const elements={};const ctx=vm.createContext({operation:'install',installerMetadata:null,$:id=>elements[id]??=( {textContent:'',parentElement:{title:''}} )});
vm.runInContext(code,ctx);
test('package build is not presented as the DW product version',()=>{
  ctx.showInstallerMetadata({version:'2026.3.0-SNAPSHOT',source:'package filename',manual:null});
  assert.equal(elements.installerVersion.textContent,'Installer package 2026.3.0-SNAPSHOT');
  assert.equal(elements.manualRevision.textContent,'DW version pending extraction');
});
test('executable product version selects its matching manual',()=>{
  ctx.showInstallerMetadata({version:'3.4.3',source:'installer executable',manual:{document:'DOC2954578-8EN',revision:'7'}});
  assert.equal(elements.installerVersion.textContent,'DW 3.4.3');
  assert.equal(elements.manualRevision.textContent,'Manual Rev. 7');
});
