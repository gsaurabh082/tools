'use strict';
const token=location.hash.slice(1),button=document.getElementById('allow'),status=document.getElementById('status');
let origin;
chrome.runtime.sendMessage({type:'permission-info',token}).then(info=>{
  if(!info?.origin){status.textContent='Request expired. Open the application again from DW Manager.';return;}
  origin=info.origin;status.textContent='Allow filling login fields on '+info.host+'?';button.disabled=false;
});
button.onclick=async()=>{
  button.disabled=true;
  if(!await chrome.permissions.request({origins:[origin]})){status.textContent='Permission was declined. No credentials were sent to the VM.';return;}
  const result=await chrome.runtime.sendMessage({type:'approve',token});
  status.textContent=result.ok?'Opened application. Review the filled login and sign in.':result.error;
};
