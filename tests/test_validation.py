"""Tests for deterministic accounting and schema validation rules."""

from __future__ import annotations

from backend.schemas import InvoiceData, LineItem
from backend.validator import validate_invoice


def test_valid_invoice_passes_all_checks() -> None:
    inv = InvoiceData(
        vendor_name="Acme Corp",
        invoice_number="INV-100",
        invoice_date="2026-01-10",
        due_date="2026-02-10",
        line_items=[
            LineItem(description="Item A", quantity=2, unit_price=50.0, amount=100.0),
            LineItem(description="Item B", quantity=1, unit_price=25.0, amount=25.0),
        ],
        subtotal=125.0,
        tax=12.5,
        total=137.5,
        currency="USD",
        confidence_score=0.92,
    )
    updated, report = validate_invoice(inv, rounding_tolerance=0.02)
    assert report.is_valid is True
    assert report.needs_human_review is False
    assert report.status_label == "VALID"
    assert updated.warnings == []


def test_incorrect_subtotal_and_total_never_silently_modified() -> None:
    inv = InvoiceData(
        vendor_name="Mismatch Vendor",
        invoice_number="INV-999",
        invoice_date="2026-03-01",
        line_items=[
            LineItem(description="Service", quantity=1, unit_price=100.0, amount=100.0),
        ],
        subtotal=150.0,  # Deliberate mismatch vs 100.0
        tax=15.0,
        total=200.0,  # Deliberate mismatch vs 165.0
        currency="USD",
        confidence_score=0.90,
    )
    updated, report = validate_invoice(inv, rounding_tolerance=0.02)
    assert report.is_valid is False
    assert report.needs_human_review is True
    assert report.status_label == "NEEDS_REVIEW"
    # Original mismatched numbers must remain intact
    assert updated.subtotal == 150.0
    assert updated.total == 200.0
    assert any("Subtotal mismatch" in w for w in updated.warnings)
    assert any("Total mismatch" in w for w in updated.warnings)


def test_rounding_tolerance_allows_tiny_penny_variance() -> None:
    inv = InvoiceData(
        vendor_name="Rounding Co",
        invoice_number="R-1",
        invoice_date="2026-03-01",
        line_items=[
            LineItem(description="Part", quantity=3, unit_price=3.33, amount=10.0),
        ],
        subtotal=10.0,
        tax=0.83,
        total=10.84,  # 0.01 rounding difference within 0.02 tolerance
        currency="USD",
        confidence_score=0.9,
    )
    _, report = validate_invoice(inv, rounding_tolerance=0.02)
    assert report.is_valid is True


def test_invalid_dates_flagged() -> None:
    inv = InvoiceData(
        vendor_name="Date Test Co",
        invoice_number="DT-1",
        invoice_date="2026-13-45",
        due_date="2026-01-01",
        line_items=[LineItem(description="Item", quantity=1, unit_price=10.0, amount=10.0)],
        subtotal=10.0,
        tax=0.0,
        total=10.0,
        currency="USD",
        confidence_score=0.85,
    )
    _, report = validate_invoice(inv)
    assert report.is_valid is False
    assert any("Invalid invoice_date format" in e for e in report.errors)


def test_negative_quantity_and_amounts_flagged() -> None:
    inv = InvoiceData(
        vendor_name="Negative Co",
        invoice_number="NEG-1",
        invoice_date="2026-04-01",
        line_items=[LineItem(description="Refund", quantity=-2, unit_price=20.0, amount=-40.0)],
        subtotal=-40.0,
        tax=0.0,
        total=-40.0,
        currency="USD",
        confidence_score=0.85,
    )
    _, report = validate_invoice(inv)
    assert report.is_valid is False
    assert any("non-positive quantity" in e for e in report.errors)
    assert any("Subtotal is negative" in e for e in report.errors)
