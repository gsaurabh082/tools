import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app
import jenkins_releases as discovery


class JenkinsReleaseTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.api = TestClient(app.app)
        self.status = 200
        self.multiple = False
        self.bad_url = False
        self.fail_deliverables = False
        def respond(request):
            self.requests.append(request)
            if self.status != 200:
                return httpx.Response(self.status)
            if self.fail_deliverables and 'dosewatch-deliverables' in str(request.url):
                return httpx.Response(403)
            path = request.url.path
            job = 'dosewatch-deliverables' if 'dosewatch-deliverables' in path else 'dosewatch-all'
            root = discovery.JOBS[job]
            if 'lastSuccessfulBuild' in path:
                files = [{'relativePath':'com/gehc/dwinstaller-2026.3.0-SNAPSHOT.zip'}] if job == 'dosewatch-deliverables' or self.multiple else []
                files += [{'relativePath':'docs/readme.zip'}]
                return httpx.Response(200,json={'number':42,'result':'SUCCESS','building':False,'artifacts':files})
            return httpx.Response(200,json={'jobs':[
                {'name':'release%2F2026.3.0','url':'https://evil.test/job/' if self.bad_url else root+'job/release%252F2026.3.0/'},
                {'name':'master','url':root+'job/master/'},
                {'name':'release%2F2027.1.0','url':root+'job/release%252F2027.1.0/','color':'disabled'},
            ]})
        self.patch = patch.object(discovery,'client',side_effect=lambda: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_release_names_and_opaque_urls(self):
        response=self.api.get('/api/jenkins/releases')
        self.assertEqual(response.status_code,200)
        items=response.json()['releases']
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]['branch'],'release/2026.3.0')
        self.assertIn('release%252F2026.3.0',items[0]['job_url'])

    def test_matching_successful_artifact_is_pinned_and_read_only(self):
        response=self.api.post('/api/jenkins/artifacts',json={'branch':'release/2026.3.0'})
        self.assertEqual(response.status_code,200)
        items=response.json()['artifacts']
        self.assertEqual(len(items),1)
        self.assertIn('/42/artifact/com/gehc/dwinstaller-',items[0]['zip_url'])
        self.assertNotIn('lastSuccessfulBuild',items[0]['zip_url'])
        self.assertEqual(items[0]['job'],'dosewatch-deliverables')
        self.assertTrue(all(request.method == 'GET' for request in self.requests))

    def test_unknown_branch_does_not_guess_job_url(self):
        response=self.api.post('/api/jenkins/artifacts',json={'branch':'release/missing'})
        self.assertEqual(response.json()['artifacts'],[])
        self.assertFalse(any('lastSuccessfulBuild' in str(r.url) for r in self.requests))

    def test_multiple_artifacts_are_returned_for_explicit_selection(self):
        self.multiple=True
        items=self.api.post('/api/jenkins/artifacts',json={'branch':'release/2026.3.0'}).json()['artifacts']
        self.assertEqual(len(items),2)
        self.assertEqual(items[0]['job'],'dosewatch-deliverables')

    def test_authentication_failure_is_actionable(self):
        self.status=403
        response=self.api.get('/api/jenkins/releases')
        self.assertEqual(response.status_code,401)
        self.assertIn('API token',response.json()['detail'])

    def test_external_job_urls_are_rejected(self):
        self.bad_url=True
        self.assertEqual(self.api.get('/api/jenkins/releases').status_code,502)

    def test_one_pipeline_failure_does_not_hide_other_artifacts(self):
        self.multiple=True
        self.fail_deliverables=True
        data=self.api.post('/api/jenkins/artifacts',json={'branch':'release/2026.3.0'}).json()
        self.assertEqual(len(data['artifacts']),1)
        self.assertTrue(data['warnings'])

    def test_nonrelease_branches_are_rejected(self):
        self.assertEqual(self.api.post('/api/jenkins/artifacts',json={'branch':'../master'}).status_code,422)
        self.assertFalse(self.requests)

if __name__ == '__main__':
    unittest.main()
