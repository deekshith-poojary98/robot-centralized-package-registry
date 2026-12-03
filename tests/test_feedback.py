"""Tests for public site feedback and admin review."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.mongo_test_utils import make_test_storage
import app as app_module


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.storage = make_test_storage()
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

    def test_public_feedback_create(self):
        response = self.client.post('/api/feedback', json={
            'type': 'bug',
            'message': 'Search filters overflow on mobile',
            'email': 'user@example.com',
            'page_url': 'http://localhost:5001/',
        })
        self.assertEqual(response.status_code, 201)
        body = response.get_json()['feedback']
        self.assertEqual(body['type'], 'bug')
        self.assertEqual(body['status'], 'open')
        self.assertEqual(body['email'], 'user@example.com')

    def test_public_feedback_requires_message(self):
        response = self.client.post('/api/feedback', json={
            'type': 'suggestion',
            'message': '  ',
        })
        self.assertEqual(response.status_code, 400)

    def test_public_feedback_rejects_javascript_page_url(self):
        response = self.client.post('/api/feedback', json={
            'type': 'bug',
            'message': 'XSS probe',
            'page_url': "javascript:alert('xss')",
        })
        self.assertEqual(response.status_code, 201)
        body = response.get_json()['feedback']
        self.assertIsNone(body.get('page_url'))

    def test_public_feedback_keeps_https_page_url(self):
        response = self.client.post('/api/feedback', json={
            'type': 'suggestion',
            'message': 'Real page',
            'page_url': 'https://example.com/registry?q=1',
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.get_json()['feedback']['page_url'],
            'https://example.com/registry?q=1',
        )

    def test_admin_list_and_resolve_feedback(self):
        created = self.client.post('/api/feedback', json={
            'type': 'suggestion',
            'message': 'Add dark-mode keyboard shortcut',
        }).get_json()['feedback']

        listed = self.client.get(
            '/api/admin/feedback',
            headers=self._admin_headers(),
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()['count'], 1)

        resolved = self.client.post(
            f"/api/admin/feedback/{created['id']}/resolve",
            headers=self._admin_headers(),
            json={'admin_note': 'Done'},
        )
        self.assertEqual(resolved.status_code, 200)
        self.assertTrue(resolved.get_json().get('deleted'))
        self.assertIsNone(self.storage.get_feedback(created['id']))

        open_items = self.client.get(
            '/api/admin/feedback?status=open',
            headers=self._admin_headers(),
        ).get_json()
        self.assertEqual(open_items['count'], 0)

    def test_index_has_feedback_fab(self):
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('feedback-open', html)
        self.assertIn('feedback-dialog', html)


if __name__ == '__main__':
    unittest.main()
