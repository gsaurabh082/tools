'use strict';
// Independent side-panel action: no DoseWatch wizard state or credentials are reused.
(() => {
  const byId = id => document.getElementById(id);
  const escape = text => String(text ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let batchId = sessionStorage.getItem('dw-quick-tools-batch'), timer = null, polling = false, starting = false, knownVms = [], batchOperation='tools';
  if(document.createElement){
    const field=document.createElement('div');field.className='field';
    field.innerHTML='<label for="quickAction">VM action</label><select id="quickAction"><option value="tools">Install utilities</option><option value="command">Run command</option></select>';
    byId('quickToolsForm').prepend(field);byId('quickInstallTools').before(byId('commandFields'));
    const helper=document.createElement('p');helper.className='helper';helper.textContent='Uses WinGet when available, or official standalone installers with verified SHA256 checksums. Administrator access and vendor-download connectivity are required.';byId('quickToolsForm').append(helper);
    for(const note of byId('quickToolsForm').querySelectorAll('p.helper'))if(note!==helper&&note.textContent.includes('WinGet'))note.hidden=true;
    byId('quickAction').onchange=updateMode;
    byId('chooseTools').hidden=true;byId('chooseCommand').hidden=true;
  }
  const mode=()=>byId('quickAction')?.value==='command'?'command':'tools';
  function updateMode(){
    if(!document.createElement)return;
    const command=mode()==='command';byId('commandFields').hidden=!command;
    byId('quickToolsForm').querySelector('.quick-packages').hidden=command;
    byId('quickInstallTools').textContent=command?'Run command on selected VMs':'↓ Install on VM';
  }
  function lock() { for(const control of byId('quickToolsForm').querySelectorAll('input,textarea,select,button')) control.disabled = starting || !!batchId; }
  function status(text,error=false) { byId('quickToolsStatus').textContent=text; byId('quickToolsStatus').classList.toggle('error',error); }
  async function request(url,body) {
    const response=await fetch(url,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});
    let result; try{result=await response.json();}catch{throw Error('The tool server returned an unexpected response.');}
    if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Could not start tool installation.');
    return result;
  }
  function focusPanel() {
    updateMode();
    document.body.classList.add('vm-tools-view');
    byId('navVmTools').classList.add('selected');byId('navDeploy').classList.remove('selected');
    byId('openVmTools').classList.add('active');
    byId('navVmTools').setAttribute('aria-current','page');
    const loaded = loadKnownVms();
    byId('vmToolsPanel').scrollIntoView({behavior:'smooth',block:'start'});
    byId('vmToolsPanel').classList.add('flash');setTimeout(()=>byId('vmToolsPanel').classList.remove('flash'),1800);
    if(!byId('quickVmHosts').disabled) byId('quickVmHosts').focus({preventScroll:true});
    return loaded;
  }
  byId('openVmTools').onclick=byId('navVmTools').onclick=focusPanel;
  for(const id of ['navDeploy','navHistory','mainInstall','mainUninstall','mainStatus','mainVms']) {
    byId(id).addEventListener('click',()=>{
      document.body.classList.remove('vm-tools-view');byId('navVmTools').classList.remove('selected');
      byId('navDeploy').classList.add('selected');byId('openVmTools').classList.remove('active');
      byId('navVmTools').removeAttribute('aria-current');
    });
  }
  function useKnownHosts(hosts) {
    if(starting||batchId)return;
    if(!hosts.length)return status('No saved VMs yet. Enter an IP address below.',true);
    if(hosts.length>30)return status('Select at most 30 VMs per installation.',true);
    byId('quickVmHosts').value=hosts.join('\n');
    status(hosts.length+' VM IPs filled. Check the targets, choose tools, then click Install.');
  }
  async function loadKnownVms() {
    try {
      const data=await request('/api/vms');knownVms=data.vms||[];
      byId('quickKnownVms').innerHTML=knownVms.map(vm=>`<option value="${escape(vm.host)}">${escape(vm.host)}${vm.label?' · '+escape(vm.label):''}</option>`).join('');
      byId('quickKnownCount').textContent=knownVms.length+' saved VM IPs';
      if(!byId('quickVmHosts').value.trim() && !starting && !batchId && knownVms.length<=30)useKnownHosts(knownVms.map(vm=>vm.host));
    }catch(e){byId('quickKnownCount').textContent='Could not load saved IPs: '+e.message;}
  }
  byId('quickUseSelected').onclick=()=>useKnownHosts([...byId('quickKnownVms').selectedOptions].map(option=>option.value));
  byId('quickUseAll').onclick=()=>useKnownHosts(knownVms.map(vm=>vm.host));
  byId('quickRefreshVms').onclick=loadKnownVms;
  async function poll() {
    if(!batchId || polling)return;
    polling=true;
    try {
      const result=await request('/api/batches/'+encodeURIComponent(batchId));
      batchOperation=result.operation||batchOperation;
      const jobs=result.jobs || [], terminal=jobs.length && jobs.every(j=>!['queued','running'].includes(j.status));
      const open=new Set([...byId('quickToolJobs').querySelectorAll('details[open]')].map(el=>el.dataset.job));
      byId('quickToolJobs').innerHTML=jobs.map(job=>`<article class="quick-job"><div class="job-head"><b>${escape(job.host)}</b><span class="status-tag ${escape(job.status)}">${escape(job.status)}</span></div><progress max="100" value="${Number(job.progress)||0}">${Number(job.progress)||0}%</progress><ol class="job-steps">${(job.steps||[]).map((step,i)=>`<li class="${escape(step.status)}"><span class="step-dot">${step.status==='complete'?'✓':step.status==='failed'?'!':i+1}</span>${escape(step.label)}</li>`).join('')}</ol><details data-job="${escape(job.id)}" ${open.has(job.id)||job.status==='failed'?'open':''}><summary>View installation output</summary><pre class="logs">${escape((job.logs||[]).join('\n')||'Waiting to start…')}</pre></details></article>`).join('');
      const done=jobs.filter(j=>j.status==='complete').length, failed=jobs.filter(j=>['failed','blocked'].includes(j.status)).length;
      status(terminal ? `${done} of ${jobs.length} VMs completed${failed ? '; '+failed+' failed. Review the output below.' : batchOperation==='command'?'. Command finished. Review its output.':'. Selected tools are ready.'}` : `${batchOperation==='command'?'Running command':'Installing tools'} · ${done} of ${jobs.length} VMs completed.`,terminal && failed>0);
      if(terminal){batchId=null;sessionStorage.removeItem('dw-quick-tools-batch');lock();}
    } catch(e) {
      status(e.message+' Retrying status…',true);
      if(/not found|restarted/i.test(e.message)){batchId=null;sessionStorage.removeItem('dw-quick-tools-batch');lock();}
    } finally {polling=false;if(batchId)timer=setTimeout(poll,1500);}
  }
  byId('quickToolsForm').onsubmit=async event=>{
    event.preventDefault();if(starting||batchId)return;
    const packages=[['chrome','quickChrome'],['heidisql','quickHeidi'],['notepadpp','quickNotepad'],['winrar','quickWinrar']].filter(([,id])=>byId(id).checked).map(([name])=>name);
    const hosts=byId('quickVmHosts').value.split(/[\s,;]+/).map(h=>h.trim()).filter(Boolean);
    if(mode()==='tools'&&!packages.length)return status('Select Chrome, HeidiSQL, Notepad++, or WinRAR to install.',true);
    if(mode()==='command'&&!byId('vmCommand').value.trim())return status('Enter a command to run.',true);
    if(!hosts.length||hosts.length>30||hosts.some(h=>!/^[A-Za-z0-9][A-Za-z0-9.-]*$/.test(h)))return status('Enter 1–30 valid VM IP addresses or hostnames.',true);
    if(new Set(hosts.map(h=>h.toLowerCase().replace(/\.$/,''))).size!==hosts.length)return status('Enter each VM only once.',true);
    const username=byId('quickVmUsername').value.trim(), password=byId('quickVmPassword').value;
    const body={topology:'independent',operation:'tools',targets:hosts.map(host=>({host,username,password})),parallelism:Number(byId('quickToolsParallel').value),tools:{packages,timeout_seconds:(byId('quickToolsTimeout').value.trim()?Number(byId('quickToolsTimeout').value):null)}};
    if(mode()==='command'){
      body.operation='command';delete body.tools;
      body.command={command:byId('vmCommand').value,shell:byId('commandShell').value,working_directory:byId('commandFolder').value.trim(),timeout_seconds:(byId('commandTimeout').value.trim()?Number(byId('commandTimeout').value):null),redact_values:byId('commandRedactions').value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean)};
    }
    batchOperation=body.operation;
    starting=true;lock();status('Connecting to your VM and preparing tool installation…');
    try {
      const result=await request('/api/batches',body);
      batchId=result.id;sessionStorage.setItem('dw-quick-tools-batch',batchId);
      byId('quickVmPassword').value='';byId('quickToolJobs').textContent='';
      body.targets.forEach(target=>target.password='');
      if(body.operation==='command'){byId('vmCommand').value='';byId('commandRedactions').value='';body.command.command='';body.command.redact_values=[];}
      await poll();
    }catch(e){status(e.message,true);}finally{starting=false;lock();}
  };
  updateMode();lock();loadKnownVms();if(batchId)poll();
})();
