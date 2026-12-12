"""Utilities to list and securely load the built-in 15-sample invoice dataset."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status

from backend.config import SAMPLES_DIR
from backend.schemas import SampleInfo

GROUND_TRUTH_PATH = SAMPLES_DIR / "ground_truth.json"


def load_ground_truth_records() -> list[dict[str, Any]]:
    """Read ground_truth.json from the samples directory."""
    if not GROUND_TRUTH_PATH.exists():
        return []
    with GROUND_TRUTH_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, list) else data.get("samples", [])


def list_samples() -> list[SampleInfo]:
    """Return metadata for all sample invoices."""
    records = load_ground_truth_records()
    results: list[SampleInfo] = []
    for rec in records:
        results.append(
            SampleInfo(
                sample_id=rec["sample_id"],
                title=rec["title"],
                category=rec["category"],
                filename=rec["filename"],
                description=rec["description"],
                has_ground_truth=bool(rec.get("expected")),
                expected=rec.get("expected"),
            )
        )
    return results


def resolve_sample_file(sample_id: str) -> tuple[dict[str, Any], Path]:
    """Safely locate a sample record and its file path without allowing traversal."""
    records = load_ground_truth_records()
    record = next((r for r in records if r.get("sample_id") == sample_id), None)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sample invoice '{sample_id}' was not found.",
        )

    filename = Path(record["filename"]).name
    file_path = (SAMPLES_DIR / filename).resolve()
    if file_path.parent != SAMPLES_DIR.resolve() or not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sample file '{filename}' is missing on disk.",
        )
    return record, file_path
