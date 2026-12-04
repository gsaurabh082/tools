const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');

function setup(){
  const textIds=['username','quickVmUsername','manualUser','componentUser','accessWindowsUser','stagingDir','installRoot','dataDir','jmsDir','esbDir','systemId','serialNo','packageMd5','secretsPath','mysqlPath','mysqlHost','mysqlPort','uninstallRoot','uninstallerPath','externalDataPaths','manualRoot','manualStage','manualData','manualJms','manualBackup','manualEngineDir','manualEngineMd5','manualIni','manualMysql','manualDbUser','manualCoreCount','manualLinkCount','manualMaxConnections','manualEntryPort','manualDwPort','manualDlPort','manualDbPort','accessDbPort','accessDbUser','accessDatabase','accessDwPort','accessDlPort','toolsTimeout','quickToolsTimeout','commandFolder','commandTimeout','zipUrl','manualEngineUrl'];
  const checks=['preserveGeneratedSecrets','rootGrant','currentRootNone','cleanupStage','allowUntrusted','forceDownload','replaceDrives','unattended','installChrome','installHeidiSQL','installNotepadPP','removeDatabaseComponents','removeLegacyComponents','removeEnvironmentVariables','manualNoise','manualUseDbSaved','manualHttps','manualEntryDelayed','accessUseDbDefault','accessHttps','toolsChrome','quickChrome','toolsHeidi','quickHeidi','toolsNotepad','quickNotepad','quickWinrar','prerequisites'];
  const secrets=['password','quickVmPassword','manualPassword','componentPassword','accessWindowsPassword','license','serphy','adminPassword','currentRoot','newRoot','manualDbPassword','accessDbPassword'];
  const html='<html><body><div id="message" hidden></div>'+textIds.map(id=>`<input id="${id}" value="html-${id}">`).join('')+checks.map(id=>`<input id="${id}" type="checkbox" checked>`).join('')+secrets.map(id=>`<input id="${id}" type="password">`).join('')+'<textarea id="varOverrides"></textarea><textarea id="dataPaths">html paths</textarea><select id="manualVersion"><option value="3.4.3">3.4.3</option></select><select id="manualProfile"><option value="lab">Lab</option><option value="site">Site</option></select><select id="commandShell"><option value="powershell">PowerShell</option><option value="cmd">CMD</option></select><select id="resumeFrom"><option value="prepare">Prepare</option><option value="vendor">Vendor</option></select><input type="radio" name="dataDisposition" value="Preserve" checked><input type="radio" name="dataDisposition" value="Delete"><details open><summary id="manualChecklistTitle">Site checklist</summary></details><details class="post-checks" open></details><button id="startOperation">Start</button><form id="quickToolsForm"><button id="quickInstallTools">Install</button></form></body></html>';
  const {window}=parseHTML(html),document=window.document;
  Object.defineProperty(window.HTMLInputElement.prototype,'checked',{configurable:true,get(){return this.hasAttribute('checked');},set(value){this.toggleAttribute('checked',!!value);}});
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{configurable:true,get(){return ([...this.querySelectorAll('option')].find(o=>o.hasAttribute('selected'))||this.querySelector('option'))?.value||'';},set(value){for(const option of this.querySelectorAll('option'))option.toggleAttribute('selected',option.value===String(value));}});
  const calls=[];let resolveDefaults,rejectDefaults;
  const load=new Promise((resolve,reject)=>{resolveDefaults=resolve;rejectDefaults=reject;});
  const context=vm.createContext({window,document,console,api:async(url,body)=>{calls.push({url,body});if(url==='/api/defaults')return load;return {accepted:true};}});
  vm.runInContext(fs.readFileSync(__dirname+'/static/defaults.js','utf8'),context);
  return {window,document,context,calls,el:id=>document.getElementById(id),resolveDefaults,rejectDefaults,ready:window.dwDefaultsReady};
}

test('saved defaults hydrate every workflow and retain false options',async()=>{
  const s=setup();let loaded=0;s.document.addEventListener('dw-defaults-loaded',()=>loaded++);
  s.resolveDefaults({windows:{username:'DOMAIN\\operator'},sections:{
    install:{staging_dir:'C:\\Stage',install_root:'C:\\DoseWatch',data_dir:'C:\\Data',system_id:'TEST123',serial_number:'SER123',mysql_port:3311,apply_root_grant:false,unattended:false,replace_drives:false,cleanup_staging:false,resume_from:'vendor'},
    uninstall:{install_root:'C:\\Old',data_paths:['C:\\Old\\data','C:\\Old\\secrets.json'],data_disposition:'Delete',remove_database_components:false,external_data_paths:['C:\\External']},
    manual:{profile:'site',db_user:'manual-reader',db_port:3312,https:false,core_servers:2,delayed_start:false},
    database:{port:3310,user:'saved-root',database:'saved-db',use_default_password:false},verify:{dw_port:8443,dl_port:9443,https:true},
    tools:{packages:['winrar'],timeout_seconds:1200},command:{shell:'cmd',working_directory:'C:\\Work',timeout_seconds:600},
    ui:{prerequisites:false,manual_checklist_open:false,post_checks_open:false}}});
  await s.ready;
  for(const id of ['username','quickVmUsername','manualUser','componentUser','accessWindowsUser'])assert.equal(s.el(id).value,'DOMAIN\\operator',id);
  assert.equal(s.el('installRoot').value,'C:\\DoseWatch');assert.equal(s.el('manualDbUser').value,'manual-reader');
  assert.equal(s.el('mysqlPort').value,'3311');assert.equal(s.el('manualDbPort').value,'3312');assert.equal(s.el('accessDbPort').value,'3310');
  assert.equal(s.el('accessDbUser').value,'saved-root');assert.equal(s.el('accessDatabase').value,'saved-db');assert.equal(s.el('accessDwPort').value,'8443');
  assert.equal(s.el('manualHttps').checked,false);assert.equal(s.el('accessHttps').checked,true);
  for(const id of ['rootGrant','unattended','replaceDrives','cleanupStage','removeDatabaseComponents','manualEntryDelayed','manualUseDbSaved','accessUseDbDefault','prerequisites','quickChrome','quickHeidi','quickNotepad','toolsChrome'])assert.equal(s.el(id).checked,false,id);
  assert.equal(s.el('quickWinrar').checked,true);assert.equal(s.el('manualProfile').value,'site');
  assert.equal(s.el('dataPaths').value,'C:\\Old\\data\nC:\\Old\\secrets.json');assert.equal(s.document.querySelector('input[name="dataDisposition"]:checked').value,'Delete');
  assert.equal(s.el('commandShell').value,'cmd');assert.equal(s.el('commandFolder').value,'C:\\Work');assert.equal(s.el('quickToolsTimeout').value,'1200');
  assert.equal(s.el('manualChecklistTitle').closest('details').open,false);assert.equal(s.document.querySelector('.post-checks').open,false);assert.equal(loaded,1);
});

test('late defaults preserve typed, cleared and explicitly unchecked fields',async()=>{
  const s=setup();s.el('installRoot').value='C:\\Typed';s.el('installRoot').dispatchEvent(new s.window.Event('input',{bubbles:true}));
  s.el('rootGrant').checked=false;s.el('rootGrant').dispatchEvent(new s.window.Event('change',{bubbles:true}));
  s.el('manualDbUser').value='html-manualDbUser';s.el('manualDbUser').dispatchEvent(new s.window.Event('input',{bubbles:true}));
  s.el('mysqlPort').value='3319'; // An already changed value is protected even without an input event.
  s.el('systemId').value='';s.el('systemId').dispatchEvent(new s.window.Event('input',{bubbles:true}));
  s.el('quickWinrar').checked=false;s.el('quickWinrar').dispatchEvent(new s.window.Event('change',{bubbles:true}));
  s.resolveDefaults({sections:{install:{install_root:'C:\\Saved',apply_root_grant:true,mysql_port:3306,system_id:'Saved'},database:{user:'default-db',port:3320},manual:{db_user:'manual-default'},tools:{packages:['winrar']}}});await s.ready;
  assert.equal(s.el('installRoot').value,'C:\\Typed');assert.equal(s.el('rootGrant').checked,false);assert.equal(s.el('systemId').value,'');
  assert.equal(s.el('mysqlPort').value,'3319');assert.equal(s.el('manualDbUser').value,'html-manualDbUser');assert.equal(s.el('quickWinrar').checked,false);
});

test('only secret availability reaches placeholders, never secret values',async()=>{
  const s=setup();s.el('password').value='typed-memory-only';
  s.resolveDefaults({sections:{install:{license_key:'SHOULD-NOT-RENDER',zip_url:'PRIVATE-URL',varfile_overrides:'PRIVATE-OVERRIDE'},manual:{db_password:'PRIVATE-PASSWORD'}},secrets:{'windows.password':true,license_key:true,'install.current_root_password':true,new_root_password:true,varfile_overrides:true,zip_url:true}});await s.ready;
  assert.equal(s.el('password').value,'typed-memory-only');assert.equal(s.el('license').value,'');
  for(const id of ['password','license','currentRoot','newRoot','manualDbPassword','accessDbPassword','varOverrides','zipUrl'])assert.equal(s.el(id).dataset.savedDefaultAvailable,'true',id);
  assert.match(s.el('license').placeholder,/leave blank/);
  for(const value of ['SHOULD-NOT-RENDER','PRIVATE-URL','PRIVATE-OVERRIDE','PRIVATE-PASSWORD'])assert.ok(!s.document.toString().includes(value));
});

test('modifying API calls wait for defaults while metadata and credentials remain available',async()=>{
  const s=setup();let done=false;
  const operation=s.context.api('/api/manual/run',{action:'audit'}).then(()=>{done=true;});
  await s.context.api('/api/installer-metadata',{zip_url:'typed'});await s.context.api('/api/credentials',{username:'typed'});
  assert.equal(done,false);assert.ok(!s.calls.some(c=>c.url==='/api/manual/run'));
  s.resolveDefaults({sections:{}});await operation;assert.equal(done,true);assert.ok(s.calls.some(c=>c.url==='/api/manual/run'));
});

test('unavailable defaults block modifying calls and give a visible retry message',async()=>{
  const s=setup(),operation=s.context.api('/api/batches',{operation:'install'});
  s.rejectDefaults(Error('private backend failure'));
  await assert.rejects(operation,/Saved defaults could not be loaded/);
  assert.ok(!s.calls.some(c=>c.url==='/api/batches'));assert.equal(s.el('message').hidden,false);
  assert.ok(!s.document.toString().includes('private backend failure'));
});

test('an explicit empty package selection clears built-in choices',async()=>{
  const s=setup();s.resolveDefaults({sections:{tools:{packages:[]}}});await s.ready;
  for(const id of ['toolsChrome','toolsHeidi','toolsNotepad','quickChrome','quickHeidi','quickNotepad','quickWinrar'])assert.equal(s.el(id).checked,false,id);
});
