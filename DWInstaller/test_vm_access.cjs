const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const {parseHTML}=require('./.ui-test-deps/node_modules/linkedom');
function setup(){
  const {window}=parseHTML(fs.readFileSync(__dirname+'/static/index.html','utf8')),document=window.document;
  window.location=new URL('http://127.0.0.1:12345');
  Object.defineProperty(window.HTMLSelectElement.prototype,'value',{get(){return this.querySelector('option')?.value||'';},set(){}});
  const sent=[],opened=[],timers=[];window.postMessage=data=>sent.push(data);window.open=(...args)=>opened.push(args);
  const requests=[];
  const context=vm.createContext({window,document,URL,navigate(){},setTimeout:fn=>{timers.push(fn);return timers.length;},clearTimeout(){},
    api:async(path,body)=>{requests.push({path,body});if(path==='/api/vms')return {vms:[{host:'10.12.132.24'}]};if(path.startsWith('/api/vm/credential-sources'))return {sources:[{job_id:'job1',version:'3.4.4',path:'C:\\package\\secrets.json',windows_username:'Admin'}]};return {entries:[{user:'serphy',password:'test-value',component:'DoseWatch'},{user:'root',password:'db-value'}]};}});
  vm.runInContext(fs.readFileSync(__dirname+'/static/vm-access.js','utf8'),context);
  const el=id=>document.getElementById(id);
  function message(data){const event=new window.Event('message');Object.assign(event,{source:window,origin:window.location.origin,data});window.dispatchEvent(event);}
  return {window,document,el,sent,opened,timers,requests,message};
}
test('DW launches through helper without credentials in URL; does not submit',async()=>{
  const s=setup();await s.el('navVmAccess').onclick();s.el('accessAppUser').value='serphy';s.el('accessAppPassword').value='test-value';s.el('accessFillLogin').checked=true;
  s.el('accessDoseWatch').onclick();assert.equal(s.opened.length,0);assert.match(s.el('vmAccessStatus').textContent,/not connected/);
  s.message({channel:'dw-login-helper',type:'ready'});s.el('accessDoseWatch').onclick();
  const launch=s.sent.find(m=>m.type==='launch');assert.equal(launch.url,'http://10.12.132.24:8080/DoseWatch');assert.equal(launch.password,'test-value');assert.ok(!launch.url.includes('test-value'));
  s.el('accessHost').value='10.0.0.2';s.el('accessHost').dispatchEvent(new s.window.Event('input'));assert.equal(s.el('accessAppPassword').value,'');
});
test('newer export loads masked, allows explicit application use, clears on leave',async()=>{
  const s=setup();await s.el('navVmAccess').onclick();await s.el('accessLoadCredentials').onclick();
  assert.equal(s.el('accessCredentialRows').querySelector('input').type,'password');
  const use=[...s.el('accessCredentialRows').querySelectorAll('button')].find(b=>b.textContent==='Use for DW');use.click();
  assert.equal(s.el('accessAppPassword').value,'test-value');assert.equal(s.el('accessWindowsPassword').value,'');
  s.document.dispatchEvent(new s.window.Event('dw-access-leave'));assert.equal(s.el('accessAppPassword').value,'');assert.equal(s.el('accessCredentialRows').textContent,'');
});
test('DataLink uses its own credentials and expiry clears passwords',async()=>{
  const s=setup();await s.el('navVmAccess').onclick();s.message({channel:'dw-login-helper',type:'ready'});
  s.el('accessFillLogin').checked=true;s.el('accessDlUser').value='admin';s.el('accessDlPassword').value='dl-test';s.el('accessDataLink').onclick();
  const launch=s.sent.find(m=>m.type==='launch');assert.equal(launch.url,'http://10.12.132.24:9080/SerphyLink');assert.equal(launch.password,'dl-test');
  s.el('accessDlPassword').dispatchEvent(new s.window.Event('input'));s.timers.at(-1)();assert.equal(s.el('accessDlPassword').value,'');
});
test('Chrome helper fills actual JSF fields without submitting or filling reset forms',()=>{
  const {window}=parseHTML('<form><input id="loginForm:userName" name="loginForm:userName" type="text"><input name="loginForm:password" type="password"><button type="submit">Login</button></form>');
  window.HTMLElement.prototype.getClientRects=()=>[{}];
  let submitted=false;window.document.querySelector('form').addEventListener('submit',()=>submitted=true);
  const context=vm.createContext({URL,chrome:{runtime:{onMessage:{addListener(){}}}},document:window.document,HTMLInputElement:window.HTMLInputElement,Event:window.Event,
    MutationObserver:class{observe(){}disconnect(){}},setTimeout(){}});
  vm.runInContext(fs.readFileSync(__dirname+'/chrome-login-helper/background.js','utf8'),context);
  assert.equal(context.fillLogin('admin','fixture'),true);
  assert.equal(window.document.querySelector('input[type="password"]').value,'fixture');assert.equal(submitted,false);
  window.document.querySelector('input[type="password"]').value='';const second=window.document.createElement('input');second.type='password';window.document.querySelector('form').append(second);
  context.fillLogin('admin','must-not-fill');assert.equal(second.value,'');assert.equal(window.document.querySelector('input[type="password"]').value,'');
  assert.throws(()=>context.validLaunch({url:'http://10.0.0.1:8080/DoseWatch?password=x',username:'admin',password:'x'}));
});
