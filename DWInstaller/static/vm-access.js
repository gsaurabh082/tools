'use strict';
(() => {
  const el=id=>document.getElementById(id),val=id=>el(id).value.trim();
  const status=text=>el('vmAccessStatus').textContent=text;
  const validHost=host=>/^[A-Za-z0-9][A-Za-z0-9.-]*$/.test(host);
  function host(){const value=val('accessHost');if(!validHost(value))throw Error('Select a valid VM IP or hostname.');return value;}
  function port(id){const defaults=window.dwSavedDefaults?.sections,fields={accessDwPort:['verify','dw_port',8080],accessDlPort:['verify','dl_port',9080],accessDbPort:['database','port',3306]},[section,key,builtin]=fields[id];const value=Number(val(id)||defaults?.[section]?.[key]||builtin);if(!Number.isInteger(value)||value<1||value>65535)throw Error('Enter a valid port between 1 and 65535.');return value;}
  const panel=el('vmAccessDialog');
  // Bind navigation independently of optional header buttons and layout helpers.
  document.addEventListener('click',event=>{
    if(!event.target.closest?.('#navVmAccess,#mainVmAccess'))return;
    event.preventDefault();
    open().catch(error=>status(error.message));
  });
  const loginPicker=document.createElement('div');loginPicker.className='field';
  loginPicker.innerHTML='<label for="accessReadLogin">Windows account to read this VM</label><select id="accessReadLogin"><option value="">Choose saved Windows login</option></select><button id="accessRefreshReadLogins" type="button" class="link-button">Refresh saved logins</button><p id="accessReadLoginInfo" class="helper" role="status"></p>';
  el('accessLoadCredentials').before(loginPicker);
  const accountKey=name=>String(name||'').trim().toLowerCase().replace(/^\.\\/,'');
  let readLoginEpoch=0;
  function chooseReadLogin(){
    const choice=val('accessReadLogin'),select=el('accessReadLogin'),option=[...select.querySelectorAll('option')].find(item=>item.value===choice);
    el('accessWindowsPassword').value='';
    if(choice.startsWith('saved:'))el('accessWindowsUser').value=choice.slice(6);
    const needsPassword=choice==='manual:'||option?.dataset.saved==='false';
    if(needsPassword){const details=el('accessWindowsUser').closest('details');if(details)details.open=true;el(choice==='manual:'?'accessWindowsUser':'accessWindowsPassword').focus();}
    el('accessReadLoginInfo').textContent=choice==='manual:'?'Enter the Windows username and password in Windows login above.':choice?'Read will use '+choice.slice(6)+' on '+val('accessHost')+'. '+(needsPassword?'Enter its Windows password above.':'Its matching saved password will be used unless you enter an override above.'):'Choose the Windows account before reading.';
  }
  async function loadReadLogins(){
    const token=++readLoginEpoch,select=el('accessReadLogin'),previous=select.value,selectedHost=val('accessHost');select.disabled=true;
    try{const data=await api('/api/credentials');if(token!==readLoginEpoch||selectedHost!==val('accessHost'))return;
      const sources=el('accessCredentialSource'),recorded=[...sources.querySelectorAll('option')].find(item=>item.value===sources.value)?.dataset.user||'',logins=[...(data.logins||[])];
      if(recorded&&!['null','undefined'].includes(recorded)&&!logins.some(item=>accountKey(item.username)===accountKey(recorded)))logins.unshift({username:recorded,has_password:false});
      select.textContent='';const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='Choose saved Windows login';select.append(placeholder);
      for(const login of logins){const option=document.createElement('option');option.value='saved:'+login.username;option.dataset.saved=String(!!login.has_password);option.textContent=login.username+' · '+(login.has_password?'password saved':'password required')+(accountKey(login.username)===accountKey(recorded)?' · installation account':'');select.append(option);}
      const manual=document.createElement('option');manual.value='manual:';manual.textContent='Use another Windows account…';select.append(manual);
      const recommended=logins.find(item=>accountKey(item.username)===accountKey(recorded));select.value=previous&&[...select.querySelectorAll('option')].some(item=>item.value===previous)?previous:recommended?'saved:'+recommended.username:'';chooseReadLogin();
    }catch(error){if(token===readLoginEpoch){select.value='';el('accessReadLoginInfo').textContent='Could not load saved accounts. '+error.message;}}
    finally{if(token===readLoginEpoch)select.disabled=false;}
  }
  el('accessReadLogin').addEventListener('change',chooseReadLogin);el('accessRefreshReadLogins').onclick=loadReadLogins;
  let epoch=0, expiry=null, helper=false;
  let windowsUserOverridden=false,autoWindowsUser='';
  el('accessWindowsUser').addEventListener('input',()=>{windowsUserOverridden=!!val('accessWindowsUser');});
  function exportLogin(option){
    const typed=val('accessWindowsUser'),configured=window.dwSavedDefaults?.windows?.username||'';
    if(windowsUserOverridden||(typed&&typed!==configured&&typed!==autoWindowsUser))return typed;
    return option?.dataset.user||typed;
  }
  function syncExportLogin(){
    const select=el('accessCredentialSource'),option=[...select.querySelectorAll('option')].find(item=>item.value===select.value);
    const username=exportLogin(option);
    if(!windowsUserOverridden&&username){el('accessWindowsUser').value=username;autoWindowsUser=username;}
  }
  const clearApps=()=>{epoch++;loadedEntries=[];clearTimeout(expiry);for(const id of ['accessAppPassword','accessDlPassword','accessDbPassword'])el(id).value='';el('accessCredentialRows').textContent='';};
  const armExpiry=()=>{clearTimeout(expiry);expiry=setTimeout(clearApps,60000);};
  for(const id of ['accessAppPassword','accessDlPassword'])el(id).addEventListener('input',armExpiry);
  window.addEventListener('message',event=>{
    if(event.source!==window||event.origin!==window.location.origin||event.data?.channel!=='dw-login-helper')return;
    if(event.data.type==='ready'){helper=true;el('accessHelperStatus').textContent='Chrome helper connected. Login fields will be filled; you submit the form.';}
    if(event.data.type==='result')status(event.data.ok?'Login helper opened the application. Approve VM access if prompted.':'Login helper: '+(event.data.error||'Could not open application.'));
  });
  window.postMessage({channel:'dw-login-tool',type:'hello'},window.location.origin);
  async function sources(){
    clearApps();const token=epoch, selected=val('accessHost');el('accessCredentialSource').textContent='';
    el('accessCredentialStatus').textContent='Loading installation sources…';
    if(!validHost(selected))return;
    try{const data=await api('/api/vm/credential-sources?host='+encodeURIComponent(selected));if(token!==epoch||selected!==val('accessHost'))return;
      for(const source of data.sources){const option=document.createElement('option');option.value=source.job_id;option.textContent=(source.version||'DW')+' · '+source.status+' · '+(source.path||'No export recorded');option.dataset.state=source.state;option.dataset.user=source.windows_username;el('accessCredentialSource').append(option);}
      syncExportLogin();
      await loadReadLogins();
      el('accessCredentialStatus').textContent='DW 3.4.3 and earlier have no generated secrets.json. Enter the current application logins above. Newer versions can load their recorded export.';
    }catch(error){if(token===epoch)el('accessCredentialStatus').textContent=error.message;}
  }
  el('accessHost').addEventListener('input',clearApps);
  el('accessHost').addEventListener('input',()=>{readLoginEpoch++;el('accessReadLogin').value='';el('accessWindowsPassword').value='';el('accessReadLoginInfo').textContent='Choose the VM, then select a Windows login.';});
  el('accessHost').addEventListener('change',sources);
  el('accessCredentialSource').addEventListener('change',clearApps);
  el('accessCredentialSource').addEventListener('change',syncExportLogin);
  el('accessCredentialSource').addEventListener('change',loadReadLogins);
  // Entries from the last secrets.json read; memory only, cleared with the password fields.
  let loadedEntries=[];
  const eligible={dw:/^(serphy|admin|administrator)$/i,dl:/^(serphy|admin|administrator)$/i,db:/^root$/i};
  function pickEntry(kind,typedUser){
    const pool=loadedEntries.filter(e=>eligible[kind].test(e.user||''));
    const hint={dw:/dosewatch|\bdw\b/i,dl:/datalink|serphylink|\blink\b/i,db:/mysql|maria|database|\bdb\b/i}[kind];
    const text=e=>[e.component,e.label].join(' ');
    return pool.find(e=>typedUser&&e.user.toLowerCase()===typedUser.toLowerCase()&&hint.test(text(e)))||pool.find(e=>hint.test(text(e)))||pool.find(e=>typedUser&&e.user.toLowerCase()===typedUser.toLowerCase())||pool[0]||null;
  }
  // Fill only blank password fields so anything typed by hand is never overwritten.
  function autoFill(){
    let filled=0;
    for(const [kind,userId,passwordId] of [['dw','accessAppUser','accessAppPassword'],['dl','accessDlUser','accessDlPassword'],['db','accessDbUser','accessDbPassword']]){
      if(el(passwordId).value)continue;
      const entry=pickEntry(kind,val(userId));if(!entry)continue;
      if(!val(userId))el(userId).value=entry.user;
      else if(val(userId).toLowerCase()!==entry.user.toLowerCase())continue;
      el(passwordId).value=entry.password;if(kind==='db')el('accessUseDbDefault').checked=false;filled++;
    }
    if(filled)armExpiry();return filled;
  }
  async function loadExport(auto=false){
    if(!auto)clearApps();const token=epoch, selected=host(), select=el('accessCredentialSource'),job=select.value;
    if(!job)throw Error('No installation export (secrets.json) recorded for this VM. Enter the logins manually.');
    const choice=val('accessReadLogin'),username=choice==='manual:'?val('accessWindowsUser'):choice.startsWith('saved:')?choice.slice(6):'',password=el('accessWindowsPassword').value,button=el('accessLoadCredentials');
    if(el('accessReadLogin').disabled||!username)throw Error('Choose the Windows account to use before reading secrets.json.');
    button.disabled=true;
    try{el('accessCredentialStatus').textContent='Reading credential export using '+username+'…';
      const request=api('/api/jobs/'+encodeURIComponent(job)+'/secrets',{host:selected,username,password});el('accessWindowsPassword').value='';
      const data=await request;
      if(token!==epoch||selected!==val('accessHost')||panel.hidden)return 0;
      loadedEntries=(data.entries||[]).map(e=>({...e}));
      el('accessCredentialRows').textContent='';
      for(const entry of data.entries||[]){
        const row=document.createElement('div');row.className='field';
        const label=document.createElement('label');label.textContent=[entry.component,entry.user,entry.host,entry.label].filter(Boolean).join(' · ');
        const input=document.createElement('input');input.type='password';input.readOnly=true;input.value=entry.password;
        row.append(label,input);
        const reveal=document.createElement('button');reveal.type='button';reveal.className='button secondary';reveal.textContent='Show';reveal.onclick=()=>{input.type=input.type==='password'?'text':'password';reveal.textContent=input.type==='password'?'Show':'Hide';};row.append(reveal);
        const uses=entry.user.toLowerCase()==='root'?[['Use for DB','accessDbUser','accessDbPassword']]:/^(serphy|admin|administrator)$/i.test(entry.user)?[['Use for DW','accessAppUser','accessAppPassword'],['Use for DataLink','accessDlUser','accessDlPassword']]:[];
        for(const [title,userId,passwordId] of uses){
          const useButton=document.createElement('button');useButton.type='button';useButton.className='button secondary';useButton.textContent=title;
          useButton.onclick=()=>{el(userId).value=entry.user;el(passwordId).value=input.value;if(userId==='accessDbUser')el('accessUseDbDefault').checked=false;armExpiry();};row.append(useButton);
        }
        el('accessCredentialRows').append(row);
      }
      const filled=autoFill();armExpiry();
      el('accessCredentialStatus').textContent='Loaded '+(data.entries||[]).length+' accounts from secrets.json and filled '+filled+' password(s). Passwords clear after 60 seconds.';
      return filled;
    }finally{button.disabled=false;}
  }
  el('accessLoadCredentials').onclick=async()=>{try{await loadExport(false);}catch(error){el('accessCredentialStatus').textContent=error.message;}};
  // Read secrets.json on demand when a launch needs a password that is still blank.
  // DW 3.4.3 and earlier have no secrets.json: default admin/admin, then Dw@12345 once the first login changed it.
  const legacy=document.createElement('div');legacy.className='field';
  legacy.innerHTML='<label for="accessLegacyLogin">Login for DW 3.4.3 and earlier (no secrets.json)</label><select id="accessLegacyLogin"><option value="admin">admin / admin (before first login)</option><option value="Dw@12345">admin / Dw@12345 (after first login)</option></select>';
  el('accessFillLogin').closest('label').after(legacy);
  async function ensurePasswords(passwordId,legacyUserId){
    if(el(passwordId).value)return;
    try{await loadExport(true);}catch(error){el('accessCredentialStatus').textContent=error.message;}
    if(el(passwordId).value||!legacyUserId)return;
    el(legacyUserId).value='admin';el(passwordId).value=el('accessLegacyLogin').value;armExpiry();
    status('No secrets.json login found; using the DW 3.4.3 and earlier default login (admin). Change it in the selector if it fails.');
  }
  const recovery=document.createElement('details');
  const heading=document.createElement('summary');heading.textContent='Readiness diagnostics and recovery';recovery.append(heading);
  const note=document.createElement('p');note.className='helper';note.textContent='Check services, duplicate DW processes, deployment and web responses. Restart recovery stops only verified DoseWatch processes and starts its service; application data is retained. Finish or terminate active VM operations before recovery.';recovery.append(note);
  for(const [action,title] of [['readiness','Check readiness'],['restart-dw','Recover duplicate processes / restart DW']]){
    const button=document.createElement('button');button.type='button';button.className='button secondary';button.textContent=title;
    button.onclick=async()=>{button.disabled=true;try{
      const result=await api('/api/vm/recovery',{host:host(),username:val('accessWindowsUser'),password:el('accessWindowsPassword').value,action});
      el('accessWindowsPassword').value='';status('Recovery operation started. Follow its steps and log in Current status.');
      const link=document.createElement('a');link.href='/?batch='+encodeURIComponent(result.id);link.textContent=' Open recovery progress';el('vmAccessStatus').append(link);
    }catch(error){status(error.message);}finally{button.disabled=false;}};recovery.append(button);
  }
  panel.append(recovery);
  document.querySelector('main').append(panel);
  async function open(hostname=''){
    if(hostname)el('accessHost').value=hostname;
    el('accessDbHost').value='';
    try{if(typeof navigate==='function')navigate(0);}catch(error){console.error('Could not reset deployment navigation.',error);}
    document.body.classList.remove('vm-tools-view','manual-view');
    document.body.dataset.workspaceView='access';
    const menu=el('navVmAccess');if(menu){menu.classList.add('selected');menu.setAttribute('aria-current','page');}
    panel.hidden=false;document.dispatchEvent(new window.Event('dw-access-open'));status('Choose RDP, DoseWatch, DataLink, or DB connection.');
    try{
      const data=await api('/api/vms');el('accessKnownHosts').textContent='';
      if(!val('accessHost')&&el('accessHost').dataset.addressEdited!=='true'&&data.vms.length===1)el('accessHost').value=data.vms[0].host;
      for(const vm of data.vms){const option=document.createElement('option');option.value=vm.host;option.label=vm.label||vm.host;el('accessKnownHosts').append(option);}
      await sources();
    }catch(e){status(e.message);}
  }
  const clear=()=>{clearApps();el('accessWindowsPassword').value='';};
  document.addEventListener('dw-access-leave',clear);
  document.addEventListener('click',event=>{const button=event.target.closest('.vm-access');if(button)open(button.dataset.host);});
  for(const [id,portId,path] of [['accessDoseWatch','accessDwPort','DoseWatch'],['accessDataLink','accessDlPort','SerphyLink']]){
    el(id).onclick=async()=>{try{
      const url=(el('accessHttps').checked?'https':'http')+'://'+host()+':'+port(portId)+'/'+path;
      const isDw=id==='accessDoseWatch';
      if(el('accessFillLogin').checked&&helper)await ensurePasswords(isDw?'accessAppPassword':'accessDlPassword',isDw?'accessAppUser':'accessDlUser');
      const username=val(isDw?'accessAppUser':'accessDlUser'),password=el(isDw?'accessAppPassword':'accessDlPassword').value;
      if(el('accessFillLogin').checked&&password){
        if(!helper)throw Error('Chrome login helper is not connected. Enable it using the instructions below, or turn off Fill login to open normally.');
        if(!username)throw Error('Enter the application username.');
        window.postMessage({channel:'dw-login-tool',type:'launch',url,username,password},window.location.origin);status('Opening application with the Chrome login helper…');return;
      }
      const tab=window.open(url,'_blank','noopener,noreferrer');status('Opening '+url+'. If no tab appeared, allow pop-ups for this local tool.');
    }catch(e){status(e.message);}};
  }
  el('accessRdp').onclick=async()=>{
    const button=el('accessRdp');button.disabled=true;
    try{
      const body={host:host(),username:val('accessWindowsUser'),password:el('accessWindowsPassword').value};
      const request=api('/api/integrations/rdp',body);el('accessWindowsPassword').value='';
      status('Opening the Windows RDP client…');const result=await request;
      status('RDP launched using '+result.source+'. Complete any Windows login prompt.');
    }catch(e){status(e.message);}finally{button.disabled=false;}
  };
  el('accessDatabaseConnect').onclick=async()=>{
    const button=el('accessDatabaseConnect');let tab=null;button.disabled=true;
    try{
      await ensurePasswords('accessDbPassword');
      const dbHost=val('accessDbHost')||host();if(!validHost(dbHost))throw Error('Enter a valid database VM address.');
      const body={host:dbHost,port:port('accessDbPort'),user:val('accessDbUser'),password:el('accessDbPassword').value,database:val('accessDatabase'),use_default_password:el('accessUseDbDefault').checked};
      tab=window.open('about:blank','_blank');if(tab)tab.opener=null;
      const request=api('/api/integrations/database',body);el('accessDbPassword').value='';
      status('Opening local-setup DB Manager and testing the database login…');const result=await request;
      if(tab)tab.location.href=result.url;
      status(result.message);
      const link=document.createElement('a');link.href=result.url;link.target='_blank';link.rel='noopener noreferrer';link.textContent=' Open DB Manager ↗';el('vmAccessStatus').append(link);
    }catch(e){if(tab)tab.close();status(e.message);}finally{button.disabled=false;}
  };
  // Reuse the existing controls and handlers in a clearer connection workspace.
  (()=>{
    const original=[...panel.children],heading=panel.querySelector('.section-heading');
    const appHeading=original.find(node=>node.tagName==='H3'&&node.textContent==='Application login');
    const dbHeading=original.find(node=>node.tagName==='H3'&&node.textContent.includes('Connect database'));
    if(!heading||!appHeading||!dbHeading)return;
    const appIntro=appHeading.nextElementSibling,dbIntro=dbHeading.nextElementSibling;
    panel.classList.add('access-refined');heading.querySelector('p').textContent='Access your Windows desktop, applications and database.';
    const hostField=el('accessHost').closest('.field');hostField.classList.add('access-target');hostField.querySelector('label').textContent='Choose your VM';
    const hostHelp=document.createElement('p');hostHelp.className='helper';hostHelp.textContent='Select a saved IP or enter a hostname. Connections below use this VM.';hostField.append(hostHelp);
    const settings=el('accessWindowsUser').closest('details');settings.classList.add('access-settings');settings.querySelector('summary').textContent='Windows login & connection settings';
    const actions=panel.querySelector('.access-buttons');actions.classList.add('access-launchers');
    const icons={desktop:'<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 21h8m-4-5v5"/>',app:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',link:'<path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2m2 6a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2"/>'};
    for(const [id,title,description,icon] of [['accessRdp','Remote desktop','Open Windows RDP','desktop'],['accessDoseWatch','DoseWatch','Open the application','app'],['accessDataLink','DataLink','Open the application','link']]){
      el(id).innerHTML='<span class="access-launch-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">'+icons[icon]+'</svg></span><span class="access-launch-copy"><strong>'+title+'</strong><small>'+description+'</small></span><span class="access-launch-arrow" aria-hidden="true">↗</span>';
    }
    const grid=document.createElement('div');grid.className='access-content-grid';panel.append(grid);
    function card(title,description){const section=document.createElement('section');section.className='access-section';const h=document.createElement('h3');h.textContent=title;const p=document.createElement('p');p.className='helper access-section-intro';p.textContent=description;section.append(h,p);grid.append(section);return section;}
    const apps=card('Application logins','Add login details, then open DoseWatch or DataLink above. Passwords clear after 60 seconds.');
    const database=card('Database connection','Uses the selected VM by default. Choose the database VM for a distributed setup.');
    const exportSection=el('accessCredentialSource').closest('details');exportSection.classList.add('access-disclosure');exportSection.querySelector('summary').textContent='Load saved application passwords from an installation';
    exportSection.querySelector('summary').after(appIntro);
    for(const node of original.slice(original.indexOf(appHeading)+1,original.indexOf(dbHeading))){if(node!==appIntro&&node!==exportSection&&!node.classList.contains('divider'))apps.append(node);}
    for(const node of original.slice(original.indexOf(dbHeading)+1)){if(node!==dbIntro&&node!==el('vmAccessStatus')&&node!==recovery)database.append(node);}
    dbIntro.remove();appHeading.remove();dbHeading.remove();for(const node of original)if(node.classList.contains('divider'))node.remove();
    const dbConnect=el('accessDatabaseConnect');dbConnect.textContent='Connect to database ↗';const dbHelp=dbConnect.nextElementSibling;
    if(dbHelp?.classList.contains('helper')){const details=document.createElement('details'),summary=document.createElement('summary');details.className='access-inline-help';summary.textContent='How the connection works';details.append(summary,dbHelp);database.append(details);}
    for(const node of apps.querySelectorAll(':scope > details'))node.classList.add('access-inline-help');
    recovery.classList.add('access-disclosure');el('vmAccessStatus').classList.add('access-feedback');
    panel.append(heading,hostField,actions,settings,grid,exportSection,recovery,el('vmAccessStatus'));
  })();
})();
