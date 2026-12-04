'use strict';
(() => {
  const el=id=>document.getElementById(id),value=id=>el(id).value.trim();
  const isUpgrade=()=>value('installationMode')==='upgrade';
  const numericVersion=version=>/^\d+\.\d+\.\d+(?:\.\d+)?$/.test(version)&&!/^20\d{2}\./.test(version);
  const versionParts=version=>version.split('.').map(Number).concat([0,0,0,0]).slice(0,4);
  const newer=(target,source)=>{const a=versionParts(target),b=versionParts(source);for(let i=0;i<4;i++){if(a[i]!==b[i])return a[i]>b[i];}return false;};
  const fingerprint=()=>JSON.stringify({targets:targets(),root:value('installRoot'),topology:topology()});
  let generation=0,inspection=null,installPreferences=null,previousMode=false,targetEdited=false;
  let backupEdited=false,checksumEdited=false,detailsKey=null,detailsGeneration=0,detailsBusy=false;
  const prefs=['uninstallFirst','unattended','replaceDrives','rootGrant','cleanupStage'];
  const freshFields=['systemId','serialNo','dataDir','jmsDir','esbDir','varOverrides'];
  const baseTargets=targets;
  targets=function(){return baseTargets().map(target=>isUpgrade()?{...target,system_id:'',varfile_overrides:''}:target);};
  const oldLocations=new Map();
  function move(node,parent){if(!oldLocations.has(node)){const marker=document.createComment('install field');node.before(marker);oldLocations.set(node,marker);}parent.append(node);}
  const fields=el('upgradeFields');
  fields.querySelector('.note').textContent='The existing installation and data stay in place. The vendor update wizard handles migrations; confirm the supported path in the package upgrade guide DOC2954582.';
  function section(title){const node=document.createElement('section');node.className='upgrade-step';const heading=document.createElement('h3');heading.textContent=title;node.append(heading);fields.append(node);return node;}
  const existing=section('1. Check the existing installation'),packageStep=section('2. Choose the newer package'),backupStep=section('3. Record the backup and review');
  existing.append(el('inspectUpgrade'),el('upgradeInspectStatus'));
  const packageStatus=document.createElement('p');packageStatus.className='helper';packageStatus.setAttribute('role','status');packageStatus.textContent='Package checksum and DW product version are detected automatically.';packageStep.append(packageStatus);
  const overrides=document.createElement('details'),overridesTitle=document.createElement('summary');overridesTitle.textContent='Package details & overrides';overrides.append(overridesTitle,el('upgradeTargetVersion').closest('.field'));packageStep.append(overrides);
  const backupDetails=document.createElement('details'),backupTitle=document.createElement('summary');backupTitle.textContent='Backup / snapshot details';backupDetails.append(backupTitle,el('upgradeBackupReference').closest('.field'));backupStep.append(backupDetails);
  const summary=document.createElement('p');summary.className='helper';summary.textContent='The VM check detects existing SQL backups. If none is found, provide the actual backup or snapshot reference.';backupStep.append(summary);
  el('upgradeBackupReference').addEventListener('input',()=>{backupEdited=!!value('upgradeBackupReference');});
  el('packageMd5').addEventListener('input',()=>{checksumEdited=!!value('packageMd5');});
  const packageHeading=[...el('installFields').children].find(node=>node.tagName==='H3'&&node.textContent==='Installation package');
  const packageNodes=[];
  for(let node=packageHeading?.nextElementSibling;node&&!node.textContent.includes('Default steps after ZIP download');node=node.nextElementSibling)packageNodes.push(node);
  const defaultNote=[...el('installFields').children].find(node=>node.classList.contains('note')&&node.textContent.includes('Default steps after ZIP download'));
  const licenseHeading=[...el('installFields').children].find(node=>node.tagName==='H3'&&node.textContent==='License and account secrets');
  const installRootField=el('installRoot').closest('.field');
  function changed(){generation++;inspection=null;if(!backupEdited)el('upgradeBackupReference').value='';el('upgradeFromVersion').value='';el('upgradeInspectStatus').textContent='Check the selected VMs to detect the installed DW version.';}
  for(const id of ['installRoot','username','password'])el(id).addEventListener('input',changed);
  el('servers').addEventListener('input',changed);el('servers').addEventListener('change',changed);
  document.querySelectorAll('[name="topology"]').forEach(input=>input.addEventListener('change',changed));
  function syncServerFields(){for(const input of el('servers').querySelectorAll('[data-key="system_id"],[data-key="varfile_overrides"]')){const hidden=isUpgrade();if(input.disabled!==hidden)input.disabled=hidden;const field=input.closest('.field');if(field&&field.hidden!==hidden)field.hidden=hidden;}}
  if(typeof window.MutationObserver==='function')new window.MutationObserver(()=>{changed();syncServerFields();}).observe(el('servers'),{childList:true});
  function syncMode(){
    const upgrade=isUpgrade();
    if(upgrade!==previousMode){
      changed();
      if(upgrade){
        installPreferences=Object.fromEntries(prefs.map(id=>[id,el(id).checked]));
        for(const id of prefs)el(id).checked=false;
        for(const node of packageNodes)move(node,packageStep);
        packageStep.querySelector('h3').after(...packageNodes);
        move(el('packageMd5').closest('.field'),overrides);move(el('stagingDir').closest('.field'),overrides);
        move(installRootField,existing);existing.querySelector('h3').after(installRootField);
      }else{
        for(const [node,marker] of oldLocations)marker.after(node);
        if(installPreferences)for(const id of prefs)el(id).checked=installPreferences[id];
      }
      previousMode=upgrade;
    }
    fields.hidden=!upgrade;
    syncServerFields();
    el('uninstallFirst').disabled=upgrade;el('uninstallFirst').closest('label').hidden=upgrade;
    for(const id of freshFields){el(id).disabled=upgrade;el(id).closest('.field').hidden=upgrade;}
    for(const id of prefs.filter(id=>id!=='uninstallFirst'))el(id).disabled=upgrade;
    for(const node of [packageHeading,defaultNote,licenseHeading,licenseHeading?.nextElementSibling])if(node)node.hidden=upgrade;
    if(operation==='install')el('startOperation').textContent=upgrade?'Start upgrade →':'Start installation →';
    if(typeof chainSync==='function')chainSync();
  }
  el('installationMode').addEventListener('change',syncMode);
  document.addEventListener('dw-defaults-loaded',syncMode);
  const baseSelect=selectOperation;
  selectOperation=function(which){baseSelect(which);syncMode();};
  el('upgradeTargetVersion').addEventListener('input',()=>{targetEdited=!!value('upgradeTargetVersion');});
  const baseMetadata=showInstallerMetadata;
  showInstallerMetadata=function(metadata){baseMetadata(metadata);if(!targetEdited&&numericVersion(metadata?.version||''))el('upgradeTargetVersion').value=metadata.version;};
  if(typeof installerMetadata!=='undefined'&&numericVersion(installerMetadata?.version||''))el('upgradeTargetVersion').value=installerMetadata.version;
  async function populatePackage(){
    if(window.dwDefaultsReady)await window.dwDefaultsReady;
    const url=value('zipUrl');if(operation!=='install'||!url||detailsKey===url)return;
    if(detailsKey!==null){checksumEdited=false;el('packageMd5').value='';if(!targetEdited)el('upgradeTargetVersion').value='';}
    detailsKey=url;const token=++detailsGeneration;detailsBusy=true;packageStatus.textContent='Detecting checksum and DW version…';
    try{
      const data=await api('/api/jenkins/package-details',{zip_url:url});
      if(token!==detailsGeneration||value('zipUrl')!==url)return;
      if(data.package_md5&&!checksumEdited)el('packageMd5').value=data.package_md5;
      if(numericVersion(data.product_version||'')&&!targetEdited)el('upgradeTargetVersion').value=data.product_version;
      packageStatus.textContent='Staging: '+value('stagingDir')+' · '+(value('packageMd5')?'Checksum: '+(data.checksum_source||'provided'):'Checksum unavailable; expand Overrides')+' · '+(value('upgradeTargetVersion')?'DW '+value('upgradeTargetVersion'):'Version unavailable; expand Overrides');
      overrides.open=!value('packageMd5')||!value('upgradeTargetVersion');
    }catch(error){if(token===detailsGeneration){packageStatus.textContent='Automatic package details unavailable. Expand Overrides for missing values.';overrides.open=true;detailsKey=null;}}
    finally{if(token===detailsGeneration)detailsBusy=false;}
  }
  const baseRefresh=refreshInstallerMetadata;
  refreshInstallerMetadata=function(){const result=baseRefresh();populatePackage().catch(()=>{});return result;};
  document.addEventListener('dw-defaults-loaded',()=>populatePackage().catch(()=>{}));
  const baseOptions=installOptions;
  installOptions=function(){
    const options=baseOptions();options.installation_mode=isUpgrade()?'upgrade':'install';
    if(isUpgrade())Object.assign(options,{upgrade_target_version:value('upgradeTargetVersion'),upgrade_from_version:value('upgradeFromVersion'),upgrade_backup_reference:value('upgradeBackupReference'),
      unattended:false,replace_drives:false,map_package_drives_to_c:false,apply_root_grant:false,cleanup_staging:false,
      varfile_overrides:'',install_chrome:false,install_heidisql:false,install_notepadpp:false,preserve_generated_secrets:true});
    return options;
  };
  function validateUpgrade(){
    if(detailsBusy)throw Error('Package details are being detected. Please wait.');
    if(!value('packageMd5')||!value('upgradeTargetVersion'))overrides.open=true;
    if(!value('upgradeBackupReference'))backupDetails.open=true;
    if(!numericVersion(value('upgradeTargetVersion')))throw Error('Choose the package and enter its target DW product version, for example 3.4.4.');
    if(!inspection||inspection.key!==fingerprint())throw Error('Step 1: check the installed versions on the current VM selection before upgrading.');
    if(inspection.versions.length!==1)throw Error('The selected VMs have different installed versions. Review the deployment and upgrade matching versions together.');
    if(!newer(value('upgradeTargetVersion'),inspection.versions[0]))throw Error('Choose a DW product version newer than the installed version.');
    if(!/^[a-fA-F0-9]{32}$/.test(value('packageMd5')))throw Error('Step 2: supply the target package MD5.');
    if(!value('upgradeBackupReference'))throw Error('Step 3: record the database/configuration backup or VM snapshot reference.');
  }
  const baseStart=startBatch;
  const baseNavigate=navigate;
  navigate=function(step){
    if(step===2&&operation==='install'&&isUpgrade()){try{validateTargets();validateUpgrade();}catch(error){return message(error.message);}}
    return baseNavigate(step);
  };
  startBatch=async function(which){
    if(window.dwDefaultsReady)await window.dwDefaultsReady;
    if(which==='install'&&isUpgrade()){try{validateTargets();validateUpgrade();}catch(error){return message(error.message);}}
    return baseStart(which);
  };
  const baseReview=renderReview;
  renderReview=function(){
    baseReview();if(operation!=='install'||!isUpgrade())return;
    const operationLabel=el('review').querySelector('.review-meta strong');if(operationLabel)operationLabel.textContent='Upgrade existing DoseWatch';
    for(const row of el('review').querySelectorAll('.review-meta > span'))if(row.firstChild?.textContent==='Data')row.querySelector('strong').textContent='Retain existing data and settings';
    const note=document.createElement('div');note.className='note';
    const title=document.createElement('b');title.textContent='Upgrade to DW '+(value('upgradeTargetVersion')||'—');note.append(title);
    const details=document.createElement('p');details.textContent=inspection&&inspection.key===fingerprint()?inspection.results.map(info=>info.host+': '+info.version+' → '+value('upgradeTargetVersion')).join(' · '):'Installed-version check required for the selected VMs.';note.append(details);
    const backup=document.createElement('p');backup.textContent='Backup: '+(value('upgradeBackupReference')||'Required');note.append(backup);el('review').prepend(note);
    el('reviewExecutionNote').textContent='Keep an active RDP session with the selected Windows login. Confirm upgrade mode in the vendor wizard. Existing database/configuration are retained; readiness checks follow.';
  };
  el('inspectUpgrade').onclick=async()=>{
    const button=el('inspectUpgrade');button.disabled=true;
    try{
      if(window.dwDefaultsReady)await window.dwDefaultsReady;
      validateTargets();const key=fingerprint(),token=++generation,list=targets();inspection=null;el('upgradeFromVersion').value='';
      el('upgradeInspectStatus').textContent='Checking installed versions on '+list.length+' VM(s)…';
      const results=[];
      for(const target of list){const info=await api('/api/vm/installation',{host:target.host,username:target.username,password:target.password,role:target.role,install_root:value('installRoot'),staging_dir:value('stagingDir'),backup_dir:el('manualBackup')?.value.trim()||''});if(!numericVersion(info.version||''))throw Error('The installed DW product version could not be detected.');results.push({...info,host:target.host});}
      if(token!==generation||key!==fingerprint())return;
      const versions=[...new Set(results.map(result=>result.version))];inspection={key,results,versions};
      const backups=[...new Set(results.map(result=>result.backup_reference).filter(Boolean))];
      if(!backupEdited&&backups.length===1&&results.every(result=>result.backup_reference)){el('upgradeBackupReference').value=backups[0];backupDetails.open=false;summary.textContent='Detected backup: '+backups[0]+'. Confirm this backup is suitable for the upgrade.';}
      else if(!value('upgradeBackupReference')){backupDetails.open=true;summary.textContent='No common backup was found. Provide the actual backup or snapshot reference.';}
      el('upgradeFromVersion').value=versions.length===1?versions[0]:'';
      el('upgradeInspectStatus').textContent=results.map(info=>info.host+' · DW '+info.version).join(' | ')+(versions.length>1?' · Different installed versions: review the VM selection.':' · Ready to select the target package.');
    }catch(error){inspection=null;el('upgradeInspectStatus').textContent=error.message;}finally{button.disabled=false;}
  };
  syncMode();
  populatePackage().catch(()=>{});
})();
