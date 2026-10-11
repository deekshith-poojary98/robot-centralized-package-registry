"""Playwright browser regression tests for the primary discovery journey."""

import os
import socket
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / '.env')
load_dotenv(ROOT / '.env.local')

from werkzeug.serving import make_server
from backend.storage import Storage
import app as app_module

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@unittest.skipUnless(HAS_PLAYWRIGHT, 'playwright is not installed')
class BrowserE2ETest(unittest.TestCase):
    server = None
    thread = None
    base_url = None

    @classmethod
    def setUpClass(cls):
        # Ensure e2e uses the live MongoDB registry even if other tests swapped storage.
        app_module.storage = Storage()
        app_module.app.config['TESTING'] = False
        port = _free_port()
        cls.base_url = f'http://127.0.0.1:{port}'
        cls.server = make_server('127.0.0.1', port, app_module.app, threaded=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(cls.base_url, timeout=0.5) as resp:
                    if resp.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError('Test server failed to start')

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, 'browser', None):
            cls.browser.close()
        if getattr(cls, 'playwright', None):
            cls.playwright.stop()
        if cls.server:
            cls.server.shutdown()

    def setUp(self):
        self.context = self.browser.new_context()
        self.page = self.context.new_page()

    def tearDown(self):
        self.context.close()

    def test_homepage_search_filter_sort_pagination_reset(self):
        page = self.page
        page.goto(self.base_url)
        page.wait_for_selector('#results-count')
        self.assertIn('Find Robot Framework libraries', page.locator('h1').inner_text())
        self.assertNotIn('official package registry', page.content().lower())

        page.fill('#search-input', 'selenium')
        page.wait_for_function(
            "() => document.getElementById('results-count')?.textContent?.includes('selenium')"
        )
        self.assertIn('q=selenium', page.url)
        self.assertGreater(page.locator('.library-row').count(), 0)
        first = page.locator('.library-row__name').first.inner_text().lower()
        self.assertIn('selenium', first)

        page.select_option('#license-filter', 'Apache')
        page.wait_for_function(
            "() => new URL(location.href).searchParams.get('license') === 'Apache'"
        )
        self.assertEqual(page.locator('#license-filter').input_value(), 'Apache')

        page.select_option('#category-filter', 'browser-automation')
        page.wait_for_function(
            "() => new URL(location.href).searchParams.get('category') === 'browser-automation'"
        )
        self.assertEqual(page.locator('#category-filter').input_value(), 'browser-automation')

        page.select_option('#sort-select', 'name')
        page.wait_for_function(
            "() => new URL(location.href).searchParams.get('sort') === 'name'"
        )

        # Pagination may or may not appear depending on filtered total.
        if page.locator('#next-page').is_visible() and page.locator('#next-page').is_enabled():
            page.click('#next-page')
            page.wait_for_function(
                "() => new URL(location.href).searchParams.get('page') === '2'"
            )
            page.click('#prev-page')
            page.wait_for_function(
                "() => !new URL(location.href).searchParams.get('page')"
            )

        page.click('#reset-filters')
        page.wait_for_function(
            "() => !location.search && document.body.classList.contains('is-results-mode') === false"
        )
        self.assertEqual(page.locator('#search-input').input_value(), '')
        self.assertEqual(page.locator('#category-filter').input_value(), '')

    def test_empty_results_state(self):
        page = self.page
        page.goto(self.base_url)
        page.fill('#search-input', 'zzz-no-such-package-xyz')
        page.wait_for_selector('#empty-reset')
        self.assertIn('No libraries found', page.locator('.state h3').inner_text())
        page.click('#empty-reset')
        page.wait_for_function("() => !location.search")

    def test_failed_api_request_shows_retry(self):
        page = self.page
        page.route('**/api/libraries?*', lambda route: route.fulfill(
            status=500,
            content_type='application/json',
            body='{"error":"Simulated failure"}',
        ))
        page.goto(self.base_url)
        page.wait_for_selector('#retry-load')
        self.assertIn('Could not load libraries', page.locator('.state h3').inner_text())
        self.assertIn('Simulated failure', page.locator('.state').inner_text())

    def test_mobile_filters_collapsed_and_no_overflow(self):
        page = self.page
        page.set_viewport_size({'width': 390, 'height': 844})
        page.goto(self.base_url)
        page.wait_for_selector('#search-input')
        disclosure = page.locator('#filters-disclosure')
        self.assertTrue(disclosure.count() == 1)
        # Closed by default on narrow viewports.
        self.assertFalse(disclosure.evaluate('el => el.open'))
        panel_h = page.locator('.search-panel').evaluate('el => el.getBoundingClientRect().height')
        self.assertLess(panel_h, 280)
        overflow = page.evaluate(
            '() => document.documentElement.scrollWidth > window.innerWidth'
        )
        self.assertFalse(overflow)

        page.fill('#search-input', 'browser')
        page.wait_for_function(
            "() => document.getElementById('results-count')?.textContent?.includes('browser')"
        )
        page.wait_for_timeout(500)
        sticky_cover = page.evaluate(
            """() => {
                const panel = document.querySelector('.search-panel');
                const results = document.getElementById('results');
                return panel.getBoundingClientRect().bottom - results.getBoundingClientRect().top;
            }"""
        )
        self.assertLess(sticky_cover, 48)

    def test_keyboard_access_to_search_and_theme(self):
        page = self.page
        page.goto(self.base_url)
        page.wait_for_selector('#search-input')
        page.focus('#search-input')
        page.keyboard.type('pabot')
        page.keyboard.press('Enter')
        page.wait_for_function(
            "() => document.getElementById('results-count')?.textContent?.toLowerCase().includes('pabot')"
        )
        page.focus('#theme-toggle')
        page.keyboard.press('Enter')
        theme = page.evaluate("() => document.documentElement.getAttribute('data-theme')")
        self.assertIn(theme, ('light', 'dark'))

    def test_browser_back_restores_search(self):
        page = self.page
        page.goto(self.base_url)
        page.fill('#search-input', 'selenium')
        page.wait_for_function("() => location.search.includes('q=selenium')")
        page.fill('#search-input', 'browser')
        page.wait_for_function("() => location.search.includes('q=browser')")
        page.go_back()
        page.wait_for_function("() => location.search.includes('q=selenium')")
        self.assertEqual(page.locator('#search-input').input_value(), 'selenium')


if __name__ == '__main__':
    unittest.main()
