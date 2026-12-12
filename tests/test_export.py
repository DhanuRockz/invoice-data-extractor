"""Tests for CSV export module and /api/export/csv endpoint."""

from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient

from backend.exporter import export_invoice_to_csv
from backend.main import app
from backend.schemas import InvoiceData, LineItem

client = TestClient(app)


def test_csv_export_structure_and_formula_safety() -> None:
    inv = InvoiceData(
        vendor_name="=CMD|' /C calc'!A0",
        invoice_number="INV-CSV-1",
        invoice_date="2026-02-15",
        line_items=[
            LineItem(description="Widget A", quantity=2, unit_price=10.0, amount=20.0),
            LineItem(description="Widget B", quantity=1, unit_price=30.0, amount=30.0),
        ],
        subtotal=50.0,
        tax=5.0,
        total=55.0,
        currency="USD",
        confidence_score=0.95,
    )
    csv_text = export_invoice_to_csv(inv)
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(rows) == 3  # header + 2 line items
    assert rows[0][0] == "vendor_name"
    # Dangerous leading '=' neutralized with leading apostrophe
    assert rows[1][0].startswith("'=")
    assert rows[1][6] == "Widget A"
    assert rows[2][6] == "Widget B"


def test_export_csv_endpoint() -> None:
    payload = {
        "invoice": {
            "vendor_name": "Clean Vendor",
            "invoice_number": "CV-100",
            "invoice_date": "2026-05-01",
            "due_date": "2026-05-31",
            "line_items": [
                {"description": "Audit", "quantity": 1, "unit_price": 500.0, "amount": 500.0}
            ],
            "subtotal": 500.0,
            "tax": 50.0,
            "total": 550.0,
            "currency": "USD",
            "confidence_score": 0.94,
            "warnings": [],
        },
        "include_validation_summary": True,
    }
    res = client.post("/api/export/csv", json=payload)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "attachment; filename=\"invoice_CV-100.csv\"" in res.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(res.text)))
    assert len(rows) == 2
    assert rows[1][0] == "Clean Vendor"
    assert rows[1][14] == "VALID"
