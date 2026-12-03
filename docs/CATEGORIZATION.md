# Package Categorization

Deterministic, explainable categorization for Robot Framework libraries so users can browse by purpose.

## Taxonomy

Stable identifiers live in `backend/categorization/taxonomy.py` (single source of truth).

| ID | Display name | Purpose |
|----|--------------|---------|
| `browser-automation` | Browser Automation | Web browsers / WebDriver / Playwright |
| `api-testing` | API Testing | HTTP/REST/SOAP/OpenAPI clients |
| `database` | Database | SQL/NoSQL database libraries |
| `mobile-testing` | Mobile Testing | Appium / mobile app automation |
| `desktop-automation` | Desktop Automation | Windows/macOS/Linux GUI automation |
| `cloud-infrastructure` | Cloud and Infrastructure | AWS/Azure/GCP/K8s/Docker-style platforms |
| `test-data-utilities` | Test Data and Test Utilities | Faker, Excel/CSV/JSON, assertions, helpers |
| `reporting-observability` | Reporting and Observability | Allure, ReportPortal, metrics, listeners |
| `cicd-devtools` | CI/CD and Developer Tools | Pabot, Robocop, Tidy, debug/lint runners |
| `protocols-messaging` | Protocols and Messaging | SSH, Kafka, MQTT, IMAP, serial, etc. |
| `other` | Other / Unclassified | Insufficient or conflicting evidence |

Packages may have one **primary** category and up to two **secondary** categories. `other` means unclassified, not a forced catch-all domain.

### Boundaries

- Prefer **user-facing purpose** over incidental tech (a DB used only for fixtures does not make a package `database`).
- Do not force every library into a specific category.
- Display names may change; IDs must stay stable for API consumers.

## Classification algorithm

Module: `backend/categorization/classifier.py`  
Version constant: `CLASSIFIER_VERSION` in `taxonomy.py`

Hybrid rule-based scoring over local metadata only (no network, no LLM):

1. Gate on Robot Framework relevance (name/description/keywords/classifiers/deps). Bare `rf-*` prefixes are not enough.
2. Normalize name tokens, description, keywords, classifiers, dependencies, URLs.
3. Match category-specific rules with weighted evidence.
4. Ignore optional extras (`extra == …`) and generic dependencies (`requests`, `pyyaml`, …).
5. A category may win only if it has at least one name / summary / keyword / classifier hit (deps/URLs alone cannot assign).
6. Pick the highest-scoring eligible category if score ≥ primary threshold.
7. Attach secondary categories that clear a secondary threshold.
8. Otherwise assign `other`.
9. Exact score ties among leaders → `other` with `needs_review=true`, tied candidates kept in `secondary_categories` (no alphabetical tie-break).
10. Weak Robot Framework evidence raises the assign threshold; strong content may still win but is flagged for review.

### Evidence sources

| Signal | Typical weight | Notes |
|--------|----------------|-------|
| Package name tokens/phrases | High | Strongest for `robotframework-*` naming |
| Dependencies (`requires_dist`) | High | Specific libs only (e.g. `selenium`, `appium-python-client`); extras skipped |
| PyPI classifiers | Medium | `Framework :: Robot Framework` gates RF relevance, not category |
| Keywords | Medium | |
| Description terms | Lower | Word-boundary matching; broad phrases down-weighted |
| Project / homepage URLs | Lower | Supporting only; cannot win alone |

Broad tokens (`api`, `http`, `browser`, `cloud`, …) are down-weighted to reduce false positives.

### Confidence (heuristic, not calibrated)

Separate from Robot Framework detection confidence (`confidence_score`).

| Level | Meaning |
|-------|---------|
| **high** | Strong primary evidence and clear margin over alternatives |
| **medium** | Solid primary evidence with moderate ambiguity |
| **low** | Barely above threshold or contested |
| **0 / other** | Insufficient evidence |

Stored fields: `category_confidence` (0–1 heuristic), `category_confidence_level`, compact `category_evidence` (matches + conflicts + rule ids). Catalog API responses omit bulky evidence/classifiers blobs.

### Idempotency

Same metadata + same `CLASSIFIER_VERSION` ⇒ same result. Reclassification runs when:

- classifier/taxonomy version changes, or
- watched metadata changes (description, keywords, classifiers, deps, URLs), or
- `--force` backfill is used.

Failed classification never deletes the library record. Incomplete crawls COALESCE optional metadata (`classifiers`, `keywords`, `requires_dist`, downloads) and do not wipe a prior valid category.

## Adding or modifying a category

1. Update `CATEGORIES` and `CATEGORY_RULES` in `backend/categorization/`.
2. Bump `CLASSIFIER_VERSION`.
3. Extend evaluation labels for the new category where possible.
4. Run `python scripts/evaluate_categories.py` and unit tests.
5. Backfill: `python scripts/backfill_categories.py --force`.
6. Update the frontend `#category-filter` options and `CATEGORY_LABELS` in `app.js`.

## Database fields

On each `libraries` document (MongoDB):

- `primary_category`, `secondary_categories`
- `primary_category_name`, `secondary_category_names`
- `category_confidence`, `category_confidence_level`
- `category_evidence`, `classifier_version`, `classified_at`
- `category_source` (`auto` | `override`)
- `category_override` (manual correction blob, when present)
- Source signals when crawled: `classifiers`, `keywords`, `requires_dist`, `project_urls`

Index: `primary_category`.

## API

```
GET /api/libraries?category=api-testing
GET /api/categories
GET /api/categories?counts=0
```

- Category filtering is server-side and composes with search, license, Python, GitHub, updated, sort, and pagination.
- Unknown category ids return **400** with the allowed id list.
- `category=other` includes explicit `other` and missing/empty primary category.
- Omitting `category` keeps unclassified packages discoverable in the full catalog.

## Manual overrides

Config file: `data/category_overrides.json`  
CLI: `scripts/manage_category_overrides.py`

```bash
# Write config + apply to Mongo
python scripts/manage_category_overrides.py set robotframework-example \
  --primary api-testing --reason "Maintainer correction" --apply-db

# List / clear
python scripts/manage_category_overrides.py list
python scripts/manage_category_overrides.py clear robotframework-example --apply-db

# Push all active config overrides into Mongo
python scripts/manage_category_overrides.py apply
```

Automated reclassification **never** silently overwrites an active override (`category_source=override` or active `category_override` / config entry). Clearing an override re-runs auto classification.

There is no unauthenticated write API for categories.

## Backfill

```bash
python scripts/backfill_categories.py --dry-run
python scripts/backfill_categories.py
python scripts/backfill_categories.py --force
python scripts/backfill_categories.py --limit 50
```

Safe to rerun. Writes only classifier fields via `$set` (preserves downloads and other concurrent edits). Saves `prev_primary_category` when the primary changes. No external inference service required.

Admin packages view supports `needs_review=1` to list the review queue.

## Evaluation dataset

Path: `data/evaluation/labels.json`

- Human-reviewed expected primaries from registry inventory evidence (name + summary).
- **Not** regenerated from classifier predictions.
- Maintain by editing the JSON: add packages, rationale, and expected category; keep snapshots of the description used at review time.

```bash
python scripts/evaluate_categories.py
python scripts/evaluate_categories.py --json-out data/evaluation/last_results.json
```

Metrics: primary accuracy, per-category precision/recall, false positives on `other` labels, coverage, unclassified rate, high-confidence error rate.

### Limitations

- Many packages lack classifiers, keywords, dependencies, and READMEs in storage.
- Some registry rows are false-positive RF detections.
- Optimizing for coverage by forcing labels is intentionally avoided.

## Known misclassification risks

- Packages named `rf-*` that are radio-frequency / ML tools, not Robot Framework (now forced to `other` without stronger RF evidence).
- Umbrella names (`robotframework-rpa`, `robotframework-tools`) with weak summaries.
- Multi-purpose libraries where secondary purpose dominates the name.
- Contested packages that previously tied alphabetically now land in `other` for review.
- Broad description words (`cloud`, `report`, `api`) creating contested scores.

## Out of scope

LLM/embedding categorization, personalized recommendations, vector search, and package-detail redesigns.
