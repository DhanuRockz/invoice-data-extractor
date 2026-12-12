"""Rule-based accounting and structural validation for extracted invoices."""

from __future__ import annotations

import re
from datetime import datetime

from backend.schemas import (
    FieldConfidence,
    InvoiceData,
    ValidationCheck,
    ValidationReport,
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _is_valid_iso_date(value: str | None) -> bool:
    if not value or not ISO_DATE_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def validate_invoice(
    invoice: InvoiceData,
    *,
    rounding_tolerance: float = 0.02,
    field_confidence_overrides: dict[str, tuple[str, float, str]] | None = None,
) -> tuple[InvoiceData, ValidationReport]:
    """Run deterministic rule-based checks on an InvoiceData object.

    Important: This function NEVER modifies extracted invoice values (amounts,
    dates, vendor, or line items) to hide discrepancies. It only records
    warnings, errors, and human-review flags.
    """
    errors: list[str] = []
    warnings: list[str] = list(invoice.warnings)
    checks: list[ValidationCheck] = []
    overrides = field_confidence_overrides or {}

    # 1. Missing mandatory fields
    mandatory_fields = {
        "vendor_name": invoice.vendor_name,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "currency": invoice.currency,
        "subtotal": invoice.subtotal,
        "total": invoice.total,
    }
    missing_names = [name for name, val in mandatory_fields.items() if val is None]
    if not invoice.line_items:
        missing_names.append("line_items")

    if missing_names:
        msg = f"Missing mandatory fields: {', '.join(missing_names)}."
        errors.append(msg)
        checks.append(
            ValidationCheck(
                name="mandatory_fields",
                passed=False,
                severity="error",
                message=msg,
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="mandatory_fields",
                passed=True,
                severity="info",
                message="All mandatory invoice fields are present.",
            )
        )

    # 2. Date format checks
    parsed_invoice_date: datetime | None = None
    parsed_due_date: datetime | None = None
    date_errors: list[str] = []

    if invoice.invoice_date is not None:
        if _is_valid_iso_date(invoice.invoice_date):
            parsed_invoice_date = datetime.strptime(invoice.invoice_date, "%Y-%m-%d")
        else:
            date_errors.append(
                f"Invalid invoice_date format '{invoice.invoice_date}'. Expected YYYY-MM-DD."
            )

    if invoice.due_date is not None:
        if _is_valid_iso_date(invoice.due_date):
            parsed_due_date = datetime.strptime(invoice.due_date, "%Y-%m-%d")
        else:
            date_errors.append(
                f"Invalid due_date format '{invoice.due_date}'. Expected YYYY-MM-DD."
            )

    if parsed_invoice_date and parsed_due_date and parsed_due_date < parsed_invoice_date:
        date_errors.append(
            f"due_date ({invoice.due_date}) is earlier than invoice_date ({invoice.invoice_date})."
        )

    if date_errors:
        errors.extend(date_errors)
        checks.append(
            ValidationCheck(
                name="date_format",
                passed=False,
                severity="error",
                message=" ".join(date_errors),
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="date_format",
                passed=True,
                severity="info",
                message="Date format validation passed (YYYY-MM-DD).",
            )
        )

    # 3. Currency format check
    if invoice.currency is not None and not ISO_CURRENCY_RE.match(invoice.currency):
        msg = f"Currency '{invoice.currency}' is not a standard 3-letter ISO code."
        warnings.append(msg)
        checks.append(
            ValidationCheck(
                name="currency_format",
                passed=False,
                severity="warning",
                message=msg,
            )
        )

    # 4. Negative or invalid quantities and amounts
    neg_issues: list[str] = []
    line_math_issues: list[str] = []

    for idx, item in enumerate(invoice.line_items, start=1):
        if item.quantity <= 0:
            neg_issues.append(
                f"Line item #{idx} ('{item.description}') has non-positive quantity ({item.quantity})."
            )
        if item.unit_price < 0:
            neg_issues.append(
                f"Line item #{idx} ('{item.description}') has negative unit_price ({item.unit_price})."
            )
        if item.amount < 0:
            neg_issues.append(
                f"Line item #{idx} ('{item.description}') has negative amount ({item.amount})."
            )
        expected_line_amount = round(item.quantity * item.unit_price, 2)
        if abs(expected_line_amount - item.amount) > rounding_tolerance:
            line_math_issues.append(
                f"Line item #{idx} ('{item.description}') quantity * unit_price "
                f"({item.quantity} * {item.unit_price:.2f} = {expected_line_amount:.2f}) "
                f"does not match line amount ({item.amount:.2f})."
            )

    if invoice.subtotal is not None and invoice.subtotal < 0:
        neg_issues.append(f"Subtotal is negative ({invoice.subtotal}).")
    if invoice.tax is not None and invoice.tax < 0:
        neg_issues.append(f"Tax is negative ({invoice.tax}).")
    if invoice.total is not None and invoice.total < 0:
        neg_issues.append(f"Total is negative ({invoice.total}).")

    if neg_issues:
        errors.extend(neg_issues)
        checks.append(
            ValidationCheck(
                name="non_negative_values",
                passed=False,
                severity="error",
                message=" ".join(neg_issues),
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="non_negative_values",
                passed=True,
                severity="info",
                message="Quantities and monetary amounts are valid and non-negative.",
            )
        )

    if line_math_issues:
        warnings.extend(line_math_issues)
        checks.append(
            ValidationCheck(
                name="line_item_multiplication",
                passed=False,
                severity="warning",
                message=" ".join(line_math_issues),
            )
        )
    elif invoice.line_items:
        checks.append(
            ValidationCheck(
                name="line_item_multiplication",
                passed=True,
                severity="info",
                message="All line item quantity x unit_price amounts match.",
            )
        )

    # 5. Sum of line-item amounts vs subtotal
    calculated_line_sum: float | None = (
        round(sum(item.amount for item in invoice.line_items), 2)
        if invoice.line_items
        else None
    )

    if calculated_line_sum is not None and invoice.subtotal is not None:
        diff = round(calculated_line_sum - invoice.subtotal, 2)
        if abs(diff) > rounding_tolerance:
            msg = (
                f"Subtotal mismatch: sum of line items ({calculated_line_sum:.2f}) "
                f"does not match stated subtotal ({invoice.subtotal:.2f}); "
                f"difference = {diff:+.2f}. Flagged for human review."
            )
            errors.append(msg)
            checks.append(
                ValidationCheck(
                    name="line_sum_vs_subtotal",
                    passed=False,
                    severity="error",
                    message=msg,
                )
            )
        else:
            checks.append(
                ValidationCheck(
                    name="line_sum_vs_subtotal",
                    passed=True,
                    severity="info",
                    message=(
                        f"Line-item sum ({calculated_line_sum:.2f}) matches "
                        f"subtotal ({invoice.subtotal:.2f}) within tolerance ({rounding_tolerance:.2f})."
                    ),
                )
            )
    else:
        checks.append(
            ValidationCheck(
                name="line_sum_vs_subtotal",
                passed=False,
                severity="warning",
                message="Cannot verify line-item sum against subtotal because line items or subtotal are missing.",
            )
        )

    # 6. Subtotal + tax vs total
    tax_value = invoice.tax if invoice.tax is not None else 0.0
    calculated_total: float | None = None

    if invoice.subtotal is not None:
        calculated_total = round(invoice.subtotal + tax_value, 2)
    elif calculated_line_sum is not None:
        calculated_total = round(calculated_line_sum + tax_value, 2)

    if invoice.subtotal is not None and invoice.total is not None:
        assert calculated_total is not None
        diff = round(calculated_total - invoice.total, 2)
        if abs(diff) > rounding_tolerance:
            msg = (
                f"Total mismatch: subtotal ({invoice.subtotal:.2f}) + tax ({tax_value:.2f}) "
                f"= {calculated_total:.2f}, which does not match stated total "
                f"({invoice.total:.2f}); difference = {diff:+.2f}. Flagged for human review."
            )
            errors.append(msg)
            checks.append(
                ValidationCheck(
                    name="subtotal_plus_tax_vs_total",
                    passed=False,
                    severity="error",
                    message=msg,
                )
            )
        else:
            checks.append(
                ValidationCheck(
                    name="subtotal_plus_tax_vs_total",
                    passed=True,
                    severity="info",
                    message=(
                        f"Subtotal + tax ({calculated_total:.2f}) matches "
                        f"total ({invoice.total:.2f}) within tolerance ({rounding_tolerance:.2f})."
                    ),
                )
            )
    else:
        checks.append(
            ValidationCheck(
                name="subtotal_plus_tax_vs_total",
                passed=False,
                severity="warning",
                message="Cannot verify subtotal + tax against total because subtotal or total is missing.",
            )
        )

    # 7. Confidence flags for uncertain or missing values
    if invoice.confidence_score < 0.70:
        conf_msg = (
            f"Low extraction confidence ({invoice.confidence_score * 100:.0f}%). "
            "Human verification recommended."
        )
        warnings.append(conf_msg)
        checks.append(
            ValidationCheck(
                name="confidence_threshold",
                passed=False,
                severity="warning",
                message=conf_msg,
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="confidence_threshold",
                passed=True,
                severity="info",
                message=f"Overall extraction confidence is {invoice.confidence_score * 100:.0f}%.",
            )
        )

    field_confidence = _build_field_confidence(
        invoice=invoice,
        date_errors=date_errors,
        line_math_issues=line_math_issues,
        errors=errors,
        overrides=overrides,
    )

    combined_warnings = _dedupe(warnings + errors)
    deduped_errors = _dedupe(errors)

    needs_human_review = bool(deduped_errors or line_math_issues or invoice.confidence_score < 0.75)
    is_valid = len(deduped_errors) == 0

    if not is_valid:
        status_label = "INVALID" if (missing_names or neg_issues or date_errors) and not _only_math_mismatch(deduped_errors) else "NEEDS_REVIEW"
        # Flag any math mismatch or invalid invoice clearly for human review
        if any("mismatch" in err.lower() for err in deduped_errors):
            status_label = "NEEDS_REVIEW"
    elif needs_human_review:
        status_label = "NEEDS_REVIEW"
    else:
        status_label = "VALID"

    updated_invoice = invoice.model_copy(update={"warnings": combined_warnings})
    report = ValidationReport(
        is_valid=is_valid,
        needs_human_review=needs_human_review,
        status_label=status_label,
        rounding_tolerance=rounding_tolerance,
        errors=deduped_errors,
        warnings=combined_warnings,
        checks=checks,
        field_confidence=field_confidence,
        calculated_line_sum=calculated_line_sum,
        calculated_total=calculated_total,
    )
    return updated_invoice, report


def _only_math_mismatch(errors: list[str]) -> bool:
    return bool(errors) and all("mismatch" in e.lower() for e in errors)


def _build_field_confidence(
    *,
    invoice: InvoiceData,
    date_errors: list[str],
    line_math_issues: list[str],
    errors: list[str],
    overrides: dict[str, tuple[str, float, str]],
) -> list[FieldConfidence]:
    result: list[FieldConfidence] = []

    def add_field(field: str, value: object, extra_issue: str | None = None) -> None:
        if field in overrides and value is not None:
            status_str, score, note = overrides[field]
            if extra_issue:
                result.append(
                    FieldConfidence(
                        field=field,
                        status="low",
                        score=min(score, 0.45),
                        note=extra_issue,
                    )
                )
                return
            result.append(
                FieldConfidence(
                    field=field,
                    status=status_str,  # type: ignore[arg-type]
                    score=score,
                    note=note,
                )
            )
            return

        if value is None or (isinstance(value, list) and len(value) == 0):
            if field in {"tax", "due_date"}:
                result.append(
                    FieldConfidence(
                        field=field,
                        status="missing",
                        score=0.5,
                        note=f"Optional or absent on document ({field} not specified).",
                    )
                )
            else:
                result.append(
                    FieldConfidence(
                        field=field,
                        status="missing",
                        score=0.0,
                        note=f"Mandatory field '{field}' was not extracted.",
                    )
                )
            return

        if extra_issue:
            result.append(
                FieldConfidence(
                    field=field,
                    status="low",
                    score=0.4,
                    note=extra_issue,
                )
            )
            return

        base = max(0.75, min(0.98, invoice.confidence_score if invoice.confidence_score > 0 else 0.85))
        status_val = "high" if base >= 0.85 else "medium"
        result.append(
            FieldConfidence(
                field=field,
                status=status_val,
                score=round(base, 2),
                note="Extracted and passed format checks.",
            )
        )

    add_field("vendor_name", invoice.vendor_name)
    add_field("invoice_number", invoice.invoice_number)
    inv_date_issue = next((e for e in date_errors if "invoice_date" in e), None)
    add_field("invoice_date", invoice.invoice_date, inv_date_issue)
    due_date_issue = next((e for e in date_errors if "due_date" in e), None)
    add_field("due_date", invoice.due_date, due_date_issue)
    add_field(
        "line_items",
        invoice.line_items,
        "; ".join(line_math_issues) if line_math_issues else None,
    )
    subtotal_issue = next((e for e in errors if "Subtotal" in e), None)
    add_field("subtotal", invoice.subtotal, subtotal_issue)
    add_field("tax", invoice.tax)
    total_issue = next((e for e in errors if "Total mismatch" in e), None)
    add_field("total", invoice.total, total_issue)
    add_field("currency", invoice.currency)

    return result
