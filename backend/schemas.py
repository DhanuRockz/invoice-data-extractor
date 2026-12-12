"""Pydantic schemas defining the fixed invoice JSON contract and API payloads."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _ensure_finite(value: float | None) -> float | None:
    if value is None:
        return None
    if math.isnan(value) or math.isinf(value):
        raise ValueError("Numeric field must be a finite number.")
    return round(float(value), 4)


class LineItem(BaseModel):
    """Single line item on an invoice or receipt."""

    model_config = ConfigDict(str_strip_whitespace=True)

    description: str = Field(..., min_length=1, description="Item or service description.")
    quantity: float = Field(..., description="Quantity billed.")
    unit_price: float = Field(..., description="Price per single unit.")
    amount: float = Field(..., description="Line total amount.")

    @field_validator("quantity", "unit_price", "amount")
    @classmethod
    def check_finite_number(cls, value: float) -> float:
        checked = _ensure_finite(value)
        assert checked is not None
        return checked


class InvoiceData(BaseModel):
    """Fixed JSON schema for extracted and validated invoice data."""

    model_config = ConfigDict(str_strip_whitespace=True)

    vendor_name: str | None = Field(default=None, description="Supplier or merchant name.")
    invoice_number: str | None = Field(default=None, description="Unique invoice or receipt ID.")
    invoice_date: str | None = Field(default=None, description="Invoice issue date (YYYY-MM-DD).")
    due_date: str | None = Field(default=None, description="Payment due date (YYYY-MM-DD).")
    line_items: list[LineItem] = Field(
        default_factory=list, description="Extracted invoice line items."
    )
    subtotal: float | None = Field(default=None, description="Sum before tax.")
    tax: float | None = Field(default=None, description="Tax amount.")
    total: float | None = Field(default=None, description="Final grand total.")
    currency: str | None = Field(default=None, description="3-letter ISO currency code.")
    confidence_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Overall extraction confidence between 0.0 and 1.0.",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Validation, mismatch, and uncertainty warnings.",
    )

    @field_validator("subtotal", "tax", "total")
    @classmethod
    def validate_amounts(cls, value: float | None) -> float | None:
        return _ensure_finite(value)

    @field_validator("confidence_score")
    @classmethod
    def validate_confidence(cls, value: float) -> float:
        checked = _ensure_finite(value)
        assert checked is not None
        return max(0.0, min(1.0, round(checked, 4)))

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None

    @field_validator("vendor_name", "invoice_number", "invoice_date", "due_date")
    @classmethod
    def empty_string_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ValidationCheck(BaseModel):
    """Result of an individual rule-based validation check."""

    name: str
    passed: bool
    severity: Literal["info", "warning", "error"]
    message: str


class FieldConfidence(BaseModel):
    """Confidence indicator for an individual extracted field."""

    field: str
    status: Literal["high", "medium", "low", "missing"]
    score: float = Field(ge=0.0, le=1.0)
    note: str


class ValidationReport(BaseModel):
    """Comprehensive rule-based validation report."""

    is_valid: bool
    needs_human_review: bool
    status_label: Literal["VALID", "NEEDS_REVIEW", "INVALID"]
    rounding_tolerance: float
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checks: list[ValidationCheck] = Field(default_factory=list)
    field_confidence: list[FieldConfidence] = Field(default_factory=list)
    calculated_line_sum: float | None = None
    calculated_total: float | None = None


class ExtractionMetadata(BaseModel):
    """Traceability metadata describing how text and fields were extracted."""

    source_type: Literal["pdf", "image", "text", "sample"]
    extraction_mode: Literal["ai_provider", "local_fallback"]
    ocr_used: bool = False
    ocr_available: bool = False
    filename: str | None = None
    raw_text_preview: str = ""
    prompt_used: str = ""
    notes: list[str] = Field(default_factory=list)


class ExtractionResponse(BaseModel):
    """Unified API response for document and text extraction."""

    invoice: InvoiceData
    validation: ValidationReport
    metadata: ExtractionMetadata


class ManualTextRequest(BaseModel):
    """Request payload for manual invoice text extraction."""

    text: str = Field(..., min_length=5, max_length=100_000)


class ValidateInvoiceRequest(BaseModel):
    """Request payload to re-validate user-edited invoice fields."""

    invoice: InvoiceData


class ValidateInvoiceResponse(BaseModel):
    """Response payload after re-validating edited invoice data."""

    invoice: InvoiceData
    validation: ValidationReport


class ExportCsvRequest(BaseModel):
    """Request payload to export extracted/edited invoice data as CSV."""

    invoice: InvoiceData
    include_validation_summary: bool = True


class SampleInfo(BaseModel):
    """Metadata describing a sample invoice in the built-in dataset."""

    sample_id: str
    title: str
    category: str
    filename: str
    description: str
    has_ground_truth: bool = True
    expected: dict[str, Any] | None = None
