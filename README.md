# Robot Framework Library Registry

A centralized discovery and catalog for Robot Framework libraries. The crawler finds packages on PyPI, scores them as RF-related, categorizes them by purpose, and serves a searchable web UI backed by MongoDB.

## Features

- Automated PyPI discovery with heuristic RF detection and confidence scores
- Deterministic purpose categories (browser, API, database, mobile, …) with server-side filtering
- Download stats, trending / top / recently updated rankings
- Community flags and missing-package submissions
- Admin panel for moderation, exclusions, package CRUD, and crawl history
- MongoDB as the live source of truth for libraries, categories, and exclusions

## Prerequisites

- Python 3.8+
- A MongoDB database (Atlas or local) with a connection URI

## Quick start

```bash
git clone <repository-url>
cd robot-centralized-package-registry

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env: MONGODB_URI, MONGODB_DB, ADMIN_TOKEN
```

Or use the helper script (installs deps and starts the app if configured):

```bash
chmod +x run.sh
./run.sh
```

### One-time SQLite → Mongo migration

If you still have a legacy `registry.db`:

```bash
python scripts/migrate_sqlite_to_mongo.py --clear
```

### Crawl, then serve

```bash
python backend/crawler.py          # index / refresh libraries
python app.py                      # http://localhost:5001
PORT=8080 python app.py            # custom port
```

The crawler uses PyPI’s Simple Index (HTML search is bot-blocked), parallel analysis workers, and retries for download stats.

## Project structure

```
robot-centralized-package-registry/
├── app.py                      # Flask app + public/admin APIs
├── backend/
│   ├── categorization/         # Taxonomy + classifier
│   ├── crawler.py
│   ├── detector.py
│   ├── mongo.py
│   ├── pypi_scanner.py
│   └── storage.py              # Mongo storage layer
├── frontend/
│   ├── static/                 # CSS, JS, images
│   └── templates/              # index.html, admin.html
├── scripts/
│   ├── backfill_categories.py
│   ├── evaluate_categories.py  # optional eval harness
│   ├── manage_category_overrides.py
│   └── migrate_sqlite_to_mongo.py
├── data/                       # optional local tooling (see below)
├── docs/CATEGORIZATION.md
├── tests/
├── .env.example
└── requirements.txt
```

## Configuration

Copy `.env.example` → `.env`:

| Variable | Purpose |
|----------|---------|
| `MONGODB_URI` | Mongo connection string (required) |
| `MONGODB_DB` | Database name (default `rf_registry`) |
| `ADMIN_TOKEN` | Secret for `/admin` and `/api/admin/*` |
| `FLASK_SECRET_KEY` | Session signing (recommended in production) |
| `PORT` | HTTP port (default `5001`) |

### Exclusions (MongoDB)

Excluded package names live in the `package_exclusions` collection. They stay out of the public catalog and are skipped by future crawls.

- Manage in **Admin → Exclusions**, or `POST` / `DELETE` `/api/admin/exclusions`
- Not-RF and spam/malware flag actions can add exclusions
- On startup, `DEFAULT_EXCLUSION_SEED` in `storage.py` is inserted only if missing; **Mongo is the source of truth afterward**

Optional featured-section allowlist (code): set `PACKAGES_TO_INCLUDE` in `storage.py` if trending/top/recent should be restricted to a fixed name list.

## Admin

```bash
export ADMIN_TOKEN='your-secret-token'
python app.py
# open http://localhost:5001/admin
```

Admins can:

- Approve or reject missing-package submissions (handled items are deleted from the queue)
- Act on flags: exclude & remove (Not RF / spam-malware), remove package, or ignore (ignored flags are deleted)
- Add / update / remove libraries
- Manage the exclusion list
- Inspect crawl runs (phases, counters, event log)

Public users can flag a package or submit a missing package from the main UI.

## Categories

Libraries get a primary purpose category (and optional secondaries). Classification is deterministic and local to metadata—no LLM. Details: [docs/CATEGORIZATION.md](docs/CATEGORIZATION.md).

```bash
python scripts/backfill_categories.py
python scripts/backfill_categories.py --force
```

**Mongo holds live categories** on each `libraries` document (`primary_category`, `category_source`, `category_override`, …).

**Crawl vs admin edits**

- PyPI facts (version, description, license, …) refresh on each crawl by default.
- **Category overrides** always survive crawls.
- Optional **field locks** (`admin_locked_fields`) protect chosen metadata from crawl overwrite — set via flag Edit checkboxes or `PUT /api/admin/libraries/<name>/locks`.

Optional local files under `data/` are **tooling only**, not required for the site to run:

| File | Role |
|------|------|
| `data/category_overrides.json` | Optional backup / CLI workflow for manual overrides (`manage_category_overrides.py`). Prefer applying into Mongo with `--apply-db`. |
| `data/evaluation/labels.json` | Gold set for measuring classifier accuracy (`evaluate_categories.py`). Does not affect the catalog. |
| `data/evaluation/last_results.json` | Last eval run output (gitignored). |

```bash
# Optional: set an override in the JSON file and push into Mongo
python scripts/manage_category_overrides.py set PACKAGE \
  --primary api-testing --reason "..." --apply-db

# Optional: evaluate classifier vs labels.json
python scripts/evaluate_categories.py
```

## API (public)

| Endpoint | Description |
|----------|-------------|
| `GET /api/libraries` | Paginated search. Filters: `search`, `license`, `python`, `has_github`, `updated_within_days`, `category`, `min_confidence`, `sort`, `page`, `per_page` |
| `GET /api/categories` | Taxonomy ids/names (optional live counts) |
| `GET /api/stats` | Registry statistics |
| `GET /api/trending?limit=6` | Trending (last-month downloads) |
| `GET /api/top?limit=6` | Most downloaded (all time) |
| `GET /api/recent?limit=6` | Recently updated |
| `POST /api/flags` | Flag a package (`package_name`, `reason`, `comment`) |
| `POST /api/submissions` | Suggest a missing package |
| `POST /api/feedback` | Bug / suggestion feedback (`type`, `message`, optional `email`) |

Admin JSON APIs are under `/api/admin/*` (header `X-Admin-Token` or Bearer `ADMIN_TOKEN`).

## Web UI

- Search-first catalog with license, Python, GitHub, updated, and category filters
- Header **Stats** panel: trending, most downloaded, recently updated
- Row actions: flag package, open PyPI/GitHub
- Admin at `/admin` after token login

## Database (MongoDB)

Collections in `MONGODB_DB` (default `rf_registry`):

| Collection | Contents |
|------------|----------|
| `libraries` | Package metadata, downloads, RF confidence, categories |
| `package_exclusions` | Crawl/catalog exclusions |
| `package_flags` | Open community flags (resolved/ignored flags are removed) |
| `package_submissions` | Open missing-package suggestions (handled items are removed) |
| `site_feedback` | Open bug reports / suggestions (resolved items are removed) |
| `crawl_runs` / `crawl_run_events` | Crawler history |
| `counters` | Integer id sequences |

## Development notes

- Crawler debug dumps are **off by default**. Set `CRAWL_WRITE_DEBUG=1` only when you need a local `debug_packages_*.json` (gitignored).
- Rate limiting and retries live in `pypi_scanner.py` / the crawler worker pool.
- Tests: `python -m unittest discover -s tests` (uses `mongomock`; no Atlas required for unit tests).

### Playwright

```bash
playwright install chromium
```

### Port in use

```bash
PORT=8080 python app.py
```

## License

[Add your license here]

## Contributing

[Add contribution guidelines here]
