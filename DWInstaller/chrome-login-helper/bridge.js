'use strict';
// Enable only on the DW Manager page, not other loopback services.
if(document.querySelector('#accessDoseWatch')&&document.querySelector('#accessDataLink')){
  const reply=data=>window.postMessage({channel:'dw-login-helper',...data},location.origin);
  window.addEventListener('message',async event=>{
    if(event.source!==window||event.origin!==location.origin||event.data?.channel!=='dw-login-tool')return;
    if(event.data.type==='hello'){reply({type:'ready'});return;}
    if(event.data.type!=='launch')return;
    try{const result=await chrome.runtime.sendMessage({type:'launch',url:event.data.url,username:event.data.username,password:event.data.password});reply({type:'result',...result});}
    catch{reply({type:'result',ok:false,error:'Reload the DW Manager tab after enabling the helper.'});}
  });
  reply({type:'ready'});
}
