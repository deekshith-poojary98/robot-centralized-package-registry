"""Tests for public flagging and admin control-plane APIs."""

import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.mongo_test_utils import make_test_storage
import app as app_module


class AdminAndFlagsTest(unittest.TestCase):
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

    def test_public_flag_create(self):
        response = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'not_rf_library',
            'comment': 'Looks unrelated to Robot Framework.',
        })
        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertEqual(data['flag']['status'], 'open')
        self.assertEqual(data['flag']['package_name'], 'robotframework-demo')

    def test_public_flag_requires_comment(self):
        response = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'other',
            'comment': '',
        })
        self.assertEqual(response.status_code, 400)

    def test_admin_requires_auth(self):
        response = self.client.get('/api/admin/flags')
        self.assertEqual(response.status_code, 401)

    def test_admin_list_and_dismiss_flag(self):
        created = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'wrong_metadata',
            'comment': 'License is wrong',
        }).get_json()['flag']

        listed = self.client.get('/api/admin/flags', headers=self._admin_headers())
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()['count'], 1)

        dismissed = self.client.post(
            f"/api/admin/flags/{created['id']}/dismiss",
            headers=self._admin_headers(),
            json={'admin_note': 'Looks fine'},
        )
        self.assertEqual(dismissed.status_code, 200)
        self.assertTrue(dismissed.get_json().get('deleted'))
        self.assertIsNone(self.storage.get_flag(created['id']))

        open_flags = self.client.get(
            '/api/admin/flags?status=open',
            headers=self._admin_headers(),
        ).get_json()
        self.assertEqual(open_flags['count'], 0)

    def test_admin_remove_package_from_flag(self):
        created = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'not_rf_library',
            'comment': 'Please remove',
        }).get_json()['flag']

        removed = self.client.post(
            f"/api/admin/flags/{created['id']}/remove-package",
            headers=self._admin_headers(),
            json={},
        )
        self.assertEqual(removed.status_code, 200)
        body = removed.get_json()
        self.assertTrue(body['deleted'])
        self.assertTrue(body['excluded'])
        self.assertIsNone(self.storage.get_library_by_name('robotframework-demo'))
        self.assertTrue(self.storage.is_excluded('robotframework-demo'))

        exclusions = self.client.get(
            '/api/admin/exclusions',
            headers=self._admin_headers(),
        ).get_json()['exclusions']
        match = next(row for row in exclusions if row['name'] == 'robotframework-demo')
        self.assertEqual(match.get('source'), 'not_rf_flag')

        # Public catalog should no longer include it, and crawls cannot re-add.
        public = self.client.get('/api/libraries?search=robotframework-demo').get_json()
        self.assertEqual(public['total'], 0)
        self.assertFalse(self.storage.add_library({
            'name': 'robotframework-demo',
            'version': '9.0.0',
            'description': 'should not come back',
            'confidence_score': 0.9,
        }))

    def test_admin_exclude_spam_malware_flag(self):
        created = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'spam_or_malware',
            'comment': 'Looks malicious',
        }).get_json()['flag']

        removed = self.client.post(
            f"/api/admin/flags/{created['id']}/remove-package",
            headers=self._admin_headers(),
            json={},
        )
        self.assertEqual(removed.status_code, 200)
        self.assertTrue(self.storage.is_excluded('robotframework-demo'))
        exclusions = self.client.get(
            '/api/admin/exclusions',
            headers=self._admin_headers(),
        ).get_json()['exclusions']
        match = next(row for row in exclusions if row['name'] == 'robotframework-demo')
        self.assertEqual(match.get('source'), 'spam_malware_flag')
        self.assertIn('Spam or malware', match.get('reason') or '')

    def test_admin_exclusions_are_db_backed(self):
        listed = self.client.get(
            '/api/admin/exclusions',
            headers=self._admin_headers(),
        )
        self.assertEqual(listed.status_code, 200)
        data = listed.get_json()
        self.assertNotIn('hardcoded', data)
        self.assertIn('exclusions', data)

        added = self.client.post(
            '/api/admin/exclusions',
            headers=self._admin_headers(),
            json={'name': 'robotframework-spam', 'reason': 'Not RF'},
        )
        self.assertEqual(added.status_code, 201)
        self.assertTrue(self.storage.is_excluded('robotframework-spam'))

        cleared = self.client.delete(
            '/api/admin/exclusions/robotframework-spam',
            headers=self._admin_headers(),
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertFalse(self.storage.is_excluded('robotframework-spam'))

    def test_admin_package_crud(self):
        created = self.client.post(
            '/api/admin/libraries',
            headers=self._admin_headers(),
            json={
                'name': 'robotframework-manual',
                'version': '0.1.0',
                'description': 'Manually added',
                'license': 'Apache-2.0',
            },
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.get_json()['library']['name'], 'robotframework-manual')

        updated = self.client.put(
            '/api/admin/libraries/robotframework-manual',
            headers=self._admin_headers(),
            json={'description': 'Updated description', 'version': '0.2.0'},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()['library']['version'], '0.2.0')

        deleted = self.client.delete(
            '/api/admin/libraries/robotframework-manual',
            headers=self._admin_headers(),
            json={'exclude': True},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(self.storage.is_excluded('robotframework-manual'))

    def test_admin_edit_package_from_flag(self):
        created = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'wrong_classification',
            'comment': 'Should be API testing',
        }).get_json()['flag']

        edited = self.client.post(
            f"/api/admin/flags/{created['id']}/edit",
            headers=self._admin_headers(),
            json={
                'description': 'Corrected description',
                'primary_category': 'api-testing',
                'admin_note': 'Fixed category',
                'admin_locked_fields': ['description'],
            },
        )
        self.assertEqual(edited.status_code, 200)
        lib = edited.get_json()['library']
        self.assertEqual(lib['description'], 'Corrected description')
        self.assertEqual(lib['primary_category'], 'api-testing')
        self.assertEqual(lib['category_source'], 'override')
        self.assertEqual(lib.get('admin_locked_fields'), ['description'])
        self.assertIsNone(self.storage.get_flag(created['id']))

        # Crawl-style update must keep the locked description.
        self.assertTrue(self.storage.add_library({
            'name': 'robotframework-demo',
            'version': '2.0.0',
            'description': 'Fresh PyPI summary',
            'license': 'MIT',
            'confidence_score': 0.9,
        }))
        after = self.storage.get_library_by_name('robotframework-demo')
        self.assertEqual(after['description'], 'Corrected description')
        self.assertEqual(after['version'], '2.0.0')

    def test_admin_edit_flag_rejects_invalid_category_without_mutating(self):
        original = self.storage.get_library_by_name('robotframework-demo')
        created = self.client.post('/api/flags', json={
            'package_name': 'robotframework-demo',
            'reason': 'wrong_metadata',
            'comment': 'Bad category attempt',
        }).get_json()['flag']

        response = self.client.post(
            f"/api/admin/flags/{created['id']}/edit",
            headers=self._admin_headers(),
            json={
                'description': 'Should not be saved',
                'primary_category': 'not-a-real-category',
            },
        )
        self.assertEqual(response.status_code, 400)
        after = self.storage.get_library_by_name('robotframework-demo')
        self.assertEqual(after['description'], original['description'])
        self.assertIsNotNone(self.storage.get_flag(created['id']))

    def test_admin_create_rejects_invalid_category_before_insert(self):
        response = self.client.post(
            '/api/admin/libraries',
            headers=self._admin_headers(),
            json={
                'name': 'robotframework-bad-cat',
                'description': 'Should not be created',
                'primary_category': 'not-a-real-category',
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.storage.get_library_by_name('robotframework-bad-cat'))

    def test_admin_clear_field_locks(self):
        self.storage.set_field_locks('robotframework-demo', ['description', 'license'])
        cleared = self.client.put(
            '/api/admin/libraries/robotframework-demo/locks',
            headers=self._admin_headers(),
            json={'fields': []},
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.get_json()['admin_locked_fields'], [])

    def test_admin_set_and_clear_category(self):
        set_cat = self.client.put(
            '/api/admin/libraries/robotframework-demo/category',
            headers=self._admin_headers(),
            json={
                'primary_category': 'api-testing',
                'reason': 'Manual correction',
            },
        )
        self.assertEqual(set_cat.status_code, 200)
        body = set_cat.get_json()['library']
        self.assertEqual(body['primary_category'], 'api-testing')
        self.assertEqual(body['category_source'], 'override')

        cleared = self.client.delete(
            '/api/admin/libraries/robotframework-demo/category',
            headers=self._admin_headers(),
        )
        self.assertEqual(cleared.status_code, 200)
        cleared_lib = cleared.get_json()['library']
        self.assertEqual(cleared_lib.get('category_source'), 'auto')

    def test_admin_create_with_category(self):
        created = self.client.post(
            '/api/admin/libraries',
            headers=self._admin_headers(),
            json={
                'name': 'robotframework-cat-add',
                'description': 'Added with category',
                'primary_category': 'database',
            },
        )
        self.assertEqual(created.status_code, 201)
        lib = created.get_json()['library']
        self.assertEqual(lib['primary_category'], 'database')
        self.assertEqual(lib['category_source'], 'override')

    def test_admin_page_renders_login(self):
        response = self.client.get('/admin/login')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Admin login', html)
        self.assertIn('admin-gate', html)

    def test_index_has_flag_dialog(self):
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('flag-dialog', html)
        self.assertIn('Flag package', html)


if __name__ == '__main__':
    unittest.main()
