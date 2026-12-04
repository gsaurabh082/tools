'use strict';
(() => {
  const el=id=>document.getElementById(id), text=id=>el(id).value.trim(), esc=escapeHtml;
  const panel=document.createElement('section');panel.id='manualWorkspace';panel.className='card manual-workspace';panel.hidden=true;
  panel.innerHTML=`<div class="section-heading"><div><p class="eyebrow">DW 3.4.3 · MANUAL REVISION 7</p><h2 id="manualTitle">Before installation</h2><p id="manualIntro"></p></div></div>
  <div class="manual-targets"><div class="grid two"><div class="field"><label for="manualSavedVms">Saved VMs</label><select id="manualSavedVms" multiple size="4"></select><div class="quick-ip-actions"><button id="manualAddSaved" type="button" class="button secondary small">Add selected</button><button id="manualCopyTargets" type="button" class="link-button">Use deployment targets</button><button id="manualRefreshVms" type="button" class="link-button">Refresh</button></div></div>
  <div><div class="field"><label for="manualNewHost">Add VM IP / hostname</label><div class="manual-inline"><input id="manualNewHost" placeholder="10.20.30.40"><button id="manualAddHost" type="button" class="button secondary small">Add</button></div></div><p class="helper">Select the actual role of each server. Distributed audit and reboot need the complete deployment. Independent VMs use Standalone.</p></div></div>
  <div id="manualTargets" class="manual-target-list"></div><div class="grid two"><div class="field"><label for="manualUser">Windows username</label><input id="manualUser" list="savedUsers" value=".\\Administrator" autocomplete="off"></div><div class="field"><label for="manualPassword">Windows password</label><input id="manualPassword" type="password" autocomplete="new-password" placeholder="Blank uses a matching saved login"></div></div></div>
  <details class="manual-settings"><summary>Version, storage and network settings</summary><div class="grid two"><div class="field"><label for="manualVersion">Verified manual / product version</label><select id="manualVersion"><option value="3.4.3">DW 3.4.3 · DOC2954578 · Rev. 7</option></select><small>Use these workflows only for a verified matching installation.</small></div><div class="field"><label for="manualProfile">Deployment profile</label><select id="manualProfile"><option value="lab">Lab · custom storage</option><option value="site">Site · dedicated storage volumes</option></select></div>
  <div class="field"><label for="manualRoot">DoseWatch root</label><input id="manualRoot" value="C:\\SerphyDose"></div><div class="field"><label for="manualStage">Staging / diagnostics directory</label><input id="manualStage" value="C:\\DWInstall"></div><div class="field"><label for="manualData">Database directory</label><input id="manualData" value="C:\\DoseWatch_Database"></div><div class="field"><label for="manualJms">JMS directory</label><input id="manualJms" value="C:\\jmsLocalRepository"></div><div class="field"><label for="manualBackup">Database backup directory</label><input id="manualBackup" placeholder="G:\\DW_Backup"></div><div class="field"><label for="manualIni">MariaDB my.ini</label><input id="manualIni" value="C:\\DoseWatch_Database\\my.ini"></div>
  <div class="field"><label for="manualDwPort">DoseWatch web port</label><input id="manualDwPort" type="number" min="1" max="65535" value="8080"></div><div class="field"><label for="manualDlPort">DataLink web port</label><input id="manualDlPort" type="number" min="1" max="65535" value="9080"></div><div class="field"><label for="manualDbPort">MariaDB port</label><input id="manualDbPort" type="number" min="1" max="65535" value="3306"></div></div><label class="check-label"><input id="manualNoise" type="checkbox"> Size for Noise Study Score</label><label class="check-label"><input id="manualHttps" type="checkbox"> Verify web pages using HTTPS and the configured ports</label></details>
  <div data-manual-phase="before"><article class="manual-task"><div><h3>1. Check VM readiness</h3><p>Role-based specifications, storage, .NET, time synchronization and local port conflicts.</p></div><button data-manual-action="readiness" class="button primary" type="button">Run readiness checks</button></article>
  <details class="manual-task"><summary>2. Run vendor Checks Engine</summary><p class="helper">Runs the vendor entry point elevated in an active RDP session under the same account. Complete any visible prompts, then review the imported HTML/XML results (§5.7). Supply one extracted package folder, or an HTTPS ZIP and its expected MD5.</p><div class="grid two"><div class="field"><label for="manualEngineDir">Existing extracted folder on VM (optional)</label><input id="manualEngineDir" placeholder="Auto-locate inside staging"></div><div class="field"><label for="manualEngineUrl">Checks Engine ZIP URL (optional)</label><input id="manualEngineUrl" type="url"></div><div class="field"><label for="manualEngineMd5">Expected ZIP MD5</label><input id="manualEngineMd5" maxlength="32"></div></div><button data-manual-action="checksengine" class="button secondary" type="button">Run Checks Engine</button></details></div>
  <div data-manual-phase="after" hidden><article class="manual-task"><div><h3>1. Verify services and server roles</h3><p>Check application pages, master/slave flags, JMS identities and network dependencies. Preview configuration corrections before applying.</p></div><div class="manual-inline"><button data-manual-action="audit" class="button primary" type="button">Run audit / preview</button><button data-manual-apply="audit" class="button secondary" type="button" disabled>Apply reviewed corrections</button></div></article>
  <article class="manual-task"><div><h3>2. Preserve diagnostic logs</h3><p>Capture bounded, redacted installer and application log snapshots. Export the report before restarting this tool.</p></div><button data-manual-action="diagnostics" class="button secondary" type="button">Collect diagnostics</button></article>
  <details class="manual-task"><summary>3. Check database connection capacity</summary><p class="helper">Select only the database VM or standalone VMs. Enter the full deployment counts. Applying saves a backup and updates my.ini; it requires a later database restart (§7.17).</p><div class="grid two"><div class="field"><label for="manualCoreCount">Core / UI server count</label><input id="manualCoreCount" type="number" min="1" max="30" value="1"></div><div class="field"><label for="manualLinkCount">DataLink server count</label><input id="manualLinkCount" type="number" min="1" max="30" value="1"></div><div class="field"><label for="manualMaxConnections">Desired max_connections (optional)</label><input id="manualMaxConnections" type="number" min="32" max="10000" placeholder="Suggest from topology"></div><div class="field"><label for="manualMysql">mysql.exe path (optional)</label><input id="manualMysql" placeholder="Find inside DoseWatch root"></div><div class="field"><label for="manualDbUser">Database username</label><input id="manualDbUser" value="root" autocomplete="off"></div><div class="field"><label for="manualDbPassword">Database password</label><input id="manualDbPassword" type="password" autocomplete="new-password" placeholder="Blank uses configured root password"></div></div><label class="check-label"><input id="manualUseDbSaved" type="checkbox" checked> Use configured root password when blank</label><div class="manual-inline"><button data-manual-action="dbconfig" class="button secondary" type="button">Preview database settings</button><button data-manual-apply="dbconfig" class="button secondary" type="button" disabled>Apply reviewed setting</button></div></details>
  <details class="manual-task"><summary>4. Enable Manual Entry</summary><p class="helper">Select a standalone or Core VM. Starts the installed GE Manual Entry service; optional delayed automatic startup (§6.13).</p><div class="field"><label for="manualEntryPort">Manual Entry port</label><input id="manualEntryPort" type="number" min="1" max="65535" value="6080"></div><label class="check-label"><input id="manualEntryDelayed" type="checkbox" checked> Start automatically with a delay after boot</label><button data-manual-action="manualentry" class="button secondary" type="button">Start Manual Entry</button></details>
  <details class="manual-task"><summary>5. Reboot and wait for readiness</summary><p class="helper">Restarts all selected VMs. For a distributed system the database is first; Core/DataLink restarts begin only after its new boot, database service and listener are verified (§7.2). Active sessions disconnect.</p><button data-manual-action="reboot" class="button secondary" type="button">Reboot selected deployment</button></details>
  <div class="field"><label for="manualConfirmation">Confirmation for changes</label><input id="manualConfirmation" autocomplete="off" placeholder="APPLY · START · REBOOT"><small>Type APPLY for a reviewed configuration change, START for Manual Entry, or REBOOT for VM restarts.</small></div></div>
  <details class="manual-task" open><summary id="manualChecklistTitle">Site checklist</summary><div class="field"><label for="manualChecklistHost">Checklist VM</label><select id="manualChecklistHost"><option value="">Select a target VM</option></select></div><div id="manualChecklist"></div><p class="helper">Saved per VM and version. Site-specific and clinical configuration is completed in DoseWatch/DataLink and recorded here.</p></details>
  <p id="manualStatus" class="note" role="status" aria-live="polite">Choose targets and an action.</p><div id="manualResults" aria-live="polite"></div>`;
  document.querySelector('.work-layout').before(panel);
  for(const [id,label,anchor] of [['mainBefore','Before installation','mainInstall'],['mainAfter','After installation','mainStatus']]){
    const b=document.createElement('button');b.id=id;b.type='button';b.textContent=label;el(anchor).before(b);
  }
  // Secondary actions remain available in the sidebar; keep the deployment tabs short.
  el('mainVmAccess').hidden=true;el('openVmTools').hidden=true;
  el('mainVms').className='nav-item';el('navGuide').before(el('mainVms'));
  const toolGroup=el('installChrome').closest('.check-row,.grid');
  if(toolGroup&&toolGroup.contains(el('installHeidiSQL'))){toolGroup.hidden=true;if(toolGroup.previousElementSibling?.textContent==='Optional tools')toolGroup.previousElementSibling.hidden=true;if(toolGroup.nextElementSibling?.textContent.includes('Requires WinGet'))toolGroup.nextElementSibling.hidden=true;}
  const advancedSummary=toolGroup?.closest('details')?.querySelector('summary span');if(advancedSummary)advancedSummary.textContent='Database and response file';
  for(const id of ['installChrome','installHeidiSQL','installNotepadPP'])el(id).checked=false;
  for(const action of ['readiness','checksengine','diagnostics','audit','manualentry','dbconfig','reboot']){const option=document.createElement('option');option.value=action;option.textContent=({readiness:'VM readiness',checksengine:'Checks Engine',diagnostics:'Diagnostic capture',audit:'Configuration audit',manualentry:'Manual Entry setup',dbconfig:'Database capacity',reboot:'Reboot and readiness'})[action];el('historyActionFilter').append(option);}
  let phase='before',selected=[],batchId=null,pollTimer=null,busy=false,plans={audit:{},dbconfig:{}};
  const status=message=>el('manualStatus').textContent=message;
  function open(which){
    phase=which;panel.hidden=false;document.body.classList.remove('vm-tools-view');document.body.classList.add('manual-view');
    el('manualTitle').textContent=which==='before'?'Before installation':'After installation';
    el('manualIntro').textContent=which==='before'?'Prepare each server and review prerequisites before deploying.':'Verify the deployment, review configuration and complete site setup.';
    document.querySelectorAll('[data-manual-phase]').forEach(node=>node.hidden=node.dataset.manualPhase!==phase);
    document.querySelectorAll('.primary-tabs button').forEach(button=>button.classList.toggle('active',button.id===(which==='before'?'mainBefore':'mainAfter')));
    el('navDeploy').classList.add('selected');el('navVmTools').classList.remove('selected');el('navHistory').classList.remove('selected');
    loadVms();loadChecklist();
  }
  el('mainBefore').onclick=()=>open('before');el('mainAfter').onclick=()=>open('after');
  for(const id of ['mainInstall','mainUninstall','mainStatus','navDeploy','mainVms','navHistory','navVmTools','openVmTools']){
    el(id).addEventListener('click',()=>{document.body.classList.remove('manual-view');panel.hidden=true;});
  }
  function invalidate(){plans={audit:{},dbconfig:{}};updateButtons();}
  function updateButtons(){
    panel.querySelectorAll('[data-manual-action]').forEach(button=>button.disabled=busy);
    panel.querySelectorAll('[data-manual-apply]').forEach(button=>button.disabled=busy||!selected.length||!selected.every(t=>plans[button.dataset.manualApply]?.[t.host]));
  }
  function renderTargets(){
    el('manualTargets').innerHTML=selected.map((target,index)=>`<div class="manual-target"><b>${esc(target.host)}</b><select data-manual-role="${index}" aria-label="Role for ${esc(target.host)}">${Object.entries(roles).map(([key,label])=>`<option value="${key}" ${target.role===key?'selected':''}>${esc(label)}</option>`).join('')}</select><button type="button" class="icon-button" data-manual-remove="${index}" aria-label="Remove ${esc(target.host)}">×</button></div>`).join('')||'<p class="helper">No target VMs selected.</p>';
    panel.querySelectorAll('[data-manual-role]').forEach(input=>input.onchange=()=>{selected[Number(input.dataset.manualRole)].role=input.value;invalidate();});
    panel.querySelectorAll('[data-manual-remove]').forEach(button=>button.onclick=()=>{selected.splice(Number(button.dataset.manualRemove),1);invalidate();renderTargets();});
    const previous=text('manualChecklistHost');el('manualChecklistHost').textContent='';
    for(const t of selected){const option=document.createElement('option');option.value=t.host;option.textContent=t.host;el('manualChecklistHost').append(option);}
    if(selected.some(t=>t.host===previous))el('manualChecklistHost').value=previous;
    loadChecklist();updateButtons();
  }
  function add(host,role='single'){
    host=host.trim();if(!/^[A-Za-z0-9][A-Za-z0-9.-]*$/.test(host))throw Error('Enter a valid VM IP or hostname.');
    if(selected.length>=30)throw Error('Use at most 30 targets.');
    if(!selected.some(t=>t.host.toLowerCase().replace(/\.$/,'')===host.toLowerCase().replace(/\.$/,'')))selected.push({host,role:roles[role]?role:'single'});
    invalidate();renderTargets();
  }
  async function loadVms(){
    try{const data=await api('/api/vms');el('manualSavedVms').textContent='';for(const item of data.vms){const option=document.createElement('option');option.value=item.host;option.textContent=item.host+(item.label?' · '+item.label:'');option.dataset.role=item.last_deployment?.role||'single';el('manualSavedVms').append(option);}}
    catch(e){status(e.message);}
  }
  el('manualRefreshVms').onclick=loadVms;
  el('manualAddSaved').onclick=()=>{try{for(const option of [...el('manualSavedVms').querySelectorAll('option')].filter(o=>o.selected))add(option.value,option.dataset.role);}catch(e){status(e.message);}};
  el('manualAddHost').onclick=()=>{try{add(text('manualNewHost'));el('manualNewHost').value='';}catch(e){status(e.message);}};
  el('manualCopyTargets').onclick=()=>{try{const entries=targets().filter(t=>t.host);if(!entries.length)throw Error('Add deployment targets first, or select saved VMs.');selected=[];for(const t of entries)add(t.host,t.role);el('manualUser').value=value('username');}catch(e){status(e.message);}};
  function options(action,apply=false){
    if(!selected.length)throw Error('Select at least one VM.');
    return {action,targets:selected.map(t=>({...t})),version:text('manualVersion'),username:text('manualUser'),password:el('manualPassword').value,
      profile:text('manualProfile'),noise_score:el('manualNoise').checked,install_root:text('manualRoot'),staging_dir:text('manualStage'),data_dir:text('manualData'),jms_dir:text('manualJms'),backup_dir:text('manualBackup'),
      checks_engine_dir:text('manualEngineDir'),zip_url:text('manualEngineUrl'),package_md5:text('manualEngineMd5'),my_ini:text('manualIni'),mysql_path:text('manualMysql'),db_user:text('manualDbUser'),db_password:el('manualDbPassword').value,use_saved_db_password:el('manualUseDbSaved').checked,
      core_servers:(text('manualCoreCount')?Number(text('manualCoreCount')):null),link_servers:(text('manualLinkCount')?Number(text('manualLinkCount')):null),max_connections:text('manualMaxConnections')?Number(text('manualMaxConnections')):null,
      manual_entry_port:(text('manualEntryPort')?Number(text('manualEntryPort')):null),dw_port:(text('manualDwPort')?Number(text('manualDwPort')):null),dl_port:(text('manualDlPort')?Number(text('manualDlPort')):null),db_port:(text('manualDbPort')?Number(text('manualDbPort')):null),https:el('manualHttps').checked,delayed_start:el('manualEntryDelayed').checked,
      apply,confirmation:text('manualConfirmation'),plan_tokens:apply?{...plans[action]}:{}};
  }
  async function start(action,apply=false){
    if(busy)return;
    try{
      const body=options(action,apply);busy=true;updateButtons();status('Starting '+action+'…');
      const batch=await api('/api/manual/run',body);
      el('manualPassword').value='';el('manualDbPassword').value='';el('manualConfirmation').value='';body.password='';body.db_password='';
      batchId=batch.id;sessionStorage.setItem('dw-manual-batch',batchId);await poll();
    }catch(e){busy=false;status(e.message);updateButtons();}
  }
  panel.querySelectorAll('[data-manual-action]').forEach(button=>button.onclick=()=>start(button.dataset.manualAction));
  panel.querySelectorAll('[data-manual-apply]').forEach(button=>button.onclick=()=>start(button.dataset.manualApply,true));
  function renderBatchReport(batch){
    el('manualResults').innerHTML=batch.jobs.map(job=>{
      const report=job.manual_report||{},checks=report.checks||[],changes=report.changes||[];
      const rows=checks.map(check=>`<tr><td><span class="status-tag ${esc(check.status)}">${esc(check.status)}</span></td><td><b>${esc(check.name)}</b><small>${esc(check.detail)}</small></td></tr>`).join('');
      const preview=changes.length?`<details open><summary>Configuration preview</summary><table class="review-table"><thead><tr><th>Setting</th><th>Current</th><th>Proposed</th></tr></thead><tbody>${changes.map(change=>`<tr><td>${esc(change.setting)}<small>${esc(change.path)}</small></td><td>${esc(change.before)}</td><td>${esc(change.after)}</td></tr>`).join('')}</tbody></table></details>`:'';
      const entry=report.manual_entry_port?`<button type="button" class="button secondary small" data-open-manual-entry="${esc(job.host)}" data-port="${Number(report.manual_entry_port)}">Open Manual Entry ↗</button>`:'';
      return `<article class="manual-job"><div class="job-head"><b>${esc(job.host)} · ${esc(roles[job.role]||job.role)}</b><span class="status-tag ${esc(job.status)}">${esc(job.status)}</span></div><progress max="100" value="${Number(job.progress)||0}"></progress><ol class="job-steps">${(job.steps||[]).map(step=>`<li class="${esc(step.status)}">${esc(step.label)} · ${esc(step.status)}</li>`).join('')}</ol>${report.snapshot_dir?'<p class="helper">Snapshot location: '+esc(report.snapshot_dir)+'</p>':''}${report.backup_file?'<p class="helper">Backup: '+esc(report.backup_file)+'</p>':''}<table class="review-table manual-checks"><tbody>${rows}</tbody></table>${preview}<div data-report-files="${esc(job.id)}"></div>${entry}${job.manual_report?`<a class="button secondary small" href="/api/manual/jobs/${encodeURIComponent(job.id)}/report.zip">Export report ZIP</a>`:''}<details><summary>Operation log</summary><pre class="logs">${esc((job.logs||[]).join('\n'))}</pre></details></article>`;
    }).join('');
    if((batch.validation||[]).length){const box=document.createElement('article');box.className='manual-job';box.innerHTML='<h3>Cross-server validation</h3>'+batch.validation.map(check=>'<p><span class="status-tag '+esc(check.status)+'">'+esc(check.status)+'</span> <b>'+esc(check.name)+'</b> · '+esc(check.detail)+'</p>').join('');el('manualResults').prepend(box);}
    for(const job of batch.jobs){
      const report=job.manual_report||{};
      if(['audit','dbconfig'].includes(job.operation)&&report.plan_token&&!report.applied&&(report.changes||[]).length)plans[job.operation][job.host]=report.plan_token;
      if(report.applied)plans[job.operation]={};
      const target=[...panel.querySelectorAll('[data-report-files]')].find(node=>node.dataset.reportFiles===job.id);
      for(const file of report.files||[]){const detail=document.createElement('details'),summary=document.createElement('summary');summary.textContent=file.name;detail.append(summary);
        if(file.kind==='html'){const frame=document.createElement('iframe');frame.title=file.name;frame.setAttribute('sandbox','');frame.srcdoc=file.content;detail.append(frame);}else{const pre=document.createElement('pre');pre.className='logs';pre.textContent=file.content;detail.append(pre);}target.append(detail);}
    }
    panel.querySelectorAll('[data-open-manual-entry]').forEach(button=>button.onclick=()=>{window.open('http://'+button.dataset.openManualEntry+':'+button.dataset.port+'/manualentry','_blank','noopener,noreferrer');});
  }
  async function poll(){
    clearTimeout(pollTimer);
    try{const batch=await api('/api/batches/'+encodeURIComponent(batchId));renderBatchReport(batch);
      busy=batch.jobs.some(job=>['queued','running'].includes(job.status));
      if((batch.validation||[]).some(check=>check.status==='fail'))plans.audit={};
      status(busy?'Workflow running. Follow each VM below.':batch.jobs.every(job=>job.status==='complete')&&!(batch.validation||[]).some(check=>check.status==='fail')?'Workflow finished. Review warnings and complete the applicable checklist.':'Workflow finished with failures or blocked servers. Review each report before continuing.');
      if(busy)pollTimer=setTimeout(poll,2500);else sessionStorage.removeItem('dw-manual-batch');
    }catch(e){busy=false;status(e.message+' Results are session-only.');sessionStorage.removeItem('dw-manual-batch');}
    updateButtons();
  }
  let checklistEpoch=0;
  async function loadChecklist(){
    const host=text('manualChecklistHost'),epoch=++checklistEpoch;el('manualChecklist').textContent='';if(!host)return;
    try{const result=await api('/api/manual/checklist?host='+encodeURIComponent(host)+'&version='+encodeURIComponent(text('manualVersion')));if(epoch!==checklistEpoch)return;
      for(const item of result.items.filter(item=>item.phase===phase)){const row=document.createElement('div');row.className='manual-checklist-row';const detail=document.createElement('details'),label=document.createElement('summary');label.textContent=item.label+' (§'+item.section+')';detail.append(label);const help=document.createElement('p');help.className='helper';help.textContent=item.instruction||'Follow the matching manual procedure and record completion.';detail.append(help);const guide=document.createElement('a');guide.href='/api/manual/reference#page='+Number(item.page||1);guide.target='_blank';guide.rel='noopener noreferrer';guide.className='link-button';guide.textContent='Open manual ↗';detail.append(guide);
        const chosen=selected.find(t=>t.host===host),app=item.application;
        const mustMaster=['license','dictionary','email'].includes(item.id);
        const destination=app==='link'?(chosen?.role.startsWith('link')||chosen?.role==='single'?chosen:selected.find(t=>t.role==='link-master')):app==='core'?(chosen?.role==='single'||chosen?.role==='core-master'||(!mustMaster&&chosen?.role==='core-slave')?chosen:selected.find(t=>t.role==='core-master')):null;
        if(destination){const link=document.createElement('a');link.className='link-button manual-app-link';link.target='_blank';link.rel='noopener noreferrer';link.textContent='Open '+(app==='link'?'DataLink':'DoseWatch')+' · '+destination.host+' ↗';link.href=(el('manualHttps').checked?'https':'http')+'://'+destination.host+':'+Number(text(app==='link'?'manualDlPort':'manualDwPort'))+'/'+(app==='link'?'SerphyLink':'DoseWatch')+'/';detail.append(link);}
        const select=document.createElement('select');select.setAttribute('aria-label',item.label);
        for(const [key,title] of [['pending','Pending'],['done','Done'],['not-applicable','Not applicable']]){const option=document.createElement('option');option.value=key;option.textContent=title;select.append(option);}select.value=item.status;
        select.onchange=async()=>{select.disabled=true;try{await api('/api/manual/checklist',{host,version:text('manualVersion'),item:item.id,status:select.value});item.status=select.value;status('Checklist saved for '+host+'.');}catch(e){select.value=item.status;status(e.message);}finally{select.disabled=false;}};row.append(detail,select);el('manualChecklist').append(row);}
    }catch(e){if(epoch===checklistEpoch)status(e.message);}
  }
  el('manualChecklistHost').onchange=loadChecklist;
  panel.querySelectorAll('input,select').forEach(input=>{if(!['manualPassword','manualDbPassword','manualConfirmation','manualChecklistHost','manualSavedVms'].includes(input.id))input.addEventListener('input',invalidate);});
  if(sessionStorage.getItem('dw-manual-batch')){batchId=sessionStorage.getItem('dw-manual-batch');busy=true;poll();}
  api('/api/manual/catalog').then(catalog=>{if(catalog.read_only_preview){const banner=document.createElement('p');banner.className='note warning';banner.setAttribute('role','status');banner.textContent='Isolated test preview · VM-changing actions are disabled. Settings and history use a separate test store.';document.querySelector('.primary-tabs').before(banner);}}).catch(()=>{});
})();
