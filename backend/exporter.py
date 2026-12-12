"""CSV export using Python's standard csv module with spreadsheet-formula safety."""

from __future__ import annotations

import csv
import io

from backend.schemas import InvoiceData, ValidationReport

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_csv_cell(value: object) -> str:
    """Convert a cell to string and guard string cells against CSV formula injection."""
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text.startswith(FORMULA_PREFIXES):
        return f"'{text}"
    return text


def export_invoice_to_csv(
    invoice: InvoiceData,
    validation: ValidationReport | None = None,
    include_validation_summary: bool = True,
) -> str:
    """Serialize an InvoiceData object (one row per line item) to CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")

    headers = [
        "vendor_name",
        "invoice_number",
        "invoice_date",
        "due_date",
        "currency",
        "line_item_index",
        "item_description",
        "quantity",
        "unit_price",
        "line_amount",
        "subtotal",
        "tax",
        "total",
        "confidence_score",
    ]
    if include_validation_summary:
        headers.extend(["validation_status", "needs_human_review", "warnings"])

    writer.writerow(headers)

    warnings_joined = " | ".join(invoice.warnings)
    val_status = validation.status_label if validation else ("NEEDS_REVIEW" if invoice.warnings else "VALID")
    needs_review = str(validation.needs_human_review if validation else bool(invoice.warnings))

    base_prefix = [
        _safe_csv_cell(invoice.vendor_name),
        _safe_csv_cell(invoice.invoice_number),
        _safe_csv_cell(invoice.invoice_date),
        _safe_csv_cell(invoice.due_date),
        _safe_csv_cell(invoice.currency),
    ]
    base_suffix = [
        _safe_csv_cell(invoice.subtotal),
        _safe_csv_cell(invoice.tax),
        _safe_csv_cell(invoice.total),
        _safe_csv_cell(invoice.confidence_score),
    ]
    if include_validation_summary:
        base_suffix.extend(
            [
                _safe_csv_cell(val_status),
                _safe_csv_cell(needs_review),
                _safe_csv_cell(warnings_joined),
            ]
        )

    if not invoice.line_items:
        writer.writerow(base_prefix + ["", "", "", "", ""] + base_suffix)
    else:
        for idx, item in enumerate(invoice.line_items, start=1):
            row = (
                base_prefix
                + [
                    idx,
                    _safe_csv_cell(item.description),
                    _safe_csv_cell(item.quantity),
                    _safe_csv_cell(item.unit_price),
                    _safe_csv_cell(item.amount),
                ]
                + base_suffix
            )
            writer.writerow(row)

    return buffer.getvalue()
