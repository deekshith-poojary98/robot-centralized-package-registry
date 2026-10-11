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


if __name__ == '__main__':
    unittest.main()
