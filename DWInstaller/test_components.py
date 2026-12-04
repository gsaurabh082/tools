import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
import app
import component_jobs as component
from jenkins_releases import ORIGIN

class ComponentTests(unittest.TestCase):
 def setUp(self):self.api=TestClient(app.app)

 def test_unverified_engine_and_uninstall_actions_are_not_claimed_supported(self):
  items={item['id']:item for item in self.api.get('/api/components').json()['components']}
  self.assertTrue(items['dictionaries']['can_install'])
  self.assertFalse(items['iguana']['can_install'])
  self.assertFalse(items['mirth']['can_install'])
  self.assertIsNone(items['mirth']['job_url'])

 def test_dictionary_request_requires_checksum_and_core_role(self):
  body={'host':'vm1','username':'Admin','password':'unit','zip_url':'https://build.test/dictionaries.zip','package_md5':'a'*32,'target_role':'core-master'}
  with patch.object(app,'_create_jobs',return_value={'id':'dictionary1'}) as create:
   self.assertEqual(self.api.post('/api/components/dictionary/install',json=body).status_code,200)
   self.assertEqual(create.call_args.args[0],'dictionary')
   self.assertEqual(create.call_args.args[1][0]['role'],'core-master')
  for change in [{'package_md5':''},{'target_role':'core-slave'},{'zip_url':'file:///C:/bad.zip'}]:
   with patch.object(app,'_create_jobs') as create:
    self.assertEqual(self.api.post('/api/components/dictionary/install',json={**body,**change}).status_code,422)
    create.assert_not_called()

 def test_unknown_component_is_rejected(self):
  self.assertEqual(self.api.get('/api/components/branches?component=untrusted').status_code,422)

 def test_dictionary_artifact_uses_server_branch_url_and_pinned_build(self):
  root=ORIGIN+component.COMPONENTS['dictionaries']['path']
  requests=[]
  def handle(request):
   requests.append(request)
   if 'lastSuccessfulBuild' in request.url.path:return httpx.Response(200,json={'number':28,'result':'SUCCESS','building':False,'artifacts':[{'relativePath':'com/ge/dwinstaller-dictionaries-2026.3.0-SNAPSHOT.zip'}]})
   return httpx.Response(200,json={'jobs':[{'name':'release%2F2026.3.0','url':root+'job/release%252F2026.3.0/'}]})
  with patch.object(component,'client',side_effect=lambda:httpx.AsyncClient(transport=httpx.MockTransport(handle))):
   result=self.api.post('/api/components/artifacts',json={'component':'dictionaries','branch':'release/2026.3.0'})
  self.assertEqual(result.status_code,200)
  url=result.json()['artifacts'][0]['url']
  self.assertIn('release%252F2026.3.0/28/artifact/',url)
  self.assertTrue(all(r.method=='GET' for r in requests))

 def test_dictionary_script_uses_documented_executable_and_no_varfile(self):
  source=app._remote_script({'host':'unit','username':'unit','password':'unit'},'dictionary')
  block=source.split("if ($op -eq 'dictionary') {")[1].split("if ($op -in @('tools', 'command'))")[0]
  self.assertIn('DWD_windows-x64*.exe',block)
  self.assertIn('Get-FileHash',block)
  self.assertIn('Invoke-InteractiveTask',block)
  self.assertNotIn('-varfile',block)

if __name__=='__main__':unittest.main()
