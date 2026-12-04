'use strict';
const pending=new Map();
function validLaunch(message){
  const url=new URL(message.url);
  if(!['http:','https:'].includes(url.protocol)||url.username||url.password||url.search||url.hash||!/^\/(DoseWatch|SerphyLink)\/?$/.test(url.pathname))throw Error('Unsupported application URL.');
  const host=url.hostname;
  if(!/^[a-zA-Z0-9][a-zA-Z0-9.-]*$/.test(host)||!message.username||typeof message.password!=='string'||!message.password||message.password.length>512)throw Error('Application login is incomplete.');
  return url;
}
async function launch(data){
  const url=validLaunch(data),origin=url.protocol+'//'+url.hostname+'/*';
  if(!await chrome.permissions.contains({origins:[origin]})){
    const token=crypto.randomUUID();pending.set(token,{...data,created:Date.now()});
    setTimeout(()=>pending.delete(token),60000);
    await chrome.tabs.create({url:chrome.runtime.getURL('permission.html')+'#'+token});return {ok:true};
  }
  const tab=await chrome.tabs.create({url:url.href});
  // Keep credentials only in this worker closure, never extension storage or URLs.
  const deadline=Date.now()+60000;
  const listener=async(id,change,updated)=>{
    if(id!==tab.id||change.status!=='complete')return;
    try{
      const current=new URL(updated.url||'');
      if(current.origin!==url.origin||!/^\/(DoseWatch|SerphyLink|SerphyDose|dose|dose-ui)(\/|$)/.test(current.pathname)){finish();return;}
      const result=await chrome.scripting.executeScript({target:{tabId:tab.id},func:fillLogin,args:[data.username,data.password]});
      if(result.some(r=>r.result)||Date.now()>deadline)finish();
    }catch{finish();}
  };
  const finish=()=>{chrome.tabs.onUpdated.removeListener(listener);chrome.tabs.onRemoved.removeListener(removed);data.password='';};
  const removed=id=>{if(id===tab.id)finish();};
  chrome.tabs.onUpdated.addListener(listener);chrome.tabs.onRemoved.addListener(removed);setTimeout(finish,60000);
  return {ok:true};
}
function fillLogin(username,password){
  // Never submit, reset passwords or fill forms without one visible login password.
  const visible=e=>!e.disabled&&e.getClientRects().length>0;
  const attempt=()=>{
    const passwords=[...document.querySelectorAll('input[type="password"]')].filter(visible);
    if(passwords.length!==1)return false;
    const pass=passwords[0],form=pass.closest('form')||document;
    const users=[...form.querySelectorAll('input:not([type]),input[type="text"],input[type="email"]')].filter(visible);
    const user=users.find(e=>/user|login|name|email/i.test([e.name,e.id,e.autocomplete].join(' ')))||(users.length===1?users[0]:null);
    if(!user)return false;
    for(const [input,value] of [[user,username],[pass,password]]){
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,value);
      input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));
    }
    username='';password='';return true;
  };
  if(attempt())return true;
  const observer=new MutationObserver(()=>{if(attempt())observer.disconnect();});observer.observe(document.documentElement,{childList:true,subtree:true});
  setTimeout(()=>{observer.disconnect();username='';password='';},30000);return true;
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(message.type==='launch'){
    if(!sender.tab?.url||new URL(sender.tab.url).origin!==sender.origin||new URL(sender.tab.url).hostname!=='127.0.0.1')return;
    launch(message).then(reply,()=>reply({ok:false,error:'Could not launch the selected VM login.'}));return true;
  }
  if(message.type==='approve'&&sender.url?.startsWith(chrome.runtime.getURL('permission.html'))){
    const data=pending.get(message.token);pending.delete(message.token);
    if(!data||Date.now()-data.created>60000){reply({ok:false,error:'Request expired. Open the application again from DW Manager.'});return;}
    launch(data).then(reply,()=>reply({ok:false,error:'Could not open the application.'}));return true;
  }
  if(message.type==='permission-info'&&sender.url?.startsWith(chrome.runtime.getURL('permission.html'))){
    const data=pending.get(message.token);
    reply(data?{origin:new URL(data.url).protocol+'//'+new URL(data.url).hostname+'/*',host:new URL(data.url).host}:{});
  }
});
