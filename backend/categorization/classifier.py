"""
Deterministic, explainable category classifier for Robot Framework packages.

No network access. Same metadata + CLASSIFIER_VERSION => same result.
Confidence is a heuristic evidence-strength score, not a calibrated probability.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.categorization.taxonomy import (
    ASSIGNABLE_CATEGORY_IDS,
    CLASSIFIER_VERSION,
    OTHER_CATEGORY_ID,
    display_name,
)

# Evidence strength thresholds (documented heuristic scale).
PRIMARY_SCORE_MIN = 3.0
SECONDARY_SCORE_MIN = 2.5
MAX_SECONDARY = 2

# Confidence levels from evidence strength + ambiguity margin.
HIGH_SCORE_MIN = 6.0
HIGH_MARGIN_MIN = 2.0
MEDIUM_SCORE_MIN = 4.0

# Weights by signal class.
W_NAME_TOKEN = 4.0
W_NAME_PHRASE = 3.5
W_DEPENDENCY = 3.0
W_CLASSIFIER = 2.5
W_KEYWORD = 2.0
W_DESCRIPTION = 1.5
W_URL = 1.5


@dataclass
class Evidence:
    rule_id: str
    category_id: str
    signal: str
    detail: str
    weight: float


@dataclass
class ClassificationResult:
    primary_category: str
    secondary_categories: List[str] = field(default_factory=list)
    confidence: float = 0.0
    confidence_level: str = "low"
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    conflicting_signals: List[Dict[str, Any]] = field(default_factory=list)
    classifier_version: str = CLASSIFIER_VERSION
    category_source: str = "auto"
    needs_review: bool = False
    review_reason: Optional[str] = None

    def to_storage_fields(self) -> Dict[str, Any]:
        return {
            "primary_category": self.primary_category,
            "secondary_categories": list(self.secondary_categories),
            "category_confidence": round(float(self.confidence), 3),
            "category_confidence_level": self.confidence_level,
            "category_evidence": {
                "matches": self.evidence[:12],
                "conflicts": self.conflicting_signals[:6],
                "classifier_version": self.classifier_version,
            },
            "classifier_version": self.classifier_version,
            "category_source": self.category_source,
            "needs_review": bool(self.needs_review),
            "review_reason": self.review_reason,
            "primary_category_name": display_name(self.primary_category),
            "secondary_category_names": [
                display_name(cid) for cid in self.secondary_categories if display_name(cid)
            ],
        }


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = text.replace("\x00", " ")
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def _tokenize_name(name: str) -> str:
    return _normalize_text(name).replace("_", "-")


def _name_tokens(name: str) -> List[str]:
    normalized = _tokenize_name(name)
    for prefix in ("robotframework-", "robot-framework-", "robot-", "rf-"):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix) :]
            break
    parts = [p for p in re.split(r"[^a-z0-9]+", normalized) if p]
    return parts


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        # PyPI keywords are often comma or space separated.
        pieces = re.split(r"[,;]+", value) if ("," in value or ";" in value) else value.split()
        return [_normalize_text(p) for p in pieces if _normalize_text(p)]
    if isinstance(value, (list, tuple, set)):
        out: List[str] = []
        for item in value:
            text = _normalize_text(item)
            if text:
                out.append(text)
        return out
    return [_normalize_text(value)] if _normalize_text(value) else []


def _is_optional_extra(req: str) -> bool:
    """True when a requires_dist entry is gated on an extras marker."""
    if ";" not in req:
        return False
    marker = req.split(";", 1)[1]
    return re.search(r"\bextra\s*==", marker) is not None


def _dep_names(requires_dist: Any) -> List[str]:
    """
    Required runtime dependency names only.

    Skips optional extras (``extra == '…'``) so test/dev optional deps cannot
    decide the category. Generic deps are filtered later during scoring.
    """
    names: List[str] = []
    for item in _as_list(requires_dist):
        if _is_optional_extra(item):
            continue
        # "selenium>=4.0; python_version>='3.8'" -> selenium
        base = re.split(r"[<=>!~;(\s]", item, maxsplit=1)[0]
        base = _tokenize_name(base)
        if base:
            names.append(base)
    return names


def _project_url_blob(project_urls: Any, homepage: str = "", github_url: str = "") -> str:
    parts: List[str] = []
    if isinstance(project_urls, dict):
        for key, url in project_urls.items():
            parts.append(_normalize_text(key))
            parts.append(_normalize_text(url))
    elif project_urls:
        parts.append(_normalize_text(project_urls))
    parts.append(_normalize_text(homepage))
    parts.append(_normalize_text(github_url))
    return " ".join(p for p in parts if p)


def _word_boundary_search(haystack: str, needle: str) -> bool:
    if not haystack or not needle:
        return False
    if " " in needle or "-" in needle:
        return needle in haystack
    return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", haystack) is not None


# Category rules: (rule_id_suffix, patterns, weight_kind)
# Patterns are matched against the appropriate corpus.
CATEGORY_RULES: Dict[str, Dict[str, Sequence[str]]] = {
    "browser-automation": {
        "name_tokens": (
            "selenium",
            "seleniumlibrary",
            "selenium2library",
            "playwright",
            "browser",
            "webdriver",
            "puppeteer",
            "chrome",
            "firefox",
            "edgedriver",
            "angularjs",
            "seleniumtestability",
            "browsermob",
            "webtesting",
        ),
        "name_phrases": ("browser-batteries", "extendedselenium"),
        "description": (
            "web testing library",
            "browser library",
            "selenium",
            "playwright",
            "webdriver",
            "browser automation",
            "web ui",
        ),
        "keywords": ("selenium", "playwright", "webdriver", "browser"),
        "classifiers": (
            "topic :: internet :: www/http :: browsers",
            "framework :: robot framework",
        ),
        "dependencies": (
            "selenium",
            "playwright",
            "robotframework-seleniumlibrary",
            "robotframework-browser",
            "seleniumlibrary",
        ),
        "urls": ("selenium", "playwright", "robotframework-browser"),
    },
    "api-testing": {
        "name_tokens": (
            "requests",
            "httplibrary",
            "http",
            "rest",
            "restinstance",
            "openapi",
            "swagger",
            "soap",
            "graphql",
            "apistest",
            "api",
        ),
        "name_phrases": ("http-library", "rest-instance"),
        "description": (
            "http requests",
            "rest api",
            "api testing",
            "soap",
            "openapi",
            "swagger",
            "requests library",
            "http library",
        ),
        "keywords": ("requests", "rest", "http", "api", "openapi", "soap"),
        "classifiers": ("topic :: internet :: www/http",),
        # Generic HTTP clients (requests/httpx/urllib3) are ignored — see GENERIC_DEPENDENCIES.
        "dependencies": ("robotframework-requests", "requests-library"),
        "urls": (),
    },
    "database": {
        "name_tokens": (
            "database",
            "databaselibrary",
            "databaseslibrary",
            "sql",
            "sqlite",
            "postgres",
            "postgresql",
            "mysql",
            "mongodb",
            "mongo",
            "oracle",
            "redis",
            "cassandra",
            "jdbc",
        ),
        "name_phrases": ("database-library",),
        "description": (
            "database library",
            "sql database",
            "mongodb",
            "postgresql",
            "mysql",
            "oracle database",
            "jdbc",
        ),
        "keywords": ("database", "sql", "mongodb", "postgresql", "mysql"),
        "classifiers": ("topic :: database",),
        "dependencies": (
            "pymongo",
            "psycopg2",
            "psycopg2-binary",
            "mysql-connector-python",
            "cx-oracle",
            "redis",
            "sqlalchemy",
        ),
        "urls": (),
    },
    "mobile-testing": {
        "name_tokens": (
            "appium",
            "appiumlibrary",
            "mobile",
            "mobilelibrary",
            "android",
            "ios",
        ),
        "name_phrases": ("androiduiautomation", "android-ui"),
        "description": (
            "appium",
            "mobile app",
            "android & ios",
            "ios & web",
            "mobile testing",
            "android ui",
            "android automation",
        ),
        "keywords": ("appium", "mobile", "android", "ios"),
        "classifiers": (),
        "dependencies": ("appium-python-client", "Appium-Python-Client"),
        "urls": ("appium",),
    },
    "desktop-automation": {
        "name_tokens": (
            "white",
            "whitelibrary",
            "sikuli",
            "autoit",
            "desktop",
            "winapp",
            "uiautomation",
            "sapgui",
            "flaui",
            "pyautogui",
        ),
        "name_phrases": ("white-library", "sap-gui"),
        "description": (
            "windows gui",
            "desktop automation",
            "sikuli",
            "autoit",
            "sap gui",
            "winappdriver",
            "ui automation",
        ),
        "keywords": ("desktop", "sikuli", "autoit", "winappdriver"),
        "classifiers": (),
        "dependencies": ("pyautogui", "pywinauto"),
        "urls": (),
    },
    "cloud-infrastructure": {
        "name_tokens": (
            "aws",
            "azure",
            "gcp",
            "kubernetes",
            "k8s",
            "docker",
            "terraform",
            "ansible",
            "openshift",
            "cloud",
            "adf",
        ),
        "name_phrases": ("azure-data-factory", "data-factory"),
        "description": (
            "aws services",
            "azure",
            "google cloud",
            "kubernetes",
            "docker",
            "terraform",
            "cloud platform",
            "azure data factory",
        ),
        "keywords": ("aws", "azure", "gcp", "kubernetes", "docker", "cloud"),
        "classifiers": ("topic :: system :: systems administration",),
        "dependencies": ("boto3", "azure-identity", "kubernetes", "docker"),
        "urls": ("aws", "azure", "kubernetes"),
    },
    "test-data-utilities": {
        "name_tokens": (
            "faker",
            "excel",
            "excellib",
            "csv",
            "csvlibrary",
            "json",
            "jsonlibrary",
            "jsonvalidator",
            "yaml",
            "datadriver",
            "testdata",
            "crypto",
            "archive",
            "archivelibrary",
            "pdf",
            "pdf2text",
            "assertion",
            "datetime",
            "dialogs",
            "consoledialogs",
            "dependency",
            "dependencylibrary",
            "pythonlibcore",
            "zoomba",
            "doctest",
            "screencap",
            "xvfb",
        ),
        "name_phrases": ("test-data", "data-driver"),
        "description": (
            "fake test data",
            "excel",
            "csv library",
            "json object",
            "data-driven",
            "test data",
            "password handling",
            "zip files",
            "assertions",
            "screenshot",
        ),
        "keywords": ("faker", "excel", "csv", "json", "yaml", "testdata"),
        "classifiers": (),
        # pyyaml alone is too generic — see GENERIC_DEPENDENCIES.
        "dependencies": ("faker", "openpyxl", "xlrd"),
        "urls": (),
    },
    "reporting-observability": {
        "name_tokens": (
            "allure",
            "reportportal",
            "metrics",
            "report",
            "stacktrace",
            "listener",
            "dashboard",
            "notifications",
            "xray",
            "reporter",
            "webhook",
            "slack",
            "notifier",
            "notify",
            "resultnotifier",
        ),
        "name_phrases": (
            "allure-report",
            "report-portal",
            "result-notifier",
            "slack-notifier",
            "webhook-listener",
        ),
        "description": (
            "allure",
            "reportportal",
            "custom report",
            "reporting",
            "stack trace",
            "metrics",
            "notifications to slack",
            "test results",
            "webhook",
            "slack notification",
            "result notifier",
            "listener",
            "reporter",
        ),
        "keywords": (
            "allure",
            "reportportal",
            "reporting",
            "metrics",
            "listener",
            "webhook",
            "slack",
        ),
        "classifiers": (),
        "dependencies": ("allure-python-commons",),
        "urls": ("allure", "reportportal"),
    },
    "cicd-devtools": {
        "name_tokens": (
            "pabot",
            "robocop",
            "tidy",
            "lint",
            "debug",
            "debuglibrary",
            "retryfailed",
            "selfhealing",
            "jenkins",
            "gitlab",
            "ci",
            "formatter",
            "static",
            "ride",
            "lsp",
        ),
        "name_phrases": (
            "code-analysis",
            "static-analysis",
            "language-server",
        ),
        "description": (
            "parallel test runner",
            "static code analysis",
            "code formatter",
            "linter",
            "autoformatter",
            "debug library",
            "interactive shell",
            "retry tests",
            "ci/cd",
            "language server",
            "ide for robot",
            "test development",
            "editor for robot",
        ),
        "keywords": (
            "linter",
            "formatter",
            "pabot",
            "robocop",
            "ci",
            "lsp",
            "ide",
            "ride",
        ),
        "classifiers": ("topic :: software development :: quality assurance",),
        "dependencies": (),
        "urls": (),
    },
    "protocols-messaging": {
        "name_tokens": (
            "ssh",
            "sshlibrary",
            "sftp",
            "scp",
            "mqtt",
            "kafka",
            "amqp",
            "rabbitmq",
            "grpc",
            "ftp",
            "imap",
            "smtp",
            "ldap",
            "snmp",
            "serial",
            "pyserial",
            "jms",
            "websocket",
        ),
        "name_phrases": ("ssh-library", "imap-library"),
        "description": (
            "ssh and sftp",
            "secure copy",
            "kafka",
            "mqtt",
            "amqp",
            "imap email",
            "ftp",
            "serial",
            "grpc",
        ),
        "keywords": ("ssh", "kafka", "mqtt", "amqp", "imap", "ftp", "serial"),
        "classifiers": ("topic :: communications", "topic :: system :: networking"),
        "dependencies": (
            "paramiko",
            "confluent-kafka",
            "paho-mqtt",
            "pyserial",
            "grpcio",
        ),
        "urls": (),
    },
}


# Tokens that are too broad alone (need supporting evidence).
BROAD_NAME_TOKENS = frozenset({
    "api",
    "http",
    "rest",
    "cloud",
    "mobile",
    "desktop",
    "browser",
    "report",
    "ci",
    "json",
    "pdf",
    "library",
    "robot",
    "framework",
    "test",
    "testing",
    "tools",
    "notify",
    "ride",
    "slack",
    "webhook",
    "lsp",
})

# Name-contains (substring) matching only for tokens at least this long.
# Shorter tokens must appear as whole name tokens (avoids "ride" in "override").
NAME_CONTAINS_MIN_LEN = 6

# Description terms too broad without stronger signals.
BROAD_DESCRIPTION = frozenset({
    "test results",
    "reporting",
    "cloud platform",
    "screenshot",
    "assertions",
    "web ui",
    "listener",
    "reporter",
    "test development",
})

# Dependencies that appear in many unrelated packages — never decisive alone.
GENERIC_DEPENDENCIES = frozenset({
    "requests",
    "httpx",
    "urllib3",
    "pyyaml",
    "py-yaml",
    "yaml",
    "robotframework",
    "pytest",
    "setuptools",
    "wheel",
    "pip",
    "certifi",
    "charset-normalizer",
    "idna",
    "typing-extensions",
    "six",
    "click",
    "colorama",
})

# A category may win only with at least one of these signal classes.
CONTENT_SIGNALS = frozenset({"name", "description", "keyword", "classifier"})

# Name tokens that imply mobile, blocking desktop "uiautomation" collisions.
MOBILE_NAME_HINTS = frozenset({"android", "ios", "appium", "mobile"})


def _weight_for(kind: str) -> float:
    return {
        "name_tokens": W_NAME_TOKEN,
        "name_phrases": W_NAME_PHRASE,
        "dependencies": W_DEPENDENCY,
        "classifiers": W_CLASSIFIER,
        "keywords": W_KEYWORD,
        "description": W_DESCRIPTION,
        "urls": W_URL,
    }[kind]


def _looks_like_robot_framework_package(package: Dict[str, Any]) -> bool:
    """
    Require evidence the package is actually for Robot Framework.

    A bare ``rf-`` name prefix is not enough (ML/radio-frequency false positives).
    """
    name = _tokenize_name(package.get("name") or "")
    if "robotframework" in name or "robot-framework" in name:
        return True

    description = _normalize_text(package.get("description") or "")
    if description in {"no description available", "none", "n/a"}:
        description = ""
    blob_parts = [description]
    blob_parts.extend(_as_list(package.get("keywords")))
    blob_parts.extend(_as_list(package.get("classifiers")))
    url_blob = _project_url_blob(
        package.get("project_urls"),
        homepage=str(package.get("homepage") or package.get("home_page") or ""),
        github_url=str(package.get("github_url") or ""),
    )
    blob_parts.append(url_blob)
    blob = " ".join(p for p in blob_parts if p)

    if "robot framework" in blob or "robotframework" in blob:
        return True
    if "framework :: robot framework" in blob:
        return True

    deps = {_tokenize_name(d) for d in _dep_names(package.get("requires_dist"))}
    if "robotframework" in deps:
        return True

    return False


def _name_has_mobile_hint(name_norm: str, token_set: set) -> bool:
    compact = name_norm.replace("-", "")
    for hint in MOBILE_NAME_HINTS:
        if hint in token_set or hint in name_norm or hint in compact:
            return True
    return False


def _collect_evidence(package: Dict[str, Any]) -> List[Evidence]:
    name = str(package.get("name") or "")
    tokens = _name_tokens(name)
    token_set = set(tokens)
    name_norm = _tokenize_name(name)
    description = _normalize_text(package.get("description") or "")
    if description in {"no description available", "none", "n/a"}:
        description = ""
    keywords = _as_list(package.get("keywords"))
    classifiers = [_normalize_text(c) for c in _as_list(package.get("classifiers"))]
    deps = set(_dep_names(package.get("requires_dist")))
    # Normalize dep names for matching; drop generic libs that pollute scoring.
    deps_norm = {
        _tokenize_name(d) for d in deps if _tokenize_name(d) not in GENERIC_DEPENDENCIES
    }
    url_blob = _project_url_blob(
        package.get("project_urls"),
        homepage=str(package.get("homepage") or package.get("home_page") or ""),
        github_url=str(package.get("github_url") or ""),
    )
    mobile_hint = _name_has_mobile_hint(name_norm, token_set)

    evidence: List[Evidence] = []

    for category_id, rules in CATEGORY_RULES.items():
        # Name tokens
        for pattern in rules.get("name_tokens", ()):
            pat = _normalize_text(pattern).replace("_", "-")
            compact = pat.replace("-", "")
            # Android UIAutomation is mobile, not desktop Windows UIAutomation.
            if (
                category_id == "desktop-automation"
                and pat in {"uiautomation", "ui-automation"}
                and mobile_hint
            ):
                continue
            matched = False
            detail = ""
            if pat in token_set or compact in token_set:
                matched = True
                detail = f"name-token:{pat}"
            elif len(compact) >= 3 and any(
                tok.startswith(compact) for tok in token_set
            ):
                # Compound names: ftp→ftplibrary, kafka→kafkalibrary.
                # Avoid mid-string hits like ride∈override.
                matched = True
                detail = f"name-token-prefix:{pat}"
            elif len(compact) >= NAME_CONTAINS_MIN_LEN and (
                pat in name_norm or compact in name_norm.replace("-", "")
            ):
                # Longer tokens may match inside the normalized name
                # (e.g. seleniumlibrary).
                matched = True
                detail = f"name-contains:{pat}"
            if matched:
                weight = _weight_for("name_tokens")
                if pat in BROAD_NAME_TOKENS:
                    weight *= 0.45
                evidence.append(
                    Evidence(
                        rule_id=f"{category_id}.name_token",
                        category_id=category_id,
                        signal="name",
                        detail=detail,
                        weight=weight,
                    )
                )

        for phrase in rules.get("name_phrases", ()):
            phrase_n = _normalize_text(phrase).replace("_", "-")
            if phrase_n and phrase_n in name_norm:
                evidence.append(
                    Evidence(
                        rule_id=f"{category_id}.name_phrase",
                        category_id=category_id,
                        signal="name",
                        detail=f"name-phrase:{phrase_n}",
                        weight=_weight_for("name_phrases"),
                    )
                )

        for term in rules.get("description", ()):
            term_n = _normalize_text(term)
            if (
                category_id == "desktop-automation"
                and term_n == "ui automation"
                and mobile_hint
            ):
                continue
            if term_n and _word_boundary_search(description, term_n):
                weight = _weight_for("description")
                if term_n in BROAD_DESCRIPTION:
                    weight *= 0.5
                evidence.append(
                    Evidence(
                        rule_id=f"{category_id}.description",
                        category_id=category_id,
                        signal="description",
                        detail=f"description:{term_n}",
                        weight=weight,
                    )
                )

        for term in rules.get("keywords", ()):
            term_n = _normalize_text(term)
            for kw in keywords:
                if term_n == kw or (len(term_n) >= 4 and term_n in kw):
                    evidence.append(
                        Evidence(
                            rule_id=f"{category_id}.keyword",
                            category_id=category_id,
                            signal="keyword",
                            detail=f"keyword:{kw}",
                            weight=_weight_for("keywords"),
                        )
                    )
                    break

        for term in rules.get("classifiers", ()):
            term_n = _normalize_text(term)
            # Skip overly generic RF classifier alone for category assignment.
            # It is still used for RF-relevance gating in classify_package.
            if term_n == "framework :: robot framework":
                continue
            for clf in classifiers:
                if term_n in clf:
                    evidence.append(
                        Evidence(
                            rule_id=f"{category_id}.classifier",
                            category_id=category_id,
                            signal="classifier",
                            detail=f"classifier:{clf[:80]}",
                            weight=_weight_for("classifiers"),
                        )
                    )
                    break

        for dep in rules.get("dependencies", ()):
            dep_n = _tokenize_name(dep)
            if dep_n in GENERIC_DEPENDENCIES:
                continue
            if dep_n in deps_norm:
                evidence.append(
                    Evidence(
                        rule_id=f"{category_id}.dependency",
                        category_id=category_id,
                        signal="dependency",
                        detail=f"dependency:{dep_n}",
                        weight=_weight_for("dependencies"),
                    )
                )

        for term in rules.get("urls", ()):
            term_n = _normalize_text(term)
            if term_n and term_n in url_blob:
                evidence.append(
                    Evidence(
                        rule_id=f"{category_id}.url",
                        category_id=category_id,
                        signal="url",
                        detail=f"url:{term_n}",
                        weight=_weight_for("urls"),
                    )
                )

    return evidence


def _score_categories(evidence: Sequence[Evidence]) -> Dict[str, float]:
    scores: Dict[str, float] = {cid: 0.0 for cid in ASSIGNABLE_CATEGORY_IDS}
    # Cap repeated weak description hits per category.
    per_signal_counts: Dict[Tuple[str, str], int] = {}
    for ev in evidence:
        key = (ev.category_id, ev.signal)
        count = per_signal_counts.get(key, 0)
        if count >= 3 and ev.signal in {"description", "keyword"}:
            continue
        per_signal_counts[key] = count + 1
        # Diminishing returns for same signal type.
        factor = 1.0 if count == 0 else (0.5 if count == 1 else 0.25)
        scores[ev.category_id] = scores.get(ev.category_id, 0.0) + ev.weight * factor
    return scores


def _confidence_level(best: float, second: float) -> Tuple[float, str]:
    """
    Map evidence strength to a documented heuristic confidence.

    high: strong primary signal and clear margin over alternatives
    medium: solid primary signal with moderate ambiguity
    low: barely above threshold or contested
    """
    margin = best - second
    if best >= HIGH_SCORE_MIN and margin >= HIGH_MARGIN_MIN:
        # Normalize to 0.75–0.95
        score = min(0.95, 0.75 + (best - HIGH_SCORE_MIN) * 0.03 + margin * 0.02)
        return score, "high"
    if best >= MEDIUM_SCORE_MIN:
        score = min(0.74, 0.50 + (best - MEDIUM_SCORE_MIN) * 0.05 + margin * 0.02)
        return score, "medium"
    if best >= PRIMARY_SCORE_MIN:
        score = min(0.49, 0.30 + (best - PRIMARY_SCORE_MIN) * 0.05)
        return score, "low"
    return 0.0, "low"


def _evidence_to_dicts(items: Iterable[Evidence]) -> List[Dict[str, Any]]:
    out = []
    for ev in items:
        out.append({
            "rule_id": ev.rule_id,
            "category_id": ev.category_id,
            "signal": ev.signal,
            "detail": ev.detail,
            "weight": round(ev.weight, 2),
        })
    return out


def _categories_with_content_signal(evidence: Sequence[Evidence]) -> set:
    return {ev.category_id for ev in evidence if ev.signal in CONTENT_SIGNALS}


def classify_package(package: Dict[str, Any]) -> ClassificationResult:
    """
    Classify a package dict into a primary category (+ optional secondary).

    Expected keys (all optional except usefulness of name/description):
      name, description, keywords, classifiers, requires_dist,
      project_urls, homepage/home_page, github_url
    """
    if not isinstance(package, dict):
        package = {}

    evidence = _collect_evidence(package)
    rf_related = _looks_like_robot_framework_package(package)

    scores = _score_categories(evidence)
    # Dependency/URL-only hits cannot win a category without name/summary/keyword/classifier.
    content_cats = _categories_with_content_signal(evidence)
    eligible_scores = {
        cid: score for cid, score in scores.items() if cid in content_cats
    }
    ranked = sorted(
        eligible_scores.items(),
        key=lambda item: (-item[1], item[0]),
    )

    best_id, best_score = ranked[0] if ranked else (OTHER_CATEGORY_ID, 0.0)
    second_id, second_score = (
        ranked[1] if len(ranked) > 1 else (OTHER_CATEGORY_ID, 0.0)
    )

    # Weak RF evidence raises the bar: need medium-strength content to assign.
    # Strong content can still win (real rf-* libraries with sparse RF wording).
    assign_threshold = PRIMARY_SCORE_MIN if rf_related else MEDIUM_SCORE_MIN

    if best_score < assign_threshold:
        conflicts: List[Dict[str, Any]] = []
        if not rf_related:
            conflicts.append({
                "category_id": OTHER_CATEGORY_ID,
                "score": round(best_score, 2),
                "note": "weak robot framework evidence",
            })
        return ClassificationResult(
            primary_category=OTHER_CATEGORY_ID,
            secondary_categories=[],
            confidence=0.0,
            confidence_level="low",
            evidence=_evidence_to_dicts(
                sorted(evidence, key=lambda e: -e.weight)[:8]
            ),
            conflicting_signals=conflicts,
            classifier_version=CLASSIFIER_VERSION,
            category_source="auto",
            needs_review=False,
            review_reason=None,
        )

    # Tied leaders need human review — do not break ties alphabetically.
    if second_score >= assign_threshold and abs(best_score - second_score) < 1e-9:
        tied = [cid for cid, score in ranked if abs(score - best_score) < 1e-9]
        return ClassificationResult(
            primary_category=OTHER_CATEGORY_ID,
            secondary_categories=tied[:MAX_SECONDARY],
            confidence=0.0,
            confidence_level="low",
            evidence=_evidence_to_dicts(
                sorted(evidence, key=lambda e: -e.weight)[:8]
            ),
            conflicting_signals=[
                {
                    "category_id": cid,
                    "score": round(best_score, 2),
                    "note": "needs review: tied top score",
                }
                for cid in tied
            ],
            classifier_version=CLASSIFIER_VERSION,
            category_source="auto",
            needs_review=True,
            review_reason="tied top score",
        )

    primary = best_id
    secondary: List[str] = []
    for cid, score in ranked[1:]:
        if len(secondary) >= MAX_SECONDARY:
            break
        if score >= SECONDARY_SCORE_MIN and cid != primary:
            secondary.append(cid)

    conf_score, conf_level = _confidence_level(best_score, second_score)
    needs_review = False
    review_reason: Optional[str] = None
    if not rf_related:
        needs_review = True
        review_reason = "weak robot framework evidence"
        conf_level = "low"
        conf_score = min(conf_score, 0.49)

    # Compact strongest evidence for primary (+ secondary).
    relevant = [
        ev for ev in evidence
        if ev.category_id == primary or ev.category_id in secondary
    ]
    relevant.sort(key=lambda e: (-e.weight, e.rule_id))

    conflicts = []
    if second_score >= SECONDARY_SCORE_MIN and second_id not in secondary:
        conflicts.append({
            "category_id": second_id,
            "score": round(second_score, 2),
            "note": "strong runner-up",
        })
    elif second_score >= PRIMARY_SCORE_MIN and second_id != primary:
        conflicts.append({
            "category_id": second_id,
            "score": round(second_score, 2),
            "note": "competing category signal",
        })
    if needs_review:
        conflicts.append({
            "category_id": primary,
            "score": round(best_score, 2),
            "note": review_reason or "needs review",
        })

    return ClassificationResult(
        primary_category=primary,
        secondary_categories=secondary,
        confidence=conf_score,
        confidence_level=conf_level,
        evidence=_evidence_to_dicts(relevant[:12]),
        conflicting_signals=conflicts,
        classifier_version=CLASSIFIER_VERSION,
        category_source="auto",
        needs_review=needs_review,
        review_reason=review_reason,
    )


def classification_from_override(override: Dict[str, Any]) -> ClassificationResult:
    primary = override.get("primary_category") or OTHER_CATEGORY_ID
    secondary = list(override.get("secondary_categories") or [])
    reason = override.get("reason") or "manual override"
    return ClassificationResult(
        primary_category=primary,
        secondary_categories=secondary,
        confidence=1.0,
        confidence_level="high",
        evidence=[{
            "rule_id": "override.manual",
            "category_id": primary,
            "signal": "override",
            "detail": reason,
            "weight": 10.0,
        }],
        conflicting_signals=[],
        classifier_version=CLASSIFIER_VERSION,
        category_source="override",
        needs_review=False,
        review_reason=None,
    )


def should_reclassify(
    existing: Optional[Dict[str, Any]],
    incoming_meta: Dict[str, Any],
    *,
    force: bool = False,
) -> bool:
    """Decide whether automated classification should run for this package."""
    if force:
        return True
    if not existing:
        return True
    if (existing.get("category_source") or "").lower() == "override":
        return False
    if existing.get("classifier_version") != CLASSIFIER_VERSION:
        return True
    if not existing.get("primary_category"):
        return True

    watch_keys = (
        "description",
        "keywords",
        "classifiers",
        "requires_dist",
        "homepage",
        "home_page",
        "github_url",
        "project_urls",
        "name",
    )
    for key in watch_keys:
        if key not in incoming_meta:
            continue
        new_val = incoming_meta.get(key)
        old_key = "homepage" if key == "home_page" else key
        old_val = existing.get(old_key)
        if key in {"keywords", "classifiers", "requires_dist"}:
            if new_val is None:
                continue
            if _as_list(new_val) != _as_list(old_val):
                return True
        elif key == "project_urls":
            if new_val is None:
                continue
            if new_val != old_val:
                return True
        else:
            if new_val is None:
                continue
            if _normalize_text(new_val) != _normalize_text(old_val):
                return True
    return False


def apply_classification(
    package: Dict[str, Any],
    *,
    override: Optional[Dict[str, Any]] = None,
) -> ClassificationResult:
    """Classify with optional manual override taking precedence."""
    if override:
        result = classification_from_override(override)
        return result
    return classify_package(package)
