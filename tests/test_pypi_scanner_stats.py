"""Tests for pypistats download-stat failure handling."""

import os
import sys
import unittest
from unittest.mock import MagicMock

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from backend.pypi_scanner import PyPIScanner


class _Resp:
    def __init__(self, status, payload=None, text=''):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f'{self.status_code}')


class DownloadStatsTest(unittest.TestCase):
    def setUp(self):
        self.scanner = PyPIScanner(rate_limit_delay=0)

    def test_overall_404_keeps_recent_stats(self):
        def fake_get(url, timeout=10):
            if 'recent' in url:
                return _Resp(200, {'data': {'last_month': 100, 'last_week': 10}})
            return _Resp(404, {})

        self.scanner.session.get = fake_get  # type: ignore[method-assign]
        stats = self.scanner._get_download_stats('demo-pkg')
        self.assertIsNotNone(stats)
        assert stats is not None
        self.assertIsNone(stats['overall'])
        self.assertEqual(stats['last_month'], 100)
        self.assertEqual(stats['last_week'], 10)

    def test_overall_429_keeps_recent_stats(self):
        def fake_get(url, timeout=10):
            if 'recent' in url:
                return _Resp(200, {'data': {'last_month': 50, 'last_week': 5}})
            return _Resp(429, text='rate limited')

        self.scanner.session.get = fake_get  # type: ignore[method-assign]
        stats = self.scanner._get_download_stats('demo-pkg')
        self.assertIsNotNone(stats)
        assert stats is not None
        self.assertIsNone(stats['overall'])
        self.assertEqual(stats['last_month'], 50)

    def test_recent_429_returns_none(self):
        self.scanner.session.get = MagicMock(return_value=_Resp(429, text='rate limited'))
        stats = self.scanner._get_download_stats('demo-pkg')
        self.assertIsNone(stats)

    def test_overall_sums_without_mirrors_only(self):
        def fake_get(url, timeout=10):
            if 'recent' in url:
                return _Resp(200, {'data': {'last_month': 10, 'last_week': 2}})
            return _Resp(200, {
                'data': [
                    {'category': 'with_mirrors', 'date': '2026-01-01', 'downloads': 100},
                    {'category': 'without_mirrors', 'date': '2026-01-01', 'downloads': 40},
                    {'category': 'with_mirrors', 'date': '2026-01-02', 'downloads': 50},
                    {'category': 'without_mirrors', 'date': '2026-01-02', 'downloads': 20},
                ]
            })

        self.scanner.session.get = fake_get  # type: ignore[method-assign]
        stats = self.scanner._get_download_stats('Demo-Pkg')
        self.assertIsNotNone(stats)
        assert stats is not None
        self.assertEqual(stats['overall'], 60)
        self.assertEqual(stats['last_month'], 10)

    def test_overall_fallback_with_mirrors_when_without_missing(self):
        rows = [
            {'category': 'with_mirrors', 'downloads': 11},
            {'category': 'with_mirrors', 'downloads': 9},
        ]
        self.assertEqual(PyPIScanner._sum_overall_downloads(rows), 20)

    def test_stats_api_uses_lowercase_package_name(self):
        seen = []

        def fake_get(url, timeout=10):
            seen.append(url)
            if 'recent' in url:
                return _Resp(200, {'data': {'last_month': 1, 'last_week': 1}})
            return _Resp(200, {'data': []})

        self.scanner.session.get = fake_get  # type: ignore[method-assign]
        self.scanner._get_download_stats('robotframework-PuppeteerLibrary')
        self.assertTrue(any('robotframework-puppeteerlibrary' in u for u in seen))
        self.assertFalse(any('PuppeteerLibrary' in u for u in seen))

    def test_normalize_license_from_expression_and_classifier(self):
        self.assertEqual(
            PyPIScanner._normalize_license(
                '',
                'Apache-2.0',
                ['License :: OSI Approved :: Apache Software License'],
            ),
            'Apache-2.0',
        )
        self.assertEqual(
            PyPIScanner._normalize_license('LGPL', None, []),
            'LGPL',
        )


if __name__ == '__main__':
    unittest.main()
