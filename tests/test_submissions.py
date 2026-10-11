"""Tests for public missing-package submissions and admin approval."""

import os
import sys
import unittest
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.mongo_test_utils import make_test_storage
import app as app_module


class SubmissionsTest(unittest.TestCase):
    def setUp(self):
        self.storage = make_test_storage()
        self.storage.add_library({
            'name': 'robotframework-demo',
            'version': '1.0.0',
            'description': 'Demo library',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/robotframework-demo/',
            'github_url': 'https://github.com/example/demo',
            'last_update': datetime.utcnow().isoformat(),
            'requires_python': '>=3.8',
            'downloads_total': 1000,
            'downloads_last_month': 100,
            'downloads_last_week': 10,
            'confidence_score': 0.6,
        })

        self._previous_storage = app_module.storage
        self._previous_token = app_module.ADMIN_TOKEN
        app_module.storage = self.storage
        app_module.ADMIN_TOKEN = 'test-admin-token'
        app_module.app.config['TESTING'] = True
        app_module.app.config['SECRET_KEY'] = 'test-secret'
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.storage = self._previous_storage
        app_module.ADMIN_TOKEN = self._previous_token

    def _admin_headers(self):
        return {'X-Admin-Token': 'test-admin-token'}

    def test_public_submit_missing_package(self):
        response = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-missing-lib',
            'pypi_url': 'https://pypi.org/project/robotframework-missing-lib/',
            'comment': 'Useful Selenium helpers for Robot Framework.',
            'submitter_email': 'user@example.com',
        })
        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertEqual(data['submission']['status'], 'open')
        self.assertEqual(data['submission']['package_name'], 'robotframework-missing-lib')
        self.assertEqual(
            data['submission']['pypi_url'],
            'https://pypi.org/project/robotframework-missing-lib/',
        )
        self.assertEqual(data['submission']['submitter_email'], 'user@example.com')

    def test_public_submit_derives_name_from_pypi_link(self):
        response = self.client.post('/api/submissions', json={
            'pypi_url': 'https://pypi.org/project/robotframework-from-link/',
            'comment': 'Found on PyPI',
        })
        self.assertEqual(response.status_code, 201)
        data = response.get_json()['submission']
        self.assertEqual(data['package_name'], 'robotframework-from-link')
        self.assertEqual(
            data['pypi_url'],
            'https://pypi.org/project/robotframework-from-link/',
        )

    def test_public_submit_rejects_mismatched_name_and_link(self):
        response = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-one',
            'pypi_url': 'https://pypi.org/project/robotframework-two/',
            'comment': 'Mismatch',
        })
        self.assertEqual(response.status_code, 400)

    def test_public_submit_requires_comment(self):
        response = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-missing-lib',
            'comment': '',
        })
        self.assertEqual(response.status_code, 400)

    def test_public_submit_rejects_existing_library(self):
        response = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-demo',
            'comment': 'Already listed',
        })
        self.assertEqual(response.status_code, 409)

    def test_public_submit_rejects_duplicate_open(self):
        first = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-new-one',
            'comment': 'Please add this',
        })
        self.assertEqual(first.status_code, 201)
        second = self.client.post('/api/submissions', json={
            'package_name': 'RobotFramework-New-One',
            'comment': 'Duplicate',
        })
        self.assertEqual(second.status_code, 409)

    def test_admin_requires_auth(self):
        response = self.client.get('/api/admin/submissions')
        self.assertEqual(response.status_code, 401)

    def test_admin_list_and_reject_submission(self):
        created = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-reject-me',
            'comment': 'Maybe later',
        }).get_json()['submission']

        listed = self.client.get(
            '/api/admin/submissions',
            headers=self._admin_headers(),
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()['count'], 1)

        rejected = self.client.post(
            f"/api/admin/submissions/{created['id']}/reject",
            headers=self._admin_headers(),
            json={'admin_note': 'Not RF related'},
        )
        self.assertEqual(rejected.status_code, 200)
        body = rejected.get_json()
        self.assertTrue(body.get('deleted'))
        self.assertEqual(body['submission']['status'], 'rejected')
        self.assertIsNone(self.storage.get_submission(created['id']))

        open_items = self.client.get(
            '/api/admin/submissions?status=open',
            headers=self._admin_headers(),
        ).get_json()
        self.assertEqual(open_items['count'], 0)

        rejected_items = self.client.get(
            '/api/admin/submissions?status=rejected',
            headers=self._admin_headers(),
        ).get_json()
        self.assertEqual(rejected_items['count'], 0)

    def test_admin_approve_submission_adds_library(self):
        created = self.client.post('/api/submissions', json={
            'package_name': 'robotframework-approve-me',
            'comment': 'Real RF helper library',
        }).get_json()['submission']

        fake_info = {
            'name': 'robotframework-approve-me',
            'version': '2.0.0',
            'description': 'Approved via submission',
            'author': 'Tester',
            'license': 'MIT',
            'home_page': '',
            'project_urls': {},
            'pypi_url': 'https://pypi.org/project/robotframework-approve-me/',
            'github_url': 'https://github.com/example/approve-me',
            'last_update': datetime.utcnow().isoformat(),
            'requires_python': '>=3.9',
            'downloads_total': 50,
            'downloads_last_month': 5,
            'downloads_last_week': 1,
        }

        with patch.object(
            app_module.PyPIScanner,
            'get_package_info',
            return_value=fake_info,
        ):
            approved = self.client.post(
                f"/api/admin/submissions/{created['id']}/approve",
                headers=self._admin_headers(),
                json={'admin_note': 'Looks good'},
            )

        self.assertEqual(approved.status_code, 200)
        body = approved.get_json()
        self.assertTrue(body.get('deleted'))
        self.assertEqual(body['submission']['status'], 'approved')
        self.assertEqual(body['library']['name'], 'robotframework-approve-me')
        self.assertIsNone(self.storage.get_submission(created['id']))
        self.assertIsNotNone(
            self.storage.get_library_by_name('robotframework-approve-me')
        )

    def test_index_has_submit_dialog(self):
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('submit-dialog', html)
        self.assertIn('Submit package', html)
        self.assertIn('Submit a missing package', html)
        self.assertIn('submit-package-name', html)
        self.assertIn('submit-pypi-url', html)

    def test_admin_page_has_submissions_tab(self):
        # Login via session token header is enough for API; HTML admin needs session.
        with self.client.session_transaction() as sess:
            sess['admin_authenticated'] = True
        html = self.client.get('/admin').get_data(as_text=True)
        self.assertIn('data-tab="submissions"', html)
        self.assertIn('Package submissions', html)
        self.assertIn('admin-kpis', html)
        self.assertIn('Control panel', html)


if __name__ == '__main__':
    unittest.main()
