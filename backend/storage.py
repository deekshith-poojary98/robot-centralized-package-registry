"""
Storage layer for Robot Framework library registry.
Uses MongoDB (same Atlas pattern as movie-tracker: MONGODB_URI / MONGODB_DB).
"""

from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.collection import Collection
from pymongo.database import Database

from backend.mongo import get_db, get_db_name
from backend.categorization import (
    FILTERABLE_CATEGORY_IDS,
    OTHER_CATEGORY_ID,
    apply_classification,
    should_reclassify,
    taxonomy_public,
)
from backend.categorization.overrides import get_override
from backend.categorization.taxonomy import display_name

ALLOWED_SORTS = frozenset({
    'downloads',
    'recent',
    'name',
    'updated',
    'confidence',
})

# Bulky / internal fields omitted from catalog API responses.
_LIBRARY_RESPONSE_EXCLUDE = frozenset({
    'classifiers',
    'keywords',
    'requires_dist',
    'project_urls',
    'category_evidence',
    'category_override',
})

DEFAULT_PER_PAGE = 24
MAX_PER_PAGE = 100

FLAG_REASONS = frozenset({
    'not_rf_library',
    'wrong_classification',
    'wrong_metadata',
    'spam_or_malware',
    'other',
})

FLAG_STATUSES = frozenset({'open', 'dismissed', 'resolved_removed'})

SUBMISSION_STATUSES = frozenset({'open', 'approved', 'rejected'})

FEEDBACK_TYPES = frozenset({'bug', 'suggestion', 'other'})
FEEDBACK_STATUSES = frozenset({'open', 'resolved'})

# Metadata fields admins may lock so crawls do not overwrite them.
# Category is protected separately via category_source=override.
LOCKABLE_FIELDS = frozenset({
    'version',
    'description',
    'author',
    'license',
    'homepage',
    'pypi_url',
    'github_url',
    'requires_python',
})

# PyPI project names: letters, digits, and . _ - (normalized later by PyPI)
PACKAGE_NAME_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$')


def normalize_locked_fields(fields: Optional[Any]) -> List[str]:
    """Return a sorted unique list of known lockable field names."""
    if not fields:
        return []
    if isinstance(fields, str):
        raw = [part.strip() for part in fields.split(',')]
    elif isinstance(fields, (list, tuple, set)):
        raw = list(fields)
    else:
        return []
    normalized: List[str] = []
    for item in raw:
        key = str(item or '').strip()
        if key == 'home_page':
            key = 'homepage'
        if key in LOCKABLE_FIELDS and key not in normalized:
            normalized.append(key)
    return sorted(normalized)


def normalize_feedback_page_url(url: Optional[str]) -> Optional[str]:
    """
    Accept only absolute http(s) URLs for feedback page links.

    Rejects javascript:, data:, and other schemes that would become XSS
    vectors when rendered as admin hrefs.
    """
    page = (url or '').strip() or None
    if not page:
        return None
    if len(page) > 1000:
        page = page[:1000]
    try:
        parsed = urlparse(page)
    except Exception:
        return None
    if parsed.scheme.lower() not in ('http', 'https'):
        return None
    if not parsed.netloc:
        return None
    return page


def _now_iso() -> str:
    return datetime.now().isoformat()


def _public_library(doc: Optional[Dict], *, compact: bool = True) -> Optional[Dict]:
    if not doc:
        return None
    out = dict(doc)
    out.pop('_id', None)
    if compact:
        for key in _LIBRARY_RESPONSE_EXCLUDE:
            out.pop(key, None)
    # Ensure display names stay available even for older documents.
    if out.get('primary_category') and not out.get('primary_category_name'):
        out['primary_category_name'] = display_name(out.get('primary_category'))
    if out.get('secondary_categories') and not out.get('secondary_category_names'):
        out['secondary_category_names'] = [
            display_name(cid)
            for cid in (out.get('secondary_categories') or [])
            if display_name(cid)
        ]
    return out


class Storage:
    """Handles storage and retrieval of library data in MongoDB."""

    # Bootstrap list seeded into MongoDB `package_exclusions` on startup.
    # Runtime exclusion checks use the DB only — edit exclusions via admin UI/API.
    DEFAULT_EXCLUSION_SEED = [
    'robotframework',
    'rf-agent',
    'rf-api-client',
    'rf-azure-sync',
    'rf-bench',
    'rf-bench-drivers-arduino-relay-board',
    'rf-bench-drivers-buspirate',
    'rf-bench-drivers-flipper',
    'rf-bench-drivers-gpsd',
    'rf-bench-drivers-icom',
    'rf-bench-drivers-koolertron',
    'rf-bench-drivers-nanovna',
    'rf-bench-drivers-rtlsdr',
    'rf-bench-drivers-siglent',
    'rf-bench-drivers-utils',
    'rf-bench-drivers-yaesu',
    'rf-bench-drivers-yertai',
    'RF-by-haii',
    'rf-calc',
    'rf-client',
    'rf-clip',
    'rf-compute',
    'rf-counterfactuals',
    'rf-cutie',
    'rf-datasets',
    'rf-django-envconfig',
    'rf-django-misc',
    'rf-event-listener',
    'rf-faiss',
    'rf-faiss-gpu',
    'rf-funcitons-py',
    'rf-groundingdino',
    'rf-humab',
    'rf-hypersonic-emissions',
    'rf-inferno',
    'rf-info',
    'rf-kv-client',
    'rf-leafar',
    'rf-linkbudget',
    'rf-mediapipe',
    'rf-modulation-classifier',
    'rf-monitor',
    'rf-nanoowl',
    'rf-notifier',
    'rf-notifier-pkg-patdroidz',
    'rf-perm-feat-import',
    'rf-phate',
    'rf-plateau-hpo',
    'rf-probability',
    'rf-protocols',
    'RF-SAM-2',
    'rf-segment-anything',
    'rf-signal-classification',
    'rf-signal-monitor',
    'rf-string',
    'rf-survey',
    'rf-tool',
    'RF-Track',
    'rf-visuals',
    'rf-yoloworld',
    'robot-analysis',
    'robot-analysis-interface',
    'robot-arm-kinematics',
    'robot-arm-lab-coursework-2026',
    'robot-audio-player',
    'robot-awe',
    'robot-birdbrain',
    'robot-blocks',
    'robot-brain',
    'robot-brains',
    'robot-bus',
    'robot-chat',
    'robot-chronograf',
    'robot-cli',
    'robot-commands',
    'robot-common',
    'robot-compiler',
    'robot-console-improved',
    'robot-controller',
    'robot-core-local',
    'robot-dam',
    'robot-dashboard',
    'robot-data-audit',
    'robot-data-visualizer',
    'robot-description-builder',
    'robot-detect',
    'robot-detection',
    'robot-eval-logger',
    'robot-eye-display',
    'robot-fight-package',
    'robot-fleet-connect',
    'robot-folders',
    'robot-format-converter',
    'robot-gait-vis',
    'robot-grpc',
    'robot-hat',
    'robot-ik',
    'robot-jungol',
    'robot-keyframe-kit',
    'robot-kinematics',
    'robot-kit',
    'robot-library',
    'robot-lidar-fusion',
    'robot-log-visualizer',
    'robot-mcp',
    'robot-mcp-stdio',
    'robot-md',
    'robot-md-dispatcher',
    'robot-md-example-actuator',
    'robot-md-gateway',
    'robot-md-launcher',
    'robot-messenger-client',
    'robot-messenger-server',
    'robot-model-tools',
    'robot-monitoring-tools',
    'robot-motion-program-opt',
    'robot-motor-2wd',
    'robot-motor-controller',
    'robot-motor-fake',
    'robot-mouse-track',
    'robot-neck-fake',
    'robot-package',
    'robot-plugin',
    'robot-poete',
    'robot-properties-fingers',
    'robot-recovery-bench',
    'robot-reel',
    'robot-report-card',
    'robot-resources',
    'robot-resources-router',
    'robot-retarget',
    'robot-rock',
    'robot-rumble',
    'robot-rumble-stdlib',
    'robot-scratch4robots',
    'robot-soccer-kit',
    'robot-soccer-python',
    'robot-speech-to-text',
    'robot-spline',
    'robot-status-cli',
    'robot-tasks',
    'robot-test-creator',
    'robot-tool-mcp',
    'robot-triage',
    'robot-utils',
    'robot-visionaries',
    'robot-wallet',
    'robot-webcam',
    'robot-xbox-controller',
]
    PACKAGES_TO_INCLUDE = []

    def __init__(
        self,
        db_path: Optional[str] = None,
        *,
        db: Optional[Database] = None,
        uri: Optional[str] = None,
        db_name: Optional[str] = None,
    ):
        """
        Args:
            db_path: Ignored (kept for call-site compatibility with old SQLite API).
            db: Optional injected Database (tests).
            uri / db_name: Override env-based connection.
        """
        _ = db_path
        if db is not None:
            self.db = db
        else:
            # Allow REGISTRY-style override via env used by app.py
            env_uri = uri or os.getenv('MONGODB_URI')
            env_db = db_name or os.getenv('MONGODB_DB') or get_db_name()
            if env_uri:
                self.db = get_db(uri=env_uri, db_name=env_db)
            else:
                self.db = get_db()
        self.ensure_indexes()

    # --- collections -------------------------------------------------------

    @property
    def libraries(self) -> Collection:
        return self.db['libraries']

    @property
    def exclusions(self) -> Collection:
        return self.db['package_exclusions']

    @property
    def flags(self) -> Collection:
        return self.db['package_flags']

    @property
    def submissions(self) -> Collection:
        return self.db['package_submissions']

    @property
    def crawl_runs(self) -> Collection:
        return self.db['crawl_runs']

    @property
    def crawl_events(self) -> Collection:
        return self.db['crawl_run_events']

    @property
    def feedback(self) -> Collection:
        return self.db['site_feedback']

    @property
    def counters(self) -> Collection:
        return self.db['counters']

    def ensure_indexes(self) -> None:
        self.libraries.create_index('name', unique=True, name='idx_name')
        self.libraries.create_index(
            [('confidence_score', ASCENDING)], name='idx_confidence'
        )
        self.libraries.create_index(
            [('downloads_total', DESCENDING)], name='idx_downloads_total'
        )
        self.libraries.create_index(
            [('downloads_last_month', DESCENDING)], name='idx_downloads_month'
        )
        self.libraries.create_index(
            [('last_update', DESCENDING)], name='idx_last_update'
        )
        self.libraries.create_index(
            [('primary_category', ASCENDING)], name='idx_primary_category'
        )
        self.libraries.create_index(
            [('needs_review', ASCENDING)], name='idx_needs_review'
        )
        self.exclusions.create_index('name', unique=True, name='idx_exclusion_name')
        self.flags.create_index([('status', ASCENDING)], name='idx_flags_status')
        self.ensure_exclusion_seed()
        self.flags.create_index(
            [('package_name', ASCENDING)], name='idx_flags_package'
        )
        self.submissions.create_index(
            [('status', ASCENDING)], name='idx_submissions_status'
        )
        self.submissions.create_index(
            [('package_name', ASCENDING)], name='idx_submissions_package'
        )
        self.crawl_runs.create_index(
            [('started_at', DESCENDING)], name='idx_crawl_runs_started'
        )
        self.crawl_events.create_index(
            [('run_id', ASCENDING), ('id', ASCENDING)], name='idx_crawl_events_run'
        )
        self.feedback.create_index(
            [('status', ASCENDING), ('created_at', DESCENDING)],
            name='idx_feedback_status_created',
        )

    def _next_id(self, key: str) -> int:
        result = self.counters.find_one_and_update(
            {'_id': key},
            {'$inc': {'seq': 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return int(result['seq'])

    # --- exclusions --------------------------------------------------------

    def ensure_exclusion_seed(self) -> int:
        """
        Idempotently insert DEFAULT_EXCLUSION_SEED into the exclusions collection.
        Does not overwrite reasons for names that already exist.

        Uses one list-read + bulk insert (not per-name regex round-trips). The old
        loop (~150 find_one regex queries) blew past gunicorn's 30s timeout on
        Render → Atlas latency even when Network Access allowed all IPs.
        """
        now = _now_iso()
        existing_lower = {
            (row.get('name') or '').strip().lower()
            for row in self.exclusions.find({}, {'name': 1})
            if (row.get('name') or '').strip()
        }
        to_insert = []
        for raw in self.DEFAULT_EXCLUSION_SEED:
            name = (raw or '').strip()
            if not name:
                continue
            key = name.lower()
            if key in existing_lower:
                continue
            existing_lower.add(key)
            to_insert.append({
                'name': name,
                'reason': 'Seeded default exclusion',
                'created_at': now,
                'source': 'seed',
            })
        if not to_insert:
            return 0
        self.exclusions.insert_many(to_insert, ordered=False)
        return len(to_insert)

    def get_excluded_names(self) -> List[str]:
        names = {
            row['name']
            for row in self.exclusions.find({}, {'name': 1})
            if row.get('name')
        }
        return sorted(names)

    def is_excluded(self, package_name: str) -> bool:
        if not package_name:
            return False
        name = package_name.strip()
        return (
            self.exclusions.find_one(
                {'name': {'$regex': f'^{re.escape(name)}$', '$options': 'i'}},
                {'_id': 1},
            )
            is not None
        )

    def add_exclusion(
        self,
        package_name: str,
        reason: Optional[str] = None,
        *,
        source: str = 'admin',
    ) -> bool:
        name = (package_name or '').strip()
        if not name:
            return False
        existing = self.exclusions.find_one(
            {'name': {'$regex': f'^{re.escape(name)}$', '$options': 'i'}},
            {'_id': 1},
        )
        if existing:
            self.exclusions.update_one(
                {'_id': existing['_id']},
                {'$set': {'reason': reason, 'source': source}},
            )
        else:
            self.exclusions.insert_one({
                'name': name,
                'reason': reason,
                'source': source,
                'created_at': _now_iso(),
            })
        return True

    def remove_exclusion(self, package_name: str) -> bool:
        name = (package_name or '').strip()
        if not name:
            return False
        result = self.exclusions.delete_many(
            {'name': {'$regex': f'^{re.escape(name)}$', '$options': 'i'}}
        )
        return result.deleted_count > 0

    def list_exclusions(self) -> List[Dict]:
        rows = list(self.exclusions.find({}, {'_id': 0}).sort('name', ASCENDING))
        return rows

    # --- libraries ---------------------------------------------------------

    def _merge_classification(
        self,
        merged: Dict[str, Any],
        *,
        previous: Optional[Dict[str, Any]] = None,
        force: bool = False,
    ) -> None:
        """Apply override or auto classification onto a library document."""
        override = None
        stored_override = merged.get('category_override')
        if isinstance(stored_override, dict) and stored_override.get('active') is not False:
            override = stored_override
        if override is None and (merged.get('category_source') or '').lower() == 'override':
            # Legacy/persisted override without nested blob.
            override = {
                'primary_category': merged.get('primary_category'),
                'secondary_categories': merged.get('secondary_categories') or [],
                'reason': 'persisted override',
            }
        if override is None:
            override = get_override(str(merged.get('name') or ''))

        if override:
            result = apply_classification(merged, override=override)
            fields = result.to_storage_fields()
            fields['classified_at'] = _now_iso()
            fields['category_override'] = {
                'active': True,
                'primary_category': result.primary_category,
                'secondary_categories': list(result.secondary_categories),
                'reason': override.get('reason'),
                'set_by': override.get('set_by') or 'config',
                'set_at': (stored_override or {}).get('set_at') or _now_iso(),
            }
            merged.update(fields)
            return

        # No active override — classify when needed.
        # Compare pre-merge snapshot to detect metadata changes.
        if not should_reclassify(previous, merged, force=force):
            if merged.get('primary_category') and not merged.get('primary_category_name'):
                merged['primary_category_name'] = display_name(merged.get('primary_category'))
            return

        try:
            result = apply_classification(merged, override=None)
            fields = result.to_storage_fields()
            fields['classified_at'] = _now_iso()
            # Clear stale override blob when running auto classification.
            fields['category_override'] = None
            merged.update(fields)
        except Exception as exc:
            # Classification errors must not destroy the package record.
            print(
                f"  ⚠️  Classification failed for '{merged.get('name')}': "
                f"{type(exc).__name__}: {exc}"
            )

    def add_library(self, library_data: Dict) -> bool:
        """Add or update a library. Skips excluded packages."""
        package_name = library_data.get('name', '')
        if self.is_excluded(package_name):
            return False

        try:
            github_url = library_data.get('github_url')
            if not github_url:
                project_urls = library_data.get('project_urls', {})
                if isinstance(project_urls, dict):
                    for key, url in project_urls.items():
                        if 'github' in key.lower() or 'github' in (url or '').lower():
                            github_url = url
                            break
                if not github_url:
                    homepage = library_data.get('home_page', '')
                    if 'github' in (homepage or '').lower():
                        github_url = homepage

            now = _now_iso()
            incoming = {
                'name': library_data.get('name'),
                'version': library_data.get('version'),
                'description': library_data.get('description'),
                'author': library_data.get('author'),
                'license': library_data.get('license'),
                'homepage': library_data.get('home_page'),
                'pypi_url': library_data.get('pypi_url'),
                'github_url': github_url,
                'last_update': library_data.get('last_update'),
                'requires_python': library_data.get('requires_python'),
                'downloads_total': library_data.get('downloads_total'),
                'downloads_last_month': library_data.get('downloads_last_month'),
                'downloads_last_week': library_data.get('downloads_last_week'),
                'confidence_score': library_data.get('confidence_score', 0.0),
                'updated_at': now,
            }

            # Optional classification source metadata (COALESCE on update).
            for meta_key in ('classifiers', 'keywords', 'requires_dist', 'project_urls'):
                if meta_key in library_data:
                    incoming[meta_key] = library_data.get(meta_key)

            existing = self.libraries.find_one({'name': package_name})
            if existing:
                previous = dict(existing)
                merged = dict(existing)
                locked = set(normalize_locked_fields(existing.get('admin_locked_fields')))
                for key, value in incoming.items():
                    if key == 'name' or key in locked:
                        continue
                    if key in (
                        'github_url',
                        'last_update',
                        'downloads_total',
                        'downloads_last_month',
                        'downloads_last_week',
                        'classifiers',
                        'keywords',
                        'requires_dist',
                        'project_urls',
                    ):
                        if value is not None:
                            merged[key] = value
                    else:
                        merged[key] = value
                # Keep locks as stored (admin-owned); never take them from crawl payload.
                merged['admin_locked_fields'] = normalize_locked_fields(
                    existing.get('admin_locked_fields')
                )
                merged['detected_at'] = existing.get('detected_at') or now
                merged['updated_at'] = now
                # Preserve prior category if classification cannot run / fails.
                self._merge_classification(merged, previous=previous, force=False)
                merged.pop('_id', None)
                self.libraries.replace_one({'name': package_name}, merged)
            else:
                doc = {**incoming, 'detected_at': now}
                self._merge_classification(doc, previous=None, force=True)
                self.libraries.insert_one(doc)
            return True
        except Exception as e:
            print(f"Error adding library {library_data.get('name')}: {e}")
            return False

    def _exclusion_filter(self) -> Dict[str, Any]:
        excluded = self.get_excluded_names()
        if not excluded:
            return {}
        return {'name': {'$nin': excluded}}

    def get_trending_libraries(self, limit: int = 6) -> List[Dict]:
        query: Dict[str, Any] = {
            'downloads_last_month': {'$ne': None, '$gt': 0},
            **self._exclusion_filter(),
        }
        if self.PACKAGES_TO_INCLUDE:
            query['name'] = {
                **(query.get('name') or {}),
                '$in': list(self.PACKAGES_TO_INCLUDE),
            }
        cursor = (
            self.libraries.find(query, {'_id': 0})
            .sort([('downloads_last_month', DESCENDING)])
            .limit(limit)
        )
        return list(cursor)

    def get_top_libraries(self, limit: int = 6) -> List[Dict]:
        query: Dict[str, Any] = {
            'downloads_total': {'$ne': None, '$gt': 0},
            **self._exclusion_filter(),
        }
        if self.PACKAGES_TO_INCLUDE:
            query['name'] = {
                **(query.get('name') or {}),
                '$in': list(self.PACKAGES_TO_INCLUDE),
            }
        cursor = (
            self.libraries.find(query, {'_id': 0})
            .sort([('downloads_total', DESCENDING)])
            .limit(limit)
        )
        return list(cursor)

    def get_recently_updated_libraries(self, limit: int = 6) -> List[Dict]:
        query: Dict[str, Any] = {
            'last_update': {'$ne': None},
            **self._exclusion_filter(),
        }
        if self.PACKAGES_TO_INCLUDE:
            query['name'] = {
                **(query.get('name') or {}),
                '$in': list(self.PACKAGES_TO_INCLUDE),
            }
        cursor = (
            self.libraries.find(query, {'_id': 0})
            .sort([('last_update', DESCENDING)])
            .limit(limit)
        )
        return list(cursor)

    def get_all_libraries(
        self, limit: Optional[int] = None, min_confidence: float = 0.0
    ) -> List[Dict]:
        cursor = self.libraries.find(
            {'confidence_score': {'$gte': min_confidence}},
            {'_id': 0},
        ).sort([('confidence_score', DESCENDING), ('name', ASCENDING)])
        if limit:
            cursor = cursor.limit(limit)
        return list(cursor)

    def search_libraries(self, query: str, limit: Optional[int] = None) -> List[Dict]:
        pattern = re.escape(query)
        cursor = self.libraries.find(
            {
                '$or': [
                    {'name': {'$regex': pattern, '$options': 'i'}},
                    {'description': {'$regex': pattern, '$options': 'i'}},
                ]
            },
            {'_id': 0},
        ).sort([('confidence_score', DESCENDING), ('name', ASCENDING)])
        if limit:
            cursor = cursor.limit(limit)
        return list(cursor)

    def get_library_count(self) -> int:
        return self.libraries.count_documents({})

    def get_average_confidence(self) -> float:
        pipeline = [
            {'$match': {'confidence_score': {'$ne': None}}},
            {'$group': {'_id': None, 'avg': {'$avg': '$confidence_score'}}},
        ]
        rows = list(self.libraries.aggregate(pipeline))
        if not rows:
            return 0.0
        return round(float(rows[0].get('avg') or 0.0), 2)

    def get_registry_stats(self) -> Dict[str, Any]:
        cutoff_30 = (
            datetime.now(timezone.utc) - timedelta(days=30)
        ).strftime('%Y-%m-%d')
        libs = list(
            self.libraries.find(
                {},
                {
                    '_id': 0,
                    'confidence_score': 1,
                    'github_url': 1,
                    'last_update': 1,
                    'license': 1,
                    'requires_python': 1,
                },
            )
        )
        total = len(libs)
        if not total:
            return {
                'total_libraries': 0,
                'average_confidence': 0.0,
                'with_github': 0,
                'without_github': 0,
                'updated_last_30_days': 0,
                'low_confidence': 0,
                'missing_license': 0,
                'missing_python': 0,
            }

        confidences = [
            float(lib['confidence_score'])
            for lib in libs
            if lib.get('confidence_score') is not None
        ]
        with_github = 0
        updated_last_30_days = 0
        low_confidence = 0
        missing_license = 0
        missing_python = 0
        for lib in libs:
            gh = (lib.get('github_url') or '').strip()
            if gh:
                with_github += 1
            last = (lib.get('last_update') or '').strip()
            if last and last[:10] >= cutoff_30:
                updated_last_30_days += 1
            score = lib.get('confidence_score')
            if score is not None and float(score) < 0.4:
                low_confidence += 1
            license_val = (lib.get('license') or '').strip()
            if not license_val or license_val.lower() == 'unknown':
                missing_license += 1
            if not (lib.get('requires_python') or '').strip():
                missing_python += 1

        avg = round(sum(confidences) / len(confidences), 2) if confidences else 0.0
        return {
            'total_libraries': total,
            'average_confidence': avg,
            'with_github': with_github,
            'without_github': max(0, total - with_github),
            'updated_last_30_days': updated_last_30_days,
            'low_confidence': low_confidence,
            'missing_license': missing_license,
            'missing_python': missing_python,
        }

    @staticmethod
    def _parse_python_tuple(version: Optional[str]) -> Optional[Tuple[int, ...]]:
        if not version or not str(version).strip():
            return None
        match = re.search(r'(\d+(?:\.\d+)*)', str(version))
        if not match:
            return None
        try:
            return tuple(int(part) for part in match.group(1).split('.'))
        except ValueError:
            return None

    @classmethod
    def _parse_min_python(cls, requires_python: Optional[str]) -> Optional[Tuple[int, ...]]:
        if not requires_python or not str(requires_python).strip():
            return None
        match = re.search(r'>=?\s*(\d+(?:\.\d+)*)', str(requires_python))
        if not match:
            return cls._parse_python_tuple(requires_python)
        return cls._parse_python_tuple(match.group(1))

    @staticmethod
    def _normalize_pagination(page: Optional[int], per_page: Optional[int]) -> Tuple[int, int]:
        page = 1 if page is None or page < 1 else int(page)
        if per_page is None or per_page < 1:
            per_page = DEFAULT_PER_PAGE
        per_page = min(int(per_page), MAX_PER_PAGE)
        return page, per_page

    def _build_mongo_filter(
        self,
        search: Optional[str] = None,
        min_confidence: float = 0.0,
        license_filter: Optional[str] = None,
        has_github: Optional[str] = None,
        updated_within_days: Optional[int] = None,
        category: Optional[str] = None,
        needs_review: Optional[bool] = None,
        include_excluded: bool = False,
    ) -> Dict[str, Any]:
        clauses: List[Dict[str, Any]] = [
            {'confidence_score': {'$gte': min_confidence}},
        ]
        if not include_excluded:
            excl = self._exclusion_filter()
            if excl:
                clauses.append(excl)

        if search:
            pattern = re.escape(search)
            clauses.append({
                '$or': [
                    {'name': {'$regex': pattern, '$options': 'i'}},
                    {'description': {'$regex': pattern, '$options': 'i'}},
                ]
            })

        if license_filter:
            clauses.append({'license': {'$nin': [None, '']}})
            clauses.append({
                'license': {'$not': re.compile(r'^\s*unknown\s*$', re.I)}
            })
            # "GPL" must not match LGPL/AGPL (substring false positives).
            if license_filter.strip().upper() == 'GPL':
                clauses.append({'license': {'$regex': 'GPL', '$options': 'i'}})
                clauses.append({
                    'license': {'$not': re.compile(r'LGPL|AGPL', re.I)}
                })
            else:
                clauses.append({
                    'license': {
                        '$regex': re.escape(license_filter),
                        '$options': 'i',
                    }
                })

        if has_github == 'yes':
            clauses.append({
                'github_url': {'$exists': True, '$nin': [None, '']},
            })
        elif has_github == 'no':
            clauses.append({
                '$or': [
                    {'github_url': None},
                    {'github_url': ''},
                    {'github_url': {'$exists': False}},
                ]
            })

        if updated_within_days is not None and updated_within_days > 0:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(days=updated_within_days)
            ).strftime('%Y-%m-%d')
            clauses.append({'last_update': {'$nin': [None, '']}})
            clauses.append({'last_update': {'$gte': cutoff}})

        if category:
            if category == OTHER_CATEGORY_ID:
                clauses.append({
                    '$or': [
                        {'primary_category': OTHER_CATEGORY_ID},
                        {'primary_category': None},
                        {'primary_category': ''},
                        {'primary_category': {'$exists': False}},
                    ]
                })
            else:
                clauses.append({'primary_category': category})

        if needs_review is True:
            clauses.append({'needs_review': True})
        elif needs_review is False:
            clauses.append({
                '$or': [
                    {'needs_review': False},
                    {'needs_review': None},
                    {'needs_review': {'$exists': False}},
                ]
            })

        if len(clauses) == 1:
            return clauses[0]
        return {'$and': clauses}

    def _sort_libraries(self, libraries: List[Dict], sort: str) -> List[Dict]:
        sort = sort if sort in ALLOWED_SORTS else 'downloads'

        def name_key(lib: Dict) -> str:
            return (lib.get('name') or '').lower()

        if sort == 'name':
            return sorted(libraries, key=name_key)

        if sort == 'recent':
            return sorted(
                libraries,
                key=lambda lib: (
                    lib.get('downloads_last_month') or 0,
                    lib.get('downloads_total') or 0,
                    name_key(lib),
                ),
                reverse=True,
            )

        if sort == 'updated':
            return sorted(
                libraries,
                key=lambda lib: (
                    lib.get('last_update') or '',
                    name_key(lib),
                ),
                reverse=True,
            )

        if sort == 'confidence':
            return sorted(
                libraries,
                key=lambda lib: (
                    lib.get('confidence_score') or 0.0,
                    name_key(lib),
                ),
                reverse=True,
            )

        return sorted(
            libraries,
            key=lambda lib: (
                lib.get('downloads_total') or 0,
                lib.get('downloads_last_month') or 0,
                name_key(lib),
            ),
            reverse=True,
        )

    def _apply_python_filter(
        self,
        libraries: List[Dict],
        python_version: Optional[str],
    ) -> List[Dict]:
        if not python_version:
            return libraries
        selected = self._parse_python_tuple(python_version)
        if selected is None:
            return libraries
        filtered = []
        for lib in libraries:
            min_version = self._parse_min_python(lib.get('requires_python'))
            if min_version is None:
                continue
            if min_version <= selected:
                filtered.append(lib)
        return filtered

    def _rank_search_results(self, libraries: List[Dict], search: str) -> List[Dict]:
        if not search:
            return libraries
        q = search.lower().strip()

        def tier(lib: Dict) -> int:
            name = (lib.get('name') or '').lower()
            if name == q:
                return 0
            if name.startswith(q) or name.startswith(f'robotframework-{q}'):
                return 1
            if q in name:
                return 2
            return 3

        return sorted(libraries, key=tier)

    def query_libraries(
        self,
        search: Optional[str] = None,
        min_confidence: float = 0.0,
        license_filter: Optional[str] = None,
        python_version: Optional[str] = None,
        has_github: Optional[str] = None,
        updated_within_days: Optional[int] = None,
        category: Optional[str] = None,
        needs_review: Optional[bool] = None,
        sort: str = 'downloads',
        page: Optional[int] = None,
        per_page: Optional[int] = None,
        include_excluded: bool = False,
    ) -> Dict[str, Any]:
        page, per_page = self._normalize_pagination(page, per_page)
        sort = sort if sort in ALLOWED_SORTS else 'downloads'
        search = (search or '').strip() or None
        license_filter = (license_filter or '').strip() or None
        python_version = (python_version or '').strip() or None
        has_github = (has_github or '').strip().lower() or None
        if has_github not in (None, 'yes', 'no'):
            has_github = None
        category = (category or '').strip().lower() or None

        query = self._build_mongo_filter(
            search=search,
            min_confidence=min_confidence,
            license_filter=license_filter,
            has_github=has_github,
            updated_within_days=updated_within_days,
            category=category,
            needs_review=needs_review,
            include_excluded=include_excluded,
        )

        projection = {'_id': 0}
        for key in _LIBRARY_RESPONSE_EXCLUDE:
            projection[key] = 0

        libraries = list(self.libraries.find(query, projection))
        libraries = self._apply_python_filter(libraries, python_version)
        libraries = self._sort_libraries(libraries, sort)
        if search:
            libraries = self._rank_search_results(libraries, search)

        # Attach display names for older docs without stored names.
        for lib in libraries:
            if lib.get('primary_category') and not lib.get('primary_category_name'):
                lib['primary_category_name'] = display_name(lib.get('primary_category'))
            if lib.get('secondary_categories') and not lib.get('secondary_category_names'):
                lib['secondary_category_names'] = [
                    display_name(cid)
                    for cid in (lib.get('secondary_categories') or [])
                    if display_name(cid)
                ]

        total = len(libraries)
        total_pages = max(1, math.ceil(total / per_page)) if total else 0
        if total_pages and page > total_pages:
            page = total_pages

        offset = (page - 1) * per_page if total else 0
        page_items = libraries[offset:offset + per_page]

        return {
            'libraries': page_items,
            'count': len(page_items),
            'total': total,
            'page': page if total else 1,
            'per_page': per_page,
            'total_pages': total_pages,
            'sort': sort,
        }

    def get_categories(self) -> List[Dict[str, Any]]:
        """Return taxonomy plus live counts for filter UI / API docs."""
        pipeline = [
            {'$group': {'_id': '$primary_category', 'count': {'$sum': 1}}},
        ]
        counts: Dict[str, int] = {}
        for row in self.libraries.aggregate(pipeline):
            key = row.get('_id')
            if not key:
                key = OTHER_CATEGORY_ID
            counts[key] = counts.get(key, 0) + int(row.get('count') or 0)

        result = []
        for item in taxonomy_public():
            result.append({
                **item,
                'count': counts.get(item['id'], 0),
            })
        return result

    def reclassify_libraries(
        self,
        *,
        force: bool = False,
        limit: Optional[int] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Backfill / reclassify stored libraries in place.

        Writes only classifier fields via ``$set`` (never whole-document replace),
        so concurrent crawler updates to downloads/admin edits are preserved.
        Respects manual overrides. Safe to rerun.
        """
        from backend.categorization import CLASSIFIER_VERSION

        cursor = self.libraries.find({})
        if limit is not None and limit > 0:
            cursor = cursor.limit(int(limit))

        updated = 0
        skipped = 0
        errors = 0
        would_update = 0
        for doc in cursor:
            try:
                if (
                    not force
                    and (doc.get('category_source') or '').lower() != 'override'
                    and doc.get('classifier_version') == CLASSIFIER_VERSION
                    and doc.get('primary_category')
                ):
                    skipped += 1
                    continue

                merged = dict(doc)
                before_primary = merged.get('primary_category')
                before = (
                    before_primary,
                    tuple(merged.get('secondary_categories') or []),
                    merged.get('classifier_version'),
                    merged.get('category_source'),
                    bool(merged.get('needs_review')),
                    merged.get('review_reason'),
                )
                self._merge_classification(
                    merged, previous=dict(doc), force=force
                )
                after = (
                    merged.get('primary_category'),
                    tuple(merged.get('secondary_categories') or []),
                    merged.get('classifier_version'),
                    merged.get('category_source'),
                    bool(merged.get('needs_review')),
                    merged.get('review_reason'),
                )
                if after == before and merged.get('primary_category'):
                    skipped += 1
                    continue

                fields = {
                    'primary_category': merged.get('primary_category'),
                    'secondary_categories': list(
                        merged.get('secondary_categories') or []
                    ),
                    'primary_category_name': merged.get('primary_category_name'),
                    'secondary_category_names': list(
                        merged.get('secondary_category_names') or []
                    ),
                    'category_confidence': merged.get('category_confidence'),
                    'category_confidence_level': merged.get(
                        'category_confidence_level'
                    ),
                    'category_evidence': merged.get('category_evidence'),
                    'classifier_version': merged.get('classifier_version'),
                    'category_source': merged.get('category_source'),
                    'classified_at': merged.get('classified_at'),
                    'needs_review': bool(merged.get('needs_review')),
                    'review_reason': merged.get('review_reason'),
                    'category_override': merged.get('category_override'),
                }
                if (
                    before_primary
                    and before_primary != merged.get('primary_category')
                ):
                    fields['prev_primary_category'] = before_primary

                if dry_run:
                    would_update += 1
                    continue

                self.libraries.update_one({'_id': doc['_id']}, {'$set': fields})
                updated += 1
            except Exception as exc:
                errors += 1
                print(
                    f"  ⚠️  Reclassify error for '{doc.get('name')}': "
                    f"{type(exc).__name__}: {exc}"
                )
        return {
            'updated': updated,
            'skipped': skipped,
            'errors': errors,
            'would_update': would_update,
            'dry_run': bool(dry_run),
            'classifier_version': CLASSIFIER_VERSION,
        }

    def set_category_override(
        self,
        name: str,
        primary_category: str,
        secondary_categories: Optional[List[str]] = None,
        reason: Optional[str] = None,
        set_by: str = 'cli',
    ) -> Optional[Dict]:
        """Persist a manual category override on a library document."""
        name = (name or '').strip()
        primary_category = (primary_category or '').strip()
        if not name or primary_category not in FILTERABLE_CATEGORY_IDS:
            return None
        secondary: List[str] = []
        for cid in secondary_categories or []:
            cid = (cid or '').strip()
            if (
                cid in FILTERABLE_CATEGORY_IDS
                and cid != primary_category
                and cid != OTHER_CATEGORY_ID
                and cid not in secondary
            ):
                secondary.append(cid)

        override = {
            'active': True,
            'primary_category': primary_category,
            'secondary_categories': secondary,
            'reason': (reason or '').strip() or 'manual override',
            'set_by': set_by,
            'set_at': _now_iso(),
        }
        doc = self.libraries.find_one({'name': name})
        if not doc:
            return None
        merged = dict(doc)
        merged['category_override'] = override
        merged['category_source'] = 'override'
        self._merge_classification(merged, force=True)
        merged.pop('_id', None)
        self.libraries.replace_one({'name': name}, merged)
        return self.get_library_by_name(name)

    def clear_category_override(self, name: str) -> Optional[Dict]:
        """Remove a manual override and reclassify from metadata."""
        name = (name or '').strip()
        if not name:
            return None
        doc = self.libraries.find_one({'name': name})
        if not doc:
            return None
        merged = dict(doc)
        merged['category_override'] = None
        merged['category_source'] = 'auto'
        # Drop classifier_version so should_reclassify triggers.
        merged['classifier_version'] = None
        self._merge_classification(merged, force=True)
        merged.pop('_id', None)
        self.libraries.replace_one({'name': name}, merged)
        return self.get_library_by_name(name)

    def get_library_by_name(self, name: str) -> Optional[Dict]:
        name = (name or '').strip()
        if not name:
            return None
        return _public_library(self.libraries.find_one({'name': name}))

    def update_library(self, name: str, updates: Dict[str, Any]) -> Optional[Dict]:
        name = (name or '').strip()
        if not name:
            return None
        allowed = {
            'version', 'description', 'author', 'license', 'homepage',
            'pypi_url', 'github_url', 'last_update', 'requires_python',
            'downloads_total', 'downloads_last_month', 'downloads_last_week',
            'confidence_score',
        }
        fields = {k: v for k, v in updates.items() if k in allowed}
        if 'admin_locked_fields' in updates:
            fields['admin_locked_fields'] = normalize_locked_fields(
                updates.get('admin_locked_fields')
            )
        if 'home_page' in updates and 'homepage' not in fields:
            fields['homepage'] = (updates.get('home_page') or None)
            if isinstance(fields['homepage'], str):
                fields['homepage'] = fields['homepage'].strip() or None
        if not fields:
            return self.get_library_by_name(name)
        fields['updated_at'] = _now_iso()
        result = self.libraries.find_one_and_update(
            {'name': name},
            {'$set': fields},
            return_document=ReturnDocument.AFTER,
        )
        return _public_library(result)

    def set_field_locks(
        self,
        name: str,
        fields: Optional[Any],
        *,
        merge: bool = False,
    ) -> Optional[Dict]:
        """
        Replace or merge admin_locked_fields on a library.

        merge=True adds the given fields to any existing locks.
        """
        name = (name or '').strip()
        if not name:
            return None
        doc = self.libraries.find_one({'name': name})
        if not doc:
            return None
        incoming = normalize_locked_fields(fields)
        if merge:
            locked = normalize_locked_fields(
                list(doc.get('admin_locked_fields') or []) + incoming
            )
        else:
            locked = incoming
        self.libraries.update_one(
            {'name': name},
            {'$set': {'admin_locked_fields': locked, 'updated_at': _now_iso()}},
        )
        return self.get_library_by_name(name)

    def delete_library(
        self,
        name: str,
        *,
        exclude: bool = True,
        exclusion_reason: Optional[str] = None,
        exclusion_source: str = 'admin',
    ) -> bool:
        name = (name or '').strip()
        if not name:
            return False
        result = self.libraries.delete_one({'name': name})
        deleted = result.deleted_count > 0
        if exclude:
            self.add_exclusion(
                name,
                reason=exclusion_reason or 'Removed by admin',
                source=exclusion_source,
            )
        return deleted

    # --- site feedback (bugs / suggestions) --------------------------------

    def create_feedback(
        self,
        feedback_type: str,
        message: str,
        *,
        email: Optional[str] = None,
        page_url: Optional[str] = None,
    ) -> Optional[Dict]:
        feedback_type = (feedback_type or '').strip().lower()
        message = (message or '').strip()
        if feedback_type not in FEEDBACK_TYPES or not message:
            return None
        if len(message) > 4000:
            message = message[:4000]
        email_clean = (email or '').strip() or None
        if email_clean and len(email_clean) > 320:
            email_clean = email_clean[:320]
        page = normalize_feedback_page_url(page_url)
        feedback_id = self._next_id('site_feedback')
        doc = {
            'id': feedback_id,
            'type': feedback_type,
            'message': message,
            'email': email_clean,
            'page_url': page,
            'status': 'open',
            'created_at': _now_iso(),
            'resolved_at': None,
            'admin_note': None,
        }
        self.feedback.insert_one(doc)
        return _public_library(doc)

    def list_feedback(self, status: Optional[str] = 'open') -> List[Dict]:
        query: Dict[str, Any] = {}
        if status and status != 'all':
            query['status'] = status
        return list(
            self.feedback.find(query, {'_id': 0}).sort(
                [('created_at', DESCENDING), ('id', DESCENDING)]
            )
        )

    def get_feedback(self, feedback_id: int) -> Optional[Dict]:
        return _public_library(self.feedback.find_one({'id': int(feedback_id)}))

    def delete_feedback(self, feedback_id: int) -> Optional[Dict]:
        result = self.feedback.find_one_and_delete({'id': int(feedback_id)})
        return _public_library(result)

    def resolve_feedback(
        self,
        feedback_id: int,
        *,
        admin_note: Optional[str] = None,
    ) -> Optional[Dict]:
        """Mark handled by deleting (open queue only keeps unresolved items)."""
        result = self.feedback.find_one_and_delete({'id': int(feedback_id)})
        if not result:
            return None
        result['status'] = 'resolved'
        result['resolved_at'] = _now_iso()
        result['admin_note'] = admin_note
        return _public_library(result)

    # --- flags -------------------------------------------------------------

    def create_flag(
        self,
        package_name: str,
        reason: str,
        comment: str,
    ) -> Optional[Dict]:
        package_name = (package_name or '').strip()
        reason = (reason or '').strip()
        comment = (comment or '').strip()
        if not package_name or reason not in FLAG_REASONS or not comment:
            return None
        if len(comment) > 2000:
            comment = comment[:2000]
        flag_id = self._next_id('package_flags')
        doc = {
            'id': flag_id,
            'package_name': package_name,
            'reason': reason,
            'comment': comment,
            'status': 'open',
            'created_at': _now_iso(),
            'resolved_at': None,
            'admin_note': None,
        }
        self.flags.insert_one(doc)
        return _public_library(doc)

    def list_flags(self, status: Optional[str] = 'open') -> List[Dict]:
        query: Dict[str, Any] = {}
        if status and status != 'all':
            query['status'] = status
        rows = list(
            self.flags.find(query, {'_id': 0}).sort(
                [('created_at', DESCENDING), ('id', DESCENDING)]
            )
        )
        return rows

    def get_flag(self, flag_id: int) -> Optional[Dict]:
        return _public_library(self.flags.find_one({'id': int(flag_id)}))

    def delete_flag(self, flag_id: int) -> Optional[Dict]:
        """Delete a flag document. Returns the removed doc, or None."""
        result = self.flags.find_one_and_delete({'id': int(flag_id)})
        return _public_library(result)

    def resolve_flag(
        self,
        flag_id: int,
        status: str,
        admin_note: Optional[str] = None,
    ) -> Optional[Dict]:
        """Resolve a flag by deleting it (handled items are not retained)."""
        if status not in ('dismissed', 'resolved_removed'):
            return None
        result = self.flags.find_one_and_delete({'id': int(flag_id)})
        if not result:
            return None
        result['status'] = status
        result['resolved_at'] = _now_iso()
        result['admin_note'] = admin_note
        return _public_library(result)

    def resolve_open_flags_for_package(
        self,
        package_name: str,
        status: str = 'resolved_removed',
        admin_note: Optional[str] = None,
    ) -> int:
        """Delete open flags for a package (handled items are not retained)."""
        _ = status, admin_note
        package_name = (package_name or '').strip()
        if not package_name:
            return 0
        result = self.flags.delete_many(
            {
                'package_name': {
                    '$regex': f'^{re.escape(package_name)}$',
                    '$options': 'i',
                },
                'status': 'open',
            }
        )
        return int(result.deleted_count)

    # --- package submissions (missing packages) ----------------------------

    @staticmethod
    def normalize_package_name(name: str) -> str:
        return (name or '').strip()

    def is_valid_package_name(self, name: str) -> bool:
        name = self.normalize_package_name(name)
        if not name or len(name) > 214:
            return False
        return bool(PACKAGE_NAME_RE.match(name))

    @staticmethod
    def normalize_pypi_url(package_name: str, pypi_url: Optional[str] = None) -> str:
        package_name = Storage.normalize_package_name(package_name)
        url = (pypi_url or '').strip()
        if url:
            if len(url) > 500:
                url = url[:500]
            return url.rstrip('/') + '/'
        if package_name:
            return f'https://pypi.org/project/{package_name}/'
        return ''

    @staticmethod
    def package_name_from_pypi_url(pypi_url: str) -> Optional[str]:
        url = (pypi_url or '').strip()
        if not url:
            return None
        match = re.search(
            r'(?:https?://)?(?:www\.)?pypi\.org/project/([^/#?]+)',
            url,
            flags=re.IGNORECASE,
        )
        if not match:
            return None
        return Storage.normalize_package_name(match.group(1))

    def create_submission(
        self,
        package_name: str,
        comment: str,
        submitter_email: Optional[str] = None,
        pypi_url: Optional[str] = None,
    ) -> Optional[Dict]:
        package_name = self.normalize_package_name(package_name)
        comment = (comment or '').strip()
        submitter_email = (submitter_email or '').strip() or None
        pypi_url = self.normalize_pypi_url(package_name, pypi_url)
        if not self.is_valid_package_name(package_name) or not comment or not pypi_url:
            return None
        if len(comment) > 2000:
            comment = comment[:2000]
        if submitter_email and len(submitter_email) > 320:
            submitter_email = submitter_email[:320]

        if self.has_open_submission(package_name):
            return None

        submission_id = self._next_id('package_submissions')
        doc = {
            'id': submission_id,
            'package_name': package_name,
            'pypi_url': pypi_url,
            'comment': comment,
            'submitter_email': submitter_email,
            'status': 'open',
            'created_at': _now_iso(),
            'resolved_at': None,
            'admin_note': None,
        }
        self.submissions.insert_one(doc)
        return _public_library(doc)

    def has_open_submission(self, package_name: str) -> bool:
        package_name = self.normalize_package_name(package_name)
        if not package_name:
            return False
        # PyPI names are compared case-insensitively
        pattern = f'^{re.escape(package_name)}$'
        return (
            self.submissions.find_one(
                {
                    'status': 'open',
                    'package_name': {'$regex': pattern, '$options': 'i'},
                },
                {'_id': 1},
            )
            is not None
        )

    def list_submissions(self, status: Optional[str] = 'open') -> List[Dict]:
        query: Dict[str, Any] = {}
        if status and status != 'all':
            query['status'] = status
        return list(
            self.submissions.find(query, {'_id': 0}).sort(
                [('created_at', DESCENDING), ('id', DESCENDING)]
            )
        )

    def get_submission(self, submission_id: int) -> Optional[Dict]:
        return _public_library(
            self.submissions.find_one({'id': int(submission_id)})
        )

    def resolve_submission(
        self,
        submission_id: int,
        status: str,
        admin_note: Optional[str] = None,
    ) -> Optional[Dict]:
        if status not in ('approved', 'rejected'):
            return None
        result = self.submissions.find_one_and_update(
            {'id': int(submission_id), 'status': 'open'},
            {
                '$set': {
                    'status': status,
                    'resolved_at': _now_iso(),
                    'admin_note': admin_note,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return _public_library(result)

    def delete_submission(self, submission_id: int) -> Optional[Dict]:
        """Delete a submission document. Returns the removed doc, or None."""
        result = self.submissions.find_one_and_delete({'id': int(submission_id)})
        return _public_library(result)

    # --- crawl history -----------------------------------------------------

    def get_active_crawl_run(self) -> Optional[Dict]:
        """Return the newest crawl with status=running, if any."""
        doc = self.crawl_runs.find_one(
            {'status': 'running'},
            sort=[('started_at', DESCENDING), ('id', DESCENDING)],
        )
        return self._decorate_crawl_run(doc) if doc else None

    def start_crawl_run(
        self,
        *,
        workers: Optional[int] = None,
        library_count_before: Optional[int] = None,
    ) -> int:
        if library_count_before is None:
            library_count_before = self.get_library_count()
        run_id = self._next_id('crawl_runs')
        doc = {
            'id': run_id,
            'status': 'running',
            'started_at': _now_iso(),
            'finished_at': None,
            'current_phase': 'starting',
            'packages_discovered': 0,
            'packages_processed': 0,
            'packages_detected': 0,
            'packages_skipped': 0,
            'skipped_packages': [],
            'download_retries': 0,
            'download_retries_succeeded': 0,
            'download_retries_failed': 0,
            'workers': workers,
            'library_count_before': library_count_before,
            'library_count_after': None,
            'debug_file': None,
            'error_message': None,
            'summary_json': None,
        }
        self.crawl_runs.insert_one(doc)
        self.add_crawl_event(run_id, 'Crawl started', level='info', phase='starting')
        return run_id

    def update_crawl_run(self, run_id: int, **fields: Any) -> Optional[Dict]:
        allowed = {
            'status', 'finished_at', 'current_phase', 'packages_discovered',
            'packages_processed', 'packages_detected', 'packages_skipped',
            'skipped_packages',
            'download_retries', 'download_retries_succeeded',
            'download_retries_failed', 'workers', 'library_count_before',
            'library_count_after', 'debug_file', 'error_message', 'summary_json',
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if 'summary_json' in updates and not isinstance(updates['summary_json'], str):
            updates['summary_json'] = json.dumps(updates['summary_json'])
        if not updates:
            return self.get_crawl_run(run_id)
        result = self.crawl_runs.find_one_and_update(
            {'id': int(run_id)},
            {'$set': updates},
            return_document=ReturnDocument.AFTER,
        )
        return self._decorate_crawl_run(result)

    def add_crawl_event(
        self,
        run_id: int,
        message: str,
        *,
        level: str = 'info',
        phase: Optional[str] = None,
    ) -> Optional[Dict]:
        message = (message or '').strip()
        if not message:
            return None
        level = level if level in ('info', 'warning', 'error') else 'info'
        event_id = self._next_id('crawl_run_events')
        doc = {
            'id': event_id,
            'run_id': int(run_id),
            'created_at': _now_iso(),
            'level': level,
            'phase': phase,
            'message': message[:2000],
        }
        self.crawl_events.insert_one(doc)
        return _public_library(doc)

    def finish_crawl_run(
        self,
        run_id: int,
        *,
        status: str = 'completed',
        error_message: Optional[str] = None,
        **fields: Any,
    ) -> Optional[Dict]:
        if status not in ('completed', 'failed'):
            status = 'failed'
        payload = {
            'status': status,
            'finished_at': _now_iso(),
            'current_phase': 'finished' if status == 'completed' else 'failed',
            **fields,
        }
        if error_message:
            payload['error_message'] = error_message
        if 'library_count_after' not in payload:
            payload['library_count_after'] = self.get_library_count()
        result = self.update_crawl_run(run_id, **payload)
        level = 'error' if status == 'failed' else 'info'
        msg = (
            f'Crawl failed: {error_message}'
            if status == 'failed' and error_message
            else 'Crawl finished successfully'
            if status == 'completed'
            else f'Crawl finished with status {status}'
        )
        self.add_crawl_event(run_id, msg, level=level, phase=payload['current_phase'])
        return result

    def _normalize_skipped_packages(self, value: Any) -> List[Dict[str, str]]:
        if not isinstance(value, list):
            return []
        normalized: List[Dict[str, str]] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                normalized.append({'name': item.strip(), 'reason': 'unknown'})
                continue
            if not isinstance(item, dict):
                continue
            name = str(item.get('name') or '').strip()
            if not name:
                continue
            reason = str(item.get('reason') or 'unknown').strip() or 'unknown'
            normalized.append({'name': name, 'reason': reason})
        return normalized

    def derive_skipped_packages_from_debug(
        self, debug_file: Optional[str]
    ) -> List[Dict[str, str]]:
        """Best-effort recovery of skipped names from a crawl debug artifact."""
        if not debug_file:
            return []
        path = Path(debug_file)
        if not path.is_file():
            # Allow relative paths from the project root
            alt = Path(__file__).resolve().parent.parent / debug_file
            path = alt if alt.is_file() else path
        if not path.is_file():
            return []
        try:
            with path.open('r', encoding='utf-8') as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return []

        packages = payload.get('packages') if isinstance(payload, dict) else None
        if not isinstance(packages, list):
            return []

        # Local import avoids a circular dependency at module load time.
        from backend.detector import RFDetector

        detector = RFDetector()
        skipped: List[Dict[str, str]] = []
        for entry in packages:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get('package_name') or '').strip()
            info = entry.get('package_info')
            if not name or not isinstance(info, dict):
                continue
            if detector.detect_from_metadata(info):
                if self.is_excluded(name):
                    skipped.append({'name': name, 'reason': 'excluded'})
                elif not self.get_library_by_name(name):
                    skipped.append({'name': name, 'reason': 'not_saved'})
            else:
                skipped.append({'name': name, 'reason': 'not_rf'})
        return skipped

    def _decorate_crawl_run(self, doc: Optional[Dict]) -> Optional[Dict]:
        if not doc:
            return None
        run = _public_library(doc)
        assert run is not None
        summary_json = run.get('summary_json')
        if summary_json and isinstance(summary_json, str):
            try:
                run['summary'] = json.loads(summary_json)
            except json.JSONDecodeError:
                run['summary'] = None
        else:
            run['summary'] = None

        skipped = self._normalize_skipped_packages(run.get('skipped_packages'))
        if not skipped and isinstance(run.get('summary'), dict):
            skipped = self._normalize_skipped_packages(
                run['summary'].get('skipped_packages')
            )
        run['skipped_packages'] = skipped
        return run

    def list_crawl_runs(self, limit: int = 50) -> List[Dict]:
        limit = max(1, min(int(limit or 50), 200))
        rows = list(
            self.crawl_runs.find({}, {'_id': 0})
            .sort([('started_at', DESCENDING), ('id', DESCENDING)])
            .limit(limit)
        )
        return [self._decorate_crawl_run(row) for row in rows]

    def get_crawl_run(self, run_id: int, *, include_events: bool = False) -> Optional[Dict]:
        run = self._decorate_crawl_run(
            self.crawl_runs.find_one({'id': int(run_id)})
        )
        if not run:
            return None
        if include_events:
            events = list(
                self.crawl_events.find({'run_id': int(run_id)}, {'_id': 0}).sort(
                    [('id', ASCENDING)]
                )
            )
            run['events'] = events
            # Older crawls only stored a skipped count; recover names from debug JSON.
            if not run.get('skipped_packages'):
                derived = self.derive_skipped_packages_from_debug(run.get('debug_file'))
                if derived:
                    run['skipped_packages'] = derived
                    run['skipped_packages_derived'] = True
        return run

    def get_latest_crawl_run(self, *, include_events: bool = False) -> Optional[Dict]:
        row = self.crawl_runs.find_one(
            {},
            sort=[('started_at', DESCENDING), ('id', DESCENDING)],
        )
        if not row:
            return None
        return self.get_crawl_run(int(row['id']), include_events=include_events)
