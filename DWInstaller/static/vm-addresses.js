'use strict';
// Shared address suggestions. Populating fields never starts a VM operation.
(() => {
  const list=document.createElement('datalist');list.id='savedVmAddresses';document.body.append(list);
  const selectors='input[data-key="host"],#manualNewHost,#savedVmHost,#accessDbHost';
  let loading=false;
  function attach(){for(const input of document.querySelectorAll(selectors))if(input.getAttribute('list')!==list.id)input.setAttribute('list',list.id);}
  document.addEventListener('input',event=>{
    if(event.target.matches('input[data-key="host"],#accessHost'))event.target.dataset.addressEdited='true';
  });
  function fill(input,host){if(input&&!input.value.trim()&&input.dataset.addressEdited!=='true')input.value=host;}
  async function refresh(){
    if(loading)return;loading=true;
    try{
      const {vms}=await api('/api/vms');list.textContent='';
      for(const vm of vms){const option=document.createElement('option');option.value=vm.host;option.label=vm.label||vm.host;list.append(option);}
      attach();
      if(vms.length===1){
        const inputs=document.querySelectorAll('#servers input[data-key="host"]');
        if(inputs.length===1&&document.querySelector('input[name="topology"]:checked')?.value==='independent')fill(inputs[0],vms[0].host);
        fill(document.getElementById('accessHost'),vms[0].host);
      }
    }catch(e){/* Existing field-specific controls still show their loading errors. */}
    finally{loading=false;}
  }
  attach();
  if(typeof window.MutationObserver==='function')new window.MutationObserver(attach).observe(document.getElementById('servers'),{childList:true});
  document.addEventListener('dw-vms-changed',refresh);
  document.getElementById('navDeploy').addEventListener('click',refresh);
  refresh();
})();
