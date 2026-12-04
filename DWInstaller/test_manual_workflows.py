"""Manual-workflow acceptance contracts; no real VM or service is modified."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from fastapi.testclient import TestClient
import app as core
import manual_workflows as manual


class ManualTests(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(core.app)
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        self.data=patch.object(core,'DATA_DIR',self.path);self.data.start()
        self.defaults=patch.object(core,'_read_defaults',return_value={'username':'Administrator','password':'windows-private','new_root_password':'db-private'})
        self.defaults.start()
        self.jobs=copy.deepcopy(core._JOBS);self.batches=copy.deepcopy(core._BATCHES)
        core._JOBS.clear();core._BATCHES.clear()
    def tearDown(self):
        core._JOBS.clear();core._JOBS.update(self.jobs)
        core._BATCHES.clear();core._BATCHES.update(self.batches)
        self.defaults.stop();self.data.stop();self.temp.cleanup()
    def body(self,action='readiness',**options):
        return {'action':action,'version':'3.4.3','targets':[{'host':'vm1','role':'single'}],**options}
    def submit(self,body):
        with patch.object(core,'_create_jobs',return_value={'id':'batch'}) as create:
            response=self.client.post('/api/manual/run',json=body)
        return response,create

    def test_all_actions_dispatch_to_the_runner_without_revealing_passwords(self):
        for action in manual.ACTIONS:
            body=self.body(action,confirmation={'manualentry':'START','reboot':'REBOOT'}.get(action,''))
            response,create=self.submit(body)
            self.assertEqual(response.status_code,200,(action,response.text))
            self.assertEqual(create.call_args.args[0],action)
            payload=create.call_args.args[1][0]
            self.assertEqual(payload['password'],'windows-private')
            self.assertNotIn('private',response.text)

    def test_confirmation_and_preview_are_required_for_changes(self):
        for body in [self.body('reboot'),self.body('manualentry'),self.body('dbconfig',apply=True),
                     self.body('audit',apply=True,confirmation='APPLY')]:
            response,create=self.submit(body)
            self.assertEqual(response.status_code,422,response.text);create.assert_not_called()
        response,create=self.submit(self.body('dbconfig',apply=True,confirmation='APPLY',plan_tokens={'vm1':'a'*64}))
        self.assertEqual(response.status_code,200)
        self.assertFalse(create.call_args.args[1][0]['read_only'])

    def test_database_credentials_go_only_to_database_actions_and_roles(self):
        for action in ('readiness','audit','diagnostics','checksengine','manualentry'):
            response,create=self.submit(self.body(action,confirmation='START',db_password='typed-db-private'))
            self.assertEqual(response.status_code,200)
            self.assertEqual(create.call_args.args[1][0]['db_password'],'')
        response,create=self.submit(self.body('dbconfig',db_user='readonly'))
        self.assertEqual(response.status_code,200)
        self.assertEqual(create.call_args.args[1][0]['db_password'],'')

    def test_invalid_versions_hosts_paths_and_packages_are_rejected(self):
        for changes in [{'version':'3.4.2'}, {'targets':[{'host':'bad;host'}]},
                        {'targets':[{'host':'VM1'},{'host':'vm1.'}]}, {'staging_dir':'C:\\Windows\\Temp'},
                        {'zip_url':'https://example/package.zip'},
                        {'zip_url':'https://user:private@example/package.zip','package_md5':'a'*32},
                        {'db_user':'root --execute=DELETE'}, {'apply':True}]:
            response,create=self.submit(self.body(**changes))
            self.assertEqual(response.status_code,422,response.text);create.assert_not_called()
            self.assertNotIn('windows-private',response.text)

    def test_role_specific_actions_and_complete_topology(self):
        for action,role in [('manualentry','database'),('dbconfig','link-master'),('reboot','core-master'),('audit','link-slave')]:
            response,create=self.submit(self.body(action,targets=[{'host':'vm1','role':role}],confirmation='REBOOT'))
            self.assertEqual(response.status_code,422,response.text);create.assert_not_called()

    def test_distributed_reboot_is_database_first_and_stops_on_failure(self):
        targets=[{'host':'link','role':'link-master'},{'host':'core2','role':'core-slave'},
                 {'host':'db','role':'database'},{'host':'core','role':'core-master'}]
        response,create=self.submit(self.body('reboot',targets=targets,confirmation='REBOOT'))
        self.assertEqual(response.status_code,200)
        self.assertEqual([p['role'] for p in create.call_args.args[1]],['database','core-master','core-slave','link-master'])
        self.assertTrue(create.call_args.kwargs['stop_on_failure'])

    def test_a_failed_reboot_prevents_any_later_server_start(self):
        class InlineThread:
            def __init__(self,target,**kwargs):self.target=target
            def start(self):self.target()
        called=[]
        def run(job_id,operation,payload):
            called.append(payload['host']);core._JOBS[job_id]['status']='failed';payload.clear()
        with patch.object(core.threading,'Thread',InlineThread),patch.object(core,'_run_job',side_effect=run),patch.object(core.vm_history,'record'):
            result=core._create_jobs('reboot',[{'host':'db'},{'host':'core'}],stop_on_failure=True)
        self.assertEqual(called,['db'])
        self.assertEqual(core._JOBS[result['job_ids'][1]]['status'],'blocked')

    def test_write_lock_covers_configuration_apply_and_manual_entry(self):
        core._JOBS['old']={'host':'vm1','status':'running','operation':'install'}
        with patch.object(core.threading,'Thread'),patch.object(core.vm_history,'record'):
            core._create_jobs('audit',[{'host':'vm1','read_only':True}])
            for action in ('audit','manualentry','reboot','diagnostics'):
                with self.assertRaises(core.HTTPException):core._create_jobs(action,[{'host':'vm1','read_only':False}])

    def test_isolated_preview_cannot_mutate_any_vm(self):
        with patch.object(core,'PREVIEW_READ_ONLY',True),patch.object(core.threading,'Thread'),patch.object(core.vm_history,'record'):
            for action in ('install','uninstall','command','tools','diagnostics','checksengine','manualentry','reboot'):
                with self.assertRaises(core.HTTPException):core._create_jobs(action,[{'host':'vm1'}])
            with self.assertRaises(core.HTTPException):core._create_jobs('audit',[{'host':'vm1','apply':True}])
            core._create_jobs('readiness',[{'host':'vm1','read_only':True}])

    def test_checklists_persist_per_host_and_validate_item_ids(self):
        response=self.client.post('/api/manual/checklist',json={'host':'VM1','version':'3.4.3','item':'backup','status':'done'})
        self.assertEqual(response.status_code,200)
        result=self.client.get('/api/manual/checklist?host=vm1.&version=3.4.3')
        self.assertEqual(next(i for i in result.json()['items'] if i['id']=='backup')['status'],'done')
        other=self.client.get('/api/manual/checklist?host=vm2&version=3.4.3')
        self.assertTrue(all(i['status']=='pending' for i in other.json()['items']))
        self.assertEqual(self.client.post('/api/manual/checklist',json={'host':'vm1','version':'3.4.3','item':'password','status':'done'}).status_code,422)

    def test_report_scrubs_secrets_and_disables_active_html(self):
        source={'files':[{'name':'report.html','kind':'html','content':'<script>fetch("https://evil")</script><table onclick="evil()"><tr><td>Password: hidden</td></tr></table><img src="https://evil">'}],
                'checks':[{'detail':'password=private\nhttps://example/a?token=private\nwindows-private'}], 'plan_token':'a'*64}
        report=manual.clean_report(source,{'password':'windows-private'},core._redact)
        encoded=json.dumps(report)
        self.assertNotIn('windows-private',encoded);self.assertNotIn('token=private',encoded)
        self.assertNotIn('<script',encoded);self.assertNotIn('onclick',encoded);self.assertNotIn('https://evil',encoded)
        self.assertEqual(report['plan_token'],'a'*64)
        self.assertIn('Content-Security-Policy',encoded)

    def test_zip_export_is_no_store_and_cannot_escape_archive_directory(self):
        core._JOBS['r']={'manual_report':{'files':[{'name':'../../sample.txt','content':'safe'}]},'logs':['result']}
        result=self.client.get('/api/manual/jobs/r/report.zip')
        self.assertEqual(result.status_code,200);self.assertEqual(result.headers['cache-control'],'no-store')
        with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
            self.assertTrue(all('..' not in Path(name).parts for name in archive.namelist()))
        self.assertEqual(self.client.get('/api/manual/jobs/missing/report.zip').status_code,404)

    def test_runner_treats_failed_structured_checks_as_failure_even_with_exit_zero(self):
        facts={'checks':[{'name':'readiness','status':'fail','detail':'not ready'}]}
        payload={'host':'vm1','username':'Admin','password':'private','read_only':True,'action':'readiness'}
        with patch.object(core.threading,'Thread'),patch.object(core.vm_history,'record'):
            result=core._create_jobs('readiness',[payload])
        proc=MagicMock();proc.stdout=io.StringIO('[DWMANUAL]'+json.dumps(facts)+'\n');proc.stdin=io.StringIO();proc.wait.return_value=0
        with patch.object(core.subprocess,'Popen',return_value=proc),patch.object(core.threading,'Timer'),patch.object(core.vm_history,'record'):
            core._run_job(result['job_ids'][0],'readiness',payload)
        job=core._JOBS[result['job_ids'][0]]
        self.assertEqual(job['status'],'failed');self.assertEqual(payload,{})
        self.assertNotIn('private',json.dumps(job))

    def test_generated_scripts_define_helpers_before_manual_dispatch(self):
        script=core._remote_script({'host':'vm1','username':'u','password':'p'},'checksengine')
        self.assertLess(script.index('function Invoke-InteractiveTask'),script.index('& $manual $c $op'))
        self.assertIn('AddMinutes(26)',script)
        reboot=manual.reboot_script({'host':'vm1','username':'u','password':'p'})
        self.assertEqual(reboot.count('shutdown.exe'),1)
        self.assertIn('LastBootUpTime',reboot)

    def test_powershell_stdin_stops_after_credential_setup_errors(self):
        if core.platform.system()!='Windows':self.skipTest('Windows PowerShell stdin behavior')
        result=core.subprocess.run([core._powershell_path(),'-NoLogo','-NoProfile','-NonInteractive','-Command','-'],
            input=core._stdin_script("throw 'setup fixture error'\nWrite-Output 'must-not-run'"),capture_output=True,text=True,timeout=10)
        self.assertNotEqual(result.returncode,0)
        self.assertNotIn('must-not-run',result.stdout)
        self.assertIn('setup fixture error',result.stdout)

    def test_windows_runner_does_not_inherit_powershell_core_modules(self):
        with patch.object(core.platform,'system',return_value='Windows'),patch.dict(core.os.environ,{'PSModulePath':'untrusted-powershell-core-fixture'}):
            prepared=core._powershell_env()
        self.assertNotIn('untrusted-powershell-core-fixture',prepared['PSModulePath'])
        self.assertIn('WindowsPowerShell',prepared['PSModulePath'])


class SizingTests(unittest.TestCase):
    def test_cross_server_validation_detects_collisions_and_time_zone_mismatches(self):
        jobs=[{'host':'master','role':'core-master','operation':'audit','status':'complete','manual_report':{'identities':[{'kind':'core','client_id':'DoseWatch','proposed_id':'DoseWatch'}]}},
              {'host':'slave','role':'core-slave','operation':'audit','status':'complete','manual_report':{'identities':[{'kind':'core','client_id':'DoseWatch','proposed_id':'DoseWatch'}]}}]
        self.assertTrue(any(c['status']=='fail' for c in manual.batch_validation(jobs)))
        jobs[1]['manual_report']['identities'][0]['proposed_id']='DoseWatch1'
        self.assertFalse(any(c['status']=='fail' for c in manual.batch_validation(jobs)))
        for job,zone in zip(jobs,['UTC','India Standard Time']):job.update(operation='readiness',manual_report={'facts':{'timezone':zone}})
        self.assertEqual(manual.batch_validation(jobs)[0]['status'],'fail')
        for job in jobs:job['role']='single'
        self.assertEqual(manual.batch_validation(jobs),[])

    def facts(self):
        return dict(os='Microsoft Windows Server 2025',build=26100,bits=64,gui=True,cpus=12,mhz=2400,ram_gb=24,
                    locale='en-US',system_locale='en-US',dotnet=True,activated=True,dhcp=False,time_synced=True,
                    time_source='site-ntp',link_mbps=1000,pending_reboot=False,
                    disks=[{'drive':'D:','free_gb':300,'size_gb':400},{'drive':'E:','free_gb':300,'size_gb':400}])
    def test_role_and_noise_thresholds(self):
        for role,noise,minimum in [('single',False,20),('single',True,24),('core-master',True,16),('database',True,8),('link-slave',False,8)]:
            facts=self.facts();facts['ram_gb']=minimum
            cfg={'role':role,'noise_score':noise,'install_root':'D:\\SerphyDose','jms_dir':'E:\\JMS'}
            check=lambda f:next(c for c in manual.evaluate_readiness(f,cfg) if c['name']=='Memory')['status']
            self.assertEqual(check(facts),'pass');facts['ram_gb']=minimum-1;self.assertEqual(check(facts),'fail')
    def test_client_windows_and_missing_facts_do_not_pass(self):
        facts=self.facts();facts['os']='Windows 11';facts['gui']=False
        result=manual.evaluate_readiness(facts,{'role':'single'})
        self.assertEqual(next(c for c in result if c['name']=='Supported Windows Server')['status'],'fail')
        self.assertTrue(any(c['status']=='fail' for c in manual.evaluate_readiness({},{})))


if __name__=='__main__':unittest.main()
