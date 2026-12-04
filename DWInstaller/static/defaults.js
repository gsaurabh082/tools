'use strict';
// Only the server's public defaults projection is read here. Secrets stay server-side.
(() => {
  const el=id=>document.getElementById(id), dirty=new WeakSet(), initial=new WeakMap();
  let writable=null;
  const state=node=>node.type==='checkbox'||node.type==='radio'?node.checked:node.value;
  for(const node of document.querySelectorAll('input,select,textarea'))initial.set(node,state(node));
  const detailsInitial=new WeakMap();for(const node of document.querySelectorAll('details'))detailsInitial.set(node,node.open);
  function edited(event){
    const node=event.target;if(!node.matches?.('input,select,textarea'))return;dirty.add(node);
    if(node.type==='radio'&&node.name)for(const other of document.querySelectorAll('input[type="radio"]'))if(other.name===node.name)dirty.add(other);
  }
  document.addEventListener('input',edited,true);document.addEventListener('change',edited,true);
  document.addEventListener('toggle',event=>dirty.add(event.target),true);
  function set(id,value){
    const node=el(id);if(!node||value===undefined||value===null||!writable?.has(node))return;
    if(node.type==='checkbox'){if(typeof value==='boolean')node.checked=value;return;}
    if(typeof value==='string'||typeof value==='number'||Array.isArray(value))node.value=Array.isArray(value)?value.join('\n'):String(value);
  }
  const fields={
    install:{staging_dir:'stagingDir',install_root:'installRoot',data_dir:'dataDir',jms_dir:'jmsDir',esb_dir:'esbDir',system_id:'systemId',serial_number:'serialNo',package_md5:'packageMd5',secrets_path:'secretsPath',resume_from:'resumeFrom',preserve_generated_secrets:'preserveGeneratedSecrets',apply_root_grant:'rootGrant',mysql_path:'mysqlPath',mysql_host:'mysqlHost',mysql_port:'mysqlPort',current_root_has_no_password:'currentRootNone',cleanup_staging:'cleanupStage',allow_untrusted_cert:'allowUntrusted',force_download:'forceDownload',replace_drives:'replaceDrives',unattended:'unattended',install_chrome:'installChrome',install_heidisql:'installHeidiSQL',install_notepadpp:'installNotepadPP',installation_mode:'installationMode',upgrade_target_version:'upgradeTargetVersion'},
    uninstall:{install_root:'uninstallRoot',uninstaller_path:'uninstallerPath',data_paths:'dataPaths',remove_database_components:'removeDatabaseComponents',remove_legacy_components:'removeLegacyComponents',remove_environment_variables:'removeEnvironmentVariables',external_data_paths:'externalDataPaths'},
    manual:{version:'manualVersion',profile:'manualProfile',noise_score:'manualNoise',install_root:'manualRoot',staging_dir:'manualStage',data_dir:'manualData',jms_dir:'manualJms',backup_dir:'manualBackup',checks_engine_dir:'manualEngineDir',package_md5:'manualEngineMd5',my_ini:'manualIni',mysql_path:'manualMysql',db_user:'manualDbUser',use_saved_db_password:'manualUseDbSaved',core_servers:'manualCoreCount',link_servers:'manualLinkCount',max_connections:'manualMaxConnections',manual_entry_port:'manualEntryPort',dw_port:'manualDwPort',dl_port:'manualDlPort',db_port:'manualDbPort',https:'manualHttps',delayed_start:'manualEntryDelayed',username:'manualUser'},
    command:{shell:'commandShell',working_directory:'commandFolder',timeout_seconds:'commandTimeout'}
  };
  const secretFields={
    password:['password','quickVmPassword','manualPassword','componentPassword','accessWindowsPassword'],
    license_key:['license'],serphy_password:['serphy'],admin_password:['adminPassword'],
    current_root_password:['currentRoot'],new_root_password:['newRoot','manualDbPassword','accessDbPassword'],
    db_password:['manualDbPassword','accessDbPassword'],varfile_overrides:['varOverrides'],
    zip_url:['zipUrl'],checks_engine_zip_url:['manualEngineUrl']
  };
  function available(secrets,key){
    if(secrets[key]===true)return true;
    for(const section of ['windows','install','manual','database'])if(secrets[section+'.'+key]===true||secrets[section]?.[key]===true)return true;
    return false;
  }
  function apply(data){
    writable=new WeakSet([...document.querySelectorAll('input,select,textarea')].filter(node=>!dirty.has(node)&&state(node)===initial.get(node)));
    const sections=data.sections||{}, database=sections.database||{},verify=sections.verify||{},ui=sections.ui||{};
    for(const id of ['username','quickVmUsername','manualUser','componentUser','accessWindowsUser'])set(id,data.windows?.username);
    for(const [key,ids] of Object.entries({port:['accessDbPort','mysqlPort','manualDbPort'],user:['accessDbUser','manualDbUser'],database:['accessDatabase'],use_default_password:['accessUseDbDefault','manualUseDbSaved']}))for(const id of ids)set(id,database[key]);
    for(const [key,ids] of Object.entries({dw_port:['accessDwPort','manualDwPort'],dl_port:['accessDlPort','manualDlPort'],https:['accessHttps','manualHttps']}))for(const id of ids)set(id,verify[key]);
    // A workflow-specific value takes precedence over the shared connection default.
    for(const [section,map] of Object.entries(fields))for(const [key,id] of Object.entries(map))set(id,sections[section]?.[key]);
    const disposition=sections.uninstall?.data_disposition;
    if(typeof disposition==='string'){
      const group=[...document.querySelectorAll('input[name="dataDisposition"]')];
      if(group.some(node=>node.value===disposition)&&group.every(node=>!dirty.has(node)&&state(node)===initial.get(node)))for(const node of group)node.checked=node.value===disposition;
    }
    const tools=sections.tools||{};
    for(const id of ['toolsTimeout','quickToolsTimeout'])set(id,tools.timeout_seconds);
    if(Array.isArray(tools.packages))for(const [name,ids] of Object.entries({chrome:['toolsChrome','quickChrome'],heidisql:['toolsHeidi','quickHeidi'],notepadpp:['toolsNotepad','quickNotepad'],winrar:['quickWinrar']}))for(const id of ids)set(id,tools.packages.includes(name));
    set('prerequisites',ui.prerequisites);
    for(const [key,node] of [['manual_checklist_open',el('manualChecklistTitle')?.closest('details')],['post_checks_open',document.querySelector('.post-checks')]])if(node&&typeof ui[key]==='boolean'&&!dirty.has(node)&&node.open===detailsInitial.get(node))node.open=ui[key];
    for(const [key,ids] of Object.entries(secretFields))if(available(data.secrets||{},key))for(const id of ids){const node=el(id);if(node){node.dataset.savedDefaultAvailable='true';node.placeholder='Saved default available; leave blank to use it';}}
    window.dwSavedDefaults=data;
    if(data.read_only_preview){const notice=document.createElement('p');notice.className='note';notice.id='previewNotice';notice.textContent='UI preview · VM changes are disabled. The managed tool is continuing its current operation.';document.querySelector('main')?.prepend(notice);}
    document.dispatchEvent(new window.CustomEvent('dw-defaults-loaded',{detail:data}));
    return data;
  }
  const originalApi=api;
  let pending=true,failure=null;
  function error(){
    const text='Saved defaults could not be loaded. Restart the updated tool after its active operation finishes, then refresh.';
    const node=el('message');if(node){node.textContent=text;node.hidden=false;node.setAttribute('role','alert');}
    return Error(text);
  }
  window.dwDefaultsReady=Promise.resolve().then(()=>originalApi('/api/defaults')).then(apply).catch(()=>{failure=error();throw failure;}).finally(()=>{pending=false;});
  window.dwDefaultsReady.catch(()=>{}); // Actions below surface the same error when needed.
  api=async function(url,body){
    if(body&&url!=='/api/installer-metadata'&&!url.startsWith('/api/credentials'))await window.dwDefaultsReady;
    return originalApi(url,body);
  };
  const actions='#startOperation,#checkServers,#quickInstallTools,#accessRdp,#accessDoseWatch,#accessDataLink,#accessDatabaseConnect,#componentInstall,#inspectUpgrade,#submitResumeOperation,[data-next],[data-manual-action],[data-manual-apply]';
  document.addEventListener('click',event=>{
    const target=event.target.closest?.(actions);if(!target||(!pending&&!failure))return;
    event.preventDefault();event.stopImmediatePropagation();
    if(failure){error();return;}
    window.dwDefaultsReady.then(()=>{if(target.isConnected&&!target.disabled)target.click();}).catch(()=>error());
  },true);
  document.addEventListener('submit',event=>{
    if(event.target.id!=='quickToolsForm'||(!pending&&!failure))return;
    event.preventDefault();event.stopImmediatePropagation();const form=event.target;
    if(failure){error();return;}
    window.dwDefaultsReady.then(()=>form.dispatchEvent(new window.Event('submit',{bubbles:true,cancelable:true}))).catch(()=>error());
  },true);
})();
