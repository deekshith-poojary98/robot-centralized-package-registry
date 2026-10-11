"""API tests for paginated libraries endpoint."""

import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.mongo_test_utils import make_test_storage
import app as app_module


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = make_test_storage()
        now = datetime.utcnow()
        self.storage.add_library({
            'name': 'robotframework-demo',
            'version': '1.0.0',
            'description': 'Demo library for API tests',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/robotframework-demo/',
            'github_url': 'https://github.com/example/demo',
            'last_update': now.isoformat(),
            'requires_python': '>=3.8',
            'downloads_total': 1000,
            'downloads_last_month': 100,
            'downloads_last_week': 10,
            'confidence_score': 0.6,
        })
        self.storage.add_library({
            'name': 'other-lib',
            'version': '2.0.0',
            'description': 'Another package',
            'license': '',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/other-lib/',
            'github_url': None,
            'last_update': (now - timedelta(days=200)).isoformat(),
            'requires_python': None,
            'downloads_total': 50,
            'downloads_last_month': 5,
            'downloads_last_week': 1,
            'confidence_score': 0.3,
        })

        self._previous_storage = app_module.storage
        app_module.storage = self.storage
        app_module.app.config['TESTING'] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.storage = self._previous_storage

    def test_libraries_pagination_shape(self):
        response = self.client.get('/api/libraries?page=1&per_page=1')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['total'], 2)
        self.assertEqual(data['page'], 1)
        self.assertEqual(data['per_page'], 1)
        self.assertEqual(data['total_pages'], 2)
        self.assertIn('libraries', data)
        self.assertEqual(len(data['libraries']), 1)

    def test_invalid_sort(self):
        response = self.client.get('/api/libraries?sort=not-a-sort')
        self.assertEqual(response.status_code, 400)
        self.assertIn('error', response.get_json())

    def test_invalid_has_github(self):
        response = self.client.get('/api/libraries?has_github=maybe')
        self.assertEqual(response.status_code, 400)

    def test_invalid_updated(self):
        response = self.client.get('/api/libraries?updated_within_days=abc')
        self.assertEqual(response.status_code, 400)

    def test_license_filter_excludes_missing(self):
        response = self.client.get('/api/libraries?license=MIT')
        data = response.get_json()
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['libraries'][0]['name'], 'robotframework-demo')

    def test_search(self):
        response = self.client.get('/api/libraries?search=demo')
        data = response.get_json()
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['libraries'][0]['name'], 'robotframework-demo')

    def test_category_filter_and_unknown(self):
        # Seed categorized packages
        self.storage.add_library({
            'name': 'robotframework-requests',
            'version': '1.0.0',
            'description': 'Robot Framework keyword library wrapper around requests',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/robotframework-requests/',
            'confidence_score': 0.8,
            'downloads_total': 500,
        })
        self.storage.add_library({
            'name': 'robotframework-mystery',
            'version': '1.0.0',
            'description': 'No description available',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/robotframework-mystery/',
            'confidence_score': 0.5,
            'downloads_total': 10,
        })

        ok = self.client.get('/api/libraries?category=api-testing')
        self.assertEqual(ok.status_code, 200)
        data = ok.get_json()
        self.assertGreaterEqual(data['total'], 1)
        self.assertTrue(
            all(lib.get('primary_category') == 'api-testing' for lib in data['libraries'])
        )
        self.assertEqual(data.get('category'), 'api-testing')
        # Response should include category fields without bulky evidence blobs.
        lib = data['libraries'][0]
        self.assertIn('primary_category', lib)
        self.assertNotIn('category_evidence', lib)
        self.assertNotIn('classifiers', lib)

        unknown = self.client.get('/api/libraries?category=not-a-real-category')
        self.assertEqual(unknown.status_code, 400)
        self.assertIn('categories', unknown.get_json())

        other = self.client.get('/api/libraries?category=other&sort=name')
        self.assertEqual(other.status_code, 200)
        other_data = other.get_json()
        self.assertGreaterEqual(other_data['total'], 1)
        for lib in other_data['libraries']:
            self.assertIn(lib.get('primary_category'), ('other', None, ''))

        combined = self.client.get(
            '/api/libraries?category=api-testing&license=MIT&search=requests&page=1&per_page=10'
        )
        self.assertEqual(combined.status_code, 200)
        combined_data = combined.get_json()
        self.assertGreaterEqual(combined_data['total'], 1)
        self.assertLessEqual(combined_data['count'], combined_data['total'])

    def test_categories_endpoint(self):
        response = self.client.get('/api/categories')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn('categories', data)
        self.assertIn('classifier_version', data)
        ids = {c['id'] for c in data['categories']}
        self.assertIn('api-testing', ids)
        self.assertIn('other', ids)

    def test_index_includes_category_filter(self):
        response = self.client.get('/')
        html = response.get_data(as_text=True)
        self.assertIn('category-filter', html)
        self.assertIn('api-testing', html)

    def test_stats(self):
        response = self.client.get('/api/stats')
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['total_libraries'], 2)
        self.assertIn('average_confidence', data)
        self.assertEqual(data['with_github'], 1)
        self.assertEqual(data['without_github'], 1)
        self.assertIn('updated_last_30_days', data)
        self.assertIn('low_confidence', data)
        self.assertIn('missing_license', data)
        self.assertIn('missing_python', data)

    def test_index_renders(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Find Robot Framework libraries', html)
        self.assertIn('community', html.lower())
        self.assertNotIn('official package registry', html.lower())
        self.assertIn('css/app.css', html)
        self.assertIn('js/app.js', html)
        self.assertIn('stats-toggle', html)
        self.assertIn('stats-panel', html)
        self.assertIn('stats-trending-list', html)
        self.assertIn('stats-top-list', html)
        self.assertIn('stats-recent-list', html)
        self.assertIn('Most downloaded', html)


if __name__ == '__main__':
    unittest.main()
