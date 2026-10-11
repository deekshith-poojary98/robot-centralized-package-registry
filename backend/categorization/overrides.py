"""
Manual category overrides loaded from a local JSON configuration file.

Overrides are distinct from automated predictions. Reclassification must not
silently overwrite an active override.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.categorization.taxonomy import (
    ASSIGNABLE_CATEGORY_IDS,
    OTHER_CATEGORY_ID,
    is_known_category,
)

DEFAULT_OVERRIDES_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "category_overrides.json"
)


def _normalize_name(name: str) -> str:
    return (name or "").strip().lower().replace("_", "-")


def load_overrides(path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """
    Load overrides keyed by normalized package name.

    File format:
    {
      "overrides": [
        {
          "name": "robotframework-example",
          "primary_category": "api-testing",
          "secondary_categories": ["test-data-utilities"],
          "reason": "Maintainer correction",
          "active": true
        }
      ]
    }
    """
    overrides_path = Path(path) if path else DEFAULT_OVERRIDES_PATH
    if not overrides_path.is_file():
        return {}

    try:
        payload = json.loads(overrides_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    rows = payload.get("overrides") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}

    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("active") is False:
            continue
        name = _normalize_name(str(row.get("name") or ""))
        primary = (row.get("primary_category") or "").strip()
        if not name or not is_known_category(primary):
            continue
        secondary_raw = row.get("secondary_categories") or []
        secondary: List[str] = []
        if isinstance(secondary_raw, list):
            for item in secondary_raw:
                cid = str(item).strip()
                if (
                    is_known_category(cid)
                    and cid != primary
                    and cid != OTHER_CATEGORY_ID
                    and cid in ASSIGNABLE_CATEGORY_IDS
                    and cid not in secondary
                ):
                    secondary.append(cid)
        result[name] = {
            "name": str(row.get("name") or "").strip(),
            "primary_category": primary,
            "secondary_categories": secondary,
            "reason": str(row.get("reason") or "").strip() or None,
            "set_by": str(row.get("set_by") or "config").strip() or "config",
        }
    return result


def get_override(
    package_name: str, path: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    return load_overrides(path).get(_normalize_name(package_name))


def save_overrides(
    overrides: List[Dict[str, Any]], path: Optional[Path] = None
) -> Path:
    """Rewrite the overrides file. Used by the CLI helper."""
    overrides_path = Path(path) if path else DEFAULT_OVERRIDES_PATH
    overrides_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "description": (
            "Manual category overrides. Automated reclassification never "
            "overwrites active overrides."
        ),
        "overrides": overrides,
    }
    overrides_path.write_text(
        json.dumps(payload, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return overrides_path
