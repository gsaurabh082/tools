import copy
import hashlib
import tempfile
from pathlib import Path
import httpx
import unittest
from unittest.mock import MagicMock,patch
import yaml
import utility_packages as packages


class UtilityManifestTests(unittest.TestCase):
    def setUp(self):packages._CACHE.clear()
    def manifest(self,package='chrome'):
        identity,_,kind,host,prefix=packages.PACKAGES[package]
        return {'PackageIdentifier':identity,'PackageVersion':'1.10','InstallerType':{'msi':'wix','inno':'inno','nsis':'nullsoft','winrar':'exe'}[kind],'InstallerSwitches':{'Silent':'-s1'},
                'Installers':[{'Architecture':'x64','Scope':'machine','InstallerUrl':'https://'+host+prefix+'setup.exe','InstallerSha256':'a'*64}]}
    def test_only_allowlisted_x64_official_installer_types_are_accepted(self):
        for package in packages.PACKAGES:
            result=packages.installer(self.manifest(package),package)
            self.assertEqual(result['sha256'],'a'*64);self.assertEqual(result['kind'],packages.PACKAGES[package][2])
    def test_bad_origins_hashes_architectures_and_identifiers_are_rejected(self):
        for change in [{'InstallerUrl':'https://evil.example/setup.exe'},{'InstallerUrl':'http://dl.google.com/setup.msi'},
                       {'InstallerUrl':'https://user:private@dl.google.com/setup.msi'},{'InstallerSha256':'bad'},
                       {'Architecture':'arm64'},{'Scope':'user'}]:
            body=self.manifest();body['Installers'][0].update(change)
            with self.assertRaises(ValueError):packages.installer(body,'chrome')
        body=self.manifest();body['PackageIdentifier']='Untrusted.Package'
        with self.assertRaises(ValueError):packages.installer(body,'chrome')
    def test_winrar_requires_the_verified_vendor_host_and_silent_mode(self):
        body=self.manifest('winrar')
        self.assertEqual(packages.installer(body,'winrar')['id'],'RARLab.WinRAR')
        body['InstallerSwitches']['Silent']='/unknown'
        with self.assertRaises(ValueError):packages.installer(body,'winrar')
        body=self.manifest('winrar');body['Installers'][0]['InstallerUrl']='https://evil.example/rar/setup.exe'
        with self.assertRaises(ValueError):packages.installer(body,'winrar')
    def test_resolver_pins_latest_numeric_version_and_caches_without_jenkins_auth(self):
        path=packages.PACKAGES['chrome'][1]
        raw='https://raw.githubusercontent.com/microsoft/winget-pkgs/master/manifests/'+path+'/1.10/Google.Chrome.installer.yaml'
        replies=[]
        for data in [[{'name':'1.2','type':'dir'},{'name':'1.10','type':'dir'},{'name':'2.0-preview','type':'dir'}],
                     [{'name':'Google.Chrome.installer.yaml','download_url':raw}]]:
            response=MagicMock();response.json.return_value=data;replies.append(response)
        response=MagicMock();response.text=yaml.safe_dump(self.manifest());response.content=response.text.encode();replies.append(response)
        client=MagicMock();client.get.side_effect=replies
        with patch.object(packages.httpx,'Client') as create:
            create.return_value.__enter__.return_value=client
            first=packages.resolve('chrome');second=packages.resolve('chrome')
        self.assertEqual(first['version'],'1.10');self.assertEqual(second,first);self.assertEqual(create.call_count,1)
        self.assertNotIn('auth',create.call_args.kwargs)
        self.assertNotIn('Authorization',create.call_args.kwargs['headers'])
        self.assertEqual(client.get.call_args_list[-1].args[0],raw)
    def test_lookup_failure_does_not_remove_a_working_winget_path(self):
        with patch.object(packages,'resolve',side_effect=[ValueError('missing'),{'version':'1'}]):
            found,missing=packages.resolve_all(['chrome','heidisql'])
        self.assertEqual(missing,['chrome']);self.assertIn('heidisql',found)

    def test_controller_cache_verifies_hash_and_reuses_only_matching_files(self):
        data=b'official-installer-fixture';sha=hashlib.sha256(data).hexdigest()
        manifest={'chrome':{'id':'Google.Chrome','version':'1.10','kind':'msi','url':'https://dl.google.com/setup.msi','sha256':sha}}
        response=httpx.Response(200,content=data,request=httpx.Request('GET','https://dl.google.com/setup.msi'))
        with tempfile.TemporaryDirectory() as folder,patch.object(packages.httpx,'Client') as create:
            create.return_value.__enter__.return_value.stream.return_value.__enter__.return_value=response
            self.assertEqual(packages.prepare_cache(manifest,folder),[])
            target=Path(manifest['chrome']['server_file']);self.assertEqual(target.read_bytes(),data)
            self.assertEqual(packages.prepare_cache(manifest,folder),[])
            self.assertEqual(create.return_value.__enter__.return_value.stream.call_count,1)

    def test_controller_cache_never_stages_a_bad_digest_or_external_redirect(self):
        for destination in ('https://dl.google.com/setup.msi','https://evil.example/setup.msi'):
            manifest={'chrome':{'id':'Google.Chrome','version':'1','kind':'msi','url':'https://dl.google.com/setup.msi','sha256':'0'*64}}
            response=httpx.Response(200,content=b'wrong-file',request=httpx.Request('GET',destination))
            with tempfile.TemporaryDirectory() as folder,patch.object(packages.httpx,'Client') as create:
                create.return_value.__enter__.return_value.stream.return_value.__enter__.return_value=response
                self.assertEqual(packages.prepare_cache(manifest,folder),['chrome'])
                self.assertNotIn('server_file',manifest['chrome']);self.assertEqual(list(Path(folder).iterdir()),[])


if __name__=='__main__':unittest.main()
