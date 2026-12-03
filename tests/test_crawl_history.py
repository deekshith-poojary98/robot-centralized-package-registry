"""Tests for crawl run history storage and admin APIs."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tests.mongo_test_utils import make_test_storage
import app as app_module


class CrawlHistoryTest(unittest.TestCase):
    def setUp(self):
        self.storage = make_test_storage()
        self._previous_storage = app_module.storage
        self._previous_token = app_module.ADMIN_TOKEN
        self._previous_crawl_thread = app_module._crawl_thread
        app_module.storage = self.storage
        app_module.ADMIN_TOKEN = 'test-admin-token'
        app_module._crawl_thread = None
        app_module.app.config['TESTING'] = True
        app_module.app.config['SECRET_KEY'] = 'test-secret'
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.storage = self._previous_storage
        app_module.ADMIN_TOKEN = self._previous_token
        app_module._crawl_thread = self._previous_crawl_thread

    def test_crawl_run_lifecycle(self):
        run_id = self.storage.start_crawl_run(workers=4, library_count_before=10)
        self.storage.update_crawl_run(
            run_id,
            current_phase='analyzing',
            packages_discovered=100,
            packages_processed=40,
            packages_detected=12,
            packages_skipped=28,
        )
        self.storage.add_crawl_event(
            run_id, 'Progress: 40/100 analyzed', phase='analyzing'
        )
        finished = self.storage.finish_crawl_run(
            run_id,
            status='completed',
            packages_processed=100,
            packages_detected=30,
            packages_skipped=70,
            library_count_after=40,
            summary_json={'ok': True},
        )
        self.assertEqual(finished['status'], 'completed')
        self.assertEqual(finished['packages_detected'], 30)
        self.assertIsNotNone(finished['finished_at'])

        detail = self.storage.get_crawl_run(run_id, include_events=True)
        self.assertGreaterEqual(len(detail['events']), 3)
        self.assertEqual(detail['summary']['ok'], True)

        runs = self.storage.list_crawl_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]['id'], run_id)

    def test_admin_crawl_apis(self):
        run_id = self.storage.start_crawl_run(workers=2)
        self.storage.add_crawl_event(run_id, 'Discovering…', phase='discovering')
        self.storage.finish_crawl_run(run_id, status='completed')

        unauthorized = self.client.get('/api/admin/crawls')
        self.assertEqual(unauthorized.status_code, 401)

        listed = self.client.get(
            '/api/admin/crawls',
            headers={'X-Admin-Token': 'test-admin-token'},
        )
        self.assertEqual(listed.status_code, 200)
        data = listed.get_json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['runs'][0]['id'], run_id)
        self.assertIn('worker_running', data)

        detail = self.client.get(
            f'/api/admin/crawls/{run_id}',
            headers={'X-Admin-Token': 'test-admin-token'},
        )
        self.assertEqual(detail.status_code, 200)
        run = detail.get_json()['run']
        self.assertEqual(run['status'], 'completed')
        self.assertTrue(any('Crawl started' in e['message'] for e in run['events']))

    def test_admin_start_crawl_rejects_when_active(self):
        run_id = self.storage.start_crawl_run(workers=1)
        blocked = self.client.post(
            '/api/admin/crawls/start',
            headers={'X-Admin-Token': 'test-admin-token'},
            json={},
        )
        self.assertEqual(blocked.status_code, 409)
        self.storage.finish_crawl_run(run_id, status='failed', error_message='cleanup')

    def test_admin_start_crawl_starts_background(self):
        from unittest.mock import patch
        import time

        started = {'called': False}

        def fake_main():
            started['called'] = True

        with patch('backend.crawler.main', fake_main):
            response = self.client.post(
                '/api/admin/crawls/start',
                headers={'X-Admin-Token': 'test-admin-token'},
                json={},
            )
            self.assertEqual(response.status_code, 202)
            self.assertTrue(response.get_json().get('started'))
            for _ in range(50):
                if started['called']:
                    break
                time.sleep(0.02)
            self.assertTrue(started['called'])

    def test_admin_force_crawl_cannot_start_second_live_worker(self):
        from unittest.mock import patch
        import threading
        import time

        started = threading.Event()
        release = threading.Event()

        def blocking_main():
            started.set()
            release.wait(timeout=5)

        with patch('backend.crawler.main', blocking_main):
            first = self.client.post(
                '/api/admin/crawls/start',
                headers={'X-Admin-Token': 'test-admin-token'},
                json={},
            )
            self.assertEqual(first.status_code, 202)
            self.assertTrue(started.wait(2))

            forced = self.client.post(
                '/api/admin/crawls/start',
                headers={'X-Admin-Token': 'test-admin-token'},
                json={'force': True},
            )
            self.assertEqual(forced.status_code, 409)
            body = forced.get_json()
            self.assertTrue(body.get('worker_running'))
            self.assertFalse(body.get('force_allowed'))
            release.set()
            time.sleep(0.05)

    def test_admin_force_crawl_clears_stale_db_run(self):
        from unittest.mock import patch
        import time

        stale_id = self.storage.start_crawl_run(workers=1)
        started = {'called': False}

        def fake_main():
            started['called'] = True

        with patch('backend.crawler.main', fake_main):
            forced = self.client.post(
                '/api/admin/crawls/start',
                headers={'X-Admin-Token': 'test-admin-token'},
                json={'force': True},
            )
            self.assertEqual(forced.status_code, 202)
            for _ in range(50):
                if started['called']:
                    break
                time.sleep(0.02)
            self.assertTrue(started['called'])

        stale = self.storage.get_crawl_run(stale_id)
        self.assertEqual(stale['status'], 'failed')

    def test_failed_crawl_records_error(self):
        run_id = self.storage.start_crawl_run()
        self.storage.finish_crawl_run(
            run_id,
            status='failed',
            error_message='network down',
        )
        run = self.storage.get_crawl_run(run_id, include_events=True)
        self.assertEqual(run['status'], 'failed')
        self.assertEqual(run['error_message'], 'network down')
        self.assertTrue(any(e['level'] == 'error' for e in run['events']))

    def test_crawl_stores_skipped_package_names(self):
        run_id = self.storage.start_crawl_run(workers=2)
        skipped = [
            {'name': 'robot-webcam', 'reason': 'not_rf'},
            {'name': 'robotframework', 'reason': 'excluded'},
        ]
        self.storage.finish_crawl_run(
            run_id,
            status='completed',
            packages_skipped=2,
            skipped_packages=skipped,
            summary_json={'skipped_packages': skipped},
        )
        detail = self.client.get(
            f'/api/admin/crawls/{run_id}',
            headers={'X-Admin-Token': 'test-admin-token'},
        ).get_json()['run']
        names = {item['name'] for item in detail['skipped_packages']}
        self.assertEqual(names, {'robot-webcam', 'robotframework'})
        self.assertFalse(detail.get('skipped_packages_derived'))

    def test_crawl_derives_skipped_names_from_debug_file(self):
        run_id = self.storage.start_crawl_run(workers=1)
        with tempfile.TemporaryDirectory() as tmp:
            debug_path = Path(tmp) / 'debug_packages_test.json'
            debug_path.write_text(json.dumps({
                'packages': [
                    {
                        'package_name': 'plain-webcam-tool',
                        'package_info': {
                            'name': 'plain-webcam-tool',
                            'description': 'Control a webcam hardware device',
                        },
                    },
                    {
                        'package_name': 'robotframework-demo-lib',
                        'package_info': {
                            'name': 'robotframework-demo-lib',
                            'description': 'A Robot Framework library for demos',
                        },
                    },
                ],
            }), encoding='utf-8')
            self.storage.add_library({
                'name': 'robotframework-demo-lib',
                'version': '1.0.0',
                'description': 'A Robot Framework library for demos',
                'confidence_score': 0.9,
            })
            self.storage.finish_crawl_run(
                run_id,
                status='completed',
                packages_skipped=1,
                debug_file=str(debug_path),
            )
            detail = self.storage.get_crawl_run(run_id, include_events=True)

        self.assertTrue(detail.get('skipped_packages_derived'))
        self.assertEqual(
            [item['name'] for item in detail['skipped_packages']],
            ['plain-webcam-tool'],
        )
        self.assertEqual(detail['skipped_packages'][0]['reason'], 'not_rf')


if __name__ == '__main__':
    unittest.main()
