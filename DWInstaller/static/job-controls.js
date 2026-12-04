/* Operation controls share the real server state; sessionStorage is only a pointer. */
(() => {
  const activeStates = ['queued','running','cancelling','termination_failed'];
  const isActive = batch => (batch?.jobs || []).some(job => activeStates.includes(job.status));
  const labels = {connect:'Connection',tools:'VM preparation',download:'Download',extract:'Extraction',configure:'Response-file configuration',vendor:'Vendor installation',database:'Database configuration',secrets:'Password details',cleanup:'Cleanup'};
  const steps = Object.keys(labels);
  let busy = false, resumeJob = null, resumeBatch = null;
  const toolbar = document.getElementById('operationControls');
  const refresh = document.getElementById('refreshCurrentOperation');
  const terminate = document.getElementById('terminateCurrentOperation');
  const status = document.getElementById('operationControlStatus');
  const dialog = document.getElementById('resumeOperationDialog');
  const info = text => { status.textContent = text; };
  const credentials = () => value('password') ? {username:value('username'),password:value('password')} : {};
  function adopt(batch) {
    clearTimeout(timer);
    const ended = renderBatch(batch);
    activeBatch = isActive(batch) ? batch.id : null;
    sessionStorage.setItem('dw-batch-id',batch.id);
    lockSubmission();
    if(!activeBatch && /active operation|Wait for|queued or running/i.test(document.getElementById('message').textContent))message('');
    if (activeBatch && !polling) timer = setTimeout(pollBatch,1500);
    return ended;
  }
  async function reconcile() {
    if (!activeBatch) return;
    try { adopt(await api('/api/batches/'+encodeURIComponent(activeBatch))); }
    catch(error) {
      if (/not found/i.test(error.message)) {
        activeBatch=null;sessionStorage.removeItem('dw-batch-id');clearTimeout(timer);lockSubmission();
      } else throw error;
    }
  }
  const baseStart = startBatch;
  startBatch = async function(which) {
    try { await reconcile(); }
    catch(error) { message('Cannot confirm the current operation: '+error.message);return; }
    if (activeBatch) { navigate(3);info('The server confirms an active operation. Follow it here or choose Terminate.');return; }
    return baseStart(which);
  };
  const baseRender = renderBatch;
  renderBatch = function(batch) {
    const terminal = baseRender(batch);
    terminate.disabled = busy || !(batch.jobs || []).some(j => (activeStates.includes(j.status)||j.status==='interrupted') && (j.controlled||j.legacy_owner||j.status==='queued'));
    toolbar.hidden=false;
    const cards=[...document.querySelectorAll('#jobCards .job-card')];
    for (const [i,job] of (batch.jobs||[]).entries()) {
      const card=cards[i];if(!card)continue;
      card.querySelector('.job-control-details')?.remove();
      const details=document.createElement('div');details.className='job-control-details';      if(job.artifacts?.recovery_directory && job.status!=='complete'){const text=document.createElement('p');text.className='helper';text.textContent='Preserved-data recovery folder: '+job.artifacts.recovery_directory;details.append(text);}
      if(job.resume_step){const text=document.createElement('p');text.className='helper';text.textContent='Resumed from '+(labels[job.resume_step]||job.resume_step);details.append(text);}
      if(job.live_state){
        const text=document.createElement('p');text.className='helper';
        const services=(job.live_state.services||[]).map(s=>s.Name+': '+s.State).join(' · ');
        text.textContent='VM observed '+(job.refreshed_at?new Date(job.refreshed_at).toLocaleTimeString():'now')+' · '+(services||'No matching DW services')+' · Listening ports: '+((job.live_state.listeners||[]).join(', ')||'none');details.append(text);
      }
      if(job.refresh_error){const text=document.createElement('p');text.className='job-error';text.textContent='Live VM check unavailable: '+job.refresh_error;details.append(text);}
      if(job.status==='cancelled'){const text=document.createElement('p');text.className='helper';text.textContent='Terminated. Completed VM changes were not rolled back. Refresh before resuming.';details.append(text);}
      if(job.operation==='install'){
        const stepItems=[...card.querySelectorAll('.job-steps li')];
        for(const [n,step] of (job.steps||[]).entries()){
          const li=stepItems[n];if(!li||!steps.includes(step.id))continue;
          li.querySelector('.resume-step-button')?.remove();
          const next=step.status==='complete' ? steps[steps.indexOf(step.id)+1] : step.id;
          if(!next)continue;
          const button=document.createElement('button');button.type='button';button.className='button secondary small resume-step-button';
          button.textContent=step.status==='complete'?'Resume after this step':'Resume from here';
          button.disabled=isActive(batch)||busy;button.onclick=()=>openResume(job,batch,next);li.append(button);
        }
      }
      card.append(details);
    }
    return terminal;
  };
  refresh.onclick=async()=>{
    if(busy)return;busy=true;refresh.disabled=true;info('Refreshing server operations and live VM state…');
    try{
      const current=await api('/api/operations?active_only=true');
      let id=activeBatch||lastBatch?.id||sessionStorage.getItem('dw-batch-id');
      if(current.jobs?.length && !current.jobs.some(j=>j.batch_id===id))id=current.jobs[0].batch_id;
      if(!current.jobs?.length){
        const history=await api('/api/operations');
        const hosts=new Set(targets().map(t=>t.host.toLowerCase()));
        const jobs=(history.jobs||[]).filter(j=>['install','uninstall','tools','command','dictionary'].includes(j.operation)&&(!hosts.size||hosts.has(j.host.toLowerCase()))).sort((a,b)=>String(b.created_at).localeCompare(String(a.created_at)));
        id=jobs[0]?.batch_id||id;
      }
      if(!id){activeBatch=null;lockSubmission();info('No saved operation found. You can start a new operation.');return;}
      const batch=await api('/api/batches/'+encodeURIComponent(id));adopt(batch);
      const live=await api('/api/batches/'+encodeURIComponent(id)+'/refresh',credentials());adopt(live);
      info(live.jobs.some(j=>j.refresh_error)?'Server state refreshed. Some VM checks need a valid saved Windows login.':'Refreshed from the server and VM.');
    }catch(error){info('Refresh failed: '+error.message);}
    finally{busy=false;refresh.disabled=false;if(lastBatch)renderBatch(lastBatch);}
  };
  terminate.onclick=async()=>{
    if(busy||!lastBatch)return;
    if(!window.confirm('Terminate the tracked operation on '+lastBatch.jobs.filter(j=>activeStates.includes(j.status)||j.status==='interrupted').map(j=>j.host).join(', ')+'? Completed VM changes will remain. Refresh VM state before resuming.'))return;
    busy=true;terminate.disabled=true;info('Terminating tracked operation processes…');
    try{
      const jobs=lastBatch.jobs.filter(j=>(activeStates.includes(j.status)||j.status==='interrupted')&&(j.controlled||j.legacy_owner||j.status==='queued'));
      const results=await Promise.allSettled(jobs.map(j=>api('/api/jobs/'+encodeURIComponent(j.id)+'/terminate',credentials())));
      const errors=results.filter(r=>r.status==='rejected');
      adopt(await api('/api/batches/'+encodeURIComponent(lastBatch.id)));
      info(errors.length?'Termination could not be confirmed for every VM: '+errors.map(e=>e.reason.message).join('; '):isActive(lastBatch)?'Some operations are still active or untracked. Refresh their state before retrying termination.':'Operation terminated. Refresh current state before resuming.');
    }catch(error){info(error.message);}
    finally{busy=false;if(lastBatch)renderBatch(lastBatch);}
  };
  function openResume(job,batch,step){
    resumeJob=job;resumeBatch=batch;
    document.getElementById('resumeOperationTarget').textContent=batch.jobs.map(j=>j.host+' ('+(roles[j.role]||j.role)+')').join(', ');
    document.getElementById('resumeOperationStep').value=step;
    document.getElementById('resumeOperationUser').value=job.windows_username||value('username');
    document.getElementById('resumeOperationPassword').value='';
    document.getElementById('resumeOperationUrl').value=job.resume_settings?.zip_url||'';
    document.getElementById('resumeOperationSecrets').value=job.artifacts?.secrets_file||job.resume_settings?.secrets_path||value('secretsPath');
    document.getElementById('resumeOperationError').textContent='';
    const saved=job.resume_settings||{};document.getElementById('resumeOperationSettings').textContent='Install root: '+(saved.install_root||'review in Configure')+' · Staging: '+(saved.staging_dir||'review in Configure')+' · Database grant: '+(saved.apply_root_grant?'on':'off')+' · Remove staging after completion: '+(saved.cleanup_staging?'on':'off');
    dialog.showModal();
  }
  document.getElementById('cancelResumeOperation').onclick=()=>{document.getElementById('resumeOperationPassword').value='';dialog.close();};
  document.getElementById('submitResumeOperation').onclick=async()=>{
    const button=document.getElementById('submitResumeOperation');button.disabled=true;
    try{
      const username=value('resumeOperationUser'),password=document.getElementById('resumeOperationPassword').value;
      const settings={...resumeJob.resume_settings,zip_url:value('resumeOperationUrl'),secrets_path:value('resumeOperationSecrets'),force_download:false};
      // Fresh confidential settings stay in the request, never in the checkpoint/history.
      for(const [key,id] of Object.entries({license_key:'license',current_root_password:'currentRoot',new_root_password:'newRoot',serphy_password:'serphy',admin_password:'adminPassword',varfile_overrides:'varOverrides'})){
        if(document.getElementById(id)?.value)settings[key]=document.getElementById(id).value;
      }
      const batch=await api('/api/jobs/'+encodeURIComponent(resumeJob.id)+'/resume',{step:value('resumeOperationStep'),username,password,settings,
        targets:resumeBatch.jobs.map(j=>({host:j.host,role:j.role,system_id:j.resume_settings?.system_id||'',username:j.id===resumeJob.id?username:(j.windows_username||''),password:j.id===resumeJob.id?password:''}))});
      document.getElementById('resumeOperationPassword').value='';dialog.close();clearTimeout(timer);
      activeBatch=batch.id;sessionStorage.setItem('dw-batch-id',batch.id);navigate(3);lockSubmission();await pollBatch();
    }catch(error){document.getElementById('resumeOperationError').textContent=error.message;}
    finally{button.disabled=false;}
  };
  if(lastBatch)renderBatch(lastBatch);
})();
