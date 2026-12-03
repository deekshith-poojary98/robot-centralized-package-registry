#!/usr/bin/env python3
"""
Evaluate the category classifier against the human-reviewed label set.

Labels live in data/evaluation/labels.json and are never overwritten by this script.

Usage:
  python scripts/evaluate_categories.py
  python scripts/evaluate_categories.py --json-out data/evaluation/last_results.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.categorization import CLASSIFIER_VERSION, classify_package  # noqa: E402
from backend.categorization.taxonomy import ASSIGNABLE_CATEGORY_IDS, OTHER_CATEGORY_ID  # noqa: E402

DEFAULT_LABELS = ROOT / "data" / "evaluation" / "labels.json"


def load_labels(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def package_from_label(row: dict) -> dict:
    return {
        "name": row.get("name"),
        "description": row.get("description_snapshot") or row.get("description") or "",
        "keywords": row.get("keywords") or [],
        "classifiers": row.get("classifiers") or [],
        "requires_dist": row.get("requires_dist") or [],
        "project_urls": row.get("project_urls") or {},
        "homepage": row.get("homepage") or "",
        "github_url": row.get("github_url") or "",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate category classifier")
    parser.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument(
        "--min-accuracy",
        type=float,
        default=None,
        help="Exit non-zero if primary accuracy falls below this floor (0-1)",
    )
    args = parser.parse_args()

    payload = load_labels(args.labels)
    labels = payload.get("labels") or []
    if not labels:
        print("No labels found.", file=sys.stderr)
        return 1

    y_true = []
    y_pred = []
    examples = {"correct": [], "incorrect": [], "unclassified": [], "ambiguous": []}
    high_conf_errors = 0
    assigned = 0

    per_cat = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})

    for row in labels:
        expected = row["expected_primary"]
        result = classify_package(package_from_label(row))
        predicted = result.primary_category
        y_true.append(expected)
        y_pred.append(predicted)

        if predicted != OTHER_CATEGORY_ID:
            assigned += 1
        if predicted == OTHER_CATEGORY_ID:
            examples["unclassified"].append({
                "name": row["name"],
                "expected": expected,
                "predicted": predicted,
                "confidence_level": result.confidence_level,
            })

        if predicted == expected:
            examples["correct"].append(row["name"])
            per_cat[expected]["tp"] += 1
        else:
            entry = {
                "name": row["name"],
                "expected": expected,
                "predicted": predicted,
                "confidence_level": result.confidence_level,
                "confidence": result.confidence,
                "evidence": result.evidence[:4],
                "rationale": row.get("rationale"),
            }
            examples["incorrect"].append(entry)
            if result.confidence_level == "high":
                high_conf_errors += 1
            if expected != OTHER_CATEGORY_ID:
                per_cat[expected]["fn"] += 1
            if predicted != OTHER_CATEGORY_ID:
                per_cat[predicted]["fp"] += 1
            if result.conflicting_signals or result.confidence_level == "low":
                examples["ambiguous"].append(entry)

    n = len(labels)
    accuracy = sum(1 for a, b in zip(y_true, y_pred) if a == b) / n
    coverage = assigned / n
    unclassified_rate = sum(1 for p in y_pred if p == OTHER_CATEGORY_ID) / n
    false_positives = [
        e for e in examples["incorrect"]
        if e["predicted"] != OTHER_CATEGORY_ID and e["expected"] == OTHER_CATEGORY_ID
    ]
    # Also count any wrong assignable prediction as FP for that predicted class
    # (already tracked in per_cat).

    print(f"Classifier version: {CLASSIFIER_VERSION}")
    print(f"Evaluation set size: {n}")
    print(f"Primary-category accuracy: {accuracy:.3f} ({accuracy*100:.1f}%)")
    print(f"Coverage (non-other predictions): {coverage:.3f}")
    print(f"Unclassified rate: {unclassified_rate:.3f}")
    print(f"False-positive assignments onto 'other' labels: {len(false_positives)}")
    print(
        f"High-confidence error rate: "
        f"{high_conf_errors / n:.3f} ({high_conf_errors}/{n})"
    )
    print()
    print("Per-category precision / recall (where support exists):")
    for cid in sorted(ASSIGNABLE_CATEGORY_IDS | {OTHER_CATEGORY_ID}):
        stats = per_cat[cid]
        # For 'other', recompute tp/fp/fn simply
        if cid == OTHER_CATEGORY_ID:
            tp = sum(1 for a, b in zip(y_true, y_pred) if a == cid and b == cid)
            fp = sum(1 for a, b in zip(y_true, y_pred) if a != cid and b == cid)
            fn = sum(1 for a, b in zip(y_true, y_pred) if a == cid and b != cid)
        else:
            tp, fp, fn = stats["tp"], stats["fp"], stats["fn"]
        support = sum(1 for a in y_true if a == cid)
        if support == 0 and fp == 0:
            continue
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        print(
            f"  {cid:28} P={precision:.2f} R={recall:.2f} "
            f"support={support} tp={tp} fp={fp} fn={fn}"
        )

    print()
    print("Sample incorrect predictions:")
    for item in examples["incorrect"][:12]:
        print(
            f"  {item['name']}: expected={item['expected']} "
            f"predicted={item['predicted']} "
            f"({item['confidence_level']})"
        )

    out = {
        "classifier_version": CLASSIFIER_VERSION,
        "n": n,
        "accuracy": round(accuracy, 4),
        "coverage": round(coverage, 4),
        "unclassified_rate": round(unclassified_rate, 4),
        "false_positive_on_other_labels": len(false_positives),
        "high_confidence_errors": high_conf_errors,
        "high_confidence_error_rate": round(high_conf_errors / n, 4),
        "pred_distribution": dict(Counter(y_pred)),
        "expected_distribution": dict(Counter(y_true)),
        "incorrect": examples["incorrect"],
        "unclassified_examples": examples["unclassified"][:20],
    }
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print(f"\nWrote {args.json_out}")

    if args.min_accuracy is not None and accuracy < args.min_accuracy:
        print(
            f"\nAccuracy {accuracy:.3f} below floor {args.min_accuracy:.3f}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
