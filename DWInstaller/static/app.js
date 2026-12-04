'use strict';
const $ = id => document.getElementById(id);
const value = id => $(id).value.trim();
const checked = id => $(id).checked;
const escapeHtml = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles = {'single':'Standalone','database':'Database','core-master':'Core · master','core-slave':'Core · slave','link-master':'DataLink · master','link-slave':'DataLink · slave'};
const order = ['database','core-master','core-slave','link-master','link-slave'];
let operation = 'install', currentStep = 0, timer = null, activeBatch = null, lastBatch = null, polling = false, submitting = false, packageChoiceBusy = false;
const topology = () => document.querySelector('input[name="topology"]:checked').value;
const rows = () => [...document.querySelectorAll('.server-row')];
function message(text, info = false) { $('message').textContent = text; $('message').className = info ? 'info' : ''; $('message').hidden = !text; }
function syncSummary() { $('serverBadge').textContent = rows().length; }
function roleOptions(selected) { return Object.entries(roles).filter(([r]) => topology() === 'distributed' ? r !== 'single' : r === 'single').map(([r,label]) => `<option value="${r}" ${r === selected ? 'selected' : ''}>${label}</option>`).join(''); }
function addServer(role = 'single') {
  if (rows().length >= 30) return message('Maximum 30 servers per operation.');
  const id = crypto.randomUUID();
  const row = document.createElement('div'); row.className = 'server-row';
  row.innerHTML = `<div class="server-main"><span class="server-icon" aria-hidden="true">▱</span><input data-key="host" aria-label="VM hostname or IP" placeholder="${topology() === 'distributed' ? 'Actual IPv4 address' : 'VM hostname or IP address'}" autocomplete="off"><select data-key="role" aria-label="Server role">${roleOptions(role)}</select><button class="icon-button remove-server" aria-label="Remove server">×</button></div><details class="server-details"><summary>Per-server identity and credentials</summary><div class="grid two"><div class="field"><label for="user-${id}">Windows username override</label><input id="user-${id}" data-key="username" autocomplete="off" placeholder="Use shared username"></div><div class="field"><label for="pass-${id}">Windows password override</label><input id="pass-${id}" data-key="password" type="password" autocomplete="new-password" placeholder="Use shared password"></div><div class="field"><label for="system-${id}">System ID override</label><input id="system-${id}" data-key="system_id" placeholder="Use shared system ID"></div><div class="field"><label for="vars-${id}">Response-file overrides</label><textarea id="vars-${id}" data-key="varfile_overrides" rows="2" placeholder="Additional key=value settings"></textarea></div></div></details><div class="server-actions"><span>Windows VM · WinRM</span><button class="link-button open-rdp">Open RDP ↗</button></div>`;
  row.querySelector('.remove-server').onclick = () => { if (rows().length > 1) row.remove(); else message('Keep at least one target server.'); syncSummary(); };
  row.querySelector('.open-rdp').onclick = async () => { try { const t = targetFromRow(row); validateTargets([t]); await api('/api/rdp/connect',t); message(`RDP launched for ${t.host}. Sign in and keep the session open.`,true); } catch(e) { message(e.message); } };
  $('servers').append(row); syncSummary();
}
function targetFromRow(row) { const data = {}; row.querySelectorAll('[data-key]').forEach(el => data[el.dataset.key] = el.dataset.key === 'password' ? el.value : el.value.trim()); data.username ||= value('username'); data.password ||= $('password').value; return data; }
function targets() { return rows().map(targetFromRow); }
function validateTargets(list = targets()) {
  if (!list.length) throw Error('Add a target server.');
  if (list.some(t => !/^[A-Za-z0-9][A-Za-z0-9.-]*$/.test(t.host))) throw Error('Enter a valid hostname or IP address for every server.');
  if (new Set(list.map(t => t.host.toLowerCase().replace(/\.$/,''))).size !== list.length) throw Error('Remove duplicate target servers.');
  if (topology() === 'distributed' && list.length > 1) {
    const selected = list.map(t => t.role);
    if (!['database','core-master','link-master'].every(r => selected.includes(r)) || new Set(selected).size !== selected.length) throw Error('Add exactly one database, one master core, and one master DataLink. One slave of each is optional.');
    if (list.some(t => !/^(\d{1,3}\.){3}\d{1,3}$/.test(t.host) || t.host.split('.').some(n => Number(n)>255))) throw Error('Use actual IPv4 addresses for all distributed servers.');
  }
}
function changeTopology() {
  const distributed = topology() === 'distributed';
  rows().forEach((row,i) => { row.querySelector('[data-key="role"]').innerHTML = roleOptions(distributed ? order[i] || 'link-slave' : 'single'); row.querySelector('[data-key="host"]').placeholder = distributed ? 'Actual IPv4 address' : 'VM hostname or IP address'; });
  if (distributed) { while (rows().length < 3) addServer(['database','core-master','link-master'][rows().length]); }
  $('parallelism').disabled = distributed; if (distributed) $('parallelism').value = '1';
  $('executionHint').textContent = distributed ? 'Dependency order is enforced. A failure stops later servers. Uninstall uses the reverse order.' : 'Independent VMs continue if another VM fails.';
  $('topologyNote').textContent = distributed ? 'Database → master core → optional slave core → master DataLink → optional slave DataLink. Actual IPv4 addresses are required. Manual §§6.5, 6.7, 6.8.' : 'Standalone VMs can run sequentially or in parallel. Each VM receives a complete installation.';
  syncSummary();
}
function selectOperation(which) {
  operation = which; refreshInstallerMetadata();
  for (const [name,button] of Object.entries({install:'chooseInstall',uninstall:'chooseUninstall',tools:'chooseTools',command:'chooseCommand'})) {
    $(name+'Fields').hidden = which !== name; $(button).classList.toggle('active',which === name);
  }
  $('confirmRemoval').hidden = which !== 'uninstall';
  $('startOperation').textContent = ({install:'Start installation →',uninstall:'Start uninstall →',tools:'Install selected tools →',command:'Run command →'})[which];
  $('startOperation').classList.toggle('danger',which === 'uninstall'); syncSummary();
}
function navigate(step) {
  document.body.classList.remove('manual-view');
  if ($('manualWorkspace')) $('manualWorkspace').hidden=true;
  try { if (step === 1 || step === 2) validateTargets(); if (step === 2) renderReview(); } catch(e) { return message(e.message); }
  hideAllSecretViews();
  currentStep = step; message('');
  $('mainStatus').classList.toggle('active',step === 3);
  $('mainInstall').classList.toggle('active',step !== 3 && operation !== 'uninstall');
  $('mainUninstall').classList.toggle('active',step !== 3 && operation === 'uninstall');
  if(step === 3) refreshOperationDetails();
  document.querySelectorAll('[data-panel]').forEach(el => el.hidden = Number(el.dataset.panel) !== step);
  document.querySelectorAll('[data-step]').forEach(el => { const n = Number(el.dataset.step); el.classList.toggle('current',n === step); el.classList.toggle('done',n < step); if(n === step) el.setAttribute('aria-current','step'); else el.removeAttribute('aria-current'); });
}
function installOptions() {
  return {host:'options', resume_from:(resumeFrom?.value || 'prepare'), preserve_generated_secrets:checked('preserveGeneratedSecrets'), zip_url:value('zipUrl'), package_md5:value('packageMd5'), staging_dir:value('stagingDir'), install_root:value('installRoot'), data_dir:value('dataDir'), jms_dir:value('jmsDir'), esb_dir:value('esbDir'), system_id:value('systemId'), serial_number:value('serialNo'), varfile_overrides:value('varOverrides'), license_key:$('license').value, serphy_password:$('serphy').value, admin_password:$('adminPassword').value, secrets_path:value('secretsPath'), apply_root_grant:checked('rootGrant'), mysql_path:value('mysqlPath'), mysql_host:value('mysqlHost'), mysql_port:value('mysqlPort')?Number(value('mysqlPort')):null, current_root_password:$('currentRoot').value, new_root_password:$('newRoot').value, current_root_has_no_password:checked('currentRootNone'), cleanup_staging:checked('cleanupStage'), allow_untrusted_cert:checked('allowUntrusted'), force_download:checked('forceDownload'), replace_drives:checked('replaceDrives'), unattended:checked('unattended'), install_chrome:checked('installChrome'), install_heidisql:checked('installHeidiSQL'), install_notepadpp:checked('installNotepadPP')};
}
function uninstallOptions() { return {host:'options',install_root:value('uninstallRoot'),uninstaller_path:value('uninstallerPath'),data_paths:value('dataPaths').split(/\r?\n/).map(p=>p.trim()).filter(Boolean),data_disposition:document.querySelector('[name="dataDisposition"]:checked').value,confirmation:value('uninstallConfirm'),remove_database_components:checked('removeDatabaseComponents'),remove_legacy_components:checked('removeLegacyComponents'),remove_environment_variables:checked('removeEnvironmentVariables'),external_data_paths:value('externalDataPaths').split(/\r?\n/).map(p=>p.trim()).filter(Boolean)}; }
function orderedTargets() { const list = targets(); if(topology() === 'distributed') list.sort((a,b) => (order.indexOf(a.role)-order.indexOf(b.role))*(operation === 'uninstall' ? -1 : 1)); return list; }
function renderReview() {
  const list = orderedTargets();
  const entries = [['Operation', operation === 'install' ? 'Install DoseWatch' : 'Uninstall DoseWatch'],['Execution', topology() === 'distributed' ? 'Sequential · dependency order' : `Up to ${value('parallelism')} VM(s) at once`],['Install root',value(operation === 'install' ? 'installRoot' : 'uninstallRoot')],['Data', operation === 'install' ? value('dataDir') : document.querySelector('[name="dataDisposition"]:checked').value],['Package integrity',operation === 'install' ? (value('packageMd5') ? 'MD5 verification enabled' : 'No checksum supplied · verification will be skipped') : 'Not applicable'],['After execution','Manual verification and configuration required']];
  $('review').innerHTML = `<div class="review-meta">${entries.map(([k,v])=>`<span>${escapeHtml(k)}<strong>${escapeHtml(v)}</strong></span>`).join('')}</div><table class="review-table"><thead><tr><th>Order</th><th>Target server</th><th>Role</th></tr></thead><tbody>${list.map((t,i)=>`<tr><td>${String(i+1).padStart(2,'0')}</td><td>${escapeHtml(t.host)}</td><td>${escapeHtml(roles[t.role])}</td></tr>`).join('')}</tbody></table>`;
  $('reviewExecutionNote').textContent = operation === 'install' ? 'Keep an active RDP session open on each target using the same Windows account. Review the vendor summary, answer prompts, and select Finish.' : 'The configured script runs quietly through WinRM. It stops DoseWatch services, supplies the OpenBao variables, runs the vendor uninstaller, performs selected cleanup, and restores retained paths.';
  if(operation === 'uninstall') {
    const cleanup = [checked('removeDatabaseComponents') ? 'MariaDB 10.11 + database services' : '',checked('removeLegacyComponents') ? 'Legacy MySQL/Java MSI packages' : '', checked('removeEnvironmentVariables') ? 'Product environment variables' : ''].filter(Boolean).join('; ') || 'Product services and install root only';
    const extra = document.createElement('div'); extra.className = 'note warning'; extra.textContent = 'Additional cleanup: '+cleanup+'. Extra folder deletion: '+(value('externalDataPaths') || 'None')+(topology() === 'distributed' ? '. Database/legacy packages and extra folders apply only to the database VM.' : '.'); $('review').append(extra);
  }
  if (operation === 'tools' || operation === 'command') {
    const heading = operation === 'tools' ? 'Install additional tools' : 'Run command';
    const info = operation === 'tools' ? selectedVmTools().join(', ') : value('commandShell') + ' · ' + value('commandFolder') + ' · timeout '+value('commandTimeout')+'s';
    const table = $('review').querySelector('table').outerHTML;
    $('review').innerHTML = '<div class="note"><b>'+heading+'</b><p>'+escapeHtml(info)+'</p></div>'+table;
    if(operation === 'command') { const pre=document.createElement('pre'); pre.className='logs'; pre.textContent=value('vmCommand'); $('review').append(pre); }
    $('reviewExecutionNote').textContent = operation === 'tools' ? 'Selected packages are installed through WinGet on every target. No DoseWatch deployment is started.' : 'This command runs on every listed VM with the entered Windows account. Output and exit code are collected after it exits. No command text is stored in browser storage.';
  }
}
async function api(url, body) {
  const response = await fetch(url,{method:body ? 'POST':'GET',headers:body ? {'Content-Type':'application/json'} : {},body:body ? JSON.stringify(body):undefined});
  let data; try { data = await response.json(); } catch { throw Error(`Server returned ${response.status}. Please retry.`); }
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Request could not be completed.');
  return data;
}
function savedLoginMessage(text, bad = false) { const el = $('savedLoginMessage'); el.textContent = text; el.style.color = bad ? '#b42318' : ''; }
async function loadSavedLogins() {
  try {
    const { logins } = await api('/api/credentials');
    $('savedLoginCount').textContent = `${logins.length} saved`;
    $('savedUsers').innerHTML = logins.map(l => `<option value="${escapeHtml(l.username)}"></option>`).join('');
    $('savedLoginList').innerHTML = logins.length ? logins.map(l => `<li>${escapeHtml(l.username)} · password ${l.has_password ? 'saved' : 'missing'} <button type="button" class="link-button remove-login" data-user="${escapeHtml(l.username)}">Remove</button></li>`).join('') : '<li>No saved logins yet.</li>';
    document.querySelectorAll('.remove-login').forEach(btn => btn.onclick = async () => {
      try { await api('/api/credentials/delete', { username: btn.dataset.user }); savedLoginMessage(`Removed ${btn.dataset.user}.`); await loadSavedLogins(); } catch (e) { savedLoginMessage(e.message, true); }
    });
  } catch (e) { savedLoginMessage(e.message, true); }
}
async function saveLogin() {
  const username = value('savedUser'), password = $('savedPass').value;
  if (!username || !password) return savedLoginMessage('Enter both a username and a password.', true);
  try {
    await api('/api/credentials', { username, password });
    $('savedPass').value = ''; // never keep the secret in the page after saving
    savedLoginMessage(`Saved login for ${username}.`); await loadSavedLogins();
  } catch (e) { savedLoginMessage(e.message, true); }
}
function lockSubmission() { $('startOperation').disabled = submitting || !!activeBatch || packageChoiceBusy; $('checkServers').disabled = submitting || !!activeBatch || packageChoiceBusy; }
// After an install or uninstall finishes, the matching read-only verification runs as the next step.
// The targets (including any typed passwords) stay only in this page's memory until verification ends.
let pendingVerify = null;
function planVerify(which, sentTargets) {
  if (which === 'install') {
    pendingVerify = {expect:'installed', targets:sentTargets, options:{host:'options', expect:'installed', install_root:value('installRoot'), check_paths:[value('dataDir').replace(/\//g,'\\')].filter(Boolean)}};
  } else if (which === 'uninstall' && document.querySelector('[name="dataDisposition"]:checked').value === 'Delete') {
    pendingVerify = {expect:'removed', targets:sentTargets, options:{host:'options', expect:'removed', install_root:value('uninstallRoot'), check_paths:value('externalDataPaths').split(/\r?\n/).map(p=>p.trim()).filter(Boolean)}};
  } else pendingVerify = null; // Preserve mode intentionally keeps files in the install root
}
async function runVerify() {
  const plan = pendingVerify; pendingVerify = null;
  if (!plan || activeBatch) return;
  try {
    const batch = await api('/api/batches', {topology:topology(), operation:'verify', targets:plan.targets, parallelism:1, verify:plan.options});
    plan.targets.forEach(t => t.password = ''); sessionStorage.setItem('dw-batch-id', batch.id); activeBatch = batch.id;
    $('nextStep').hidden = false; $('nextStep').textContent = `Verifying that DoseWatch is ${plan.expect === 'installed' ? 'installed' : 'removed'} on every server.`;
    await pollBatch();
  } catch(e) { $('nextStep').hidden = false; $('nextStep').textContent = `Verification could not start: ${e.message}`; }
}
async function startBatch(which) {
  if (submitting || activeBatch) return message('Wait for the active operation to finish. Use Progress to follow it.');
  try {
    validateTargets();
    if (!['check'].includes(which) && !checked('prerequisites')) throw Error('Review and confirm the prerequisite checklist before starting.');
    if (which === 'uninstall' && value('uninstallConfirm') !== 'UNINSTALL') throw Error('Type UNINSTALL to confirm removal on all selected targets.');
    const body = {topology:topology(),operation:which,targets:targets(),parallelism:Number(value('parallelism'))};
    if(which === 'install') {
      if (jenkinsBusy || (value('releaseBranch') && (value('releaseArtifact') === '' || !selectedArtifactUrl || value('zipUrl') !== selectedArtifactUrl))) throw Error('Choose an available installer artifact for this release, or clear the release selection to enter a manual URL.');
      body.install = installOptions();
    }
    if(which === 'uninstall') body.uninstall = uninstallOptions();
    if(which === 'tools') { const packages=selectedVmTools(); if(!packages.length) throw Error('Select at least one tool.'); body.tools={packages,timeout_seconds:Number(value('toolsTimeout'))}; }
    if(which === 'command') { if(!value('vmCommand')) throw Error('Enter a command.'); body.command={command:$('vmCommand').value,shell:value('commandShell'),working_directory:value('commandFolder'),timeout_seconds:Number(value('commandTimeout')),redact_values:value('commandRedactions').split(/\r?\n/).map(v=>v.trim()).filter(Boolean)}; }
    const sentTargets = JSON.parse(JSON.stringify(body.targets));
    submitting = true; lockSubmission(); message('Validating every target before execution…',true);
    const batch = await api('/api/batches',body);
    if(which === 'install') $('forceDownload').checked=false;
    // Clear confidential fields only after the server accepts all targets.
    if(which === 'command'){ $('vmCommand').value=''; $('commandRedactions').value=''; }
    planVerify(which, sentTargets); $('nextStep').hidden = true;
    if(!['check','verify'].includes(which)) { document.querySelectorAll('input[type="password"]').forEach(el=>el.value=''); $('uninstallConfirm').value=''; $('varOverrides').value=''; rows().forEach(row=>row.querySelector('[data-key="varfile_overrides"]').value=''); }
    sessionStorage.setItem('dw-batch-id',batch.id); $('runCount').textContent = Number($('runCount').textContent)+1;
    activeBatch = batch.id; navigate(3); await pollBatch();
  } catch(e) { message(e.message); } finally { submitting = false; lockSubmission(); }
}
function renderBatch(batch) {
  lastBatch = batch; const jobs = batch.jobs || [];
  if (currentStep === 3 && batch.operation === 'install') {
    const confirmed = jobs.map(j=>j.installer_metadata).filter(m=>m && m.source === 'installer executable');
    if (confirmed.length && new Set(confirmed.map(m=>m.version)).size === 1) showInstallerMetadata(confirmed[0]);
    else if (confirmed.length) showInstallerMetadata({version:null,source:'mixed'});
  }
  const complete = jobs.filter(j=>j.status==='complete').length, running = jobs.filter(j=>j.status==='running').length, failed = jobs.filter(j=>['failed','blocked','cancelled','interrupted','termination_failed'].includes(j.status)).length;
  const percent = jobs.length ? Math.round(jobs.reduce((n,j)=>n+j.progress,0)/jobs.length):0;
  $('progressTitle').textContent = batch.operation === 'check' ? 'Connection checks' : batch.operation === 'verify' ? 'State verification' : batch.operation === 'install' ? 'DoseWatch installation' : batch.operation === 'tools' ? 'Additional tool installation' : batch.operation === 'command' ? 'VM command execution' : 'DoseWatch removal';
  const terminal = jobs.length && jobs.every(j=>!['queued','running','cancelling','termination_failed'].includes(j.status));
  $('progressSubtitle').textContent = terminal ? (failed ? 'Operation ended with issues. Review each server below.' : (['tools','command'].includes(batch.operation) ? 'VM action completed. Review each server’s output below.' : 'Runner finished successfully. Review the manual verification checklist below.')) : `${jobs.length} server${jobs.length===1?'':'s'} · live workflow updates`;
  $('overallProgress').value = percent; $('overallPercent').textContent = `${percent}%`;
  $('completedCount').textContent = `${complete} completed`; $('runningCount').textContent = `${running} running`; $('failedCount').textContent = `${failed} failed / blocked`;
  const open = new Set([...document.querySelectorAll('.job-card details[open]')].map(el=>el.dataset.job));
  $('jobCards').innerHTML = jobs.map(j => `<article class="job-card"><div class="job-head"><span class="job-host">${escapeHtml(j.host)}<span class="job-role">${escapeHtml(roles[j.role] || 'Standalone')} · ${escapeHtml(j.id)}</span></span><span class="status-tag ${escapeHtml(j.status)}">${escapeHtml(j.status === 'complete' ? 'Completed' : j.status[0].toUpperCase()+j.status.slice(1))} · ${j.progress}%</span></div><ol class="job-steps">${j.steps.map((s,i)=>`<li class="${escapeHtml(s.status)}"><span class="step-dot">${s.status==='complete'?'✓':s.status==='failed'?'!':i+1}</span>${escapeHtml(s.label)}</li>`).join('')}</ol>${j.status==='blocked'?'<p class="job-error">Not started because an earlier server failed.</p>':''}<details data-job="${escapeHtml(j.id)}" ${open.has(j.id)||j.status==='failed'?'open':''}><summary>View execution log · ${j.logs.length} lines</summary><pre class="logs">${escapeHtml(j.logs.join('\n') || (j.status==='queued'?'Queued. Waiting for an execution slot.':'Execution output is unavailable after a tool restart. The saved checkpoint and live VM refresh are available.'))}</pre></details></article>`).join('');
  $('downloadReport').disabled = false;
  document.querySelector('.post-checks').hidden = batch.operation !== 'install';
  $('pollStatus').textContent = `Last updated ${new Date().toLocaleTimeString()}${terminal ? ' · Operation ended' : ' · Refreshing every 1.5 seconds'}`;
  return terminal;
}
async function pollBatch() {
  if (!activeBatch || polling) return;
  polling = true; const id = activeBatch;
  let startVerify = false;
  try { const batch = await api(`/api/batches/${encodeURIComponent(id)}`); if(renderBatch(batch)) {
      activeBatch = null; clearTimeout(timer); lockSubmission();
      const allOk = (batch.jobs || []).length && batch.jobs.every(j => j.status === 'complete');
      if (['install','uninstall'].includes(batch.operation) && pendingVerify) {
        if (allOk) startVerify = true; else { pendingVerify = null; $('nextStep').hidden = false; $('nextStep').textContent = 'Verification was skipped because the deployment did not finish successfully.'; }
      } else if (batch.operation === 'uninstall' || batch.operation === 'install') { $('nextStep').hidden = false; $('nextStep').textContent = 'Automatic verification is skipped in Preserve mode, because the install root keeps the retained data.'; }
    } }
  catch(e) { $('pollStatus').textContent = `Status unavailable: ${e.message} Retrying…`; if(/not found/i.test(e.message)) { activeBatch = null; sessionStorage.removeItem('dw-batch-id'); lockSubmission(); } }
  finally { polling = false; if(activeBatch) timer = setTimeout(pollBatch,1500); else if (startVerify) runVerify(); }
}
document.querySelectorAll('[data-next]').forEach(el=>el.onclick=()=>navigate(Number(el.dataset.next)));
document.querySelectorAll('[data-step]').forEach(el=>el.onclick=()=>navigate(Number(el.dataset.step)));
document.querySelectorAll('[name="topology"]').forEach(el=>el.onchange=changeTopology);
$('addServer').onclick=()=>addServer(topology()==='distributed' ? order.find(r=>!targets().some(t=>t.role===r)) || 'link-slave' : 'single');
$('chooseInstall').onclick=()=>selectOperation('install'); $('chooseUninstall').onclick=()=>selectOperation('uninstall');
$('checkServers').onclick=()=>startBatch('check'); $('startOperation').onclick=()=>startBatch(operation);
$('navDeploy').onclick=()=>navigate(lastBatch||activeBatch ? 3 : 0); $('backToSetup').onclick=()=>navigate(0);
$('navGuide').onclick=()=>$('guideDialog').showModal(); $('closeGuide').onclick=$('closeGuideBottom').onclick=()=>$('guideDialog').close();
$('downloadReport').onclick=()=>{ if(!lastBatch)return; const text = lastBatch.jobs.map(j=>`${j.host} | ${roles[j.role]||'Standalone'} | ${j.status} | ${j.progress}%\n${j.logs.join('\n')}`).join('\n\n'); const url=URL.createObjectURL(new Blob([text],{type:'text/plain'}));const a=document.createElement('a');a.href=url;a.download=`dosewatch-${lastBatch.id}.log`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000); };
$('saveLogin').onclick = saveLogin; loadSavedLogins();
addServer();
const linkedBatch=new URLSearchParams(window.location?.search||'').get('batch');
if(linkedBatch&&/^[a-f0-9]{12}$/.test(linkedBatch))sessionStorage.setItem('dw-batch-id',linkedBatch);
const saved = sessionStorage.getItem('dw-batch-id'); if(saved){ activeBatch=saved; navigate(3); lockSubmission(); pollBatch(); }

// The supplied manual applies to its exact product version only.
let installerMetadata = null, metadataGeneration = 0, metadataTimer = null;
function showInstallerMetadata(metadata) {
  installerMetadata = metadata;
  const version = metadata && metadata.version;
  const packageBuild = metadata?.source === 'package filename' && /^20\d{2}\./.test(version || '');
  const manual = packageBuild ? null : metadata && metadata.manual;
  if (operation === 'tools' || operation === 'command') {
    $('installerVersion').textContent = operation === 'tools' ? 'VM tools' : 'Command runner';
    $('manualRevision').textContent = 'No DW package required';
    $('guideManualRef').textContent = 'Standalone VM action';
    $('guideManualDescription').textContent = 'This VM action does not deploy or remove DoseWatch.';
    return;
  }
  $('installerVersion').textContent = version ? (packageBuild ? 'Installer package ' : 'DW ') + version : metadata?.source === 'mixed' ? 'Mixed installer versions' : operation === 'uninstall' ? 'Installed version unknown' : 'Version not detected';
  $('manualRevision').textContent = manual ? 'Manual Rev. ' + manual.revision : packageBuild ? 'DW version pending extraction' : version ? 'Matching manual not verified' : 'Manual match pending';
  $('guideManualRef').textContent = manual ? manual.document + ' · Rev. ' + manual.revision + ' · DW ' + version : packageBuild ? 'DW product version pending detection from the extracted installer.' : 'No verified manual mapping for this version.';
  $('guideManualDescription').textContent = manual ? 'Matched reference: ' + manual.document + ' Revision ' + manual.revision + ', DoseWatch ' + version + '. General workflow guidance follows.' : packageBuild ? 'The package build number is not the DoseWatch product version. The extracted DW executable determines the product version and matching manual.' : 'A matching manual has not been verified. General workflow guidance follows; review the documentation supplied with your installer.';
  $('installerVersion').parentElement.title = version ? 'Version source: ' + metadata.source + (metadata.source === 'package filename' ? '. The DW product version is confirmed from the executable after extraction.' : '.') : 'Version cannot be inferred safely. No manual revision is assumed.';
}
async function refreshInstallerMetadata() {
  const generation = ++metadataGeneration;
  if (operation !== 'install') { showInstallerMetadata(null); return; }
  try {
    const metadata = await api('/api/installer-metadata', {zip_url:value('zipUrl')});
    if (generation === metadataGeneration) showInstallerMetadata(metadata);
  } catch { if (generation === metadataGeneration) showInstallerMetadata(null); }
}
$('zipUrl').addEventListener('input',()=>{
  ++metadataGeneration; clearTimeout(metadataTimer); showInstallerMetadata(null);
  metadataTimer = setTimeout(refreshInstallerMetadata,300);
});
refreshInstallerMetadata();

/* Fix popup: shown once per job+fix when a job fails (or hangs) with a known signature. */
const shownFixes = new Set();
function showFixes(batch) {
  const queue = [];
  for (const job of (batch.jobs || [])) for (const fix of (job.fixes || [])) {
    const key = `${job.id}:${fix.id}`; if (!shownFixes.has(key)) { shownFixes.add(key); queue.push({job, fix}); }
  }
  if (!queue.length) return;
  const dlg = $('fixDialog'); if (dlg.open) return;
  const {job, fix} = queue[0];
  $('fixTitle').textContent = fix.title;
  $('fixCause').textContent = `${job.host}: ${fix.cause}`;
  $('fixSteps').innerHTML = fix.steps.map((s, i) => `<div class="fix-item"><div class="fix-where">${escapeHtml(s.where)}</div><p>${escapeHtml(s.note)}</p>${s.command ? `<pre>${escapeHtml(s.command)}</pre><button class="button" data-copy="${i}">Copy command</button>${s.run === 'pc' ? ` <button class="button primary" data-apply="${i}">Apply (asks for admin approval)</button>` : s.run === 'vm' ? ` <button class="button primary" data-apply="${i}">Apply on the VM</button>` : ''}<span class="fix-result" data-result="${i}"></span>` : ''}</div>`).join('');
  $('fixSteps').querySelectorAll('[data-copy]').forEach(b => b.onclick = async () => { await navigator.clipboard.writeText(fix.steps[Number(b.dataset.copy)].command); b.textContent = 'Copied'; });
  $('fixSteps').querySelectorAll('[data-apply]').forEach(b => b.onclick = async () => {
    const i = Number(b.dataset.apply), out = $('fixSteps').querySelector(`[data-result="${i}"]`);
    const onVm = fix.steps[i].run === 'vm';
    b.disabled = true; out.textContent = onVm ? ' Running on the VM…' : ' Waiting for admin approval…';
    try {
      const r = await api('/api/fixes/apply', {job_id: job.id, fix_id: fix.id, step: i, username: value('username')});
      out.textContent = ' ' + r.message;
      if (r.batch_id) {
        for (let n = 0; n < 90; n++) {
          await new Promise(res => setTimeout(res, 2000));
          const batch = await api(`/api/batches/${encodeURIComponent(r.batch_id)}`); const j = batch.jobs[0];
          if (!['queued', 'running'].includes(j.status)) {
            const lines = j.logs.filter(l => l.startsWith('[output]')).map(l => l.slice(9)).slice(-6).join(' | ');
            out.textContent = j.status === 'complete' ? ` Done on the VM. ${lines}` : ` Failed on the VM: ${j.logs.slice(-2).join(' ').slice(0, 200)}`;
            break;
          }
        }
      }
    } catch (e) { out.textContent = ' ' + e.message; } finally { b.disabled = false; }
  });
  dlg.showModal();
}
$('fixDismiss').onclick = () => $('fixDialog').close();
const renderBatchBase = renderBatch;
renderBatch = function (batch) { const terminal = renderBatchBase(batch); try { showFixes(batch); } catch (e) { console.error(e); } return terminal; };

let releaseArtifacts = [], selectedArtifactUrl = null, jenkinsBusy = false, artifactGeneration = 0;
function jenkinsStatus(text) { $('jenkinsStatus').textContent = text; }
async function loadReleaseBranches() {
  const previous = value('releaseBranch');
  $('loadReleases').disabled = true;
  jenkinsStatus('Loading release branches from dosewatch-all…');
  try {
    const data = await api('/api/jenkins/releases');
    $('releaseBranch').innerHTML = '<option value="">Manual ZIP URL / local default</option>' + data.releases.map(r=>`<option value="${escapeHtml(r.branch)}">${escapeHtml(r.branch)}</option>`).join('');
    $('releaseBranch').disabled = false;
    if (data.releases.some(r=>r.branch === previous)) $('releaseBranch').value = previous;
    else if (previous) {
      // Keep an unavailable selection explicit so it cannot silently use defaults.
      const unavailable = document.createElement('option'); unavailable.value = previous; unavailable.textContent = previous + ' (not currently listed)';
      $('releaseBranch').append(unavailable); $('releaseBranch').value = previous;
      ++artifactGeneration; selectedArtifactUrl = null; $('selectedJenkinsJob').hidden = true;
    }
    jenkinsStatus(data.releases.length ? 'Select a release to discover installer ZIPs in successful builds.' : 'No active release branches were found. You can enter a ZIP URL manually.');
  } catch(e) {
    if (!previous) $('releaseBranch').innerHTML = '<option value="">Manual ZIP URL / local default</option>';
    $('releaseBranch').disabled = false;
    jenkinsStatus(e.message + ' Manual ZIP entry is available.');
  } finally { $('loadReleases').disabled = false; }
}
function chooseReleaseArtifact() {
  const item = releaseArtifacts[Number(value('releaseArtifact'))];
  if (!item || value('releaseArtifact') === '') {
    selectedArtifactUrl = null; $('zipUrl').value = ''; $('packageMd5').value = '';
    $('selectedJenkinsJob').hidden = true; refreshInstallerMetadata();
    jenkinsStatus('Select an installer artifact before deploying this release.'); return;
  }
  selectedArtifactUrl = item.zip_url;
  $('zipUrl').value = item.zip_url;
  $('packageMd5').value = '';
  refreshInstallerMetadata();
  $('selectedJenkinsJob').href = item.build_url;
  $('selectedJenkinsJob').textContent = `${item.job} · build #${item.build} · ${item.branch} ↗`;
  $('selectedJenkinsJob').hidden = false;
  jenkinsStatus('ZIP URL filled from this successful build. Check the package checksum before deployment.');
}
async function discoverReleaseArtifacts() {
  const generation = ++artifactGeneration, branch = value('releaseBranch');
  selectedArtifactUrl = null; releaseArtifacts = []; $('selectedJenkinsJob').hidden = true;
  $('releaseArtifact').disabled = true; $('releaseArtifact').innerHTML = '<option value="">Select an artifact</option>';
  if (!branch) { jenkinsBusy = false; jenkinsStatus('Manual ZIP URL or local default selected.'); return; }
  $('zipUrl').value = ''; $('packageMd5').value = ''; refreshInstallerMetadata();
  jenkinsBusy = true; jenkinsStatus('Finding successful builds and installer ZIPs for '+branch+'…');
  try {
    const data = await api('/api/jenkins/artifacts',{branch});
    if(generation !== artifactGeneration) return;
    releaseArtifacts = data.artifacts;
    $('releaseArtifact').innerHTML = '<option value="">Select installer ZIP</option>' + releaseArtifacts.map((a,i)=>`<option value="${i}">${escapeHtml(a.job)} #${a.build} · ${escapeHtml(a.filename)}</option>`).join('');
    $('releaseArtifact').disabled = !releaseArtifacts.length;
    if(releaseArtifacts.length === 1) { $('releaseArtifact').value = '0'; chooseReleaseArtifact(); }
    else jenkinsStatus(releaseArtifacts.length ? 'Multiple ZIPs found. Choose the installer to deploy.' : 'No installer ZIP was found in the latest successful builds. Deployment from this release is blocked until an artifact is selected.');
    if(data.warnings.length) jenkinsStatus($('jenkinsStatus').textContent+' '+data.warnings.join(' '));
  } catch(e) { if(generation === artifactGeneration) jenkinsStatus(e.message); }
  finally { if(generation === artifactGeneration) jenkinsBusy = false; }
}
$('loadReleases').onclick = loadReleaseBranches;
$('releaseBranch').onchange = discoverReleaseArtifacts;
$('releaseArtifact').onchange = chooseReleaseArtifact;
$('zipUrl').addEventListener('input',()=>{ if(selectedArtifactUrl && value('zipUrl') !== selectedArtifactUrl){selectedArtifactUrl=null;$('selectedJenkinsJob').hidden=true;jenkinsStatus('ZIP edited manually. Clear the release selection to use a manual override.');} });
loadReleaseBranches();

/* Uninstall-then-install chain with a check/skip/continue box. Targets (with typed passwords) stay only in page memory. */
let chain = null;
const CHAIN_LABELS = ['Uninstall existing DoseWatch', 'Verify it is removed', 'Install new version', 'Verify it is installed'];
function chainSync() { $('confirmRemoval').hidden = !(operation === 'uninstall' || (operation === 'install' && checked('uninstallFirst'))); }
function chainRender(stage, note, pause, failed) {
  $('chainBox').hidden = false; $('nextStep').hidden = true; // the chain box replaces the generic next-step note
  $('chainTitle').textContent = 'Uninstall, then install';
  $('chainText').textContent = note || '';
  $('chainSteps').innerHTML = CHAIN_LABELS.map((label, i) => `<li class="${i < stage ? 'complete' : i === stage ? (pause || failed ? 'failed' : 'running') : 'pending'}"><span class="step-dot">${i < stage ? '✓' : (pause || failed) && i === stage ? '!' : i + 1}</span>${escapeHtml(label)}</li>`).join('');
  $('chainActions').hidden = !pause;
}
function chainAbort(note) { if (chain) chain.targets.forEach(t => t.password = ''); chain = null; chainRender(0, note); $('chainSteps').innerHTML = ''; }
async function chainInstall() {
  const c = chain; chain.stage = 2; chainRender(2, 'Installing the new version…', false);
  try {
    const batch = await api('/api/batches', {topology: topology(), operation: 'install', targets: c.targets, parallelism: c.parallelism, install: c.install});
    pendingVerify = {expect: 'installed', targets: c.targets, options: {host: 'options', expect: 'installed', install_root: c.install.install_root, check_paths: [c.install.data_dir.replace(/\//g, '\\')].filter(Boolean)}};
    sessionStorage.setItem('dw-batch-id', batch.id); activeBatch = batch.id; chain.stage = 3; await pollBatch();
  } catch (e) { chainAbort(`The install could not start: ${e.message}`); }
}
function onChainTerminal(batch) {
  const ok = (batch.jobs || []).length && batch.jobs.every(j => j.status === 'complete');
  if (batch.operation === 'uninstall') {
    if (ok) chainRender(1, 'Uninstall finished. Verifying the VM is clean…', false);
    else chainRender(0, 'The uninstall did not finish cleanly. Check the log below, then choose: skip and continue to install, or stop.', true);
  } else if (batch.operation === 'verify' && chain.stage === 1) {
    if (ok) chainInstall();
    else chainRender(1, 'Verification found leftovers from the old installation. Check the log below, then choose: skip and continue to install, or stop.', true);
  } else if (batch.operation === 'install') {
    chainRender(ok ? 3 : 2, ok ? 'Install finished; verifying the result…' : 'The install did not finish cleanly. See the log and the fix suggestions.', false, !ok);
    if (!ok) chain = null;
  } else if (batch.operation === 'verify' && chain.stage === 3) {
    chainRender(ok ? 4 : 3, ok ? 'All steps finished and verified.' : 'Install finished but verification found issues. See the log.', false, !ok);
    chain = null;
  }
}
const startBatchBase = startBatch;
startBatch = async function (which) {
  if (which !== 'install' || !checked('uninstallFirst')) return startBatchBase(which);
  if (submitting || activeBatch) return message('Wait for the active operation to finish. Use Progress to follow it.');
  try {
    validateTargets();
    if (!checked('prerequisites')) throw Error('Review and confirm the prerequisite checklist before starting.');
    if (value('uninstallConfirm') !== 'UNINSTALL') throw Error('Type UNINSTALL to confirm that the existing installation will be deleted first.');
    if (jenkinsBusy || (value('releaseBranch') && (value('releaseArtifact') === '' || !selectedArtifactUrl || value('zipUrl') !== selectedArtifactUrl))) throw Error('Choose an available installer artifact for this release, or clear the release selection to enter a manual URL.');
    const install = installOptions();
    const dataDir = value('dataDir').replace(/\//g, '\\');
    const folders = [...new Set([dataDir, 'C:\\GE_Data', 'C:\\GE_Install'].filter(Boolean))];
    const uninstall = {host: 'options', install_root: install.install_root, uninstaller_path: '', data_paths: [install.install_root + '\\data', install.install_root + '\\secrets.json'], data_disposition: 'Delete', confirmation: 'UNINSTALL',
      remove_database_components: true, remove_legacy_components: false, remove_environment_variables: true, external_data_paths: folders};
    const body = {topology: topology(), operation: 'uninstall', targets: targets(), parallelism: Number(value('parallelism')), uninstall};
    const sent = JSON.parse(JSON.stringify(body.targets));
    submitting = true; lockSubmission(); message('Validating every target before execution…', true);
    const batch = await api('/api/batches', body);
    chain = {install, targets: sent, parallelism: body.parallelism, stage: 0, handled: new Set()};
    pendingVerify = {expect: 'removed', targets: JSON.parse(JSON.stringify(sent)), options: {host: 'options', expect: 'removed', install_root: install.install_root, check_paths: folders}};
    chain.stage = 1;
    document.querySelectorAll('input[type="password"]').forEach(el => el.value = ''); $('uninstallConfirm').value = ''; $('varOverrides').value = '';
    sessionStorage.setItem('dw-batch-id', batch.id); $('runCount').textContent = Number($('runCount').textContent) + 1;
    activeBatch = batch.id; $('nextStep').hidden = true; chainRender(0, 'Uninstalling the existing installation…', false); navigate(3); await pollBatch();
  } catch (e) { message(e.message); } finally { submitting = false; lockSubmission(); }
};
const renderBatchChain = renderBatch;
renderBatch = function (batch) {
  const terminal = renderBatchChain(batch);
  if (terminal && chain && !chain.handled.has(batch.id)) { chain.handled.add(batch.id); try { onChainTerminal(batch); } catch (e) { console.error(e); } }
  return terminal;
};
$('uninstallFirst').onchange = chainSync;
const selectOperationBase = selectOperation;
selectOperation = function (which) { selectOperationBase(which); chainSync(); };
$('chainStop').onclick = () => chainAbort('Stopped. Nothing further will run.');
$('chainContinue').onclick = () => { if (chain) { $('chainActions').hidden = true; pendingVerify = null; chainInstall(); } };

function selectedVmTools(){return [['chrome','toolsChrome'],['heidisql','toolsHeidi'],['notepadpp','toolsNotepad']].filter(([,id])=>checked(id)).map(([name])=>name);}
$('chooseTools').onclick=()=>selectOperation('tools'); $('chooseCommand').onclick=()=>selectOperation('command');

var statusRefreshTimer;
function hideSecretView(card) {
  const pre = card.querySelector('.secret-document'); if(!pre) return;
  pre.textContent = ''; pre.hidden = true;
  card.dataset.revealEpoch = String(Number(card.dataset.revealEpoch || 0)+1);
  const btn = card.querySelector('.reveal-secret'); if(btn) btn.textContent = 'Reveal secrets.json';
}
function hideAllSecretViews() { document.querySelectorAll('.status-card').forEach(hideSecretView); }
function openWorkspaceView(view) {
  if(view === 'status') { navigate(3); return; }
  selectOperation(view);
  // The server configuration remains the first step when no target has been entered.
  navigate(targets().every(t=>t.host) ? 1 : 0);
}
function createStatusCard(job) {
  const card=document.createElement('article');card.className='status-card';card.id='status-'+job.id;
  card.innerHTML = `<div class="job-head"><span class="job-host"></span><span class="status-tag"></span></div><button class="button secondary small vm-access" type="button">RDP / DoseWatch / DataLink / DB ↗</button><div class="status-summary helper"></div><dl class="artifact-paths"></dl><div class="secret-controls" hidden><p class="helper">Windows login for reading this VM’s secrets.json</p><div class="grid two"><div class="field"><label>Windows username<input class="secret-username" autocomplete="off"></label></div><div class="field"><label>Windows password<input class="secret-password" type="password" autocomplete="new-password" placeholder="Blank uses matching saved login"></label></div></div><button class="button secondary small reveal-secret" type="button">Reveal secrets.json</button><span class="secret-message helper"> &nbsp; Passwords hidden</span><pre class="logs secret-document" hidden></pre></div>`;
  card.querySelector('.job-host').textContent=job.host;
  card.querySelector('.vm-access').dataset.host=job.host;
  card.querySelector('.secret-username').value=value('username');
  card.querySelector('.reveal-secret').onclick=async()=>{
    const pre=card.querySelector('.secret-document'), btn=card.querySelector('.reveal-secret'), note=card.querySelector('.secret-message');
    if(!pre.hidden) {hideSecretView(card);return;}
    const epoch=Number(card.dataset.revealEpoch||0);btn.disabled=true;note.textContent=' Reading the file from VM…';
    try {
      const password=card.querySelector('.secret-password');
      const request=api('/api/jobs/'+encodeURIComponent(job.id)+'/secrets',{host:job.host,username:card.querySelector('.secret-username').value.trim(),password:password.value});
      password.value='';
      const result=await request;
      if(epoch !== Number(card.dataset.revealEpoch||0) || currentStep !== 3) return;
      pre.textContent=JSON.stringify(result.document,null,2);pre.hidden=false;
      btn.textContent='Hide passwords';note.textContent=' Visible for 60 seconds · not included in exported logs';
      setTimeout(()=>{if(epoch===Number(card.dataset.revealEpoch||0)){hideSecretView(card);note.textContent=' Passwords hidden';}},60000);
    }catch(e){note.textContent=' '+e.message;}finally{btn.disabled=false;}
  };
  return card;
}
async function refreshOperationDetails() {
  clearTimeout(statusRefreshTimer);
  try {
    const data=await api('/api/operations');
    if(currentStep !== 3) return;
    const jobs=data.jobs.slice().reverse();
    if(!jobs.length) $('statusError').textContent='No operations recorded yet. Start an install, uninstall, tools action, or command to see its current status here.';
    else $('statusError').textContent='Updated '+new Date().toLocaleTimeString()+'. Operation summaries and paths are saved locally; live output is session-only.';
    for(const job of jobs){
      let card=$('status-'+job.id);
      if(!card){card=createStatusCard(job);$('operationDetails').append(card);}
      const tag=card.querySelector('.status-tag');tag.className='status-tag '+job.status;tag.textContent=job.status+' · '+job.progress+'%';
      card.querySelector('.status-summary').textContent=(job.resume_settings?.installation_mode==='upgrade'?'upgrade':job.operation)+' · '+job.id+' · '+new Date(job.created_at).toLocaleString();
      const paths=job.artifacts||{}, dl=card.querySelector('.artifact-paths');
      const details=[['Downloaded ZIP',paths.download_file],['Unzipped folder',paths.extraction_dir],['DW installer',paths.installer_file],['secrets.json',paths.secrets_file],['File status',paths.secrets_state ? paths.secrets_state+(paths.staging_removed ? ' · staging folder removed' : '') : null]];
      dl.innerHTML=details.filter(([,path])=>path).map(([label,path])=>'<dt>'+escapeHtml(label)+'</dt><dd>'+escapeHtml(path)+'</dd>').join('');
      if(job.operation==='install'&&!paths.download_file)dl.innerHTML='<dt>Installer location</dt><dd>Waiting for the VM to stage the package…</dd>';
      card.querySelector('.secret-controls').hidden=paths.secrets_state!=='ready';
      if(paths.secrets_state!=='ready')hideSecretView(card);
      if(job.manual_report&&!card.querySelector('.diagnostic-export')){const link=document.createElement('a');link.className='button secondary small diagnostic-export';link.href='/api/manual/jobs/'+encodeURIComponent(job.id)+'/report.zip';link.textContent='Export diagnostic report';card.append(link);}
    }
    const ids=new Set(jobs.map(j=>'status-'+j.id));
    for(const card of [...$('operationDetails').children])if(!ids.has(card.id)){hideSecretView(card);card.remove();}
    // Newest operation first: re-append the cards in created_at order (append moves an existing element).
    for(const job of jobs.slice().sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at))){const existing=$('status-'+job.id);if(existing)$('operationDetails').append(existing);}
  }catch(e){$('statusError').textContent=e.message;}
  finally{if(currentStep===3)statusRefreshTimer=setTimeout(refreshOperationDetails,3000);}
}
$('mainInstall').onclick=()=>openWorkspaceView('install');
$('mainUninstall').onclick=()=>openWorkspaceView('uninstall');
$('mainStatus').onclick=()=>openWorkspaceView('status');
$('refreshStatus').onclick=refreshOperationDetails;
document.addEventListener('visibilitychange',()=>{if(document.hidden)hideAllSecretViews();});

/* Per-job progress bars for download and install, fed by [DWPROGRESS] lines parsed on the server. */
const SUBPROGRESS_LABELS = {download: 'Package download', install: 'DoseWatch installation'};
function renderSubprogress(batch) {
  for (const job of (batch.jobs || [])) {
    const card = document.querySelector(`details[data-job="${CSS.escape(job.id)}"]`)?.closest('.job-card'); if (!card) continue;
    card.querySelector('.subprogress')?.remove();
    const entries = Object.entries(job.subprogress || {}); if (!entries.length) continue;
    const box = document.createElement('div'); box.className = 'subprogress';
    box.innerHTML = entries.map(([key, v]) => `<label>${escapeHtml(SUBPROGRESS_LABELS[key] || key)} · ${v.pct}%${v.label ? ' · ' + escapeHtml(v.label) : ''}<progress max="100" value="${v.pct}"></progress></label>`).join('');
    card.querySelector('.job-steps')?.before(box);
  }
}
const renderBatchSub = renderBatch;
renderBatch = function (batch) { const terminal = renderBatchSub(batch); try { renderSubprogress(batch); } catch (e) { console.error(e); } return terminal; };


/* "Files on the VM": where the package was downloaded and extracted, from the server's [DWARTIFACTS] data. */
const ARTIFACT_LABELS = [['download_file', 'Downloaded ZIP'], ['extraction_dir', 'Extracted package folder'], ['installer_file', 'Installer']];
function renderArtifacts(batch) {
  for (const job of (batch.jobs || [])) {
    const card = document.querySelector(`details[data-job="${CSS.escape(job.id)}"]`)?.closest('.job-card'); if (!card) continue;
    card.querySelector('.vm-files')?.remove();
    const found = ARTIFACT_LABELS.filter(([key]) => typeof (job.artifacts || {})[key] === 'string' && /^[A-Za-z]:[\\/]/.test(job.artifacts[key]));
    if (!found.length) continue;
    const box = document.createElement('div'); box.className = 'vm-files';
    box.innerHTML = `<strong>Files on the VM (${escapeHtml(job.host)})</strong>` + found.map(([key, label], i) =>
      `<div class="vm-file"><span>${escapeHtml(label)}</span><code>${escapeHtml(job.artifacts[key])}</code><button type="button" class="button" data-copy-path="${i}">Copy path</button></div>`).join('');
    box.querySelectorAll('[data-copy-path]').forEach(b => b.onclick = async () => { await navigator.clipboard.writeText(job.artifacts[found[Number(b.dataset.copyPath)][0]]); b.textContent = 'Copied'; });
    (card.querySelector('.subprogress') || card.querySelector('.job-steps'))?.after(box);
  }
}
const renderBatchFiles = renderBatch;
renderBatch = function (batch) { const terminal = renderBatchFiles(batch); try { renderArtifacts(batch); } catch (e) { console.error(e); } return terminal; };


/* "Clean up VM leftovers": stops leftover installer tasks/processes and removes old package folders on an idle VM. */
(function addCleanupButton() {
  const anchor = $('checkServers'); if (!anchor || $('cleanupVm')) return;
  const button = document.createElement('button'); button.type = 'button'; button.id = 'cleanupVm'; button.className = anchor.className;
  button.textContent = '🧹 Clean up VM leftovers'; button.title = 'Stops leftover installer tasks and processes and deletes old DoseWatch-<id> package folders in the staging folder.';
  anchor.after(button);
  button.onclick = async () => {
    if (activeBatch) return message('Wait for the active operation to finish first.');
    try {
      validateTargets(); const host = targets()[0]?.host; if (!host) throw Error('Enter the VM address first.');
      if (!confirm(`Remove leftover installer sessions and old package folders on ${host}?\nThis stops any installer wizard that is still running there.`)) return;
      const r = await api('/api/vm/cleanup', {host, username: value('username'), staging_dir: value('stagingDir') || 'C:\\DWInstall'});
      sessionStorage.setItem('dw-batch-id', r.batch_id); activeBatch = r.batch_id; navigate(3); await pollBatch();
    } catch (e) { message(e.message); }
  };
})();


/* Status view shows the latest first: newest log line on top, newest server first. Exported logs stay chronological. */
function showNewestFirst(batch) {
  const jobs = new Map((batch.jobs || []).map(j => [j.id, j]));
  const container = $('jobCards'); if (!container) return;
  const cards = [...container.querySelectorAll('.job-card')];
  for (const card of cards) {
    const id = card.querySelector('details[data-job]')?.dataset.job, job = jobs.get(id); if (!job) continue;
    const pre = card.querySelector('pre.logs'); if (pre && job.logs?.length) pre.textContent = job.logs.slice().reverse().join('\n');
    const summary = card.querySelector('details[data-job] > summary'); if (summary && !/newest first/.test(summary.textContent)) summary.textContent += ' · newest first';
  }
  const created = card => Date.parse(jobs.get(card.querySelector('details[data-job]')?.dataset.job)?.created_at || '') || 0;
  cards.sort((a, b) => created(b) - created(a)).forEach(card => container.append(card));
}
const renderBatchLatest = renderBatch;
renderBatch = function (batch) { const terminal = renderBatchLatest(batch); try { showNewestFirst(batch); } catch (e) { console.error(e); } return terminal; };


/* Before an install: if a matching package is already on the VM, ask whether to reuse it or do a clean fresh install. */
function askPackageDialog(matches, failures = []) {
  return new Promise(resolve => {
    const dlg = document.createElement('dialog'); dlg.id = 'pkgDialog'; dlg.className = 'guide-dialog';
    dlg.setAttribute('aria-labelledby','pkgDialogTitle');
    dlg.innerHTML = `<h2 id="pkgDialogTitle">Choose the installation package</h2>
      ${matches.length?'<p>Matching packages already on your VMs:</p><ul>'+matches.map(match=>'<li><b>'+escapeHtml(match.host)+'</b> · '+escapeHtml(match.folder)+' · '+(Number(match.zip_bytes)/1073741824).toFixed(2)+' GB</li>').join('')+'</ul>':''}
      ${failures.length?'<p class="note warning">Package lookup could not finish for '+failures.map(escapeHtml).join(', ')+'. Choose a fresh download or cancel and check VM access.</p>':''}
      <p>Reuse a matching package to skip downloading and extraction. Its source is checked again before use; changed or unavailable packages require a fresh download. VMs without a match download normally.</p>
      <p class="helper">This choice controls package files. Removing an existing DoseWatch installation is a separate operation.</p>
      <div class="fix-actions"><button type="button" class="button" id="pkgCancel">Cancel</button><button type="button" class="button" id="pkgFresh">Download fresh package</button><button type="button" class="button primary" id="pkgReuse" ${!matches.length?'disabled':''}>Use existing package</button></div>`;
    document.body.append(dlg);
    let settled=false;
    const done = choice => { if(settled)return;settled=true;dlg.close();dlg.remove();resolve(choice); };
    dlg.querySelector('#pkgFresh').onclick = () => done('fresh'); dlg.querySelector('#pkgReuse').onclick = () => done('reuse');
    dlg.querySelector('#pkgCancel').onclick = () => done('cancel');
    dlg.addEventListener('cancel', event => {event.preventDefault();done('cancel');});
    dlg.addEventListener('close',()=>done('cancel'));
    dlg.showModal();
    dlg.querySelector(matches.length?'#pkgReuse':'#pkgFresh').focus();
  });
}
async function askPackageChoice() {
  if(checked('forceDownload'))return 'fresh';
  const matches=[],failures=[];
  for(const target of targets()){
    try {
      message('Checking existing packages on '+target.host+'…',true);
      const request = await api('/api/vm/packages', {host:target.host,username:target.username,password:target.password,zip_url:value('zipUrl'),staging_dir:value('stagingDir')||'C:\\DWInstall'});
      let result=null;
      for(let i=0;i<45;i++){
        const data=await api('/api/vm/packages/'+encodeURIComponent(request.batch_id));
        if(data.status==='done'){result=data;break;}
        if(data.status==='failed')throw Error('Package lookup failed.');
        await new Promise(resolve=>setTimeout(resolve,2000));
      }
      if(!result)throw Error('Package lookup timed out.');
      if(result.match)matches.push({...result.match,host:target.host});
    }catch(e){failures.push(target.host);}
  }
  if(!matches.length&&!failures.length)return 'auto';
  return askPackageDialog(matches,failures);
}
const startBatchAsk = startBatch;
startBatch = async function (which) {
  if(which!=='install')return startBatchAsk(which);
  if(activeBatch||submitting||packageChoiceBusy)return message('Wait for the current operation or package choice to finish.');
  packageChoiceBusy=true;lockSubmission();
  try{
    validateTargets();
    if(!checked('prerequisites'))throw Error('Review and confirm the prerequisite checklist before starting.');
    const fingerprint=()=>JSON.stringify({targets:targets(),url:value('zipUrl'),stage:value('stagingDir'),force:checked('forceDownload')});
    const before=fingerprint(),choice=await askPackageChoice();
    if(choice==='cancel'){message('Installation cancelled.');return;}
    if(before!==fingerprint())throw Error('Targets or package settings changed during the check. Review them and start again.');
    $('forceDownload').checked=choice==='fresh';
    packageChoiceBusy=false;lockSubmission();
    return await startBatchAsk(which);
  }catch(e){message(e.message);}finally{packageChoiceBusy=false;lockSubmission();}
};
