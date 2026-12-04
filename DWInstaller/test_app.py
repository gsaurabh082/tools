"""Local contract tests. No network connections or VM operations are executed."""
import copy
import io
import unittest
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient
import app as deployment

# Tests must never write fake operations into the user's real history database.
import tempfile
from pathlib import Path as _Path
_TEST_HISTORY_DIR = tempfile.mkdtemp(prefix="dw-test-history-")
deployment.vm_history = deployment.VMHistory(_Path(_TEST_HISTORY_DIR) / "history.sqlite3")


class DeploymentTests(unittest.TestCase):
    def test_sidebar_accepts_winrar_and_all_four_supported_utilities(self):
        body=self.body('tools');body['tools']={'packages':['chrome','heidisql','notepadpp','winrar']}
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        self.assertEqual(create.call_args.args[1][0]['packages'],['chrome','heidisql','notepadpp','winrar'])
        self.assertIn('RARLab.WinRAR',(deployment.ROOT/'scripts'/'vm-maintenance.ps1').read_text())

    def test_generated_account_passwords_are_preserved_by_default(self):
        body=self.body()
        body['install'].pop('serphy_password')
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        self.assertTrue(create.call_args.args[1][0]['preserve_generated_secrets'])
        body['install']['preserve_generated_secrets']=False
        with patch.object(deployment,'_create_jobs') as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,422)
            create.assert_not_called()

    def test_explicit_database_login_takes_precedence_over_generated_root(self):
        request=deployment.InstallIn(host='vm1',username='Admin',password='windows',current_root_password='explicit-root')
        self.assertFalse(deployment._install_payload(request)['use_generated_root_password'])
        request=deployment.InstallIn(host='vm1',username='Admin',password='windows')
        self.assertTrue(deployment._install_payload(request)['use_generated_root_password'])

    def staged_job(self):
        with patch.object(deployment.threading,'Thread'):
            batch=deployment._create_jobs('install',[{'host':'vm1'}])
        job_id=batch['job_ids'][0]
        deployment._JOBS[job_id]['artifacts']={'download_file':r'C:\DWInstall\run\dosewatch-installer.zip','extraction_dir':r'C:\DWInstall\run\package','secrets_file':r'C:\DWInstall\run\package\secrets.json','secrets_state':'ready'}
        return job_id

    def test_secrets_are_only_fetched_on_dedicated_request(self):
        import base64,json
        job_id=self.staged_job()
        document=[{'secrets':[{'user':'admin','password':'secret-from-vm'}]}]
        encoded=base64.b64encode(json.dumps(document).encode()).decode()
        with patch.object(deployment.subprocess,'run',return_value=MagicMock(returncode=0,stdout='[DWSECRETS]'+encoded+'\n')) as run:
            before=self.client.get('/api/operations')
            run.assert_not_called()
            response=self.client.post('/api/jobs/'+job_id+'/secrets',json={'host':'vm1','username':'Admin','password':'windows-secret'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['document'],document)
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertNotIn('secret-from-vm',before.text)
        self.assertNotIn('secret-from-vm',self.client.get('/api/operations').text)
        self.assertNotIn('windows-secret',str(deployment._JOBS))

    def test_secret_read_cannot_target_other_vm_or_removed_file(self):
        job_id=self.staged_job()
        with patch.object(deployment.subprocess,'run') as run:
            response=self.client.post('/api/jobs/'+job_id+'/secrets',json={'host':'vm2','username':'Admin','password':'pw'})
            self.assertEqual(response.status_code,422)
            deployment._JOBS[job_id]['artifacts']['secrets_state']='removed'
            response=self.client.post('/api/jobs/'+job_id+'/secrets',json={'host':'vm1','username':'Admin','password':'pw'})
            self.assertEqual(response.status_code,409)
            run.assert_not_called()

    def test_secret_read_error_does_not_echo_sensitive_process_output(self):
        job_id=self.staged_job()
        with patch.object(deployment.subprocess,'run',return_value=MagicMock(returncode=1,stdout='sensitive-value',stderr='windows-secret')):
            response=self.client.post('/api/jobs/'+job_id+'/secrets',json={'host':'vm1','username':'Admin','password':'windows-secret'})
        self.assertEqual(response.status_code,502)
        self.assertNotIn('sensitive-value',response.text)
        self.assertNotIn('windows-secret',response.text)

    def test_pending_export_can_be_read_and_sources_are_host_scoped(self):
        import base64, json
        job_id=self.staged_job()
        deployment._JOBS[job_id]['artifacts']['secrets_state']='pending'
        document={'components':[{'name':'DoseWatch','secrets':[{'user':'serphy','password':'export-value'}]}]}
        encoded=base64.b64encode(json.dumps(document).encode()).decode()
        with patch.object(deployment.subprocess,'run',return_value=MagicMock(returncode=0,stdout='[DWSECRETS]'+encoded)):
            response=self.client.post('/api/jobs/'+job_id+'/secrets',json={'host':'vm1','username':'Admin','password':'pw'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['entries'][0]['user'],'serphy')
        sources=self.client.get('/api/vm/credential-sources?host=vm1')
        self.assertIn(job_id,[source['job_id'] for source in sources.json()['sources']])
        self.assertNotIn('export-value',sources.text)
        other=self.client.get('/api/vm/credential-sources?host=vm2')
        self.assertNotIn(job_id,[source['job_id'] for source in other.json()['sources']])
        self.assertEqual(sources.headers['cache-control'],'no-store')

    def test_upgrade_forces_vendor_wizard_and_disables_fresh_install_changes(self):
        body=self.body()
        body['install'].update(installation_mode='upgrade',upgrade_target_version='3.4.4',upgrade_backup_reference='vm-snapshot-before-upgrade',package_md5='a'*32)
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            response=self.client.post('/api/batches',json=body)
        self.assertEqual(response.status_code,200,response.text)
        payload=create.call_args.args[1][0]
        self.assertEqual(payload['installation_mode'],'upgrade')
        for key in ('unattended','replace_drives','map_package_drives_to_c','apply_root_grant','cleanup_staging','install_chrome'):
            self.assertFalse(payload[key],key)

    def test_upgrade_requires_target_backup_and_package_checksum(self):
        for missing in ('upgrade_target_version','upgrade_backup_reference','package_md5'):
            body=self.body()
            body['install'].update(installation_mode='upgrade',upgrade_target_version='3.4.4',upgrade_backup_reference='snapshot',package_md5='a'*32)
            body['install'][missing]=''
            with patch.object(deployment,'_create_jobs') as create:
                response=self.client.post('/api/batches',json=body)
            self.assertEqual(response.status_code,422,missing)
            create.assert_not_called()

    def test_recovery_command_uses_canonical_root_and_waits_for_readiness(self):
        with patch.object(deployment,'create_batch',return_value={'id':'fixture'}) as create:
            response=self.client.post('/api/vm/recovery',json={'host':'vm1','username':'Admin','password':'fixture','action':'restart-dw'})
        self.assertEqual(response.status_code,200)
        options=create.call_args.args[0].command
        import base64,re
        encoded=re.search(r"FromBase64String\('([A-Za-z0-9+/=]{100,})'\)",options.command).group(1)
        inner=base64.b64decode(encoded).decode('utf-8')
        self.assertIn("install_root='C:"+chr(92)+"SerphyDose'",inner)
        self.assertNotIn("install_root='C:"+chr(92)*2+"SerphyDose'",options.command)
        self.assertIn('Readiness timed out after 5 minutes',options.command)
        self.assertEqual(options.timeout_seconds,900)

    def test_upgrade_inspection_returns_metadata_only(self):
        import json
        data={'version':'3.4.3','application_release':'2026.2.0','install_root':r'C:\SerphyDose','role':'single','source':'vendor metadata','password':'must-not-return'}
        with patch.object(deployment.subprocess,'run',return_value=MagicMock(returncode=0,stdout='[DWUPGRADE]'+json.dumps(data))):
            response=self.client.post('/api/vm/installation',json={'host':'vm1','username':'Admin','password':'windows-fixture'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['version'],'3.4.3')
        self.assertNotIn('must-not-return',response.text)
        self.assertNotIn('windows-fixture',response.text)

    def test_artifact_events_store_paths_without_secret_fields_or_log_contents(self):
        import json
        job_id=self.staged_job()
        event={'secrets_file':r'C:\DWInstall\nested\secrets.json','secrets_state':'ready','password':'must-not-be-stored'}
        proc=MagicMock();proc.stdout=io.StringIO('[DWARTIFACTS]'+json.dumps(event)+'\n');proc.wait.return_value=0;proc.poll.return_value=0
        with patch.object(deployment.subprocess,'Popen',return_value=proc):
            deployment._run_job(job_id,'install',{'host':'vm1'})
        state=deployment.job_status(job_id)
        self.assertEqual(state['artifacts']['secrets_file'],event['secrets_file'])
        self.assertNotIn('must-not-be-stored',str(state))
        self.assertFalse(any('[DWARTIFACTS]' in line for line in state['logs']))

    def test_maintenance_tools_are_validated_before_dispatch(self):
        body=self.body('tools');body['tools']={'packages':['chrome','heidisql','notepadpp']}
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        self.assertEqual(create.call_args.args[1][0]['packages'],['chrome','heidisql','notepadpp'])
        for packages in [[],['chrome; bad'],['unknown']]:
            body['tools']['packages']=packages
            with patch.object(deployment,'_create_jobs') as create:
                self.assertEqual(self.client.post('/api/batches',json=body).status_code,422)
                create.assert_not_called()

    def test_command_preserves_text_and_validates_timeout_and_folder(self):
        body=self.body('command');body['command']={'command':"Write-Output 'hello'",'timeout_seconds':30,'working_directory':'C:\\'}
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        self.assertEqual(create.call_args.args[1][0]['command'],"Write-Output 'hello'")
        for change in [{'command':' '},{'timeout_seconds':0},{'working_directory':'relative'},{'shell':'unknown'},{'redact_values':['']}]:
            options=dict(body['command']);options.update(change)
            with patch.object(deployment,'_create_jobs') as create:
                self.assertEqual(self.client.post('/api/batches',json={**body,'command':options}).status_code,422)
                create.assert_not_called()

    def test_command_redactions_and_no_script_in_history(self):
        text=deployment._redact('hidden-value from vm-secret',{'redact_values':['hidden-value'],'password':'vm-secret'})
        self.assertNotIn('hidden-value',text)
        self.assertNotIn('vm-secret',text)
        with patch.object(deployment.threading,'Thread'):
            batch=deployment._create_jobs('command',[{'host':'vm1','command':'secret-command'}])
        self.assertNotIn('secret-command',str(deployment.batch_status(batch['id'])))

    def test_maintenance_does_not_require_dosewatch_options(self):
        body=self.body('tools');body.pop('install');body.pop('uninstall');body['tools']={'packages':['chrome']}
        with patch.object(deployment,'_create_jobs',return_value={}):
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)

    def test_distributed_maintenance_does_not_block_other_vms(self):
        body=self.body('command',True);body['command']={'command':'hostname'}
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        self.assertFalse(create.call_args.kwargs['stop_on_failure'])

    def test_maintenance_script_is_embedded_without_shell_interpolation(self):
        import base64
        encoded=base64.b64encode((deployment.ROOT/'scripts'/'vm-maintenance.ps1').read_bytes()).decode('ascii')
        for operation in ['command','tools']:
            source=deployment._remote_script({'host':'vm1','command':"echo 'hello'"},operation)
            self.assertIn(encoded,source)
            self.assertNotIn('__MAINTENANCE_SCRIPT__',source)
            self.assertNotIn("echo 'hello'",source)

    def setUp(self):
        import tempfile
        from pathlib import Path
        from vm_history import VMHistory
        self.history_temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.history_temp.cleanup)
        history_patch=patch.object(deployment,'vm_history',VMHistory(Path(self.history_temp.name)/'history.sqlite3'))
        history_patch.start();self.addCleanup(history_patch.stop)
        deployment._JOBS.clear()
        deployment._BATCHES.clear()
        self.client = TestClient(deployment.app)
        self.defaults = patch.object(deployment, '_read_defaults', return_value={})
        self.defaults.start()
        self.addCleanup(self.defaults.stop)

    def body(self, operation='install', distributed=False):
        roles = ['link-master', 'core-slave', 'database', 'core-master'] if distributed else ['single']
        return {'operation': operation, 'topology': 'distributed' if distributed else 'independent',
                'targets': [{'host': f'10.0.0.{i+10}', 'role': role, 'username': '.\\Admin', 'password': 'vm-secret'} for i, role in enumerate(roles)],
                'install': {'host': 'options', 'zip_url': 'https://example.test/package.zip', 'system_id': 'T123',
                            'serial_number': 'T12345678', 'license_key': 'license-secret', 'serphy_password': 'serphy-secret',
                            'apply_root_grant': False},
                'uninstall': {'host': 'options', 'confirmation': 'UNINSTALL'}}

    def test_static_ui_and_health(self):
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get('/static/app.js').status_code, 200)
        self.assertEqual(self.client.get('/api/health').json()['status'], 'ok')

    def test_installer_version_and_manual_follow_selected_package(self):
        for filename, version, revision in [
            ('dwinstaller-3.4.3.zip','3.4.3','7'),
            ('DW_windows-x64_3_4_3.exe','3.4.3','7'),
            ('dosewatch-3.4.2.1.zip','3.4.2.1',None),
            ('dwinstaller-2026.3.0-SNAPSHOT.zip','2026.3.0-SNAPSHOT',None),
            ('dwinstaller-3.4.3-beta.zip','3.4.3-beta',None),
            ('package.zip',None,None),
        ]:
            result=self.client.post('/api/installer-metadata',json={'zip_url':'https://build.test/release/3.4.3/'+filename}).json()
            self.assertEqual(result['version'],version)
            self.assertEqual(result['manual']['revision'] if result['manual'] else None,revision)

    def test_version_metadata_does_not_expose_default_url_or_credentials(self):
        secret_url='https://user:secret@build.test/dwinstaller-3.4.3.zip?token=hidden-token'
        with patch.object(deployment,'_read_defaults',return_value={'zip_url':secret_url}):
            response=self.client.post('/api/installer-metadata',json={})
        self.assertEqual(response.json()['version'],'3.4.3')
        self.assertNotIn('secret',response.text)
        self.assertNotIn('hidden-token',response.text)

    def test_version_detection_ignores_directory_versions_and_handles_invalid_url(self):
        self.assertIsNone(deployment._package_metadata('https://build.test/3.4.3/package.zip')['version'])
        self.assertIsNone(deployment._package_metadata('https://[invalid')['version'])
        self.assertEqual(deployment._package_metadata('https://build.test/DW_windows-x64_3_4_3.exe?token=x')['version'],'3.4.3')

    def test_executable_version_takes_precedence_in_job_status(self):
        with patch.object(deployment.threading,'Thread'):
            batch=deployment._create_jobs('install',[{'host':'vm1','zip_url':'https://build.test/dwinstaller-3.4.3.zip'}])
        proc=MagicMock()
        proc.stdout=io.StringIO('[DWVERSION]3.4.2.1\n')
        proc.wait.return_value=0
        proc.poll.return_value=0
        with patch.object(deployment.subprocess,'Popen',return_value=proc):
            deployment._run_job(batch['job_ids'][0],'install',{'host':'vm1'})
        metadata=deployment.job_status(batch['job_ids'][0])['installer_metadata']
        self.assertEqual(metadata['version'],'3.4.2.1')
        self.assertEqual(metadata['source'],'installer executable')
        self.assertIsNone(metadata['manual'])

    def test_distributed_order_and_flags(self):
        with patch.object(deployment, '_create_jobs', return_value={'id':'test'}) as create:
            self.assertEqual(self.client.post('/api/batches', json=self.body(distributed=True)).status_code, 200)
        args = create.call_args
        payloads = args.args[1]
        self.assertEqual([p['role'] for p in payloads], ['database','core-master','core-slave','link-master'])
        self.assertEqual(args.args[2], 1)
        self.assertTrue(args.kwargs['stop_on_failure'])
        self.assertEqual(payloads[0]['managed_varfile']['DB.install'], 'true')
        self.assertEqual(payloads[1]['managed_varfile']['DB.install'], 'false')
        self.assertEqual(payloads[2]['managed_varfile']['dosewatch.slaveServer'], 'true')
        self.assertEqual(payloads[3]['managed_varfile']['db.serverIp'], payloads[0]['host'])

    def test_uninstall_reverse_order(self):
        with patch.object(deployment, '_create_jobs', return_value={}) as create:
            self.client.post('/api/batches', json=self.body('uninstall', True))
        self.assertEqual([p['role'] for p in create.call_args.args[1]], ['link-master','core-slave','core-master','database'])

    def test_invalid_last_target_starts_nothing(self):
        body = self.body()
        body['targets'].append({'host':'bad;host', 'password':'x', 'username':'a'})
        with patch.object(deployment, '_create_jobs') as create:
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 422)
            create.assert_not_called()

    def test_missing_master_and_duplicate_roles_rejected(self):
        body = self.body(distributed=True)
        body['targets'][0]['role'] = 'core-master'
        self.assertEqual(self.client.post('/api/batches', json=body).status_code, 422)

    def test_actual_ip_required(self):
        body = self.body(distributed=True)
        body['targets'][0]['host'] = 'vm-link'
        self.assertEqual(self.client.post('/api/batches', json=body).status_code, 422)

    def test_duplicates_and_busy_hosts(self):
        with patch.object(deployment.threading, 'Thread'):
            deployment._create_jobs('check', [{'host':'VM1'}])
            with self.assertRaises(deployment.HTTPException) as caught:
                deployment._create_jobs('check', [{'host':'vm1'}])
            self.assertEqual(caught.exception.status_code, 409)
            with self.assertRaises(deployment.HTTPException):
                deployment._create_jobs('check', [{'host':'vm2'},{'host':'VM2'}])

    def test_destructive_paths_and_confirmation_rejected(self):
        for options in [{'install_root':'C:\\Windows'}, {'confirmation':''}, {'data_paths':['C:\\outside']}]:
            body = self.body('uninstall')
            body['uninstall'].update(options)
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 422)

    def test_managed_overrides_rejected_before_run(self):
        body = self.body()
        body['install']['varfile_overrides'] = 'DB.install=false'
        with patch.object(deployment, '_create_jobs') as create:
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 422)
            create.assert_not_called()

    def test_merge_shared_and_server_settings(self):
        body = self.body()
        body['install']['varfile_overrides'] = 'db.password=shared-secret'
        body['targets'][0]['varfile_overrides'] = 'monitoring.install=false'
        with patch.object(deployment, '_create_jobs', return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 200)
        self.assertIn('shared-secret\nmonitoring.install=false', create.call_args.args[1][0]['varfile_overrides'])

    def test_sensitive_logs_and_validation_redacted(self):
        payload = {'password':'vm-secret','license_key':'license-secret', 'varfile_overrides':'db.password=db-secret'}
        line = deployment._redact('vm-secret license-secret db-secret', payload)
        self.assertNotIn('secret', line)
        response = self.client.post('/api/batches', json={'operation':'invalid','targets':[], 'password':'hidden-secret'})
        self.assertNotIn('hidden-secret', response.text)

    def test_job_snapshots_and_steps(self):
        with patch.object(deployment.threading, 'Thread'):
            batch = deployment._create_jobs('check',[{'host':'vm1','password':'do-not-store'}])
        state = deployment.batch_status(batch['id'])
        self.assertNotIn('do-not-store', str(state))
        deployment._set_step(state['jobs'][0], 'verify')
        self.assertEqual(state['jobs'][0]['progress'], 50)
        self.assertEqual(deployment.job_status(batch['job_ids'][0])['progress'], 0)

    def test_runner_consumes_real_step_markers_and_clears_credentials(self):
        with patch.object(deployment.threading, 'Thread'):
            batch = deployment._create_jobs('check',[{'host':'vm1'}])
        proc = MagicMock()
        proc.stdout = io.StringIO('[DWSTEP:verify] Verified\npassword-value\n')
        proc.wait.return_value = 0
        proc.poll.return_value = 0
        payload = {'host':'vm1','password':'password-value'}
        with patch.object(deployment.subprocess, 'Popen', return_value=proc):
            deployment._run_job(batch['job_ids'][0], 'check', payload)
        state = deployment.job_status(batch['job_ids'][0])
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(state['progress'], 100)
        self.assertNotIn('password-value', str(state))
        self.assertEqual(payload,{})

    def test_dependency_failure_blocks_later_servers(self):
        threads = []
        class DeferredThread:
            def __init__(self, target, **kwargs): threads.append(target)
            def start(self): pass
        def fail(job_id, operation, payload):
            deployment._JOBS[job_id]['status'] = 'failed'
            payload.clear()
        with patch.object(deployment.threading,'Thread',DeferredThread):
            batch = deployment._create_jobs('install',[{'host':'db'},{'host':'core'}],stop_on_failure=True)
        with patch.object(deployment,'_run_job', side_effect=fail) as runner:
            threads[0]()
            self.assertEqual(runner.call_count,1)
        self.assertEqual(deployment.batch_status(batch['id'])['jobs'][1]['status'],'blocked')

    def test_uninstall_script_embedded_with_explicit_switches(self):
        source = deployment._remote_script({'host':'vm1'}, 'uninstall')
        import base64
        encoded = base64.b64encode((deployment.ROOT / 'scripts' / 'uninstall-dosewatch-complete.ps1').read_bytes()).decode('ascii')
        self.assertIn(encoded, source)
        self.assertIn('RemoveDatabaseComponents = [bool]$c.remove_database_components', source)
        self.assertNotIn('__UNINSTALL_SCRIPT__',source)

    def test_external_cleanup_requires_delete_and_scoped_paths(self):
        for path in ['C:\\Windows\\System32','C:\\Users','C:\\ProgramData','C:\\SerphyDose','C:\\']:
            body = self.body('uninstall')
            body['uninstall'].update(data_disposition='Delete',external_data_paths=[path])
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,422,path)
        body = self.body('uninstall')
        body['uninstall']['external_data_paths']=['C:\\DoseWatch_Database']
        self.assertEqual(self.client.post('/api/batches',json=body).status_code,422)

    def test_selected_cleanup_options_pass_to_runner(self):
        body = self.body('uninstall')
        body['uninstall'].update(data_disposition='Delete',external_data_paths=['D:\\DoseWatch_Database'],remove_database_components=True,remove_environment_variables=True)
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        payload=create.call_args.args[1][0]
        self.assertEqual(payload['external_data_paths'],['D:\\DoseWatch_Database'])
        self.assertTrue(payload['remove_database_components'])

    def test_database_cleanup_only_on_database_vm(self):
        body=self.body('uninstall',True)
        body['uninstall'].update(data_disposition='Delete',external_data_paths=['D:\\DoseWatch_Database'],remove_database_components=True,remove_legacy_components=True)
        with patch.object(deployment,'_create_jobs',return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,200)
        for payload in create.call_args.args[1]:
            self.assertEqual(payload['remove_database_components'],payload['role']=='database')
            self.assertEqual(bool(payload['external_data_paths']),payload['role']=='database')

    def test_metadata_cannot_be_preserved_and_legacy_requires_db_option(self):
        for options in [{'data_paths':['C:\\SerphyDose\\.install4j']},{'remove_legacy_components':True}]:
            body=self.body('uninstall')
            body['uninstall'].update(options)
            self.assertEqual(self.client.post('/api/batches',json=body).status_code,422)

    # ---- Verify operation (read-only post-install / post-uninstall state check) ----
    def verify_body(self, **options):
        body = self.body('verify')
        body['verify'] = {'host': 'options', **options}
        return body

    def test_verify_has_steps_and_is_accepted(self):
        self.assertEqual([k for k, _ in deployment.STEPS['verify']][0], 'connect')
        with patch.object(deployment, '_create_jobs', return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches', json=self.verify_body()).status_code, 200)
        payload = create.call_args.args[1][0]
        self.assertEqual(create.call_args.args[0], 'verify')
        self.assertEqual(payload['expect'], 'removed')
        self.assertEqual(payload['install_root'], 'C:\\SerphyDose')
        self.assertIn('C:\\GE_Install', payload['check_paths'])

    def test_verify_passes_selected_expectation_and_paths(self):
        body = self.verify_body(expect='installed', install_root='D:\\SerphyDose', check_paths=['D:\\DoseWatch_Database'])
        with patch.object(deployment, '_create_jobs', return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 200)
        payload = create.call_args.args[1][0]
        self.assertEqual((payload['expect'], payload['install_root'], payload['check_paths']),
                         ('installed', 'D:\\SerphyDose', ['D:\\DoseWatch_Database']))

    def test_verify_rejects_bad_input_before_running(self):
        for options in [{'expect': 'maybe'}, {'install_root': 'C:\\Windows'}, {'check_paths': ['relative\\path']},
                        {'check_paths': ['C:\\']}, {'check_paths': ['C:\\x'] * 21}]:
            with patch.object(deployment, '_create_jobs') as create:
                self.assertEqual(self.client.post('/api/batches', json=self.verify_body(**options)).status_code, 422, options)
                create.assert_not_called()

    def test_installed_verification_requires_application_deployment_and_web_response(self):
        script = deployment._remote_script({'host':'vm1'}, 'verify')
        block = script.split("if ($op -eq 'verify')", 1)[1].split("if ($op -eq 'install')", 1)[0]
        self.assertIn("'.deployed'", block)
        self.assertIn("'.failed'", block)
        self.assertIn('Invoke-WebRequest', block)
        self.assertIn('Required port $port is not listening', block)
        body = self.verify_body(expect='installed', dw_port=8180, dl_port=9180, db_port=3310)
        with patch.object(deployment, '_create_jobs', return_value={}) as create:
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 200)
        self.assertEqual(create.call_args.args[1][0]['dw_port'], 8180)

    def test_delete_mode_does_not_require_paths_to_preserve(self):
        body = self.body('uninstall')
        body['uninstall'].update(data_disposition='Delete', data_paths=[])
        with patch.object(deployment, '_create_jobs', return_value={}):
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 200)
            body['uninstall']['data_disposition'] = 'Preserve'
            self.assertEqual(self.client.post('/api/batches', json=body).status_code, 422)

    def test_verify_script_is_read_only_and_parses(self):
        source = deployment._remote_script({'host': 'vm1'}, 'verify')
        block = source[source.index("if ($op -eq 'verify')"):]
        block = block[:block.index("if ($op -eq 'install')")]
        for forbidden in ('Remove-Item', 'Stop-Service', 'sc.exe', 'Set-ItemProperty', 'Start-Process', 'SetEnvironmentVariable'):
            self.assertNotIn(forbidden, block)
        for expected in ('Get-CimInstance Win32_Service', 'Get-NetTCPConnection', 'Test-Path', '[DWSTEP:report]'):
            self.assertIn(expected, block)
        if deployment.platform.system() == 'Windows':
            import subprocess, tempfile, os
            with tempfile.NamedTemporaryFile('w', suffix='.ps1', delete=False, encoding='utf-8') as handle:
                handle.write(source)
            try:
                check = ("$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile("
                         f"'{handle.name}',[ref]$null,[ref]$e);if($e){{$e|ForEach-Object{{$_.Message}};exit 1}}")
                result = subprocess.run(['powershell.exe', '-NoProfile', '-Command', check], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            finally:
                os.unlink(handle.name)

    def test_empty_remote_output_is_flagged_and_fails_verify(self):
        for operation, expected_status in (('verify', 'failed'), ('check', 'complete')):
            with patch.object(deployment.threading, 'Thread'):
                batch = deployment._create_jobs(operation, [{'host': f'vm-{operation}'}])
            proc = MagicMock()
            proc.stdout = io.StringIO('')
            proc.wait.return_value = 0
            proc.poll.return_value = 0
            with patch.object(deployment.subprocess, 'Popen', return_value=proc):
                deployment._run_job(batch['job_ids'][0], operation, {'host': f'vm-{operation}'})
            state = deployment.job_status(batch['job_ids'][0])
            self.assertEqual(state['status'], expected_status, operation)
            self.assertTrue(any('no output' in line.lower() for line in state['logs']), operation)

    def test_multiple_saved_credentials_pick_password_by_username(self):
        saved = {'credentials': [{'username': '.\\vmadmin', 'password': 'pw-vm'},
                                 {'username': '.\\Administrator', 'password': 'pw-admin'}],
                 'username': '.\\Administrator'}
        with patch.object(deployment, '_read_defaults', return_value=saved):
            for user, expected in (('.\\vmadmin', 'pw-vm'), ('.\\ADMINISTRATOR', 'pw-admin'), ('Administrator', 'pw-admin'), ('', 'pw-admin')):
                data = deployment._payload(deployment.TargetIn(host='vm1', username=user))
                self.assertEqual(data['password'], expected, user)
            with self.assertRaises(deployment.HTTPException) as caught:
                deployment._payload(deployment.TargetIn(host='vm1', username='.\\someoneelse'))
            self.assertEqual(caught.exception.status_code, 422)
            explicit = deployment._payload(deployment.TargetIn(host='vm1', username='.\\vmadmin', password='typed'))
            self.assertEqual(explicit['password'], 'typed')

    def test_legacy_single_saved_password_still_works(self):
        saved = {'username': '.\\Administrator', 'password_username': '.\\Administrator', 'password': 'legacy'}
        with patch.object(deployment, '_read_defaults', return_value=saved):
            self.assertEqual(deployment._payload(deployment.TargetIn(host='vm1'))['password'], 'legacy')
            with self.assertRaises(deployment.HTTPException):
                deployment._payload(deployment.TargetIn(host='vm1', username='.\\vmadmin'))

    # ---- Saved logins panel API ----
    def saved_file(self, initial):
        import json, tempfile, pathlib
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = pathlib.Path(folder.name) / 'defaults.json'
        path.write_text(json.dumps(initial), encoding='utf-8')
        patcher = patch.object(deployment, 'DEFAULTS_FILE', path)
        patcher.start()
        self.addCleanup(patcher.stop)
        return path

    def test_saved_logins_save_list_remove_without_exposing_passwords(self):
        import json
        path = self.saved_file({'zip_url': 'keep-me', 'username': '.\\Administrator'})
        r = self.client.post('/api/credentials', json={'username': '.\\Administrator', 'password': 'pw-admin'})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('pw-admin', r.text)
        self.client.post('/api/credentials', json={'username': '.\\vmadmin', 'password': 'pw-vm'})
        listing = self.client.get('/api/credentials')
        self.assertNotIn('pw-', listing.text)
        self.assertEqual([(e['username'], e['has_password']) for e in listing.json()['logins']],
                         [('.\\Administrator', True), ('.\\vmadmin', True)])
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(saved['zip_url'], 'keep-me')
        self.assertEqual({e['username']: e['password'] for e in saved['credentials']},
                         {'.\\Administrator': 'pw-admin', '.\\vmadmin': 'pw-vm'})
        # Same account (case/prefix-insensitive) updates instead of duplicating.
        self.client.post('/api/credentials', json={'username': 'administrator', 'password': 'pw-new'})
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(len(saved['credentials']), 2)
        self.assertIn('pw-new', [e['password'] for e in saved['credentials']])
        self.assertEqual(self.client.post('/api/credentials/delete', json={'username': '.\\VMADMIN'}).status_code, 200)
        self.assertEqual([e['username'] for e in self.client.get('/api/credentials').json()['logins']], ['administrator'])

    def test_saved_logins_migrate_legacy_pair_and_validate_input(self):
        import json
        path = self.saved_file({'username': '.\\vmadmin', 'password_username': '.\\vmadmin', 'password': 'legacy-pw'})
        listed = self.client.get('/api/credentials').json()['logins']
        self.assertEqual([(e['username'], e['has_password']) for e in listed], [('.\\vmadmin', True)])
        self.client.post('/api/credentials', json={'username': '.\\Administrator', 'password': 'pw-admin'})
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual({e['username']: e['password'] for e in saved['credentials']},
                         {'.\\vmadmin': 'legacy-pw', '.\\Administrator': 'pw-admin'})
        for body in ({'username': '', 'password': 'x'}, {'username': 'a\nb', 'password': 'x'},
                     {'username': '.\\u', 'password': ''}, {'username': '.\\u', 'password': 'bad\npw'}):
            r = self.client.post('/api/credentials', json=body)
            self.assertEqual(r.status_code, 422, body)
            self.assertNotIn('bad', r.text)
        self.assertEqual(self.client.post('/api/credentials/delete', json={'username': '.\\nobody'}).status_code, 404)

    def test_stdin_script_is_terminated_so_powershell_actually_runs_it(self):
        # Regression: `powershell -Command -` silently executes NOTHING (exit 0, no output) when the
        # piped script ends in a multi-line block without a trailing blank line.
        if deployment.platform.system() != 'Windows':
            self.skipTest('Windows PowerShell stdin behaviour')
        import subprocess
        script = "& {\n Write-Output 'ran-multiline-block'\n}"
        result = subprocess.run(
            [deployment._powershell_path(), '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', '-'],
            input=deployment._stdin_script(script), capture_output=True, text=True)
        self.assertIn('ran-multiline-block', result.stdout)
        self.assertTrue(deployment._stdin_script('x').endswith('\n\n'))

    def test_runner_sends_terminated_script_to_powershell(self):
        with patch.object(deployment.threading, 'Thread'):
            batch = deployment._create_jobs('check', [{'host': 'vm1'}])
        proc = MagicMock()
        proc.stdout = io.StringIO('[DWSTEP:verify] ok\n')
        proc.wait.return_value = 0
        proc.poll.return_value = 0
        with patch.object(deployment.subprocess, 'Popen', return_value=proc):
            deployment._run_job(batch['job_ids'][0], 'check', {'host': 'vm1'})
        sent = proc.stdin.write.call_args.args[0]
        self.assertTrue(sent.endswith('\n\n'))

    def test_failed_verification_exit_marks_job_failed_and_keeps_report(self):
        with patch.object(deployment.threading, 'Thread'):
            batch = deployment._create_jobs('verify', [{'host': 'vm1'}])
        proc = MagicMock()
        proc.stdout = io.StringIO('[DWSTEP:report] Summary\n[FAIL] Folder still exists: C:\\SerphyDose\n')
        proc.wait.return_value = 1
        proc.poll.return_value = 0
        with patch.object(deployment.subprocess, 'Popen', return_value=proc):
            deployment._run_job(batch['job_ids'][0], 'verify', {'host': 'vm1'})
        state = deployment.job_status(batch['job_ids'][0])
        self.assertEqual(state['status'], 'failed')
        self.assertIn('[FAIL] Folder still exists: C:\\SerphyDose', state['logs'])

class UninstallScriptStopTests(unittest.TestCase):
    def test_service_stop_cannot_block_forever_and_escalates_safely(self):
        text = (deployment.ROOT / "scripts" / "uninstall-dosewatch-complete.ps1").read_text(encoding="utf-8")
        self.assertIn("Stop-Service -Name $Name -NoWait", text)
        self.assertIn("TimeoutException", text)
        self.assertIn("svchost.exe", text)  # never end a shared service host

class FixEchoTests(unittest.TestCase):
    def test_echoed_runner_source_does_not_trigger_connection_fixes(self):
        logs = ["[DWSTEP:vendor] x", "try {", "    # 0x8009030e is raised while opening the HTTP session (TrustedHosts/NTLM)",
                "        if ($_.Exception.Message -notmatch '0x8009030e') { throw }", "} : Component removal failed with exit code 1.",
                "At line:12 char:5"]
        self.assertEqual(deployment.diagnose_job({"status": "failed", "host": "h", "logs": logs}), [])
        real = logs[:1] + ["try {", "} : WinRM cannot process the request. 0x8009030e TrustedHosts"]
        self.assertEqual([f["id"] for f in deployment.diagnose_job({"status": "failed", "host": "h", "logs": real})], ["trusted-hosts"])

class UninstallSkipAndContinueTests(unittest.TestCase):
    def setUp(self):
        self.text = (deployment.ROOT / "scripts" / "uninstall-dosewatch-complete.ps1").read_text(encoding="utf-8")

    def test_genuine_step_failures_warn_and_continue(self):
        self.assertIn("function Invoke-Optional", self.text)
        for step in ("vendor uninstall", "delete service", "remove environment variable", "remove folder"):
            self.assertIn(f'Invoke-Optional "{step}' if step != "vendor uninstall" else "Invoke-Optional 'vendor uninstall'", self.text)
        self.assertIn("skipped step(s)", self.text)

    def test_openbao_fix_only_when_openbao_exists_and_missing_vendor_data_is_a_warning(self):
        self.assertIn("$hasOpenBao", self.text)
        self.assertIn("OpenBao not present in this version", self.text)
        self.assertIn(".install4j", self.text)
        self.assertNotIn("No removal started", self.text)

    def test_safety_checks_stay_fatal(self):
        for guard_text in ("Supply -Confirmation UNINSTALL", "Refusing protected cleanup path", "Restore conflict"):
            self.assertIn(guard_text, self.text)

class ApplyFixTests(unittest.TestCase):
    def setUp(self):
        deployment._JOBS.clear()
        self.client = TestClient(deployment.app)
        deployment._JOBS["j1"] = {"id": "j1", "host": "10.1.1.1", "status": "failed",
                                  "logs": ["} : WinRM cannot process the request. 0x8009030e TrustedHosts"]}

    def test_pc_step_runs_elevated_and_command_comes_from_the_server(self):
        done = MagicMock(returncode=0, stdout="")
        with patch.object(deployment.subprocess, "run", return_value=done) as run, \
                patch.object(deployment.platform, "system", return_value="Windows"):
            reply = self.client.post("/api/fixes/apply", json={"job_id": "j1", "fix_id": "trusted-hosts", "step": 0})
        self.assertTrue(reply.json()["ok"])
        launcher = run.call_args[0][0][-1]
        self.assertIn("-Verb RunAs", launcher)
        self.assertIn("-EncodedCommand", launcher)

    def test_unknown_fix_or_non_pc_step_is_rejected(self):
        with patch.object(deployment.subprocess, "run") as run:
            bad = self.client.post("/api/fixes/apply", json={"job_id": "j1", "fix_id": "nope", "step": 0})
            missing = self.client.post("/api/fixes/apply", json={"job_id": "zzz", "fix_id": "trusted-hosts", "step": 0})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(missing.status_code, 404)
        run.assert_not_called()

    def test_declined_approval_is_reported(self):
        declined = MagicMock(returncode=2, stdout="Not applied: The operation was canceled by the user.")
        with patch.object(deployment.subprocess, "run", return_value=declined), \
                patch.object(deployment.platform, "system", return_value="Windows"):
            reply = self.client.post("/api/fixes/apply", json={"job_id": "j1", "fix_id": "trusted-hosts", "step": 0})
        self.assertFalse(reply.json()["ok"])
        self.assertIn("canceled", reply.json()["message"])

class SubprogressTests(unittest.TestCase):
    def test_progress_lines_update_the_job_and_are_not_logged(self):
        deployment._JOBS.clear()
        job_id = "p1"
        deployment._JOBS[job_id] = {"id": job_id, "host": "h", "status": "running", "progress": 0, "logs": [], "created_at": "2026-11-30T00:00:00+00:00", "operation": "install", "role": "single",
                                    "steps": [{"id": "download", "label": "d", "status": "running"}]}
        lines = ["[DWSTEP:download] go", "[DWPROGRESS:download:42:2.1 of 5 GB]", "[DWPROGRESS:install:7:0.3 GB written (estimate)]", "plain line"]

        class FakeProc:
            stdin = io.StringIO()
            stdout = io.StringIO("\n".join(lines) + "\n")
            returncode = 0
            def wait(self, timeout=None): return 0
            def poll(self): return 0
            def kill(self): pass

        with patch.object(deployment.subprocess, "Popen", return_value=FakeProc()):
            deployment._run_job(job_id, "install", {"host": "h", "username": "u", "password": "zz-secret-9"})
        job = deployment._JOBS[job_id]
        self.assertEqual(job["subprogress"]["download"], {"pct": 42, "label": "2.1 of 5 GB"})
        self.assertEqual(job["subprogress"]["install"]["pct"], 7)
        self.assertFalse(any("DWPROGRESS" in line for line in job["logs"]))
        self.assertIn("plain line", job["logs"])

    def test_remote_script_reports_download_and_install_progress(self):
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p", "zip_url": "https://x/y.zip", "install_root": "C:\\SerphyDose"}, "install")
        self.assertIn("[DWPROGRESS:download:", script)
        self.assertIn("[DWPROGRESS:install:", script)

class ApplyVmFixTests(unittest.TestCase):
    def setUp(self):
        deployment._JOBS.clear()
        self.client = TestClient(deployment.app)
        wait = "WARNING: Waiting for service 'GE DataLink (GE_DataLink)' to stop..."
        deployment._JOBS["v1"] = {"id": "v1", "host": "10.1.1.1", "status": "running", "logs": [wait] * 40}

    def test_vm_step_runs_through_the_command_operation_with_server_built_text(self):
        with patch.object(deployment, "create_batch", return_value={"id": "b1"}) as create:
            reply = self.client.post("/api/fixes/apply", json={"job_id": "v1", "fix_id": "service-stop-hang", "step": 0,
                                                              "username": "HOST\\Administrator"})
        self.assertEqual(reply.json()["batch_id"], "b1")
        request = create.call_args[0][0]
        self.assertEqual(request.operation, "command")
        self.assertEqual(request.targets[0].host, "10.1.1.1")
        self.assertIn("Name='GE_DataLink'", request.command.command)

    def test_browser_supplied_command_text_is_ignored(self):
        with patch.object(deployment, "create_batch", return_value={"id": "b2"}) as create:
            self.client.post("/api/fixes/apply", json={"job_id": "v1", "fix_id": "service-stop-hang", "step": 0,
                                                       "username": "u", "command": "calc.exe"})
        self.assertNotIn("calc", create.call_args[0][0].command.command)

    def test_winrm_down_fix_is_guidance_only(self):
        deployment._JOBS["v2"] = {"id": "v2", "host": "10.1.1.1", "status": "failed",
                                  "logs": ["The client cannot connect to the destination specified in the request."]}
        with patch.object(deployment, "create_batch") as create:
            reply = self.client.post("/api/fixes/apply", json={"job_id": "v2", "fix_id": "vm-winrm", "step": 0})
        self.assertEqual(reply.status_code, 422)
        create.assert_not_called()

class DriveReplaceTests(unittest.TestCase):
    def test_default_step_rewrites_d_and_e_to_c_with_real_powershell(self):
        import subprocess as sp, tempfile, os
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p", "zip_url": "https://x/y.zip"}, "install")
        block = script.split("# DRIVE-REPLACE-BEGIN")[1].split("# DRIVE-REPLACE-END")[0]
        sample = ("# comment mentions D:\\keep\n"
                  "general.installLocation=D:\n"
                  "DB.dataDirLocation=D:/DoseWatch_Database\n"
                  "microService.deadLetterDirectory=E\\:/jmsLocalRepository\n"
                  "path.win=e:\\GE_Data\\x\n"
                  "keep.me=Value: 5 and ADD:x\n")
        harness = ("$c = [pscustomobject]@{ replace_drives = $true }\n$content = @'\n" + sample + "'@\n" + block +
                   "\nWrite-Output '---'\nWrite-Output $content\n")
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
            handle.write(harness)
        try:
            out = sp.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", handle.name],
                         capture_output=True, text=True, timeout=60).stdout
        finally:
            os.unlink(handle.name)
        result = out.split("---", 1)[1]
        self.assertIn("replaced 4 D:/E: drive reference(s)", out)
        self.assertIn("general.installLocation=C:", result)
        self.assertIn("DB.dataDirLocation=C:/DoseWatch_Database", result)
        self.assertIn("microService.deadLetterDirectory=C\\:/jmsLocalRepository", result)
        self.assertIn("path.win=C:\\GE_Data\\x", result)
        self.assertIn("# comment mentions D:\\keep", result)   # comments untouched
        self.assertIn("keep.me=Value: 5 and ADD:x", result)        # not a drive reference

    def test_option_defaults_on_and_can_be_disabled(self):
        self.assertTrue(deployment.InstallIn(host="options").replace_drives)
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p", "replace_drives": False}, "install")
        self.assertIn("$c.replace_drives -ne $false", script)

class AdminElevationTests(unittest.TestCase):
    def test_every_remote_operation_requires_elevation(self):
        for operation in ("check", "verify", "install", "uninstall"):
            script = deployment._remote_script({"host": "h", "username": "u", "password": "p"}, operation)
            self.assertIn("IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)", script)
            self.assertIn("not running as an elevated administrator", script)
            # the check runs before any operation block
            self.assertLess(script.index("not running as an elevated administrator"), script.index("if ($op -eq 'check')"))

    def test_not_admin_failure_offers_a_fix(self):
        job = {"status": "failed", "host": "h", "logs": ["} : The remote session for H\\u is not running as an elevated administrator. Nothing was changed."]}
        ids = [f["id"] for f in deployment.diagnose_job(job)]
        self.assertIn("not-admin", ids)

class StaleInstallerTests(unittest.TestCase):
    def test_install_and_uninstall_clean_up_leftover_sessions_first_and_narrowly(self):
        for operation in ("install", "uninstall"):
            script = deployment._remote_script({"host": "h", "username": "u", "password": "p", "staging_dir": "C:\\DWInstall"}, operation)
            self.assertIn("function Stop-StaleInstallers", script)
            self.assertIn("-like 'DWInstall-*'", script)
            self.assertIn("StartsWith($prefix", script)  # only processes inside the staging folder
            self.assertIn("if ($op -eq 'uninstall' -or ($op -eq 'install' -and $c.resume_from -in @('prepare',$null,''))) { Stop-StaleInstallers }", script)
            self.assertLess(script.index("Stop-StaleInstallers }"), script.index("if ($op -eq 'check')"))

class StagingCleanupTests(unittest.TestCase):
    def test_install_preserves_staging_folders_for_checkpoint_resume(self):
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p", "staging_dir": "C:\\DWInstall"}, "install")
        self.assertIn("^DoseWatch-[0-9a-f]{32}$", script)
        self.assertIn("ReparsePoint", script)
        self.assertNotIn("Remove-Item -LiteralPath $old.FullName", script)
        self.assertIn("Keep all installer folders", script)

class VmCleanupTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(deployment.app)

    def test_cleanup_builds_a_server_side_command_through_the_command_operation(self):
        with patch.object(deployment, "create_batch", return_value={"id": "c1"}) as create:
            reply = self.client.post("/api/vm/cleanup", json={"host": "10.1.1.1", "username": "H\\Administrator", "staging_dir": "C:\\DWInstall"})
        self.assertEqual(reply.json(), {"batch_id": "c1"})
        request = create.call_args[0][0]
        self.assertEqual(request.operation, "command")
        text = request.command.command
        self.assertIn("$stage = 'C:\\DWInstall'", text)
        self.assertIn("^DoseWatch-[0-9a-f]{32}$", text)
        self.assertIn("ExecutablePath.StartsWith($prefix", text)
        self.assertNotIn("CommandLine", text)  # must not match by command line (would match its own runner)

    def test_cleanup_rejects_unsafe_folders(self):
        for folder in ("C:\\", "C:\\Windows", "relative\\path"):
            with patch.object(deployment, "create_batch") as create:
                reply = self.client.post("/api/vm/cleanup", json={"host": "10.1.1.1", "username": "u", "staging_dir": folder})
            self.assertEqual(reply.status_code, 422, folder)
            create.assert_not_called()

    def test_cleanup_command_parses_in_powershell(self):
        import subprocess as sp, tempfile, os
        text = deployment._CLEANUP_COMMAND.replace("__STAGE__", "C:\\DWInstall")
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as handle:
            handle.write(text)
        checker = "$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($env:CHK,[ref]$null,[ref]$e);if($e){$e|%{$_.Message}}else{'OK'}"
        try:
            out = sp.run(["powershell.exe", "-NoProfile", "-Command", checker], capture_output=True, text=True,
                         env={**os.environ, "CHK": handle.name}, timeout=60).stdout.strip()
        finally:
            os.unlink(handle.name)
        self.assertEqual(out, "OK")

class SilentInstallTests(unittest.TestCase):
    def test_retry_boundaries_and_native_mysql_arguments(self):
        script = self.script(resume_from='database')
        self.assertIn('"--port=$($c.mysql_port)"', script)
        self.assertIn('"--host=$($c.mysql_host)"', script)
        self.assertNotIn('--port=$c.mysql_port', script)
        self.assertIn('Cannot resume post-install steps', script)
        self.assertEqual(deployment.InstallIn(host='vm',resume_from='secrets').resume_from,'secrets')
    def script(self, **extra):
        return deployment._remote_script({"host": "h", "username": "u", "password": "p", "zip_url": "https://x/y.zip", **extra}, "install")

    def test_automatic_install_cannot_wait_for_overwrite_answers(self):
        self.assertTrue(deployment.InstallIn(host="options").unattended)
        script = self.script(unattended=True)
        self.assertIn("function Invoke-ConsoleInstall", script)
        self.assertIn("'-q -console -overwrite -varfile \"'", script)
        self.assertNotIn("'-c -varfile", script)
        self.assertIn('$proc.StandardInput.Close()', script)
        self.assertNotIn('$feeder', script)
        self.assertIn('$read.Wait(1000)', script)
        self.assertIn("Invoke-ConsoleInstall $installer.FullName $varfile.FullName $c.install_root", script)
        self.assertLess(script.index('& $bootstrap $varfile.FullName'), script.index('Invoke-ConsoleInstall $installer.FullName'))

    def test_console_mode_masks_secrets_and_checks_the_exit_code(self):
        script = self.script()
        self.assertIn("license\\w*", script)
        self.assertIn("Vendor installer exited with code", script)

    def test_failures_print_the_vendor_error_log(self):
        script = self.script()
        self.assertIn("install4jError*.log", script)
        self.assertIn("vendor log tail", script)


class ReadOnlyBesideInstallTests(unittest.TestCase):
    def setUp(self):
        deployment._JOBS.clear()
        deployment._BATCHES.clear()

    def test_verify_and_check_may_run_while_an_install_is_active_but_writes_may_not(self):
        deployment._JOBS["i1"] = {"id": "i1", "host": "10.1.1.1", "status": "running", "operation": "install"}
        with patch.object(deployment.threading, "Thread"), patch.object(deployment.vm_history, "record"):
            deployment._create_jobs("verify", [{"host": "10.1.1.1", "username": "u", "password": "p"}])
            deployment._JOBS["i2"] = {"id": "i2", "host": "10.1.1.3", "status": "running", "operation": "install"}
            deployment._create_jobs("check", [{"host": "10.1.1.3", "username": "u", "password": "p"}])
        with self.assertRaises(deployment.HTTPException) as caught:
            deployment._create_jobs("install", [{"host": "10.1.1.3", "username": "u", "password": "p"}])
        self.assertEqual(caught.exception.status_code, 409)
        with self.assertRaises(deployment.HTTPException):
            deployment._create_jobs("uninstall", [{"host": "10.1.1.3", "username": "u", "password": "p"}])

    def test_a_running_verify_does_not_block_an_install(self):
        deployment._JOBS["v1"] = {"id": "v1", "host": "10.1.1.2", "status": "running", "operation": "verify"}
        with patch.object(deployment.threading, "Thread"), patch.object(deployment.vm_history, "record"):
            deployment._create_jobs("install", [{"host": "10.1.1.2", "username": "u", "password": "p"}])

class RdpSessionPreflightTests(unittest.TestCase):
    def test_wizard_launch_checks_for_an_active_session_and_explains_failures(self):
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p"}, "install")
        self.assertIn("quser.exe", script)
        self.assertIn("No active session for", script)
        self.assertLess(script.index("quser.exe"), script.index("Register-ScheduledTask"))
        job = {"status": "failed", "host": "h", "logs": ["} : No active session for H\\Administrator. Open an RDP connection as H\\Administrator and keep it connected."]}
        self.assertIn("no-rdp-session", [f["id"] for f in deployment.diagnose_job(job)])

class MariaDbPreInstallTests(unittest.TestCase):
    def test_console_install_installs_mariadb_from_the_package_msi_first(self):
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p", "zip_url": "https://x/y.zip", "unattended": True}, "install")
        self.assertIn("function Install-MariaDbFromPackage", script)
        self.assertLess(script.index("Install-MariaDbFromPackage $package"), script.index("Invoke-ConsoleInstall $installer.FullName"))
        self.assertIn("SERVICENAME=\"GE Dose DB\"", script)
        self.assertIn("mariadb-*-winx64.msi", script)

    def test_password_comes_from_the_response_file_and_is_never_printed(self):
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p"}, "install")
        block = script.split("function Install-MariaDbFromPackage")[1].split("function Invoke-ConsoleInstall")[0]
        self.assertIn("$settings['db.password']", block)
        for line in block.splitlines():
            if "Write-Output" in line:
                self.assertNotIn("$settings['db.password']", line)
        self.assertIn("Remove-Item -LiteralPath $msiLog", block)  # the MSI log is deleted

class ReparsePointRemovalTests(unittest.TestCase):
    def test_links_inside_an_approved_folder_are_removed_not_followed_and_not_a_blocker(self):
        text = (deployment.ROOT / "scripts" / "uninstall-dosewatch-complete.ps1").read_text(encoding="utf-8")
        self.assertNotIn("Folder contains reparse points", text)
        self.assertIn("its target is left untouched", text)
        self.assertIn("rmdir", text)
        self.assertIn("Could not remove", text)
        self.assertIn("Refusing junction or symbolic-link path", text)  # the approved folder itself must still not be a link

class MariaDbLeftoverTests(unittest.TestCase):
    def test_install_clears_a_leftover_mariadb_folder_only_when_mysqld_is_missing(self):
        script = deployment._remote_script({"host": "h", "username": "u", "password": "p"}, "install")
        block = script.split("function Install-MariaDbFromPackage")[1].split("function Invoke-ConsoleInstall")[0]
        self.assertIn("(Test-Path -LiteralPath $installDir) -and -not (Test-Path -LiteralPath $mysqld)", block)
        self.assertIn("exists and is not empty", block)
        self.assertLess(block.index("Remove-Item -LiteralPath $installDir"), block.index("Start-Process -FilePath 'msiexec.exe'"))

    def test_uninstall_removes_the_leftover_folder_with_database_components(self):
        text = (deployment.ROOT / "scripts" / "uninstall-dosewatch-complete.ps1").read_text(encoding="utf-8")
        self.assertIn("remove leftover MariaDB folder", text)
        self.assertIn("bin\\mysqld.exe", text)

class PackageReuseTests(unittest.TestCase):
    def script(self, **extra):
        return deployment._remote_script({"host": "h", "username": "u", "password": "p", "zip_url": "https://x/y.zip", **extra}, "install")

    def test_option_defaults_to_reuse(self):
        self.assertFalse(deployment.InstallIn(host="options").force_download)
        self.assertIn("-not $c.force_download", self.script())

    def test_matching_package_is_detected_verified_against_the_server_and_reused(self):
        script = self.script()
        self.assertIn("function Get-UrlHash", script)
        self.assertIn("package-info.json", script)
        self.assertIn("$headRequest.Method = 'HEAD'", script)  # the lastSuccessfulBuild file may have changed
        self.assertIn("$remoteLength -eq [int64]$markerInfo.zip_bytes", script)
        self.assertIn("Reusing it: no download, no extraction.", script)
        self.assertIn("Restored the original response file from its backup", script)

    def test_cleanup_keeps_the_reusable_package_and_a_fresh_download_writes_the_marker(self):
        script = self.script()
        self.assertIn("Keeping the package already on the VM for reuse", script)
        self.assertLess(script.index("Expand-Archive -LiteralPath $archive -DestinationPath $destination -Force"),
                        script.index('downloaded=$true;complete=$true'))

class PackageAskTests(unittest.TestCase):
    def setUp(self):
        deployment._JOBS.clear()
        deployment._BATCHES.clear()
        deployment._PACKAGE_QUERIES.clear()
        self.client = TestClient(deployment.app)

    def test_url_hash_matches_the_scripts_fingerprint_algorithm(self):
        import hashlib
        self.assertEqual(deployment._url_hash("https://x/y.zip"), hashlib.sha256(b"https://x/y.zip").hexdigest()[:16].upper())

    def test_lookup_is_a_server_built_command_and_rejects_unsafe_folders(self):
        with patch.object(deployment, "_create_jobs", return_value={"id": "p1"}) as create:
            reply = self.client.post("/api/vm/packages", json={"host": "10.1.1.1", "username": "H\\A", "password":"fixture-login", "zip_url": "https://x/y.zip", "staging_dir": "C:\\DWInstall"})
        self.assertEqual(reply.json(), {"batch_id": "p1"})
        self.assertEqual(create.call_args.args[0],'packagecheck')
        self.assertTrue(create.call_args.args[1][0]['read_only'])
        self.assertEqual(create.call_args.args[1][0]['password'],'fixture-login')
        self.assertIn('package-info.json',deployment._PACKAGES_COMMAND)
        with patch.object(deployment, "_create_jobs") as create:
            bad = self.client.post("/api/vm/packages", json={"host": "10.1.1.1", "username": "u", "zip_url": "u", "staging_dir": "C:\\"})
        self.assertEqual(bad.status_code, 422)
        create.assert_not_called()

    def test_result_reports_the_matching_package_and_ignores_other_sources(self):
        wanted = deployment._url_hash("https://x/y.zip")
        deployment._PACKAGE_QUERIES["p2"] = wanted
        deployment._BATCHES["p2"] = {"id": "p2", "job_ids": ["j"]}
        deployment._JOBS["j"] = {"id": "j", "status": "complete", "logs": [
            "[output] PKG|DoseWatch-%s|%s|5000000000|2026-11-30T23:00:00" % ('a'*32,wanted),
            "[output] PKG|DoseWatch-%s|%s|5000000000|2026-11-30T22:00:00" % ('b'*32,"F" * 16), "[output] DONE"]}
        data = self.client.get("/api/vm/packages/p2").json()
        self.assertEqual(data["status"], "done")
        self.assertEqual(len(data["packages"]), 2)
        self.assertEqual(data["match"]["folder"], "DoseWatch-"+'a'*32)
        self.assertEqual(data["match"]["zip_bytes"], 5000000000)
        self.assertEqual(data["match"]["created"], "2026-11-30T23:00:00")
        deployment._JOBS["j"]["logs"] = ["[output] DONE"]
        self.assertIsNone(self.client.get("/api/vm/packages/p2").json()["match"])

    def test_package_lookup_can_inspect_a_vm_during_an_install_without_stopping_it(self):
        deployment._JOBS['active']={'id':'active','host':'10.1.1.1','operation':'install','status':'running'}
        with patch.object(deployment.threading,'Thread'),patch.object(deployment.vm_history,'record'):
            response=self.client.post('/api/vm/packages',json={'host':'10.1.1.1','username':'H\\Admin','password':'fixture-password','zip_url':'https://x/y.zip'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(deployment._JOBS['active']['status'],'running')
        self.assertNotIn('fixture-password',response.text)

    def test_invalid_sizes_and_folder_records_cannot_be_reuse_candidates(self):
        wanted=deployment._url_hash('https://x/y.zip')
        deployment._PACKAGE_QUERIES['p3']=wanted
        deployment._BATCHES['p3']={'id':'p3','job_ids':['j3']}
        prefix='[output] PKG|DoseWatch-'+'a'*32+'|'+wanted+'|'
        deployment._JOBS['j3']={'id':'j3','status':'complete','logs':[
            prefix+'2026-11-30|5000000000',prefix+'-1|2026-11-30',prefix+'0|2026-11-30',
            '[output] PKG|../unsafe|'+wanted+'|5000000000|2026-11-30']}
        result=self.client.get('/api/vm/packages/p3').json()
        self.assertEqual(result['packages'],[]);self.assertIsNone(result['match'])


if __name__ == '__main__':
    unittest.main()
