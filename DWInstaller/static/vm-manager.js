'use strict';
(() => {
  const el=id=>document.getElementById(id), selected=new Set();
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let inventory=[],timer=null,inflight=false;
  const note=text=>el('vmManagerMessage').textContent=text;
  const visible=()=>inventory.filter(v=>(v.host+' '+v.label).toLowerCase().includes(el('vmSearch').value.toLowerCase()));
  function deploymentStatus(vm){
    const job=vm.last_deployment;if(!job)return 'DoseWatch status unknown';
    if(job.operation==='verify')return job.status==='complete'?'Verified '+(job.verify_expect||'state'):'Verification '+job.status;
    return (job.operation==='install'?(job.resume_settings?.installation_mode==='upgrade'?'Upgrade ':'Install '):'Uninstall ')+job.status;
  }
  function updateSelection(){el('vmSelectionCount').textContent=selected.size+' selected';el('selectAllVms').checked=visible().length>0&&visible().every(v=>selected.has(v.host));}
  function render(){
    const list=visible();
    el('vmInventory').innerHTML=list.map(v=>`<tr><td><input type="checkbox" data-vm="${esc(v.host)}" aria-label="Select ${esc(v.host)}" ${selected.has(v.host)?'checked':''}></td><td>${esc(v.host)}<small>${esc(v.label)}</small></td><td>${esc(v.latest?.resume_settings?.installation_mode==='upgrade'?'upgrade':v.latest?.operation||'No actions yet')}<small>${v.latest?esc(new Date(v.latest.created_at).toLocaleString()):''}</small></td><td><span class="status-tag ${esc(v.latest?.status||'')}">${esc(v.latest?.status||'Unknown')}${v.latest&&['running','queued'].includes(v.latest.status)?' · '+Number(v.latest.progress)+'%':''}</span><small>${esc(deploymentStatus(v))}</small></td><td><button class="link-button" data-history="${esc(v.host)}">${Number(v.operation_count)} actions ↗</button></td><td><button class="link-button vm-access" data-host="${esc(v.host)}">RDP / Web / DB ↗</button></td></tr>`).join('');
    el('vmInventory').querySelectorAll('[data-vm]').forEach(box=>box.onchange=()=>{box.checked?selected.add(box.dataset.vm):selected.delete(box.dataset.vm);updateSelection();});
    el('vmInventory').querySelectorAll('[data-history]').forEach(button=>button.onclick=()=>showHistory(button.dataset.history));
    updateSelection();
  }
  async function refresh(){
    if(inflight)return;clearTimeout(timer);inflight=true;
    try{const data=await api('/api/vms');inventory=data.vms;render();if(!inventory.length)note('Add a VM, or run an action to register its IP automatically.');}
    catch(e){note(e.message);}finally{inflight=false;if(currentStep===3)timer=setTimeout(refresh,4000);}
  }
  async function showHistory(host){
    el('vmHistoryDetail').hidden=false;el('vmHistoryTitle').textContent='History · '+host;el('vmHistoryRows').textContent='Loading…';
    try{
      const data=await api('/api/vms/history?host='+encodeURIComponent(host));
      el('vmHistoryRows').innerHTML=data.jobs.map(job=>`<article class="history-status"><b>${esc(job.resume_settings?.installation_mode==='upgrade'?'upgrade':job.operation)} · ${esc(job.status)}</b><br>${esc(new Date(job.created_at).toLocaleString())}${job.finished_at?' → '+esc(new Date(job.finished_at).toLocaleString()):''}<br>${esc(job.role||'single')} · ${esc(job.id)}${job.installer_metadata?.version?'<br>DW '+esc(job.installer_metadata.version):''}${job.artifacts?.extraction_dir?'<br>Unzip: '+esc(job.artifacts.extraction_dir):''}${job.artifacts?.secrets_file?'<br>Secrets: '+esc(job.artifacts.secrets_file):''}${job.status==='interrupted'?'<br>Server restarted before completion was recorded. Inspect the VM before retrying.':''}</article>`).join('')||'No operations yet.';
    }catch(e){el('vmHistoryRows').textContent=e.message;}
  }
  el('addVmForm').onsubmit=async event=>{
    event.preventDefault();try{await api('/api/vms',{host:el('savedVmHost').value.trim(),label:el('savedVmLabel').value.trim()});el('savedVmHost').value='';el('savedVmLabel').value='';note('VM saved.');await refresh();document.dispatchEvent(new window.Event('dw-vms-changed'));}catch(e){note(e.message);}
  };
  function useSelected(operation){
    if(!selected.size)return note('Select at least one VM first.');
    if(selected.size>30)return note('Select at most 30 VMs per operation.');
    if([...selected].some(host=>{const vm=inventory.find(v=>v.host===host);return ['queued','running'].includes(vm?.latest?.status);}))return note('An operation is already running on a selected VM. Wait for it to finish.');
    rows().forEach(row=>row.remove());
    for(const host of selected){addServer('single');rows().at(-1).querySelector('[data-key="host"]').value=host;}
    document.querySelector('[name="topology"][value="independent"]').checked=true;changeTopology();
    openWorkspaceView(operation);note('Selected VMs copied to the operation. Review credentials and settings before starting.');
  }
  el('installSelectedVms').onclick=()=>useSelected('install');
  el('uninstallSelectedVms').onclick=()=>useSelected('uninstall');
  el('toolsSelectedVms').onclick=()=>{if(!selected.size||selected.size>30)return note('Select 1–30 VMs first.');el('quickVmHosts').value=[...selected].join('\n');el('openVmTools').click();};
  el('selectAllVms').onchange=()=>{for(const vm of visible())el('selectAllVms').checked?selected.add(vm.host):selected.delete(vm.host);render();};
  el('vmSearch').oninput=render;el('refreshVms').onclick=refresh;
  el('mainVms').onclick=()=>{navigate(3);refresh();el('vmManager').scrollIntoView({behavior:'smooth',block:'start'});};
  el('mainStatus').addEventListener('click',refresh);
  if(currentStep===3)refresh();
})();

// Sidebar history is independent of the selected deployment batch.
(() => {
  const el=id=>document.getElementById(id);
  let requestId=0;
  async function loadOperationHistory(){
    const generation=++requestId;
    el('historyLoadStatus').textContent='Loading saved operations…';
    try{
      const params=new URLSearchParams({host:el('historyVmFilter').value,operation:el('historyActionFilter').value});
      const result=await api('/api/history?'+params.toString());
      if(generation!==requestId)return;
      const body=el('operationHistoryRows');body.textContent='';
      for(const job of result.jobs){
        const row=document.createElement('tr');
        for(const value of [job.host,job.operation,job.status,new Date(job.created_at).toLocaleString(),job.finished_at?new Date(job.finished_at).toLocaleString():'—']){
          const cell=document.createElement('td');cell.textContent=value;row.append(cell);
        }
        body.append(row);
      }
      el('historyLoadStatus').textContent=result.jobs.length?result.jobs.length+' saved operations (up to 200 newest matches).':'No operations match these filters yet.';
    }catch(e){if(generation===requestId)el('historyLoadStatus').textContent=e.message;}
  }
  el('navHistory').onclick=async()=>{
    navigate(3);el('operationHistory').hidden=false;
    el('navHistory').classList.add('selected');el('navDeploy').classList.remove('selected');
    el('operationHistory').scrollIntoView({behavior:'smooth',block:'start'});
    try{
      const data=await api('/api/vms'), current=el('historyVmFilter').value;
      el('historyVmFilter').textContent='';
      const all=document.createElement('option');all.value='';all.textContent='All VMs';el('historyVmFilter').append(all);
      for(const vm of data.vms){const option=document.createElement('option');option.value=vm.host;option.textContent=vm.host+(vm.label?' · '+vm.label:'');el('historyVmFilter').append(option);}
      if(data.vms.some(vm=>vm.host===current))el('historyVmFilter').value=current;
    }catch(e){el('historyLoadStatus').textContent=e.message;}
    await loadOperationHistory();
  };
  for(const id of ['navDeploy','navVmTools','mainInstall','mainUninstall','mainStatus','mainVms','openVmTools'])el(id).addEventListener('click',()=>{el('operationHistory').hidden=true;el('navHistory').classList.remove('selected');});
  el('refreshHistory').onclick=el('historyVmFilter').onchange=el('historyActionFilter').onchange=loadOperationHistory;
})();
