#!/usr/bin/env python3
"""
Backfill / reclassify package categories in MongoDB.

Safe to rerun. Manual overrides are preserved. Does not call PyPI.
Writes only classifier fields (``$set``), never whole-document replaces.

Usage:
  python scripts/backfill_categories.py --dry-run
  python scripts/backfill_categories.py
  python scripts/backfill_categories.py --force
  python scripts/backfill_categories.py --limit 50
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env")
load_dotenv(ROOT / ".env.local")

from backend.categorization import CLASSIFIER_VERSION  # noqa: E402
from backend.storage import Storage  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill library categories")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reclassify even when classifier version and metadata are unchanged",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute changes without writing to Mongo",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit for smoke tests",
    )
    args = parser.parse_args()

    storage = Storage()
    total = storage.get_library_count()
    print(f"Classifier version: {CLASSIFIER_VERSION}")
    print(f"Libraries in registry: {total}")
    print(f"Force reclassify: {bool(args.force)}")
    print(f"Dry run: {bool(args.dry_run)}")

    started = time.perf_counter()
    result = storage.reclassify_libraries(
        force=args.force,
        limit=args.limit,
        dry_run=args.dry_run,
    )
    elapsed = time.perf_counter() - started

    print(
        f"Done in {elapsed:.3f}s — "
        f"updated={result['updated']} skipped={result['skipped']} "
        f"would_update={result.get('would_update', 0)} "
        f"errors={result['errors']}"
    )
    return 0 if result["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
