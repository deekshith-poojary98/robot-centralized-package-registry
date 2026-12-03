"""
Central category taxonomy for Robot Framework library discovery.

Stable identifiers are API/storage keys. Display names may change without
breaking consumers. Keep this module as the single source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


# Bump when rules or taxonomy semantics change in a way that warrants reclassification.
CLASSIFIER_VERSION = "1.1.1"

OTHER_CATEGORY_ID = "other"


@dataclass(frozen=True)
class Category:
    id: str
    name: str
    description: str
    includes: str
    excludes: str


CATEGORIES: Tuple[Category, ...] = (
    Category(
        id="browser-automation",
        name="Browser Automation",
        description="Libraries for driving web browsers and web UI testing.",
        includes="Selenium, Playwright, Browser library, WebDriver wrappers, Angular/JS browser extensions.",
        excludes="HTTP/API clients without browser control; visual PDF/document testing without a browser driver.",
    ),
    Category(
        id="api-testing",
        name="API Testing",
        description="Libraries for HTTP/REST/SOAP and related API verification.",
        includes="Requests wrappers, HTTP libraries, OpenAPI/Swagger helpers, GraphQL clients used for API tests.",
        excludes="Browser libraries that happen to make XHR; generic JSON utilities without an HTTP client purpose.",
    ),
    Category(
        id="database",
        name="Database",
        description="Libraries whose primary purpose is talking to databases.",
        includes="SQL/NoSQL clients, DB assertion helpers, ORM/test DB connectors.",
        excludes="Libraries that only use a DB incidentally for test setup while serving another primary purpose.",
    ),
    Category(
        id="mobile-testing",
        name="Mobile Testing",
        description="Libraries for native/hybrid mobile app automation.",
        includes="Appium-based libraries, Android/iOS device controllers focused on app testing.",
        excludes="Generic ADB/hardware bench tools without a mobile-testing library purpose; browser mobile emulation.",
    ),
    Category(
        id="desktop-automation",
        name="Desktop Automation",
        description="Libraries for desktop GUI automation (Windows/macOS/Linux).",
        includes="WhiteLibrary, AutoIt, Sikuli, WinAppDriver, SAP GUI automation, desktop accessibility drivers.",
        excludes="Browser automation; headless server tools without a GUI target.",
    ),
    Category(
        id="cloud-infrastructure",
        name="Cloud and Infrastructure",
        description="Libraries for cloud providers and infrastructure platforms.",
        includes="AWS/Azure/GCP helpers, Kubernetes/Docker/Terraform integrations used from Robot Framework.",
        excludes="Generic CI runners; local filesystem utilities.",
    ),
    Category(
        id="test-data-utilities",
        name="Test Data and Test Utilities",
        description="Libraries for generating, transforming, or managing test data and general test helpers.",
        includes="Faker, Excel/CSV/JSON/YAML helpers, crypto/password helpers, archives, assertions, datadriver, dialogs.",
        excludes="Domain-specific clients (DB/API/browser) even if they manipulate data.",
    ),
    Category(
        id="reporting-observability",
        name="Reporting and Observability",
        description="Libraries and listeners for reports, metrics, logs, and result publishing.",
        includes="Allure, ReportPortal, metrics/report generators, stacktrace listeners, screenshots as reporting aids.",
        excludes="Core test runners whose primary job is execution rather than reporting.",
    ),
    Category(
        id="cicd-devtools",
        name="CI/CD and Developer Tools",
        description="Tools for running, linting, formatting, debugging, or integrating RF in CI/CD.",
        includes="Pabot, Robocop, Tidy, DebugLibrary, listeners for retry/status, IDE/CI adapters, static analysis.",
        excludes="Test libraries for a product domain (browser/API/DB) even if used in CI.",
    ),
    Category(
        id="protocols-messaging",
        name="Protocols and Messaging",
        description="Libraries for network protocols and messaging systems beyond plain HTTP APIs.",
        includes="SSH/SFTP/SCP, MQTT, Kafka, AMQP, gRPC, FTP, IMAP/SMTP, LDAP, serial, SNMP.",
        excludes="HTTP/REST API libraries (use API Testing); browser WebSocket helpers tied to UI automation.",
    ),
    Category(
        id=OTHER_CATEGORY_ID,
        name="Other / Unclassified",
        description="Insufficient or conflicting evidence for a specific purpose category.",
        includes="Ambiguous, weakly documented, or multi-purpose packages without a clear primary use case.",
        excludes="Packages with clear primary purpose evidence (those should use a specific category).",
    ),
)

CATEGORY_BY_ID: Dict[str, Category] = {c.id: c for c in CATEGORIES}

# Filterable categories (includes other for explicit unclassified discovery).
FILTERABLE_CATEGORY_IDS = frozenset(CATEGORY_BY_ID.keys())

# Categories that represent a real purpose assignment (not unclassified).
ASSIGNABLE_CATEGORY_IDS = frozenset(
    c.id for c in CATEGORIES if c.id != OTHER_CATEGORY_ID
)


def get_category(category_id: Optional[str]) -> Optional[Category]:
    if not category_id:
        return None
    return CATEGORY_BY_ID.get(category_id)


def is_known_category(category_id: Optional[str]) -> bool:
    return bool(category_id) and category_id in CATEGORY_BY_ID


def taxonomy_public() -> List[Dict]:
    """JSON-serializable taxonomy for API/docs consumers."""
    return [
        {
            "id": c.id,
            "name": c.name,
            "description": c.description,
            "includes": c.includes,
            "excludes": c.excludes,
        }
        for c in CATEGORIES
    ]


def display_name(category_id: Optional[str]) -> Optional[str]:
    cat = get_category(category_id)
    return cat.name if cat else None
