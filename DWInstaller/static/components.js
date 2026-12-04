'use strict';
(() => {
  const el=id=>document.getElementById(id),val=id=>el(id).value.trim();
  let catalog=[],files=[],generation=0,batch=null,timer=null;
  const note=text=>el('componentStatus').textContent=text;
  function option(select,value,label){const item=document.createElement('option');item.value=value;item.textContent=label;select.append(item);}
  function tab(components){el('utilityToolsSection').hidden=components;el('componentToolsSection').hidden=!components;el('otherUtilities').classList.toggle('active',!components);el('otherComponents').classList.toggle('active',components);}
  async function loadTargets(){
    try{const data=await api('/api/vms');el('accessKnownHosts').textContent='';for(const vm of data.vms){const item=document.createElement('option');item.value=vm.host;item.label=vm.label||vm.host;el('accessKnownHosts').append(item);}
      if(!val('componentVm')&&data.vms.length===1)el('componentVm').value=data.vms[0].host;
    }catch(e){note('Saved VM IPs could not be loaded: '+e.message);}
  }
  el('componentUser').setAttribute('list','savedUsers');
  el('otherUtilities').onclick=()=>tab(false);el('otherComponents').onclick=()=>{el('openVmTools').click();tab(true);loadTargets();if(!catalog.length)loadCatalog();};
  async function loadCatalog(){
    try{const data=await api('/api/components');catalog=data.components;el('componentKind').textContent='';for(const item of catalog)option(el('componentKind'),item.id,item.name);await chooseComponent();}
    catch(e){note(e.message+' Restart the tool after the active installation has finished to load component discovery.');}
  }
  async function chooseComponent(){
    const id=++generation,item=catalog.find(c=>c.id===val('componentKind'));
    el('componentProcedure').textContent=item?.procedure||'';el('componentJobLink').hidden=!item?.job_url;
    if(item?.job_url)el('componentJobLink').href=item.job_url;
    el('componentInstall').disabled=true;el('componentBranch').textContent='';el('componentArtifact').textContent='';el('componentUrl').value='';el('componentMd5').value='';
    if(!item?.job_url){note(item?.procedure||'Select a component.');return;}
    note('Loading the separate '+item.name+' job…');
    try{const data=await api('/api/components/branches?component='+encodeURIComponent(item.id));if(id!==generation)return;option(el('componentBranch'),'','Choose component branch');for(const branch of data.branches)option(el('componentBranch'),branch.name,branch.name);note('Choose the matching component release. No build is triggered.');}
    catch(e){if(id===generation)note(e.message);}
  }
  async function chooseBranch(){
    const id=++generation;el('componentArtifact').textContent='';el('componentUrl').value='';el('componentMd5').value='';el('componentInstall').disabled=true;
    if(!val('componentBranch'))return;
    note('Finding successful-build artifacts…');
    try{
      const data=await api('/api/components/artifacts',{component:val('componentKind'),branch:val('componentBranch')});if(id!==generation)return;
      files=data.artifacts;option(el('componentArtifact'),'','Choose installer/package');files.forEach((file,i)=>option(el('componentArtifact'),String(i),file.name+' · #'+file.build));
      note(files.length+' artifacts found. Select the intended package; script bundles do not install the Iguana engine.');
      const zips=files.map((file,index)=>({file,index})).filter(({file})=>/\.zip$/i.test(file.name));
      if(val('componentKind')==='dictionaries'&&zips.length===1){el('componentArtifact').value=String(zips[0].index);chooseArtifact();}
    }catch(e){if(id===generation)note(e.message);}
  }
  function chooseArtifact(){const file=files[Number(val('componentArtifact'))],item=catalog.find(c=>c.id===val('componentKind'));el('componentUrl').value=file&&val('componentArtifact')!==''?file.url:'';el('componentMd5').value='';el('componentInstall').disabled=!!batch||!item?.can_install||!el('componentUrl').value;if(!item?.can_install)note(item?.procedure||'Install procedure not verified.');else note('Package selected. Supply its MD5, target core VM and login, then run the dictionary wizard in RDP.');}
  async function poll(){
    if(!batch)return;
    try{const data=await api('/api/batches/'+encodeURIComponent(batch));const job=data.jobs[0];
      el('componentProgress').textContent='';const p=document.createElement('p');p.textContent=job.host+' · '+job.status+' · '+job.progress+'%';el('componentProgress').append(p);
      for(const step of job.steps){const line=document.createElement('p');line.className='helper';line.textContent=step.label+' · '+step.status;el('componentProgress').append(line);}
      const pre=document.createElement('pre');pre.className='logs';pre.textContent=job.logs.join('\n');el('componentProgress').append(pre);
      if(!['running','queued'].includes(job.status)){note(job.status==='complete'?'Dictionary installer completed. Verify dictionary versions in DoseWatch.':'Dictionary update did not complete. Review the output.');batch=null;sessionStorage.removeItem('dw-dictionary-batch');el('componentInstall').disabled=false;return;}
    }catch(e){note(e.message);if(/not found|restarted/i.test(e.message)){batch=null;sessionStorage.removeItem('dw-dictionary-batch');}}
    if(batch)timer=setTimeout(poll,1500);
  }
  el('componentKind').onchange=chooseComponent;el('componentBranch').onchange=chooseBranch;el('componentArtifact').onchange=chooseArtifact;
  el('componentInstall').onclick=async()=>{
    if(batch)return;
    if(val('componentKind')!=='dictionaries')return note('This component procedure is not verified.');
    if(!/^[a-fA-F0-9]{32}$/.test(val('componentMd5')))return note('Enter the package source’s expected 32-character MD5.');
    if(!el('componentRdpReady').checked)return note('Prepare an active RDP login and check the RDP confirmation.');
    el('componentInstall').disabled=true;
    try{
      const body={host:val('componentVm'),username:val('componentUser'),password:el('componentPassword').value,zip_url:val('componentUrl'),package_md5:val('componentMd5'),target_role:val('componentRole')};
      const result=await api('/api/components/dictionary/install',body);el('componentPassword').value='';batch=result.id;sessionStorage.setItem('dw-dictionary-batch',batch);note('Dictionary update started. Complete the wizard in RDP.');await poll();
    }catch(e){note(e.message);}finally{el('componentInstall').disabled=!!batch;}
  };
  const saved=sessionStorage.getItem('dw-dictionary-batch');if(saved){batch=saved;tab(true);poll();}
})();
