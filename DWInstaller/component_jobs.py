"""Confirmed Jenkins component jobs; discovery never triggers a build."""
from urllib.parse import unquote,quote
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel
from jenkins_releases import client,get_json,ORIGIN,safe_url

router=APIRouter(prefix='/api/components')
COMPONENTS={
 'dictionaries':{'name':'DoseWatch dictionaries','path':'/job/DoseWatch/job/Dictionaries/job/dictionaries-installer/','procedure':'Manual §6.11: install/update once on the master core. No varfile. Active RDP wizard required. Standalone removal is not documented.','can_install':True},
 'iguana':{'name':'Iguana HL7 channel scripts','path':'/job/DoseWatch/job/iguana-scripts/','procedure':'Channel/script bundles found. Windows Iguana 6.1.2 engine package and DOC3043695 procedure are still required; these bundles are not an engine installer.','can_install':False},
 'iguana-docker':{'name':'Iguana Docker image','path':'/job/CI-CD/job/Docker/job/Docker_Iguana/','procedure':'Container build job. This is not a Windows VM installer.','can_install':False},
 'monitoring':{'name':'Monitoring Agent','path':'/job/GIBS/job/Builds/job/monitoring-agent/','procedure':'Installer job found. Verify the compatible release and DOC2373551 procedure before automation.','can_install':False},
 'rsvp':{'name':'RSVP','path':'/job/GIBS/job/Builds/job/rsvp/','procedure':'Separate agent job found. Manual §6.12 requires its own installation procedure.','can_install':False},
 'mirth':{'name':'Mirth / NextGen Connect','path':None,'procedure':'No matching Mirth job found in the scanned Jenkins folders. Package and installation/uninstallation procedure remain unverified.','can_install':False},
}

def selected(component):
 if component not in COMPONENTS:raise HTTPException(422,'Unknown component.')
 entry=COMPONENTS[component]
 if not entry['path']:raise HTTPException(404,entry['procedure'])
 return entry,ORIGIN+entry['path']

@router.get('')
def catalog():
 return {'components':[{'id':key,**item,'job_url':ORIGIN+item['path'] if item['path'] else None} for key,item in COMPONENTS.items()]}

@router.get('/branches')
async def component_branches(component:str):
 entry,root=selected(component)
 async with client() as c:
  data=await get_json(c,root+'api/json','jobs[name,url,color],lastSuccessfulBuild[number]')
 items=[]
 for job in data.get('jobs',[]):
  if job.get('color')=='disabled':continue
  branch=unquote(unquote(str(job['name'])))
  items.append({'name':branch,'url':safe_url(job['url'],root)})
 # Some component jobs are a single pipeline rather than multibranch.
 if not items and data.get('lastSuccessfulBuild'):items=[{'name':'Job default','url':root}]
 return {'branches':items,'procedure':entry['procedure']}

class ComponentArtifactIn(BaseModel):
 component:str
 branch:str

@router.post('/artifacts')
async def component_artifacts(request:ComponentArtifactIn):
 _,root=selected(request.component)
 branches=(await component_branches(request.component))['branches']
 job=next((b for b in branches if b['name']==request.branch),None)
 if job is None:raise HTTPException(422,'Select a branch from this component job.')
 async with client() as c:
  build=await get_json(c,job['url']+'lastSuccessfulBuild/api/json','number,result,building,artifacts[fileName,relativePath]')
 if build.get('result')!='SUCCESS' or build.get('building'):raise HTTPException(409,'No completed successful build is available.')
 number=build.get('number')
 if not isinstance(number,int) or isinstance(number,bool) or number<1:raise HTTPException(502,'Invalid build number.')
 build_url=job['url']+str(number)+'/'
 files=[]
 for a in build.get('artifacts',[]):
  path=str(a.get('relativePath',''));name=path.rsplit('/',1)[-1]
  if not name.lower().endswith(('.zip','.exe','.msi','.pdf','.md5','.sha256')):continue
  if path.startswith('/') or '\\' in path or any(p in ('','.','..') for p in unquote(path).split('/')):continue
  files.append({'name':name,'url':build_url+'artifact/'+quote(path,safe='/'),'build':number,'build_url':build_url})
 return {'artifacts':files}
