"""Read trusted package metadata without downloading the multi-gigabyte ZIP."""
import asyncio
import io
import re
import zipfile
from urllib.parse import quote, unquote

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field


class PackageDetailsRequest(BaseModel):
    zip_url: str = Field(min_length=1, max_length=2048)


class RemoteZip(io.RawIOBase):
    def __init__(self, connection, url):
        self.connection, self.url, self.position, self.budget, self.calls = connection, url, 0, 2*1024*1024, 0
        with connection.stream('GET', url, headers={'Range':'bytes=0-0', 'Accept-Encoding':'identity'}) as response:
            match = re.fullmatch(r'bytes 0-0/(\d+)', response.headers.get('content-range', ''))
            if response.status_code != 206 or not match:
                raise ValueError('Package server does not support bounded metadata reads.')
            self.size = int(match[1])

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.position
    def seek(self, offset, whence=0):
        self.position = offset if whence == 0 else self.position+offset if whence == 1 else self.size+offset
        if self.position < 0: raise ValueError('Invalid ZIP position.')
        return self.position

    def read(self, size=-1):
        size = min(self.size-self.position, size if size >= 0 else self.size-self.position)
        if size <= 0: return b''
        if size > self.budget or self.calls >= 10: raise ValueError('Metadata size limit reached.')
        self.calls += 1
        end = self.position+size-1
        with self.connection.stream('GET', self.url, headers={'Range':f'bytes={self.position}-{end}', 'Accept-Encoding':'identity'}) as response:
            expected = f'bytes {self.position}-{end}/{self.size}'
            if response.status_code != 206 or response.headers.get('content-range') != expected:
                raise ValueError('Package server did not honor the metadata range.')
            data = bytearray()
            for part in response.iter_bytes():
                if len(data)+len(part) > size: raise ValueError('Metadata response exceeded its range.')
                data.extend(part)
            if len(data) != size: raise ValueError('Incomplete ZIP metadata.')
        self.position += size; self.budget -= size
        return bytes(data)


def installer_version(url, options):
    try:
        with httpx.Client(**options) as connection:
            remote = RemoteZip(connection, url)
            with zipfile.ZipFile(remote) as archive:
                versions = set()
                for item in archive.infolist():
                    match = re.search(r'(?:^|/)DW_windows-x64_(\d+\.\d+\.\d+(?:\.\d+)?)\.exe$', item.filename, re.I)
                    if match: versions.add(match[1])
                return next(iter(versions)) if len(versions) == 1 else None
    except (OSError, ValueError, httpx.HTTPError, zipfile.BadZipFile, NotImplementedError):
        return None


async def package_details(connection, url, options, get_json):
    build, selected = url.split('/artifact/', 1)
    document = await get_json(connection, build+'/api/json', 'artifacts[fileName,relativePath],fingerprint[fileName,hash]')
    artifacts = document.get('artifacts', [])
    path = unquote(selected)
    if not any(item.get('relativePath') == path for item in artifacts):
        raise HTTPException(422, 'This ZIP is not an archived artifact of the selected build.')
    name = path.rsplit('/', 1)[-1]
    md5 = next((item['hash'].lower() for item in document.get('fingerprint', [])
                if str(item.get('fileName', '')).rsplit('/', 1)[-1] == name
                and re.fullmatch('[a-fA-F0-9]{32}', str(item.get('hash', '')))), None)
    source = 'Jenkins fingerprint' if md5 else None
    if not md5:
        sidecar = next((item.get('relativePath') for item in artifacts
                        if item.get('relativePath') in (path+'.md5', path+'.md5sum')), None)
        if sidecar:
            async with connection.stream('GET', build+'/artifact/'+quote(sidecar, safe='/')) as response:
                content = bytearray()
                if response.status_code == 200:
                    async for part in response.aiter_bytes():
                        if len(content)+len(part) > 65536: break
                        content.extend(part)
                    text = content.decode('utf-8', errors='replace').strip()
                    match = re.fullmatch(r'([a-fA-F0-9]{32})(?:\s+\*?([^\r\n]+))?', text)
                    if match and (not match[2] or match[2].replace('\\','/').rsplit('/',1)[-1] == name):
                        md5, source = match[1].lower(), 'Archived checksum file'
    version = await asyncio.to_thread(installer_version, url, options)
    return {'zip_url':url, 'package_md5':md5, 'checksum_source':source, 'product_version':version,
            'version_source':'DW executable filename inside package' if version else None}
