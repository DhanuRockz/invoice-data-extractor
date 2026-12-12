"""Evaluate invoice extraction accuracy across the 15-sample PDF dataset."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Ensure project root is importable when running `python evaluation/evaluate.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import EVALUATION_DIR, SAMPLES_DIR, get_settings
from backend.extractor import extract_from_uploaded_file
from backend.samples_loader import load_ground_truth_records


def _str_match(actual: str | None, expected: str | None) -> bool:
    if actual is None and expected is None:
        return True
    if actual is None or expected is None:
        return False
    return actual.strip().lower() == expected.strip().lower()


def _num_match(actual: float | None, expected: float | None, tol: float = 0.02) -> bool:
    if actual is None and expected is None:
        return True
    if actual is None or expected is None:
        return False
    return abs(actual - expected) <= tol


def _line_items_match(actual_items: list[dict[str, Any]], expected_items: list[dict[str, Any]]) -> bool:
    if len(actual_items) != len(expected_items):
        return False
    for act, exp in zip(actual_items, expected_items):
        if not _str_match(act.get("description"), exp.get("description")):
            return False
        if not _num_match(act.get("quantity"), exp.get("quantity"), tol=0.01):
            return False
        if not _num_match(act.get("unit_price"), exp.get("unit_price"), tol=0.02):
            return False
        if not _num_match(act.get("amount"), exp.get("amount"), tol=0.02):
            return False
    return True


def run_evaluation() -> dict[str, Any]:
    settings = get_settings()
    records = load_ground_truth_records()
    if not records:
        raise RuntimeError("No ground truth records found in samples/ground_truth.json.")

    tracked_fields = (
        "vendor_name",
        "invoice_number",
        "invoice_date",
        "line_items",
        "subtotal",
        "tax",
        "total",
    )
    field_correct_counts = {field: 0 for field in tracked_fields}
    validation_matches = 0
    total_expected_fields = 0
    total_correct_fields = 0
    sample_reports: list[dict[str, Any]] = []

    for rec in records:
        pdf_path = SAMPLES_DIR / rec["filename"]
        content = pdf_path.read_bytes()
        response = extract_from_uploaded_file(
            content=content,
            mime_type="application/pdf",
            safe_filename=pdf_path.name,
            settings=settings,
        )
        extracted = response.invoice.model_dump()
        expected = rec["expected"]

        field_results = {
            "vendor_name": _str_match(extracted["vendor_name"], expected["vendor_name"]),
            "invoice_number": _str_match(extracted["invoice_number"], expected["invoice_number"]),
            "invoice_date": _str_match(extracted["invoice_date"], expected["invoice_date"]),
            "line_items": _line_items_match(extracted["line_items"], expected["line_items"]),
            "subtotal": _num_match(extracted["subtotal"], expected["subtotal"]),
            "tax": _num_match(extracted["tax"], expected["tax"]),
            "total": _num_match(extracted["total"], expected["total"]),
        }

        for field, passed in field_results.items():
            total_expected_fields += 1
            if passed:
                field_correct_counts[field] += 1
                total_correct_fields += 1

        val_expected = expected.get("expect_valid")
        val_matched = response.validation.is_valid == val_expected
        if val_matched:
            validation_matches += 1

        sample_reports.append(
            {
                "sample_id": rec["sample_id"],
                "filename": rec["filename"],
                "category": rec["category"],
                "field_matches": field_results,
                "correct_fields": sum(1 for v in field_results.values() if v),
                "total_fields": len(tracked_fields),
                "expected_valid": val_expected,
                "actual_valid": response.validation.is_valid,
                "validation_matched": val_matched,
                "confidence_score": extracted["confidence_score"],
                "warnings": extracted["warnings"],
            }
        )

    num_samples = len(records)
    per_field_accuracy = {
        f"{field}_accuracy_pct": round((count / num_samples) * 100, 2)
        for field, count in field_correct_counts.items()
    }
    overall_accuracy = round((total_correct_fields / total_expected_fields) * 100, 2)

    results = {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "extraction_mode": "ai_provider" if settings.is_ai_configured else "local_fallback",
        "sample_count": num_samples,
        "total_correct_fields": total_correct_fields,
        "total_expected_fields": total_expected_fields,
        "overall_field_level_accuracy_pct": overall_accuracy,
        "validation_flag_accuracy_pct": round((validation_matches / num_samples) * 100, 2),
        "field_counts": field_correct_counts,
        "field_accuracy": per_field_accuracy,
        "limitations": [
            "Evaluation was executed against the 15 generated text-based PDF samples using PyMuPDF and the local deterministic fallback parser (no paid AI API key configured).",
            "Image OCR (Tesseract) accuracy on noisy real-world camera scans is not measured in this automated benchmark because Tesseract is an optional external system binary.",
        ],
        "samples": sample_reports,
    }

    out_path = EVALUATION_DIR / "results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


if __name__ == "__main__":
    summary = run_evaluation()
    print(f"Evaluated {summary['sample_count']} samples ({summary['extraction_mode']} mode)")
    print(
        f"Overall field-level accuracy: {summary['total_correct_fields']}/"
        f"{summary['total_expected_fields']} = {summary['overall_field_level_accuracy_pct']}%"
    )
    for k, v in summary["field_accuracy"].items():
        print(f"  - {k}: {v}%")
    print(f"Validation flag accuracy: {summary['validation_flag_accuracy_pct']}%")
