"""
PyPI Scanner - Discovers potential Robot Framework libraries from PyPI.

Uses the official Simple Index API (PEP 503 / PEP 691) for discovery.
PyPI's HTML search UI is blocked by a Fastly client challenge, so scraping
/search/ is no longer viable.
"""

from __future__ import annotations

import re
import time
import traceback
from typing import Any, ClassVar, cast

import requests


class PyPIScanner:
    """Scans PyPI for packages that might be Robot Framework libraries."""

    BASE_URL = "https://pypi.org"
    PYPI_SIMPLE_API = f"{BASE_URL}/simple/"
    PYPI_JSON_API = f"{BASE_URL}/pypi/{{package}}/json"
    PYPI_STATS_RECENT_API = "https://pypistats.org/api/packages/{package}/recent"
    PYPI_STATS_OVERALL_API = "https://pypistats.org/api/packages/{package}/overall"

    # Common patterns for Robot Framework library names
    RF_NAME_PATTERNS: ClassVar[tuple[str, ...]] = (
        "robotframework",
        "robot-framework",
        "rf-",
        "robot-",
    )

    def __init__(self, rate_limit_delay: float = 1.0) -> None:
        """
        Initialize the scanner.

        Args:
            rate_limit_delay: Delay between API calls in seconds (default 1.0 for politeness)
        """
        self.rate_limit_delay = rate_limit_delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "RobotFramework-Library-Registry/1.0 (contact: robotframework-registry@example.com)"
        })
        self._all_project_names: list[str] | None = None

    def _fetch_all_project_names(self) -> list[str]:
        """
        Fetch all project names from PyPI's Simple Index JSON API.

        Returns:
            List of project names registered on PyPI
        """
        if self._all_project_names is not None:
            return self._all_project_names

        print("  📥 Fetching full PyPI package index (Simple API)...")
        response = self.session.get(
            self.PYPI_SIMPLE_API,
            headers={"Accept": "application/vnd.pypi.simple.v1+json"},
            timeout=120,
        )
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        projects: list[dict[str, Any]] = data.get("projects", [])
        self._all_project_names = [
            name for p in projects if isinstance((name := p.get("name")), str) and name
        ]
        print(f"  ✅ Indexed {len(self._all_project_names):,} packages from PyPI")
        return self._all_project_names

    def _name_matches_pattern(self, package_name: str, pattern: str) -> bool:
        """Return True if package_name matches a discovery pattern."""
        name = package_name.lower()
        pattern = pattern.lower()

        if pattern.endswith("-") and not pattern.startswith("-"):
            # Prefix patterns like "rf-" / "robot-"
            return name.startswith(pattern)

        # Substring patterns; treat '-', '_', '.' as equivalent (PEP 503)
        normalized_name = name.replace("-", "").replace("_", "").replace(".", "")
        normalized_pattern = pattern.replace("-", "").replace("_", "").replace(".", "")
        return normalized_pattern in normalized_name

    def search_by_name_pattern(
        self, pattern: str, limit: int = 1000, num_workers: int = 4
    ) -> list[str]:
        """
        Search PyPI for packages matching a name pattern via the Simple Index.

        Args:
            pattern: Pattern to search for (e.g., "robotframework")
            limit: Maximum number of results to return
            num_workers: Unused; kept for API compatibility with older callers

        Returns:
            List of package names
        """
        _ = num_workers  # Not needed for index-based discovery
        all_names = self._fetch_all_project_names()
        matches = [name for name in all_names if self._name_matches_pattern(name, pattern)]
        print(f"  🔍 Pattern '{pattern}': {len(matches)} matches")
        return matches[:limit]

    def discover_potential_libraries(
        self, limit_per_pattern: int = 1000, num_workers: int = 4
    ) -> list[str]:
        """
        Discover potential Robot Framework libraries using name patterns.

        Args:
            limit_per_pattern: Maximum packages to fetch per pattern
            num_workers: Unused; kept for API compatibility with older callers

        Returns:
            List of unique package names
        """
        _ = num_workers
        all_packages: set[str] = set()

        # Warm the index once, then filter locally for each pattern
        self._fetch_all_project_names()

        for pattern in self.RF_NAME_PATTERNS:
            print(f"\nSearching for packages matching pattern: {pattern}")
            packages = self.search_by_name_pattern(pattern, limit_per_pattern)
            all_packages.update(packages)
            print(
                f"✅ Found {len(packages)} packages for pattern '{pattern}' "
                f"(Total unique: {len(all_packages)})"
            )

        return list(all_packages)

    def get_package_info(self, package_name: str) -> dict[str, Any] | None:
        """
        Get detailed information about a package from PyPI.

        Args:
            package_name: Name of the package

        Returns:
            Dictionary with package information or None if not found
        """
        try:
            url = self.PYPI_JSON_API.format(package=package_name)
            response = self.session.get(url, timeout=10)

            if response.status_code == 404:
                print(f"  ⚠️  Package '{package_name}' not found on PyPI (404)")
                return None

            if response.status_code != 200:
                print(
                    f"  ⚠️  HTTP {response.status_code} error fetching "
                    f"'{package_name}': {response.text[:200]}"
                )
                return None

            response.raise_for_status()
            data: dict[str, Any] = response.json()

            info: dict[str, Any] = data.get("info", {}) or {}
            releases: dict[str, Any] = data.get("releases", {}) or {}

            latest_version = str(info.get("version") or "")

            last_update: str | None = None
            release_files_raw: Any = releases.get(latest_version) if latest_version else None
            if latest_version and isinstance(release_files_raw, list) and release_files_raw:
                typed_files: list[dict[str, Any]] = []
                for item in cast(list[Any], release_files_raw):
                    if isinstance(item, dict):
                        typed_files.append(cast(dict[str, Any], item))
                if typed_files:
                    latest_file = max(
                        typed_files,
                        key=lambda f: str(
                            f.get("upload_time_iso_8601") or f.get("upload_time") or ""
                        ),
                    )
                    raw_update = (
                        latest_file.get("upload_time_iso_8601")
                        or latest_file.get("upload_time")
                    )
                    last_update = str(raw_update) if raw_update else None

            github_url: str | None = None
            raw_project_urls: Any = info.get("project_urls") or {}
            project_urls: dict[str, str] = {}
            if isinstance(raw_project_urls, dict):
                for key, value in cast(dict[Any, Any], raw_project_urls).items():
                    if value is not None:
                        project_urls[str(key)] = str(value)
            home_page = str(info.get("home_page") or "").strip()
            if home_page.lower() in {"unknown", "none", "n/a"}:
                home_page = ""

            candidates: list[str] = list(project_urls.values())
            if home_page:
                candidates.append(home_page)
            for candidate_url in candidates:
                if "github.com" in candidate_url.lower():
                    github_url = candidate_url
                    break

            summary = str(info.get("summary") or "").strip()
            if not summary:
                summary = "No description available"

            # Lightweight classification signals (no full README body).
            classifiers = info.get("classifiers") or []
            if not isinstance(classifiers, list):
                classifiers = []
            classifiers = [str(c) for c in classifiers if c]

            license_text = self._normalize_license(
                info.get("license"),
                info.get("license_expression"),
                classifiers,
            )

            keywords_raw = info.get("keywords") or ""
            if isinstance(keywords_raw, list):
                keywords = [str(k).strip() for k in keywords_raw if str(k).strip()]
            else:
                keywords = str(keywords_raw).strip()

            requires_dist = info.get("requires_dist") or []
            if not isinstance(requires_dist, list):
                requires_dist = []
            # Cap dependency list to keep stored docs small.
            requires_dist = [str(d) for d in requires_dist if d][:40]

            package_info: dict[str, Any] = {
                "name": str(info.get("name") or package_name),
                "version": latest_version,
                "description": summary,
                "author": str(info.get("author") or ""),
                "license": license_text,
                "home_page": home_page,
                "project_urls": project_urls,
                "pypi_url": f"https://pypi.org/project/{package_name}/",
                "github_url": github_url,
                "last_update": last_update,
                "requires_python": str(info.get("requires_python") or ""),
                "classifiers": classifiers,
                "keywords": keywords,
                "requires_dist": requires_dist,
            }

            download_stats = self._get_download_stats(package_name)
            if download_stats:
                package_info["downloads_total"] = download_stats.get("overall")
                package_info["downloads_last_month"] = download_stats.get("last_month")
                package_info["downloads_last_week"] = download_stats.get("last_week")
            else:
                package_info["downloads_total"] = None
                package_info["downloads_last_month"] = None
                package_info["downloads_last_week"] = None

            time.sleep(self.rate_limit_delay)
            return package_info

        except requests.exceptions.RequestException as e:
            print(
                f"  ⚠️  Network error fetching info for '{package_name}': "
                f"{type(e).__name__} - {e}"
            )
            return None
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            print(
                f"  ⚠️  Error fetching info for package '{package_name}': "
                f"{type(e).__name__} - {e}"
            )
            print(f"  📋 Traceback: {traceback.format_exc()}")
            return None

    @staticmethod
    def _normalize_license(
        license_field: Any,
        license_expression: Any = None,
        classifiers: list[str] | None = None,
    ) -> str:
        """
        Prefer short SPDX-ish labels from license_expression / license / classifiers.
        """
        candidates: list[str] = []
        for raw in (license_expression, license_field):
            text = str(raw or "").strip()
            if text:
                candidates.append(text)

        for clf in classifiers or []:
            if clf.lower().startswith("license ::"):
                # "License :: OSI Approved :: Apache Software License"
                parts = [p.strip() for p in clf.split("::")]
                if parts:
                    candidates.append(parts[-1])

        if not candidates:
            return ""

        # Prefer the shortest non-empty candidate that still looks like a label.
        primary = min(candidates, key=len)

        def shorten(license_text: str) -> str:
            compact = license_text.strip()
            upper = compact.upper()
            if "APACHE" in upper or "Apache-2.0" in compact:
                return "Apache-2.0"
            if re.search(r"\bMIT\b", compact, re.I):
                return "MIT"
            if "BSD" in upper:
                return "BSD"
            if "LGPL" in upper:
                return "LGPL"
            if "AGPL" in upper:
                return "AGPL"
            if re.search(r"(?<![LA])GPL", upper):
                if "GPL-3" in upper or "GPLV3" in upper or "GPL 3" in upper:
                    return "GPL-3.0"
                if "GPL-2" in upper or "GPLV2" in upper or "GPL 2" in upper:
                    return "GPL-2.0"
                return "GPL"
            if "MOZILLA" in upper or re.search(r"\bMPL\b", upper):
                return "MPL-2.0"
            if len(compact) > 100:
                first_line = compact.split("\n")[0].strip()
                if len(first_line) <= 50:
                    return first_line
                return compact[:50].strip() + "..."
            return compact

        return shorten(primary)

    @staticmethod
    def _sum_overall_downloads(overall_data_raw: Any) -> int:
        """
        Sum pypistats /overall rows for the without_mirrors series only.

        The API returns both with_mirrors and without_mirrors daily rows. Adding
        both series double-counts downloads (~2×). Prefer without_mirrors; fall
        back to with_mirrors only when that series is absent.
        """
        if not isinstance(overall_data_raw, list):
            return 0

        by_category: dict[str, int] = {}
        uncategorized = 0
        for row in cast(list[Any], overall_data_raw):
            if not isinstance(row, dict):
                continue
            row_data = cast(dict[str, Any], row)
            downloads = int(row_data.get("downloads", 0) or 0)
            category = str(row_data.get("category") or "").strip().lower()
            if not category:
                uncategorized += downloads
                continue
            by_category[category] = by_category.get(category, 0) + downloads

        if "without_mirrors" in by_category:
            return by_category["without_mirrors"]
        if "with_mirrors" in by_category:
            return by_category["with_mirrors"]
        return uncategorized

    def _get_download_stats(
        self, package_name: str, retry_on_rate_limit: bool = False
    ) -> dict[str, int | None] | None:
        """
        Get download statistics for a package from pypistats.org API.

        ``overall`` is the sum of the without_mirrors daily series (typically
        ~180 days of history — not true lifetime). Also returns last_month and
        last_week from the recent endpoint.

        Args:
            package_name: Name of the package
            retry_on_rate_limit: If True, raises exception on 429 to allow retry logic

        Returns:
            Dictionary with 'overall', 'last_month', 'last_week' or None if unavailable
        """
        # pypistats package paths are lowercase; mixed-case names 404.
        stats_name = str(package_name or "").strip().lower()
        if not stats_name:
            return None

        try:
            recent_url = self.PYPI_STATS_RECENT_API.format(package=stats_name)
            recent_resp = self.session.get(recent_url, timeout=10)

            if recent_resp.status_code == 404:
                return None

            if recent_resp.status_code == 429:
                if retry_on_rate_limit:
                    raise requests.exceptions.HTTPError(f"429 Rate Limited: {stats_name}")
                print(f"  ⚠️  Downloads rate limited for '{package_name}', will retry later")
                return None

            recent_resp.raise_for_status()
            recent_payload: dict[str, Any] = recent_resp.json()
            recent_data: dict[str, Any] = recent_payload.get("data", {}) or {}
            last_month = int(recent_data.get("last_month", 0) or 0)
            last_week = int(recent_data.get("last_week", 0) or 0)

            overall_url = self.PYPI_STATS_OVERALL_API.format(package=stats_name)
            overall_resp = self.session.get(overall_url, timeout=10)

            overall_count: int | None
            if overall_resp.status_code == 404:
                # Keep recent stats; storage preserves prior overall via COALESCE.
                overall_count = None
            elif overall_resp.status_code == 429:
                if retry_on_rate_limit:
                    raise requests.exceptions.HTTPError(f"429 Rate Limited: {stats_name}")
                print(
                    f"  ⚠️  Overall downloads rate limited for '{package_name}', "
                    f"keeping recent stats"
                )
                overall_count = None
            else:
                overall_resp.raise_for_status()
                overall_payload: dict[str, Any] = overall_resp.json()
                overall_data_raw: Any = overall_payload.get("data", []) or []
                overall_count = self._sum_overall_downloads(overall_data_raw)

            stats: dict[str, int | None] = {
                "overall": overall_count,
                "last_month": last_month,
                "last_week": last_week,
            }

            if (overall_count or 0) > 0 or last_month > 0:
                overall_display = f"{overall_count:,}" if overall_count is not None else "n/a"
                print(
                    f"  📊 Downloads: {package_name} - Overall: {overall_display}, "
                    f"Last month: {last_month:,}, Last week: {last_week:,}"
                )

            return stats

        except requests.exceptions.HTTPError as e:
            if "429" in str(e) and retry_on_rate_limit:
                raise
            print(f"  ⚠️  Downloads HTTP error for '{package_name}': {e}")
            return None
        except requests.exceptions.RequestException as e:
            print(f"  ⚠️  Downloads error for '{package_name}': {type(e).__name__} - {e}")
            return None
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            print(f"  ⚠️  Downloads error for '{package_name}': {type(e).__name__} - {e}")
            return None
