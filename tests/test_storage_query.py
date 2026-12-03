"""Tests for server-side library query, filters, and pagination."""

import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.mongo_test_utils import make_test_storage


class StorageQueryTest(unittest.TestCase):
    def setUp(self):
        self.storage = make_test_storage()
        now = datetime.utcnow()
        samples = [
            {
                'name': 'robotframework-seleniumlibrary',
                'version': '6.0.0',
                'description': 'Web testing library for Robot Framework',
                'license': 'Apache License 2.0',
                'home_page': 'https://example.com',
                'pypi_url': 'https://pypi.org/project/robotframework-seleniumlibrary/',
                'github_url': 'https://github.com/robotframework/SeleniumLibrary',
                'last_update': (now - timedelta(days=10)).isoformat(),
                'requires_python': '>=3.8',
                'downloads_total': 20000000,
                'downloads_last_month': 1000000,
                'downloads_last_week': 200000,
                'confidence_score': 0.6,
            },
            {
                'name': 'robotframework-requests',
                'version': '0.9.0',
                'description': 'HTTP library wrapper',
                'license': 'MIT',
                'home_page': '',
                'pypi_url': 'https://pypi.org/project/robotframework-requests/',
                'github_url': 'https://github.com/example/requests',
                'last_update': (now - timedelta(days=40)).isoformat(),
                'requires_python': '>=3.10',
                'downloads_total': 15000000,
                'downloads_last_month': 900000,
                'downloads_last_week': 180000,
                'confidence_score': 0.6,
            },
            {
                'name': 'mystery-rf-tool',
                'version': '1.0.0',
                'description': 'Unknown metadata package',
                'license': '',
                'home_page': '',
                'pypi_url': 'https://pypi.org/project/mystery-rf-tool/',
                'github_url': None,
                'last_update': None,
                'requires_python': None,
                'downloads_total': 10,
                'downloads_last_month': 1,
                'downloads_last_week': 0,
                'confidence_score': 0.2,
            },
            {
                'name': 'alpha-helper',
                'version': '2.0.0',
                'description': 'Alphabetically first helper',
                'license': 'BSD',
                'home_page': '',
                'pypi_url': 'https://pypi.org/project/alpha-helper/',
                'github_url': '',
                'last_update': (now - timedelta(days=5)).isoformat(),
                'requires_python': '>=3.7',
                'downloads_total': 100,
                'downloads_last_month': 20,
                'downloads_last_week': 5,
                'confidence_score': 0.5,
            },
            {
                'name': 'selenium',
                'version': '4.0.0',
                'description': 'Exact name match candidate',
                'license': 'Apache-2.0',
                'home_page': '',
                'pypi_url': 'https://pypi.org/project/selenium/',
                'github_url': 'https://github.com/example/selenium',
                'last_update': (now - timedelta(days=3)).isoformat(),
                'requires_python': '>=3.8',
                'downloads_total': 50,
                'downloads_last_month': 5,
                'downloads_last_week': 1,
                'confidence_score': 0.4,
            },
        ]
        for sample in samples:
            self.assertTrue(self.storage.add_library(sample))

    def test_pagination_boundaries(self):
        page1 = self.storage.query_libraries(page=1, per_page=2, sort='name')
        self.assertEqual(page1['count'], 2)
        self.assertEqual(page1['total'], 5)
        self.assertEqual(page1['total_pages'], 3)
        self.assertEqual(page1['page'], 1)

        page3 = self.storage.query_libraries(page=3, per_page=2, sort='name')
        self.assertEqual(page3['count'], 1)
        self.assertEqual(page3['page'], 3)

        overflow = self.storage.query_libraries(page=99, per_page=2, sort='name')
        self.assertEqual(overflow['page'], 3)
        self.assertEqual(overflow['count'], 1)

    def test_empty_dataset(self):
        empty = make_test_storage()
        result = empty.query_libraries()
        self.assertEqual(result['total'], 0)
        self.assertEqual(result['total_pages'], 0)
        self.assertEqual(result['libraries'], [])
        self.assertEqual(result['page'], 1)

    def test_search_across_dataset(self):
        result = self.storage.query_libraries(search='selenium', sort='downloads')
        names = [lib['name'] for lib in result['libraries']]
        self.assertIn('robotframework-seleniumlibrary', names)
        self.assertIn('selenium', names)
        self.assertEqual(names[0], 'selenium')  # exact match first

    def test_missing_license_excluded(self):
        result = self.storage.query_libraries(license_filter='MIT')
        names = [lib['name'] for lib in result['libraries']]
        self.assertEqual(names, ['robotframework-requests'])
        self.assertNotIn('mystery-rf-tool', names)

    def test_gpl_filter_excludes_lgpl(self):
        self.assertTrue(self.storage.add_library({
            'name': 'robotframework-gpl-lib',
            'version': '1.0.0',
            'description': 'GPL licensed',
            'license': 'GPL-3.0',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/robotframework-gpl-lib/',
            'confidence_score': 0.5,
            'downloads_total': 1,
        }))
        self.assertTrue(self.storage.add_library({
            'name': 'robotframework-lgpl-lib',
            'version': '1.0.0',
            'description': 'LGPL licensed',
            'license': 'LGPL',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/robotframework-lgpl-lib/',
            'confidence_score': 0.5,
            'downloads_total': 1,
        }))
        result = self.storage.query_libraries(license_filter='GPL')
        names = [lib['name'] for lib in result['libraries']]
        self.assertIn('robotframework-gpl-lib', names)
        self.assertNotIn('robotframework-lgpl-lib', names)

    def test_missing_python_excluded(self):
        result = self.storage.query_libraries(python_version='3.8')
        names = [lib['name'] for lib in result['libraries']]
        self.assertIn('robotframework-seleniumlibrary', names)
        self.assertIn('alpha-helper', names)
        self.assertNotIn('robotframework-requests', names)  # requires 3.10
        self.assertNotIn('mystery-rf-tool', names)  # missing requires_python

    def test_has_github_filter(self):
        yes = self.storage.query_libraries(has_github='yes')
        no = self.storage.query_libraries(has_github='no')
        self.assertTrue(all(lib.get('github_url') for lib in yes['libraries']))
        self.assertTrue(all(not lib.get('github_url') for lib in no['libraries']))
        self.assertEqual(yes['total'] + no['total'], 5)

    def test_updated_filter_excludes_missing(self):
        result = self.storage.query_libraries(updated_within_days=30)
        names = [lib['name'] for lib in result['libraries']]
        self.assertNotIn('mystery-rf-tool', names)
        self.assertNotIn('robotframework-requests', names)  # 40 days ago
        self.assertIn('robotframework-seleniumlibrary', names)

    def test_sort_across_pages(self):
        page1 = self.storage.query_libraries(sort='downloads', page=1, per_page=2)
        page2 = self.storage.query_libraries(sort='downloads', page=2, per_page=2)
        totals = [lib['downloads_total'] for lib in page1['libraries'] + page2['libraries']]
        self.assertEqual(totals, sorted(totals, reverse=True))

    def test_min_confidence(self):
        result = self.storage.query_libraries(min_confidence=0.5)
        self.assertTrue(all((lib['confidence_score'] or 0) >= 0.5 for lib in result['libraries']))
        self.assertNotIn('mystery-rf-tool', [lib['name'] for lib in result['libraries']])

    def test_per_page_cap(self):
        result = self.storage.query_libraries(per_page=1000)
        self.assertEqual(result['per_page'], 100)

    def test_average_confidence(self):
        avg = self.storage.get_average_confidence()
        self.assertGreater(avg, 0)

    def test_recrawl_preserves_downloads_when_stats_missing(self):
        """Re-crawl must not wipe download counts when pypistats returns None."""
        name = 'robotframework-seleniumlibrary'
        before = self.storage.query_libraries(search=name)['libraries'][0]
        self.assertEqual(before['downloads_total'], 20000000)
        detected_at = before['detected_at']

        self.assertTrue(self.storage.add_library({
            'name': name,
            'version': '6.1.0',
            'description': 'Updated description',
            'license': 'Apache License 2.0',
            'home_page': 'https://example.com',
            'pypi_url': before['pypi_url'],
            'github_url': before['github_url'],
            'last_update': before['last_update'],
            'requires_python': '>=3.8',
            'downloads_total': None,
            'downloads_last_month': None,
            'downloads_last_week': None,
            'confidence_score': 0.7,
        }))

        after = self.storage.query_libraries(search=name)['libraries'][0]
        self.assertEqual(after['version'], '6.1.0')
        self.assertEqual(after['description'], 'Updated description')
        self.assertEqual(after['downloads_total'], 20000000)
        self.assertEqual(after['downloads_last_month'], 1000000)
        self.assertEqual(after['downloads_last_week'], 200000)
        self.assertEqual(after['detected_at'], detected_at)
        self.assertEqual(after['confidence_score'], 0.7)

    def test_recrawl_preserves_real_zero_downloads(self):
        """NULL from a failed fetch must not overwrite a legitimate zero."""
        self.assertTrue(self.storage.add_library({
            'name': 'zero-downloads-lib',
            'version': '1.0.0',
            'description': 'Never downloaded',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/zero-downloads-lib/',
            'github_url': 'https://github.com/example/zero',
            'last_update': datetime.utcnow().isoformat(),
            'requires_python': '>=3.8',
            'downloads_total': 0,
            'downloads_last_month': 0,
            'downloads_last_week': 0,
            'confidence_score': 0.4,
        }))
        self.assertTrue(self.storage.add_library({
            'name': 'zero-downloads-lib',
            'version': '1.0.1',
            'description': 'Never downloaded',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/zero-downloads-lib/',
            'github_url': None,
            'last_update': datetime.utcnow().isoformat(),
            'requires_python': '>=3.8',
            'downloads_total': None,
            'downloads_last_month': None,
            'downloads_last_week': None,
            'confidence_score': 0.4,
        }))
        row = self.storage.query_libraries(search='zero-downloads-lib')['libraries'][0]
        self.assertEqual(row['version'], '1.0.1')
        self.assertEqual(row['downloads_total'], 0)
        self.assertEqual(row['downloads_last_month'], 0)
        self.assertEqual(row['downloads_last_week'], 0)
        self.assertEqual(row['github_url'], 'https://github.com/example/zero')

    def test_recrawl_partial_stats_update_per_field(self):
        """Each download field is COALESCE'd independently on refresh."""
        self.assertTrue(self.storage.add_library({
            'name': 'partial-stats-lib',
            'version': '1.0.0',
            'description': 'Partial refresh candidate',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/partial-stats-lib/',
            'github_url': 'https://github.com/example/partial',
            'last_update': datetime.utcnow().isoformat(),
            'requires_python': '>=3.8',
            'downloads_total': 99999,
            'downloads_last_month': 4200,
            'downloads_last_week': 850,
            'confidence_score': 0.5,
        }))
        self.assertTrue(self.storage.add_library({
            'name': 'partial-stats-lib',
            'version': '1.1.0',
            'description': 'Partial refresh candidate',
            'license': 'MIT',
            'home_page': '',
            'pypi_url': 'https://pypi.org/project/partial-stats-lib/',
            'github_url': 'https://github.com/example/partial',
            'last_update': datetime.utcnow().isoformat(),
            'requires_python': '>=3.8',
            'downloads_total': None,
            'downloads_last_month': None,
            'downloads_last_week': 900,
            'confidence_score': 0.5,
        }))
        row = self.storage.query_libraries(search='partial-stats-lib')['libraries'][0]
        self.assertEqual(row['downloads_total'], 99999)
        self.assertEqual(row['downloads_last_month'], 4200)
        self.assertEqual(row['downloads_last_week'], 900)

    def test_category_filter_composes_with_search_and_pagination(self):
        browser = self.storage.query_libraries(
            category='browser-automation', sort='name', page=1, per_page=10
        )
        self.assertGreaterEqual(browser['total'], 1)
        names = [lib['name'] for lib in browser['libraries']]
        self.assertIn('robotframework-seleniumlibrary', names)
        self.assertTrue(
            all(lib.get('primary_category') == 'browser-automation' for lib in browser['libraries'])
        )

        api = self.storage.query_libraries(category='api-testing', search='requests')
        self.assertEqual(api['total'], 1)
        self.assertEqual(api['libraries'][0]['name'], 'robotframework-requests')

        other = self.storage.query_libraries(category='other', sort='name')
        other_names = {lib['name'] for lib in other['libraries']}
        self.assertIn('mystery-rf-tool', other_names)

        page = self.storage.query_libraries(
            category='browser-automation', page=1, per_page=1, sort='name'
        )
        self.assertEqual(page['count'], 1)
        self.assertGreaterEqual(page['total'], page['count'])
        self.assertNotIn('category_evidence', page['libraries'][0])


if __name__ == '__main__':
    unittest.main()
