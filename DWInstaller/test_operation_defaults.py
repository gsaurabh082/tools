import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app as core
import operation_defaults as settings


class DefaultsTests(unittest.TestCase):
    def setUp(self):
        self.saved = {
            'username': 'VM\\Admin', 'password': 'windows-private',
            'license_key': 'license-private', 'new_root_password': 'root-private',
            'zip_url': 'https://example.test/private.zip?token=url-private',
            'install': {'install_root': r'D:\SerphyDose', 'unattended': False, 'apply_root_grant': False,
                        'mysql_port': 3310, 'package_md5': 'a'*32, 'varfile_overrides': 'setting=private-value'},
            'database': {'user': 'operator', 'password': 'db-private', 'port': 3310, 'database': 'customdb'},
            'manual': {'noise_score': True, 'use_saved_db_password': False},
            'ui': {'prerequisites': True, 'manual_checklist_open': True},
        }
        self.patcher = patch.object(core, '_read_defaults', return_value=self.saved)
        self.patcher.start(); self.addCleanup(self.patcher.stop)
        self.client = TestClient(core.app)

    def test_missing_and_blank_values_inherit_but_false_and_lists_override(self):
        request = core.InstallIn(host='vm1', install_root='', mysql_port=None)
        self.assertEqual(request.install_root, r'D:\SerphyDose')
        self.assertEqual(request.mysql_port, 3310)
        self.assertFalse(request.unattended)
        self.assertFalse(request.apply_root_grant)
        self.assertTrue(core.InstallIn(host='vm1', unattended=True).unattended)
        self.saved['uninstall'] = {'data_paths': [r'C:\SerphyDose\keep']}
        self.assertEqual(core.UninstallIn(host='vm1', data_paths=[]).data_paths, [])

    def test_missing_required_choice_can_use_a_saved_choice(self):
        self.saved['tools'] = {'packages': ['chrome'], 'timeout_seconds': 900}
        self.assertEqual(core.ToolsIn().packages, ['chrome'])
        self.assertEqual(core.ToolsIn(packages=['notepadpp']).packages, ['notepadpp'])

    def test_shared_paths_and_package_lookups_use_the_same_effective_defaults(self):
        self.saved['install'].update(data_dir=r'D:\Database', zip_url='https://example.test/new-default.zip', staging_dir=r'D:\Stage')
        manual=core.manual_workflows.ManualRun(action='audit', targets=[{'host':'vm1'}], version='3.4.3')
        self.assertEqual(manual.install_root,r'D:\SerphyDose')
        self.assertEqual(manual.my_ini,r'D:\Database\my.ini')
        self.assertEqual(core.UninstallIn(host='vm1').data_paths,[r'D:\SerphyDose\data',r'D:\SerphyDose\secrets.json'])
        self.assertEqual(core.InstallerMetadataIn().zip_url,'https://example.test/new-default.zip')
        self.assertEqual(core.PackagesIn(host='vm1').zip_url,'https://example.test/new-default.zip')
        self.assertEqual(core.PackagesIn(host='vm1').staging_dir,r'D:\Stage')

    def test_database_defaults_are_account_bound_and_opt_out_works(self):
        request = core.DatabaseAccessIn(host='vm1', user='', port=None)
        self.assertEqual((request.user,request.port), ('operator',3310))
        self.assertEqual(settings.database_password(request.user), 'db-private')
        self.assertEqual(settings.database_password('another'), '')
        self.assertEqual(settings.database_password('operator','override'), 'override')
        self.assertEqual(settings.database_password('operator',use_saved=False), '')
        with patch.object(core.local_integrations,'database',return_value={}) as connect:
            response=self.client.post('/api/integrations/database',json={'host':'vm1'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(connect.call_args.args[1:5], (3310,'operator','db-private','customdb'))

    def test_manual_defaults_keep_default_database_user_and_explicit_false(self):
        request=core.manual_workflows.ManualRun(action='dbconfig',targets=[{'host':'vm1'}],version='3.4.3',noise_score=False)
        self.assertEqual((request.db_user,request.db_port),('operator',3310))
        self.assertFalse(request.noise_score)
        self.assertFalse(request.use_saved_db_password)

    def test_public_defaults_never_include_secrets_urls_or_overrides(self):
        response=self.client.get('/api/defaults'); self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.headers['cache-control'],'no-store')
        for value in ('windows-private','license-private','root-private','db-private','url-private','private-value'):
            self.assertNotIn(value,response.text)
        document=response.json()
        self.assertFalse(document['sections']['install']['unattended'])
        self.assertTrue(document['sections']['ui']['prerequisites'])
        self.assertTrue(document['secrets']['db_password'])

    def test_action_approval_and_backup_are_not_taken_from_saved_preferences(self):
        self.saved['install'].update(upgrade_backup_reference='stale-snapshot', resume_from='cleanup')
        self.saved['manual'].update(apply=True, confirmation='APPLY')
        install=core.InstallIn(host='vm1')
        self.assertEqual(install.upgrade_backup_reference,'')
        self.assertEqual(install.resume_from,'prepare')
        manual=core.manual_workflows.ManualRun(action='audit',targets=[{'host':'vm1'}],version='3.4.3')
        self.assertFalse(manual.apply);self.assertEqual(manual.confirmation,'')

    def test_saved_current_root_password_precedes_generated_root(self):
        self.saved['current_root_password']='current-private'
        data=core._install_payload(core.InstallIn(host='vm1'))
        self.assertEqual(data['current_root_password'],'current-private')
        self.assertFalse(data['use_generated_root_password'])

    def test_upgrade_honors_fresh_download_and_saved_checksum(self):
        self.saved['install'].update(upgrade_target_version='3.4.4',varfile_overrides='')
        data=core._validate_install(core.InstallIn(host='vm1',installation_mode='upgrade',upgrade_backup_reference='new-snapshot',force_download=True))
        self.assertTrue(data['force_download']);self.assertFalse(data['unattended'])

    def test_upgrade_can_derive_target_from_product_filename_but_not_a_release_build(self):
        self.saved['install']['varfile_overrides']=''
        options={'host':'vm1','installation_mode':'upgrade','upgrade_backup_reference':'current-snapshot'}
        data=core._validate_install(core.InstallIn(**options,zip_url='https://example.test/DW_windows-x64_3.4.4.zip'))
        self.assertEqual(data['upgrade_target_version'],'3.4.4')
        with self.assertRaises(core.HTTPException):
            core._validate_install(core.InstallIn(**options,zip_url='https://example.test/dwinstaller-2026.3.0.zip'))


if __name__ == '__main__': unittest.main()
