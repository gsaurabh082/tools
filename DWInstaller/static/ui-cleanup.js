'use strict';
// Presentation only: keep existing controls, handlers and active job polling intact.
(() => {
  const el=id=>document.getElementById(id);
  const paths={deploy:'M3 4h18v13H3z M8 21h8 M12 17v4',status:'M4 19V9 M10 19V4 M16 19v-7 M22 19H2',vms:'M3 3h18v7H3z M3 14h18v7H3z M7 6h.01 M7 17h.01',access:'M14 3h7v7 M21 3l-9 9 M10 5H3v16h16v-7',history:'M3 11a9 9 0 1 1 2 7 M3 4v7h7 M12 7v5l3 2',tools:'M14 6l4 4 M6 18l5-5 M20 3a6 6 0 0 0-7 7L3 20l1 1 10-10a6 6 0 0 0 7-7l-4 4-3-3z',guide:'M4 3h7c2 0 3 1 3 3v15c0-2-1-3-3-3H4z M14 6c0-2 1-3 3-3h4v15h-4c-2 0-3 1-3 3'};
  function navLabel(id,title,icon){
    const button=el(id);if(!button)return;
    const count=button.querySelector('#runCount');
    button.textContent='';button.classList.add('nav-item');
    button.insertAdjacentHTML('afterbegin','<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+paths[icon]+'"/></svg>');
    const label=document.createElement('span');label.className='nav-text';label.textContent=title;button.append(label);
    if(count){count.hidden=true;button.append(count);}
    button.title=title;
  }
  const sidebar=document.querySelector('.sidebar');
  sidebar.insertBefore(el('mainStatus'),el('navVmAccess'));
  sidebar.insertBefore(el('mainVms'),el('navVmAccess'));
  navLabel('navDeploy','Deployments','deploy');navLabel('mainStatus','Current status','status');
  navLabel('mainVms','VMs','vms');navLabel('navVmAccess','Connect to VM','access');
  navLabel('navHistory','History','history');navLabel('navVmTools','Other tools','tools');navLabel('navGuide','Installation guide','guide');
  el('mainInstall').textContent='Install';el('mainUninstall').textContent='Uninstall';
  document.querySelector('.page-heading>.muted')?.remove();
  const description=document.querySelector('.page-heading .muted');if(description)description.textContent='Deploy, verify and manage your Windows VMs.';
  const headings=[['0','Target servers','Choose your VMs and Windows login.'],['1','Installation settings','Select the package and review the required settings.'],['2','Review deployment','Check the targets and execution order before starting.']];
  for(const [index,title,subtitle] of headings){const panel=document.querySelector('[data-panel="'+index+'"]');panel.querySelector('h2').textContent=title;const p=panel.querySelector('.section-heading p');if(p)p.textContent=subtitle;}
  for(const panel of document.querySelectorAll('.wizard-panel'))panel.querySelector('.section-number')?.setAttribute('aria-hidden','true');
  function disclosure(node,id,title,open=false){
    if(!node)return null;
    const details=document.createElement('details');details.id=id;details.className='clean-disclosure';details.open=open;
    const summary=document.createElement('summary');summary.textContent=title;details.append(summary);node.before(details);details.append(node);
    return details;
  }
  const details=disclosure(document.querySelector('.deployment-details'),'statusDetails','Installer paths & passwords');
  details?.addEventListener('toggle',()=>{if(!details.open&&typeof hideAllSecretViews==='function')hideAllSecretViews();});
  function groupStatusCards(){
    const seen=new Set(),seenFiles=new Set();
    for(const card of el('operationDetails').children){
      if(!card.classList.contains('status-card'))continue;
      if(!card.querySelector('.clean-status-files')){
        const files=document.createElement('details');files.className='clean-status-files';
        const summary=document.createElement('summary');summary.textContent='Files & passwords';files.append(summary);
        for(const node of card.querySelectorAll('.artifact-paths,.secret-controls'))files.append(node);
        files.addEventListener('toggle',()=>{if(!files.open&&typeof hideSecretView==='function')hideSecretView(card);});
        card.append(files);
      }
      const host=card.querySelector('.job-host')?.textContent.trim().toLowerCase();
      const tag=card.querySelector('.status-tag');
      const active=tag?.classList.contains('running')||tag?.classList.contains('queued');
      const hasFiles=card.querySelector('.artifact-paths')?.children.length>0;
      const keepFiles=!!host&&hasFiles&&!seenFiles.has(host);
      if(host&&hasFiles)seenFiles.add(host);
      const hidden=!!host&&seen.has(host)&&!active&&!keepFiles;
      if(card.hidden!==hidden)card.hidden=hidden;
      if(host)seen.add(host);
    }
  }
  if(typeof window.MutationObserver==='function')new window.MutationObserver(groupStatusCards).observe(el('operationDetails'),{childList:true});
  groupStatusCards();
  const targetPicker=disclosure(document.querySelector('.manual-targets'),'manualTargetPicker','Targets & Windows login',true);
  const manualChecklist=el('manualChecklistTitle')?.closest('details');if(manualChecklist)manualChecklist.open=false;
  const inlineOperation=document.querySelector('.operation-toggle[aria-label="Operation"]');if(inlineOperation)inlineOperation.hidden=true;
  const manualHeader=el('manualTitle')?.closest('.section-heading');if(manualHeader)manualHeader.classList.add('clean-manual-heading');
  el('vmToolsTitle').textContent='Other tools';
  const toolEyebrow=el('vmToolsPanel').querySelector('.eyebrow');if(toolEyebrow)toolEyebrow.hidden=true;
  el('otherComponents').textContent='DW components / HL7';
  const toolsIntro=el('vmToolsPanel').querySelector('p.helper');if(toolsIntro)toolsIntro.textContent='Choose your VMs, then install utilities or run a command.';
  const statusPanel=document.querySelector('[data-panel="3"]');
  const contextHeading=document.createElement('div');contextHeading.id='workspaceContextHeading';contextHeading.className='section-heading';contextHeading.hidden=true;
  contextHeading.innerHTML='<div><h2></h2><p></p></div>';statusPanel.prepend(contextHeading);
  const crumb=document.querySelector('.topbar>span');
  const titles={deploy:'Deployments',status:'Current status',vms:'VMs',history:'Operation history',tools:'Other tools',manual:'Deployment checks'};
  const selected={deploy:'navDeploy',status:'mainStatus',vms:'mainVms',history:'navHistory',tools:'navVmTools',manual:'navDeploy'};
  function showView(view){
    if(document.body.dataset.workspaceView==='access'&&view!=='access')document.dispatchEvent(new window.Event('dw-access-leave'));
    el('vmAccessDialog').hidden=view!=='access';
    document.body.dataset.workspaceView=view;
    const hasRun=(typeof activeBatch!=='undefined'&&!!activeBatch)||(typeof lastBatch!=='undefined'&&!!lastBatch);
    document.body.dataset.cleanRunVisible=String(hasRun);
    if(view==='status'&&details)details.open=!hasRun;
    for(const button of sidebar.querySelectorAll('.nav-item')){button.classList.remove('selected','active');button.removeAttribute('aria-current');}
    const button=el(selected[view]);if(button){button.classList.add('selected');button.setAttribute('aria-current','page');}
    if(crumb){crumb.textContent='Workspace / ';const name=document.createElement('b');name.textContent=titles[view];crumb.append(name);}
    contextHeading.hidden=!['vms','history'].includes(view)&&!(view==='status'&&!hasRun);
    if(!contextHeading.hidden){contextHeading.querySelector('h2').textContent=titles[view];contextHeading.querySelector('p').textContent=view==='vms'?'Saved addresses and the latest recorded state.':view==='status'?'Latest operations on your VMs. Open a row for files and passwords.':'Actions performed on your VMs.';}
    const configure=document.querySelector('[data-panel="1"] .section-heading h2');
    if(typeof operation!=='undefined')configure.textContent=operation==='uninstall'?'Uninstall settings':'Installation settings';
    if(targetPicker){const count=el('manualTargets').querySelectorAll('.manual-target').length;targetPicker.querySelector('summary').textContent='Targets & Windows login'+(count?' · '+count+' VM'+(count===1?'':'s'):'');}
  }
  titles.access='Connect to VM';selected.access='navVmAccess';
  document.addEventListener('dw-access-open',()=>showView('access'));
  if(typeof navigate==='function'){
    const originalNavigate=navigate;
    navigate=function(step){const result=originalNavigate(step);showView(step===3?'status':'deploy');return result;};
  }
  const views={navDeploy:'deploy',mainInstall:'deploy',mainUninstall:'deploy',mainStatus:'status',mainVms:'vms',navHistory:'history',navVmTools:'tools',openVmTools:'tools',mainBefore:'manual',mainAfter:'manual'};
  for(const [id,view] of Object.entries(views))el(id)?.addEventListener('click',()=>showView(view));
  for(const id of ['manualAddHost','manualAddSaved','manualCopyTargets'])el(id)?.addEventListener('click',()=>showView('manual'));
  const initial=document.body.classList.contains('manual-view')?'manual':document.body.classList.contains('vm-tools-view')?'tools':typeof currentStep!=='undefined'&&currentStep===3?'status':'deploy';
  showView(initial);
})();
