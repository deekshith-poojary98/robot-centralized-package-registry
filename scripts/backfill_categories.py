#!/usr/bin/env python3
"""
Backfill / reclassify package categories in MongoDB.

Safe to rerun. Manual overrides are preserved. Does not call PyPI.

Usage:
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

    started = time.perf_counter()
    result = storage.reclassify_libraries(force=args.force, limit=args.limit)
    elapsed = time.perf_counter() - started

    print(
        f"Done in {elapsed:.3f}s — "
        f"updated={result['updated']} skipped={result['skipped']} "
        f"errors={result['errors']}"
    )
    return 0 if result["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
