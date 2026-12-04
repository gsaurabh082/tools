"""Bridge to the existing local-setup DevHub services; no duplicated credential store."""
import time
from urllib.parse import quote, urlsplit

import httpx
from fastapi import HTTPException

HUB='http://127.0.0.1:7272'


def local_url(value):
    try:
        parsed=urlsplit(value)
        valid=parsed.scheme=='http' and parsed.hostname=='127.0.0.1' and parsed.port and not parsed.username and not parsed.password and parsed.path in ('','/') and not parsed.query and not parsed.fragment
    except (TypeError,ValueError):valid=False
    if not valid:raise HTTPException(502,'DevHub returned an invalid local service address.')
    return value.rstrip('/')


def service_url(connection, service):
    if service not in ('db','rdp'):raise HTTPException(422,'Unsupported local service.')
    try:
        response=connection.get(HUB+'/api/services/'+service)
        response.raise_for_status();state=response.json()
        if not state.get('running'):
            # DevHub launch restarts running services. Only launch when it reports stopped.
            response=connection.post(HUB+'/api/services/'+service+'/launch')
            response.raise_for_status()
            deadline=time.monotonic()+25
            while time.monotonic()<deadline:
                state=connection.get(HUB+'/api/services/'+service).json()
                if state.get('running') and state.get('url'):break
                time.sleep(.5)
        if not state.get('running') or not state.get('url'):
            raise HTTPException(503,'The local '+service.upper()+' Manager did not start. Open DevHub and check its service log.')
        return local_url(state['url'])
    except (httpx.HTTPError,ValueError):
        raise HTTPException(503,'Cannot reach local-setup DevHub. Start local-setup/hub/start-hub.bat, then retry.') from None


def saved_rdp(host):
    try:
        with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as connection:
            root=service_url(connection,'rdp')
            response=connection.get(root+'/api/hosts');response.raise_for_status()
            match=next((h for h in response.json().get('hosts',[]) if str(h.get('ip','')).casefold().rstrip('.')==host.casefold().rstrip('.')),None)
            if not match:return {'found':False,'manager_url':root}
            result=connection.post(root+'/api/hosts/'+quote(str(match['id']),safe='')+'/connect')
            if not result.is_success:raise HTTPException(502,'RDP Host Manager could not open this host. Check its saved Windows login.')
            return {'found':True,'status':'launched','manager_url':root}
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,'RDP Host Manager did not return a valid response.') from None


def database(host,port,user,password,database_name):
    try:
        with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as connection:
            root=service_url(connection,'db')
            response=connection.get(root+'/api/connections');response.raise_for_status()
            profiles=response.json()
            match=next((p for p in profiles if str(p.get('host','')).casefold()==host.casefold() and p.get('port')==port and p.get('user')==user),None)
            name=match['name'] if match else f'DW-{host}-{port}-{user}'
            if not match or password:
                if not password:raise HTTPException(422,'Enter the database password for a new connection.')
                if any(p.get('name')==name and p is not match for p in profiles):raise HTTPException(409,'A different DB profile already uses this name. Resolve it in DB Manager first.')
                response=connection.post(root+'/api/connections',json={'name':name,'host':host,'port':port,'user':user,'password':password,'database':database_name})
                response.raise_for_status()
            result=connection.get(root+'/api/test/'+quote(name,safe=''));result.raise_for_status()
            ok=bool(result.json().get('ok'))
            return {'connected':ok,'url':root+'/?connection='+quote(name,safe=''),'profile':name,
                    'message':'Database connection verified.' if ok else 'Profile saved, but connection failed. Check the VM firewall, port, database service and account grants in DB Manager.'}
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,'DB Manager did not return a valid response. Check its DevHub service log.') from None
