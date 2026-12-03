"""Unit tests for the deterministic category classifier and overrides."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from backend.categorization import CLASSIFIER_VERSION, classify_package
from backend.categorization.classifier import (
    apply_classification,
    should_reclassify,
)
from backend.categorization.overrides import load_overrides, save_overrides
from backend.categorization.taxonomy import OTHER_CATEGORY_ID, taxonomy_public
from tests.mongo_test_utils import make_test_storage


class TaxonomyTests(unittest.TestCase):
    def test_taxonomy_has_stable_ids(self):
        cats = taxonomy_public()
        ids = [c["id"] for c in cats]
        self.assertIn("browser-automation", ids)
        self.assertIn("api-testing", ids)
        self.assertIn(OTHER_CATEGORY_ID, ids)
        self.assertEqual(len(ids), len(set(ids)))


class ClassifierKnownExamplesTests(unittest.TestCase):
    def test_browser_selenium(self):
        result = classify_package({
            "name": "robotframework-seleniumlibrary",
            "description": "Web testing library for Robot Framework",
        })
        self.assertEqual(result.primary_category, "browser-automation")
        self.assertIn(result.confidence_level, {"high", "medium", "low"})
        self.assertTrue(result.evidence)

    def test_api_requests(self):
        result = classify_package({
            "name": "robotframework-requests",
            "description": "Robot Framework keyword library wrapper around requests",
        })
        self.assertEqual(result.primary_category, "api-testing")

    def test_database(self):
        result = classify_package({
            "name": "robotframework-databaselibrary",
            "description": "Database Library for Robot Framework",
        })
        self.assertEqual(result.primary_category, "database")

    def test_mobile_appium(self):
        result = classify_package({
            "name": "robotframework-appiumlibrary",
            "description": "Robot Framework Mobile app testing library for Appium",
        })
        self.assertEqual(result.primary_category, "mobile-testing")

    def test_desktop_white(self):
        result = classify_package({
            "name": "robotframework-whitelibrary",
            "description": "Windows GUI testing library for Robot Framework",
        })
        self.assertEqual(result.primary_category, "desktop-automation")

    def test_cloud_aws(self):
        result = classify_package({
            "name": "robotframework-aws",
            "description": "A python package to test AWS services in Robot Framework",
        })
        self.assertEqual(result.primary_category, "cloud-infrastructure")

    def test_test_data_faker(self):
        result = classify_package({
            "name": "robotframework-faker",
            "description": "Robot Framework wrapper for faker, a fake test data generator",
        })
        self.assertEqual(result.primary_category, "test-data-utilities")

    def test_reporting_allure(self):
        result = classify_package({
            "name": "allure-robotframework",
            "description": "Allure Robot Framework integration",
        })
        self.assertEqual(result.primary_category, "reporting-observability")

    def test_cicd_pabot(self):
        result = classify_package({
            "name": "robotframework-pabot",
            "description": "Parallel test runner for Robot Framework",
        })
        self.assertEqual(result.primary_category, "cicd-devtools")

    def test_protocols_ssh(self):
        result = classify_package({
            "name": "robotframework-sshlibrary",
            "description": "Robot Framework test library for SSH and SFTP",
        })
        self.assertEqual(result.primary_category, "protocols-messaging")


class ClassifierEdgeCaseTests(unittest.TestCase):
    def test_missing_metadata_unclassified(self):
        result = classify_package({"name": "robotframework-mysterypkg"})
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)
        self.assertEqual(result.confidence, 0.0)

    def test_empty_placeholder_description(self):
        result = classify_package({
            "name": "rf-clip",
            "description": "No description available",
        })
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)

    def test_malformed_inputs_safe(self):
        result = classify_package({
            "name": None,
            "description": None,
            "keywords": None,
            "classifiers": "not-a-list",
            "requires_dist": 123,
            "project_urls": "oops",
        })
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)

    def test_conflicting_signals_deterministic(self):
        pkg = {
            "name": "robotframework-selenium-requests",
            "description": "Combines selenium browser and requests HTTP helpers",
        }
        a = classify_package(pkg)
        b = classify_package(pkg)
        self.assertEqual(a.primary_category, b.primary_category)
        self.assertEqual(a.secondary_categories, b.secondary_categories)
        self.assertEqual(a.confidence, b.confidence)
        # Primary should be one of the two strong domains; secondary may capture the other.
        self.assertIn(
            a.primary_category,
            {"browser-automation", "api-testing"},
        )

    def test_generic_dependency_alone_stays_other(self):
        result = classify_package({
            "name": "robotframework-customclient",
            "description": "Client helpers",
            "requires_dist": ["requests>=2.0", "robotframework"],
        })
        # Generic deps like requests must not assign API without content signals.
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)

    def test_optional_extra_dependency_ignored(self):
        result = classify_package({
            "name": "robotframework-lsp",
            "description": "Language Server Protocol implementation for Robot Framework",
            "requires_dist": [
                "robotframework",
                "selenium>=4.0; extra == 'browser'",
            ],
        })
        self.assertEqual(result.primary_category, "cicd-devtools")
        self.assertNotEqual(result.primary_category, "browser-automation")

    def test_ride_editor_is_cicd(self):
        result = classify_package({
            "name": "robotframework-ride",
            "description": "IDE for Robot Framework test development",
            "requires_dist": ["requests>=2.0", "robotframework", "pyyaml"],
        })
        self.assertEqual(result.primary_category, "cicd-devtools")

    def test_android_uiautomation_is_mobile_not_desktop(self):
        result = classify_package({
            "name": "robotframework-androiduiautomation",
            "description": "Android UI automation library for Robot Framework",
        })
        self.assertEqual(result.primary_category, "mobile-testing")

    def test_webhook_listener_is_reporting(self):
        result = classify_package({
            "name": "robotframework-webhook-listener",
            "description": "Webhook listener publishing Robot Framework test results",
            "requires_dist": ["requests>=2.0", "robotframework"],
        })
        self.assertEqual(result.primary_category, "reporting-observability")

    def test_slack_notifier_is_reporting(self):
        result = classify_package({
            "name": "robotframework-slack-notifier",
            "description": "Slack notifications for Robot Framework results",
        })
        self.assertEqual(result.primary_category, "reporting-observability")

    def test_non_rf_package_stays_other(self):
        result = classify_package({
            "name": "rf-shap",
            "description": "SHAP values for machine learning models",
            "requires_dist": ["pyyaml", "numpy"],
        })
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)
        self.assertFalse(result.needs_review)
        self.assertTrue(
            any(
                "weak robot framework evidence" in (c.get("note") or "")
                for c in result.conflicting_signals
            )
        )

    def test_tied_scores_need_review(self):
        # Equal name-token scores for browser + api, no description to break the tie.
        result = classify_package({
            "name": "robotframework-selenium-requests",
            "description": "",
        })
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)
        self.assertTrue(result.needs_review)
        self.assertEqual(result.review_reason, "tied top score")
        self.assertIn("api-testing", result.secondary_categories)
        self.assertIn("browser-automation", result.secondary_categories)
        fields = result.to_storage_fields()
        self.assertTrue(fields["needs_review"])
        self.assertEqual(fields["review_reason"], "tied top score")

    def test_short_token_does_not_match_substring(self):
        # "ride" must not fire inside "override".
        result = classify_package({
            "name": "robotframework-env-override",
            "description": "Environment variable helpers for Robot Framework",
        })
        self.assertNotEqual(result.primary_category, "cicd-devtools")

    def test_pyyaml_dependency_alone_not_test_data(self):
        result = classify_package({
            "name": "robotframework-helpers",
            "description": "Misc helpers for Robot Framework",
            "requires_dist": ["pyyaml", "robotframework"],
        })
        self.assertEqual(result.primary_category, OTHER_CATEGORY_ID)

    def test_classifier_and_keyword_signals(self):
        # Sparse RF wording + strong content signals still assign (soft RF gate).
        result = classify_package({
            "name": "acme-rf-dbtools",
            "description": "Helpers",
            "keywords": "database, sql",
            "classifiers": ["Topic :: Database :: Front-Ends"],
        })
        self.assertEqual(result.primary_category, "database")
        self.assertTrue(result.needs_review)
        self.assertEqual(result.review_reason, "weak robot framework evidence")

    def test_idempotent_across_calls(self):
        pkg = {
            "name": "robotframework-databaselibrary",
            "description": "Database Library for Robot Framework",
        }
        results = [classify_package(pkg).to_storage_fields() for _ in range(3)]
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[1], results[2])
        self.assertEqual(results[0]["classifier_version"], CLASSIFIER_VERSION)

    def test_rf_detection_score_not_reused(self):
        # Category confidence must come from category evidence, not RF score.
        result = classify_package({
            "name": "robotframework-seleniumlibrary",
            "description": "Web testing library for Robot Framework",
            "confidence_score": 0.1,
        })
        self.assertGreater(result.confidence, 0.1)
        self.assertEqual(result.primary_category, "browser-automation")

    def test_secondary_categories(self):
        result = classify_package({
            "name": "robotframework-seleniumscreenshots",
            "description": (
                "Robot Framework keyword library for capturing annotated "
                "screenshots with SeleniumLibrary"
            ),
        })
        self.assertEqual(result.primary_category, "browser-automation")
        # Screenshot wording may yield a secondary reporting signal.
        self.assertIsInstance(result.secondary_categories, list)


class OverrideAndReclassifyTests(unittest.TestCase):
    def test_override_beats_auto(self):
        pkg = {
            "name": "robotframework-seleniumlibrary",
            "description": "Web testing library for Robot Framework",
        }
        override = {
            "primary_category": "test-data-utilities",
            "secondary_categories": [],
            "reason": "forced for test",
        }
        result = apply_classification(pkg, override=override)
        self.assertEqual(result.primary_category, "test-data-utilities")
        self.assertEqual(result.category_source, "override")
        self.assertEqual(result.confidence_level, "high")

    def test_should_reclassify_respects_override_source(self):
        existing = {
            "name": "pkg",
            "primary_category": "api-testing",
            "category_source": "override",
            "classifier_version": CLASSIFIER_VERSION,
            "description": "old",
        }
        self.assertFalse(
            should_reclassify(existing, {"description": "new http api library"})
        )

    def test_should_reclassify_on_version_change(self):
        existing = {
            "name": "pkg",
            "primary_category": "api-testing",
            "category_source": "auto",
            "classifier_version": "0.0.1",
            "description": "same",
        }
        self.assertTrue(should_reclassify(existing, {"description": "same"}))

    def test_storage_override_survives_reclassify(self):
        storage = make_test_storage()
        storage.add_library({
            "name": "robotframework-seleniumlibrary",
            "version": "1.0",
            "description": "Web testing library for Robot Framework",
            "license": "Apache",
            "home_page": "",
            "pypi_url": "https://pypi.org/project/robotframework-seleniumlibrary/",
            "confidence_score": 0.8,
        })
        storage.set_category_override(
            "robotframework-seleniumlibrary",
            "cicd-devtools",
            reason="test override",
        )
        doc = storage.get_library_by_name("robotframework-seleniumlibrary")
        self.assertEqual(doc["primary_category"], "cicd-devtools")
        self.assertEqual(doc["category_source"], "override")

        # Recrawl / reclassify must not overwrite override.
        storage.add_library({
            "name": "robotframework-seleniumlibrary",
            "version": "1.1",
            "description": "Web testing library for Robot Framework",
            "license": "Apache",
            "home_page": "",
            "pypi_url": "https://pypi.org/project/robotframework-seleniumlibrary/",
            "confidence_score": 0.9,
        })
        doc2 = storage.get_library_by_name("robotframework-seleniumlibrary")
        self.assertEqual(doc2["primary_category"], "cicd-devtools")
        self.assertEqual(doc2["category_source"], "override")
        self.assertEqual(doc2["version"], "1.1")

        storage.reclassify_libraries(force=True)
        doc3 = storage.get_library_by_name("robotframework-seleniumlibrary")
        self.assertEqual(doc3["primary_category"], "cicd-devtools")

    def test_backfill_preserves_downloads(self):
        storage = make_test_storage()
        storage.add_library({
            "name": "robotframework-requests",
            "version": "1.0",
            "description": "Robot Framework keyword library wrapper around requests",
            "license": "MIT",
            "home_page": "",
            "pypi_url": "https://pypi.org/project/robotframework-requests/",
            "downloads_total": 12345,
            "downloads_last_month": 100,
            "downloads_last_week": 10,
            "confidence_score": 0.7,
        })
        before = storage.get_library_by_name("robotframework-requests")
        storage.reclassify_libraries(force=True)
        after = storage.get_library_by_name("robotframework-requests")
        self.assertEqual(after["downloads_total"], 12345)
        self.assertEqual(after["primary_category"], "api-testing")
        self.assertEqual(before["downloads_last_month"], after["downloads_last_month"])

    def test_reclassify_dry_run_and_needs_review_filter(self):
        storage = make_test_storage()
        storage.add_library({
            "name": "robotframework-selenium-requests",
            "version": "1.0",
            "description": "",
            "license": "MIT",
            "home_page": "",
            "pypi_url": "https://pypi.org/project/robotframework-selenium-requests/",
            "confidence_score": 0.5,
            "downloads_total": 99,
        })
        # Stale auto label so backfill has something to rewrite.
        storage.libraries.update_one(
            {"name": "robotframework-selenium-requests"},
            {"$set": {
                "classifier_version": "0.0.1",
                "primary_category": "api-testing",
                "category_source": "auto",
                "needs_review": False,
                "review_reason": None,
            }},
        )
        dry = storage.reclassify_libraries(force=False, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertGreaterEqual(dry["would_update"], 1)
        self.assertEqual(dry["updated"], 0)
        # Dry-run must not write.
        mid = storage.get_library_by_name("robotframework-selenium-requests")
        self.assertEqual(mid.get("downloads_total"), 99)
        self.assertEqual(mid.get("primary_category"), "api-testing")

        live = storage.reclassify_libraries(force=False, dry_run=False)
        self.assertGreaterEqual(live["updated"], 1)
        after = storage.get_library_by_name("robotframework-selenium-requests")
        self.assertEqual(after["downloads_total"], 99)
        self.assertTrue(after.get("needs_review"))
        self.assertEqual(after.get("review_reason"), "tied top score")
        self.assertEqual(after.get("primary_category"), OTHER_CATEGORY_ID)
        self.assertEqual(after.get("prev_primary_category"), "api-testing")

        queued = storage.query_libraries(needs_review=True)
        names = [lib["name"] for lib in queued["libraries"]]
        self.assertIn("robotframework-selenium-requests", names)

    def test_failed_metadata_refresh_keeps_category(self):
        storage = make_test_storage()
        storage.add_library({
            "name": "robotframework-sshlibrary",
            "version": "1.0",
            "description": "Robot Framework test library for SSH and SFTP",
            "license": "Apache",
            "home_page": "",
            "pypi_url": "https://pypi.org/project/robotframework-sshlibrary/",
            "confidence_score": 0.8,
            "classifiers": ["Topic :: System :: Networking"],
        })
        first = storage.get_library_by_name("robotframework-sshlibrary")
        self.assertEqual(first["primary_category"], "protocols-messaging")

        # Simulate incomplete refresh: no classifiers/keywords provided (None omitted),
        # description unchanged — category should remain.
        storage.add_library({
            "name": "robotframework-sshlibrary",
            "version": "1.0.1",
            "description": "Robot Framework test library for SSH and SFTP",
            "license": "Apache",
            "home_page": "",
            "pypi_url": "https://pypi.org/project/robotframework-sshlibrary/",
            "confidence_score": 0.8,
            "downloads_total": None,
        })
        second = storage.get_library_by_name("robotframework-sshlibrary")
        self.assertEqual(second["primary_category"], "protocols-messaging")
        self.assertEqual(second["version"], "1.0.1")

    def test_overrides_file_roundtrip(self, tmp_path=None):
        # Use storage temp via pathlib in repo data is fine; write to temp file.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "overrides.json"
            save_overrides([
                {
                    "name": "demo-pkg",
                    "primary_category": "database",
                    "secondary_categories": [],
                    "reason": "unit test",
                    "active": True,
                }
            ], path)
            loaded = load_overrides(path)
            self.assertIn("demo-pkg", loaded)
            self.assertEqual(loaded["demo-pkg"]["primary_category"], "database")


class EvaluationDatasetTests(unittest.TestCase):
    def test_labels_file_is_static_and_populated(self):
        path = Path(__file__).resolve().parents[1] / "data" / "evaluation" / "labels.json"
        self.assertTrue(path.is_file())
        payload = json.loads(path.read_text(encoding="utf-8"))
        labels = payload.get("labels") or []
        self.assertGreaterEqual(len(labels), 50)
        for row in labels[:5]:
            self.assertIn("expected_primary", row)
            self.assertIn("rationale", row)
            self.assertIn("name", row)


if __name__ == "__main__":
    unittest.main()
