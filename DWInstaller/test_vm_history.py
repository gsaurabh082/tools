import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
from vm_history import VMHistory


class VMHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'history.sqlite3'
        self.store=VMHistory(self.path)

    def job(self,**extra):
        return {'id':'job1','host':'VM-ONE','operation':'install','role':'single','status':'complete','progress':100,'created_at':'2026-11-30T10:00:00Z',**extra}

    def test_history_survives_reopening_database(self):
        self.store.record(self.job())
        reopened=VMHistory(self.path)
        self.assertEqual(reopened.list_vms()[0]['host'],'vm-one')
        self.assertEqual(reopened.history('VM-ONE.')[0]['status'],'complete')

    def test_passwords_commands_and_logs_are_excluded(self):
        self.store.record(self.job(password='do-not-save-password',command='do-not-save-command',logs=['do-not-save-output'],artifacts={'secrets_file':r'C:\DWInstall\secrets.json','password':'do-not-save-secret'}))
        text=json.dumps(self.store.history('vm-one'))
        self.assertNotIn('do-not-save',text)
        self.assertNotIn(b'do-not-save',self.path.read_bytes())
        self.assertIn('secrets.json',text)

    def test_restart_marks_pending_operations_interrupted(self):
        self.store.record(self.job(status='running'))
        self.store.record(self.job(id='job2',host='vm-two'))
        self.store.interrupted()
        self.assertEqual(self.store.job('job1')['status'],'interrupted')
        self.assertEqual(self.store.job('job2')['status'],'complete')

    def test_latest_status_and_counts_per_vm(self):
        self.store.record(self.job())
        self.store.record(self.job(id='job2',operation='uninstall',status='failed',created_at='2026-11-30T11:00:00Z'))
        vm=self.store.list_vms()[0]
        self.assertEqual(vm['operation_count'],2)
        self.assertEqual(vm['latest']['operation'],'uninstall')
        self.assertEqual(vm['latest']['status'],'failed')

    def test_inventory_endpoints_validate_hosts_and_return_history(self):
        with patch.object(app,'vm_history',self.store):
            client=TestClient(app.app)
            self.assertEqual(client.post('/api/vms',json={'host':'10.0.0.1','label':'QA server'}).status_code,200)
            self.assertEqual(client.post('/api/vms',json={'host':'invalid;host'}).status_code,422)
            self.assertEqual(client.get('/api/vms').json()['vms'][0]['label'],'QA server')
            self.store.record(self.job(host='10.0.0.1'))
            self.assertEqual(len(client.get('/api/vms/history?host=10.0.0.1').json()['jobs']),1)

    def test_tool_setup_does_not_replace_dosewatch_deployment_result(self):
        self.store.record(self.job())
        self.store.record(self.job(id='tools1',operation='tools',created_at='2026-11-30T12:00:00Z'))
        vm=self.store.list_vms()[0]
        self.assertEqual(vm['latest']['operation'],'tools')
        self.assertEqual(vm['last_deployment']['operation'],'install')

    def test_sidebar_history_filters_by_vm_and_action(self):
        self.store.record(self.job())
        self.store.record(self.job(id='job2',host='vm-two',operation='uninstall'))
        self.assertEqual(len(self.store.search()),2)
        self.assertEqual(len(self.store.search(operation='install')),1)
        with patch.object(app,'vm_history',self.store):
            client=TestClient(app.app)
            result=client.get('/api/history?host=VM-TWO&operation=uninstall')
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()['jobs'][0]['id'],'job2')
            self.assertEqual(client.get('/api/history?operation=invalid').status_code,422)

if __name__=='__main__':unittest.main()
