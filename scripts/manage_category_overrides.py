#!/usr/bin/env python3
"""
Manage manual category overrides (config file + optional Mongo persistence).

Overrides are never silently overwritten by automated reclassification.

Usage:
  python scripts/manage_category_overrides.py set NAME --primary api-testing --reason "..."
  python scripts/manage_category_overrides.py clear NAME
  python scripts/manage_category_overrides.py list
  python scripts/manage_category_overrides.py apply   # push config overrides into Mongo
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env")
load_dotenv(ROOT / ".env.local")

from backend.categorization.overrides import (  # noqa: E402
    DEFAULT_OVERRIDES_PATH,
    load_overrides,
    save_overrides,
)
from backend.categorization.taxonomy import (  # noqa: E402
    FILTERABLE_CATEGORY_IDS,
    OTHER_CATEGORY_ID,
)
from backend.storage import Storage  # noqa: E402


def _load_raw_list(path: Path) -> list:
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("overrides") if isinstance(payload, dict) else None
    return list(rows) if isinstance(rows, list) else []


def cmd_list(path: Path) -> int:
    rows = _load_raw_list(path)
    if not rows:
        print("(no overrides)")
        return 0
    for row in rows:
        active = row.get("active", True)
        print(
            f"{row.get('name')}: {row.get('primary_category')} "
            f"secondary={row.get('secondary_categories') or []} "
            f"active={active} reason={row.get('reason')!r}"
        )
    return 0


def cmd_set(args: argparse.Namespace, path: Path) -> int:
    if args.primary not in FILTERABLE_CATEGORY_IDS:
        print(f"Unknown primary category: {args.primary}", file=sys.stderr)
        return 2
    secondary = []
    for cid in args.secondary or []:
        if cid not in FILTERABLE_CATEGORY_IDS or cid == OTHER_CATEGORY_ID:
            print(f"Ignoring invalid secondary: {cid}", file=sys.stderr)
            continue
        if cid != args.primary and cid not in secondary:
            secondary.append(cid)

    rows = _load_raw_list(path)
    name = args.name.strip()
    updated = False
    for row in rows:
        if str(row.get("name") or "").lower() == name.lower():
            row.update({
                "name": name,
                "primary_category": args.primary,
                "secondary_categories": secondary,
                "reason": args.reason or row.get("reason") or "manual override",
                "active": True,
                "set_by": "cli",
            })
            updated = True
            break
    if not updated:
        rows.append({
            "name": name,
            "primary_category": args.primary,
            "secondary_categories": secondary,
            "reason": args.reason or "manual override",
            "active": True,
            "set_by": "cli",
        })
    save_overrides(rows, path)
    print(f"Saved override for {name} -> {args.primary}")

    if args.apply_db:
        storage = Storage()
        doc = storage.set_category_override(
            name,
            args.primary,
            secondary_categories=secondary,
            reason=args.reason or "manual override",
            set_by="cli",
        )
        if not doc:
            print("Warning: package not found in Mongo; config saved only.", file=sys.stderr)
            return 0
        print("Applied override to Mongo document.")
    return 0


def cmd_clear(args: argparse.Namespace, path: Path) -> int:
    rows = _load_raw_list(path)
    name = args.name.strip()
    found = False
    for row in rows:
        if str(row.get("name") or "").lower() == name.lower():
            row["active"] = False
            found = True
    if found:
        save_overrides(rows, path)
        print(f"Deactivated override for {name} in config.")
    else:
        print(f"No config override found for {name}.")

    if args.apply_db:
        storage = Storage()
        doc = storage.clear_category_override(name)
        if doc:
            print(
                f"Cleared Mongo override; auto category now "
                f"{doc.get('primary_category')}."
            )
        else:
            print("Warning: package not found in Mongo.", file=sys.stderr)
    return 0


def cmd_apply(path: Path) -> int:
    storage = Storage()
    overrides = load_overrides(path)
    if not overrides:
        print("No active overrides to apply.")
        return 0
    applied = 0
    missing = 0
    for _key, ov in overrides.items():
        doc = storage.set_category_override(
            ov["name"],
            ov["primary_category"],
            secondary_categories=ov.get("secondary_categories") or [],
            reason=ov.get("reason"),
            set_by=ov.get("set_by") or "config",
        )
        if doc:
            applied += 1
        else:
            missing += 1
            print(f"Missing package: {ov['name']}", file=sys.stderr)
    print(f"Applied {applied} overrides ({missing} missing packages).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage category overrides")
    parser.add_argument(
        "--file",
        type=Path,
        default=DEFAULT_OVERRIDES_PATH,
        help=f"Overrides JSON (default: {DEFAULT_OVERRIDES_PATH})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List overrides from config")

    p_set = sub.add_parser("set", help="Add or update an override")
    p_set.add_argument("name")
    p_set.add_argument("--primary", required=True)
    p_set.add_argument("--secondary", action="append", default=[])
    p_set.add_argument("--reason", default="")
    p_set.add_argument(
        "--apply-db",
        action="store_true",
        help="Also write the override onto the Mongo library document",
    )

    p_clear = sub.add_parser("clear", help="Deactivate an override")
    p_clear.add_argument("name")
    p_clear.add_argument("--apply-db", action="store_true")

    sub.add_parser("apply", help="Push all active config overrides into Mongo")

    args = parser.parse_args()
    path = args.file

    if args.command == "list":
        return cmd_list(path)
    if args.command == "set":
        return cmd_set(args, path)
    if args.command == "clear":
        return cmd_clear(args, path)
    if args.command == "apply":
        return cmd_apply(path)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
