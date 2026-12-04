import unittest
from unittest.mock import MagicMock,patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
import app
import local_integrations as integration


class LocalIntegrationTests(unittest.TestCase):
    def response(self,data):
        result=MagicMock();result.json.return_value=data;result.is_success=True
        return result

    def test_running_local_tool_is_reused_without_restart(self):
        client=MagicMock();client.get.return_value=self.response({'running':True,'url':'http://127.0.0.1:8765'})
        self.assertEqual(integration.service_url(client,'db'),'http://127.0.0.1:8765')
        client.post.assert_not_called()

    def test_service_address_cannot_send_credentials_to_remote_host(self):
        for url in ['http://evil.test:8765','http://127.0.0.1:8765/path','http://user:secret@127.0.0.1:8765']:
            with self.assertRaises(HTTPException):integration.local_url(url)

    def test_database_reuses_existing_profile_and_tests_without_querying(self):
        client=MagicMock()
        client.get.side_effect=[self.response([{'name':'saved','host':'vm1','port':3306,'user':'root'}]),self.response({'ok':True})]
        with patch.object(integration.httpx,'Client') as factory,patch.object(integration,'service_url',return_value='http://127.0.0.1:8765'):
            factory.return_value.__enter__.return_value=client
            result=integration.database('vm1',3306,'root','','serphydose')
        self.assertTrue(result['connected']);self.assertIn('connection=saved',result['url'])
        client.post.assert_not_called()
        self.assertTrue(client.get.call_args.args[0].endswith('/api/test/saved'))

    def test_new_database_profile_saves_to_existing_db_manager_only(self):
        client=MagicMock();client.get.side_effect=[self.response([]),self.response({'ok':False})]
        with patch.object(integration.httpx,'Client') as factory,patch.object(integration,'service_url',return_value='http://127.0.0.1:8765'):
            factory.return_value.__enter__.return_value=client
            result=integration.database('vm1',3306,'root','private-value','serphydose')
        self.assertFalse(result['connected']);self.assertNotIn('private-value',str(result))
        self.assertEqual(client.post.call_args.args[0],'http://127.0.0.1:8765/api/connections')
        self.assertEqual(client.post.call_args.kwargs['json']['password'],'private-value')

    def test_rdp_uses_saved_host_without_new_credentials(self):
        client=TestClient(app.app)
        with patch.object(integration,'saved_rdp',return_value={'found':True,'status':'launched'}),patch.object(app,'connect_rdp') as direct:
            response=client.post('/api/integrations/rdp',json={'host':'vm1'})
        self.assertEqual(response.status_code,200);direct.assert_not_called()

    def test_explicit_windows_login_uses_existing_direct_rdp(self):
        with patch.object(app,'connect_rdp',return_value={'status':'launched'}) as direct,patch.object(integration,'saved_rdp') as saved:
            response=TestClient(app.app).post('/api/integrations/rdp',json={'host':'vm1','username':'Admin','password':'private'})
        self.assertEqual(response.status_code,200);saved.assert_not_called();direct.assert_called_once()
        self.assertNotIn('private',response.text)

    def test_root_defaults_are_not_used_for_other_database_accounts(self):
        with patch.object(app,'_read_defaults',return_value={'new_root_password':'default-secret'}),patch.object(integration,'database',return_value={'connected':True}) as connect:
            client=TestClient(app.app)
            client.post('/api/integrations/database',json={'host':'vm1','user':'other'})
            self.assertEqual(connect.call_args.args[3],'')
            client.post('/api/integrations/database',json={'host':'vm1','user':'root'})
            self.assertEqual(connect.call_args.args[3],'default-secret')

if __name__=='__main__':unittest.main()
