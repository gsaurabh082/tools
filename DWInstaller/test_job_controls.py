import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient
import app
import job_controls
from vm_history import VMHistory


class JobControlsTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.history=patch.object(app,'vm_history',VMHistory(Path(self.directory.name)/'history.sqlite3'));self.history.start();self.addCleanup(self.history.stop)
        self.client=TestClient(app.app)
        app._JOBS.clear();app._BATCHES.clear();app._CANCEL_REQUESTS.clear();app._RUN_PROCESSES.clear();app._RUN_PAYLOADS.clear()
        self.job={'id':'a'*12,'batch_id':'b'*12,'host':'10.12.132.24','windows_username':r'VM\Administrator',
                  'operation':'install','role':'single','status':'failed','progress':56,'controlled':True,
                  'steps':[{'id':k,'label':v,'status':'complete' if k in ('connect','tools') else 'pending'} for k,v in app.STEPS['install']],
                  'logs':[],'created_at':'2026-12-02T01:00:00+00:00','artifacts':{'secrets_file':r'C:\DWInstall\original\package\secrets.json'},
                  'resume_settings':{'zip_url':'https://example.test/package.zip','system_id':'T123','apply_root_grant':False}}
        app._JOBS[self.job['id']]=copy.deepcopy(self.job)
        app._BATCHES[self.job['batch_id']]={'id':self.job['batch_id'],'operation':'install','job_ids':[self.job['id']]}
        app.vm_history.record(self.job)

    def request(self,suffix,body=None):
        return self.client.post('/api/jobs/'+self.job['id']+'/'+suffix,json=body or {})

    def test_checkpoint_history_does_not_store_credentials_or_overrides(self):
        settings=job_controls.public_settings({'password':'windows-secret','license_key':'license-secret','varfile_overrides':'db.password=secret',
            'zip_url':'https://user:token@server.test/p.zip?token=hidden','install_root':r'C:\SerphyDose'})
        self.assertEqual(settings,{'install_root':r'C:\SerphyDose'})
        app.vm_history.record({**self.job,'resume_settings':settings})
        app._JOBS.clear();app._BATCHES.clear()
        response=self.client.get('/api/batches/'+self.job['batch_id'])
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['jobs'][0]['steps'],self.job['steps'])
        self.assertNotIn('windows-secret',response.text)

    def test_queued_termination_never_launches_vm_work(self):
        app._JOBS[self.job['id']]['status']='queued'
        with patch.object(job_controls,'remote_control') as remote, patch.object(app.subprocess,'Popen') as launch:
            self.assertEqual(self.request('terminate').json()['job']['status'],'cancelled')
            payload={'host':self.job['host']}
            app._run_job(self.job['id'],'install',payload)
            remote.assert_not_called();launch.assert_not_called()
        self.assertEqual(app._JOBS[self.job['id']]['status'],'cancelled')

    def test_running_termination_requires_vm_confirmation(self):
        app._JOBS[self.job['id']]['status']='running'
        with patch.object(job_controls,'remote_control',return_value={'state':'cancelled','process_running':False}) as remote:
            self.assertEqual(self.request('terminate').json()['job']['status'],'cancelled')
            self.assertEqual(remote.call_args.args[2],'terminate')

    def test_unconfirmed_termination_does_not_unlock_vm(self):
        app._JOBS[self.job['id']]['status']='running'
        with patch.object(job_controls,'remote_control',return_value={'state':'running','process_running':True}):
            self.assertEqual(self.request('terminate').status_code,409)
        self.assertEqual(app._JOBS[self.job['id']]['status'],'termination_failed')
        with self.assertRaises(app.HTTPException) as failure:
            app._create_jobs('command',[{'host':self.job['host']}])
        self.assertEqual(failure.exception.status_code,409)

    def test_untracked_legacy_process_is_never_terminated(self):
        app._JOBS[self.job['id']].update(status='interrupted',controlled=False)
        with patch.object(job_controls,'remote_control') as remote:
            self.assertEqual(self.request('terminate').status_code,409)
            remote.assert_not_called()

    def test_preview_cannot_terminate(self):
        with patch.object(app,'PREVIEW_READ_ONLY',True):self.assertEqual(self.request('terminate').status_code,409)

    def test_refresh_preserves_cancelled_legacy_history_when_process_is_gone(self):
        app._JOBS[self.job['id']].update(status='cancelled',controlled=False,legacy_owner={'pid':42})
        with patch.object(job_controls,'remote_control',return_value={'state':'untracked','process_running':False}):
            response=self.client.post('/api/batches/'+self.job['batch_id']+'/refresh',json={})
        self.assertEqual(response.json()['jobs'][0]['status'],'cancelled')

    def test_refresh_preserves_logs_written_while_vm_check_runs(self):
        app._JOBS[self.job['id']]['status']='running';app._RUN_PROCESSES[self.job['id']]=object()
        def observe(*args):
            app._JOBS[self.job['id']]['logs'].append('New live output')
            app._JOBS[self.job['id']]['progress']=77
            return {'state':'running','step':'vendor','services':[{'Name':'GE_DoseWatch','State':'Running'}]}
        with patch.object(job_controls,'remote_control',side_effect=observe):
            reply=self.client.post('/api/batches/'+self.job['batch_id']+'/refresh',json={}).json()['jobs'][0]
        self.assertEqual(reply['progress'],77);self.assertIn('New live output',reply['logs']);self.assertIn('live_state',reply)

    def test_refresh_recovers_completed_remote_process_after_restart(self):
        app._JOBS[self.job['id']]['status']='interrupted'
        with patch.object(job_controls,'remote_control',return_value={'state':'complete','step':'cleanup','exit_code':0}):
            reply=self.client.post('/api/batches/'+self.job['batch_id']+'/refresh',json={}).json()['jobs'][0]
        self.assertEqual((reply['status'],reply['progress'],reply['checkpoint']),('complete',100,'cleanup'))

    def test_every_install_step_resumes_through_normal_validation(self):
        for step in job_controls.INSTALL_STEPS:
            with self.subTest(step=step),patch.object(app,'_read_defaults',return_value={'license_key':'license','serphy_password':'password'}),patch.object(app,'_create_jobs',return_value={'id':'c'*12,'job_ids':[]}) as create:
                reply=self.request('resume',{'step':step,'username':'Admin','password':'Windows','settings':{}})
                self.assertEqual(reply.status_code,200,reply.text)
                payload=create.call_args.args[1][0]
                self.assertEqual(payload['resume_from'],step)
                if step in ('database','secrets','cleanup'):self.assertEqual(payload['secrets_path'],self.job['artifacts']['secrets_file'])

    def test_active_or_unknown_step_cannot_resume(self):
        self.assertEqual(self.request('resume',{'step':'unsafe'}).status_code,422)
        app._JOBS[self.job['id']]['status']='running'
        self.assertEqual(self.request('resume',{'step':'database'}).status_code,409)

    def test_post_install_resume_does_not_choose_default_release_or_require_license(self):
        for step in ('database','secrets','cleanup'):
            with self.subTest(step=step),patch.object(app,'_read_defaults',return_value={}):
                payload=app._validate_install(app.InstallIn(host='vm1',username='Admin',password='Windows',resume_from=step,apply_root_grant=False))
                self.assertEqual(payload['zip_url'],'')

    def test_vm_process_recovered_after_restart_blocks_new_writes(self):
        app._JOBS[self.job['id']]['status']='interrupted'
        with patch.object(job_controls,'remote_control',return_value={'state':'running','process_running':True,'step':'vendor'}):
            response=self.client.post('/api/batches/'+self.job['batch_id']+'/refresh',json={})
        self.assertEqual(response.json()['jobs'][0]['status'],'running')
        with self.assertRaises(app.HTTPException):app._create_jobs('command',[{'host':self.job['host']}])

    def test_pre_vm_preparation_can_be_terminated_without_connecting_to_vm(self):
        app._JOBS[self.job['id']]['status']='running'
        app._RUN_PAYLOADS[self.job['id']]={'host':self.job['host']}
        with patch.object(job_controls,'remote_control') as remote:
            self.assertEqual(self.request('terminate').json()['job']['status'],'cancelled')
            remote.assert_not_called()

    def test_distributed_resume_requires_complete_roles(self):
        app._JOBS[self.job['id']]['role']='core-master'
        self.assertEqual(self.request('resume',{'step':'vendor'}).status_code,422)

    def test_controlled_runner_is_inserted_before_tool_transport(self):
        for op in ('install','uninstall','tools','command'):
            script=app._remote_script({'host':'vm','username':'Admin','password':'example','control_id':'a'*12},op)
            self.assertIn('started_ticks',script)
            self.assertIn('Select-Object * -ExcludeProperty password,runner_body',script)
            self.assertLess(script.index('$cfg | Add-Member -NotePropertyName runner_body'),script.index('$utilitySession=$null') if op=='tools' else script.index('$httpsOptions = '))


if __name__=='__main__':unittest.main()
