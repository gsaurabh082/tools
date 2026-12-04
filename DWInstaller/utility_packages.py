"""Resolve pinned official utility installers from Microsoft's WinGet manifests."""
import re
import ssl
import threading
import time
import hashlib
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml

PACKAGES={
    'chrome':('Google.Chrome','g/Google/Chrome','msi','dl.google.com','/'),
    'heidisql':('HeidiSQL.HeidiSQL','h/HeidiSQL/HeidiSQL','inno','github.com','/heidisql/heidisql/releases/download/'),
    'notepadpp':('Notepad++.Notepad++','n/Notepad++/Notepad++','nsis','github.com','/notepad-plus-plus/notepad-plus-plus/releases/download/'),
    'winrar':('RARLab.WinRAR','r/RARLab/WinRAR','winrar','www.rarlab.com','/rar/'),
}
_CACHE={}
_LOCK=threading.Lock()
ROOT='https://api.github.com/repos/microsoft/winget-pkgs/contents/manifests/'


def installer(manifest, package):
    package_id,_,kind,host,prefix=PACKAGES[package]
    if manifest.get('PackageIdentifier')!=package_id:raise ValueError('Manifest package identifier did not match.')
    candidates=[item for item in manifest.get('Installers',[]) if item.get('Architecture')=='x64' and item.get('Scope',manifest.get('Scope','machine'))!='user']
    for entry in candidates:
        url=entry.get('InstallerUrl','');parsed=urlsplit(url)
        sha=str(entry.get('InstallerSha256',''))
        actual=entry.get('InstallerType',manifest.get('InstallerType',''))
        if actual not in ({'msi','wix'} if kind=='msi' else {'nsis','nullsoft'} if kind=='nsis' else {'exe'} if kind=='winrar' else {kind}):continue
        if kind=='winrar' and entry.get('InstallerSwitches',{}).get('Silent',manifest.get('InstallerSwitches',{}).get('Silent'))!='-s1':continue
        if parsed.scheme!='https' or parsed.hostname!=host or parsed.username or parsed.password or not parsed.path.lower().startswith(prefix):continue
        if not re.fullmatch('[a-fA-F0-9]{64}',sha):continue
        return {'id':package_id,'version':str(manifest['PackageVersion']),'url':url,'sha256':sha.lower(),'kind':kind,
                'source':'Microsoft WinGet manifest; official vendor download'}
    raise ValueError('No verified x64 machine installer was found in the manifest.')


def resolve(package):
    if package not in PACKAGES:raise ValueError('Unknown utility package.')
    with _LOCK:
        cached=_CACHE.get(package)
        if cached and time.monotonic()-cached[0]<1800:return dict(cached[1])
        context=ssl.create_default_context()
        ca=Path(__file__).parent.parent/'certs'/'ge-corp-ca-bundle.pem'
        if ca.is_file():context.load_verify_locations(cafile=str(ca))
        # This client has no Jenkins credentials and cannot send them to GitHub.
        with httpx.Client(verify=context,timeout=20,follow_redirects=False,headers={'Accept':'application/vnd.github+json','User-Agent':'DoseWatch-VM-Tools'}) as client:
            def listing(path):
                response=client.get(ROOT+path,params={'ref':'master'});response.raise_for_status()
                data=response.json()
                if not isinstance(data,list):raise ValueError('Unexpected manifest listing.')
                return data
            package_id,path,*_=PACKAGES[package]
            versions=[item['name'] for item in listing(path) if item.get('type')=='dir' and re.fullmatch(r'\d+(?:\.\d+){0,4}',item.get('name',''))]
            if not versions:raise ValueError('No stable package version was found.')
            version=max(versions,key=lambda s:tuple(int(n) for n in s.split('.')))
            files=listing(path+'/'+version)
            match=next((item for item in files if item.get('name')==package_id+'.installer.yaml'),None)
            if not match:raise ValueError('Installer manifest was not found.')
            raw=match.get('download_url','')
            expected='https://raw.githubusercontent.com/microsoft/winget-pkgs/master/manifests/'+path+'/'+version+'/'
            if not raw.startswith(expected):raise ValueError('Unexpected manifest download origin.')
            response=client.get(raw);response.raise_for_status()
            if len(response.content)>500000:raise ValueError('Installer manifest is too large.')
            result=installer(yaml.safe_load(response.text),package)
            _CACHE[package]=(time.monotonic(),result)
            return dict(result)


def resolve_all(packages):
    result={};errors=[]
    for package in packages:
        try:result[package]=resolve(package)
        except (ValueError,httpx.HTTPError,yaml.YAMLError,KeyError,TypeError):errors.append(package)
    return result,errors


def prepare_cache(manifests, cache_dir, progress=None):
    """Download verified installers on the controller for authenticated WinRM transfer."""
    cache_dir=Path(cache_dir)
    cache_dir.mkdir(parents=True,exist_ok=True)
    context=ssl.create_default_context()
    ca=Path(__file__).parent.parent/'certs'/'ge-corp-ca-bundle.pem'
    if ca.is_file():context.load_verify_locations(cafile=str(ca))
    failures=[]
    with httpx.Client(verify=context,timeout=httpx.Timeout(90,connect=15),follow_redirects=True,headers={'User-Agent':'DoseWatch-VM-Tools'}) as client:
        for key,manifest in manifests.items():
            temporary=None
            try:
                digest=manifest['sha256']
                if not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Invalid package digest.')
                suffix='.msi' if manifest['kind']=='msi' else '.exe'
                target=cache_dir/(digest+suffix)
                if target.is_file():
                    with target.open('rb') as cached_file:valid=hashlib.file_digest(cached_file,'sha256').hexdigest()==digest
                    if valid:
                        manifest['server_file']=str(target.resolve());continue
                temporary=cache_dir/(digest+'.'+uuid.uuid4().hex+'.part')
                if progress:progress('Downloading verified standalone installer: '+manifest['id']+' '+manifest['version'])
                actual=hashlib.sha256();size=0
                with client.stream('GET',manifest['url']) as response:
                    response.raise_for_status()
                    if response.url.scheme!='https' or response.url.host not in ('dl.google.com','dl.googleusercontent.com','github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'):
                        raise ValueError('Unexpected installer redirect origin.')
                    with temporary.open('xb') as output:
                        for chunk in response.iter_bytes(1024*1024):
                            size+=len(chunk)
                            if size>1024**3:raise ValueError('Utility installer exceeded the download limit.')
                            actual.update(chunk);output.write(chunk)
                if actual.hexdigest()!=digest:raise ValueError('Official installer SHA256 did not match its manifest.')
                temporary.replace(target)
                manifest['server_file']=str(target.resolve())
                if progress:progress('Verified controller cache: '+manifest['id'])
            except (ValueError,OSError,httpx.HTTPError,KeyError):
                failures.append(key)
                if temporary and temporary.is_file():temporary.unlink()
    return failures
