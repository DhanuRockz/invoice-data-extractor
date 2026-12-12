"""Tests for PDF, text, and OCR extraction pathways."""

from __future__ import annotations

from unittest.mock import patch

import pymupdf
import pytest

from backend.config import SAMPLES_DIR, Settings
from backend.extractor import (
    OcrUnavailableError,
    extract_from_uploaded_file,
    run_extraction_pipeline,
)


def test_valid_invoice_text_extraction() -> None:
    raw_text = (
        "Vendor: Northstar Logistics\n"
        "Invoice Number: NSL-2026-01\n"
        "Invoice Date: 2026-03-10\n"
        "Due Date: 2026-04-09\n"
        "Currency: USD\n"
        "Description | Qty | Unit Price | Amount\n"
        "Freight Handling | 2 | $150.00 | $300.00\n"
        "Insurance Surcharge | 1 | $45.00 | $45.00\n"
        "Subtotal: $345.00\n"
        "Tax: $34.50\n"
        "Total: $379.50\n"
    )
    res = run_extraction_pipeline(
        raw_text=raw_text,
        source_type="text",
        filename=None,
        ocr_used=False,
        settings=Settings(ai_provider_enabled=False),
    )
    inv = res.invoice
    assert inv.vendor_name == "Northstar Logistics"
    assert inv.invoice_number == "NSL-2026-01"
    assert inv.invoice_date == "2026-03-10"
    assert inv.due_date == "2026-04-09"
    assert inv.currency == "USD"
    assert len(inv.line_items) == 2
    assert inv.subtotal == 345.0
    assert inv.tax == 34.5
    assert inv.total == 379.5
    assert res.validation.is_valid is True
    assert res.validation.status_label == "VALID"


def test_pdf_extraction_on_sample_01() -> None:
    pdf_bytes = (SAMPLES_DIR / "sample_01_apex_cloud.pdf").read_bytes()
    res = extract_from_uploaded_file(
        content=pdf_bytes,
        mime_type="application/pdf",
        safe_filename="sample_01_apex_cloud.pdf",
        settings=Settings(ai_provider_enabled=False),
    )
    assert res.invoice.vendor_name == "Apex Cloud Solutions Inc."
    assert res.invoice.invoice_number == "INV-2026-1001"
    assert res.invoice.total == 864.0
    assert res.validation.is_valid is True


def test_missing_fields_flagged_properly() -> None:
    pdf_bytes = (SAMPLES_DIR / "sample_06_missing_inv_num.pdf").read_bytes()
    res = extract_from_uploaded_file(
        content=pdf_bytes,
        mime_type="application/pdf",
        safe_filename="sample_06_missing_inv_num.pdf",
        settings=Settings(ai_provider_enabled=False),
    )
    assert res.invoice.invoice_number is None
    assert res.validation.is_valid is False
    assert res.validation.needs_human_review is True
    assert any("invoice_number" in err for err in res.validation.errors)


def test_ocr_unavailable_raises_graceful_error() -> None:
    # Minimal valid PNG bytes (1x1 pixel)
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color=(255, 255, 255)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    with patch("backend.extractor.resolve_tesseract_binary", return_value=None):
        with pytest.raises(OcrUnavailableError) as exc_info:
            extract_from_uploaded_file(
                content=png_bytes,
                mime_type="image/png",
                safe_filename="receipt.png",
                settings=Settings(ai_provider_enabled=False),
            )
    assert "Tesseract OCR" in str(exc_info.value)


def test_scanned_pdf_without_ocr_raises_graceful_error() -> None:
    doc = pymupdf.open()
    doc.new_page(width=200, height=200)  # blank page with 0 text
    pdf_bytes = doc.tobytes()
    doc.close()

    with patch("backend.extractor.resolve_tesseract_binary", return_value=None):
        with pytest.raises(OcrUnavailableError):
            extract_from_uploaded_file(
                content=pdf_bytes,
                mime_type="application/pdf",
                safe_filename="scanned.pdf",
                settings=Settings(ai_provider_enabled=False),
            )


def test_image_ocr_success_with_mocked_tesseract() -> None:
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=(255, 255, 255)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    ocr_output = (
        "Vendor: ScanCafe Bistro\n"
        "Receipt No: SCB-44\n"
        "Date: 2026-07-11\n"
        "Currency: USD\n"
        "Latte | 2 | $4.50 | $9.00\n"
        "Subtotal: $9.00\n"
        "Tax: $0.90\n"
        "Total: $9.90\n"
    )
    with patch("backend.extractor.resolve_tesseract_binary", return_value=r"C:\fake\tesseract.exe"):
        with patch("backend.extractor.pytesseract.image_to_string", return_value=ocr_output):
            res = extract_from_uploaded_file(
                content=png_bytes,
                mime_type="image/png",
                safe_filename="scan.png",
                settings=Settings(ai_provider_enabled=False),
            )

    assert res.metadata.ocr_used is True
    assert res.metadata.source_type == "image"
    assert res.invoice.vendor_name == "ScanCafe Bistro"
    assert res.invoice.total == 9.90
    assert res.validation.is_valid is True


def test_optional_ai_provider_fallback_when_request_fails() -> None:
    import httpx

    raw_text = (
        "Vendor: Fallback Co\n"
        "Invoice #: FB-12\n"
        "Invoice Date: 2026-08-01\n"
        "Currency: USD\n"
        "Support | 1 | $100.00 | $100.00\n"
        "Subtotal: $100.00\n"
        "Tax: $0.00\n"
        "Total: $100.00\n"
    )
    ai_settings = Settings(ai_provider_enabled=True, ai_api_key="test-key-only")
    with patch("backend.extractor.extract_with_ai_provider", side_effect=httpx.ConnectError("offline")):
        res = run_extraction_pipeline(
            raw_text=raw_text,
            source_type="text",
            filename=None,
            ocr_used=False,
            settings=ai_settings,
        )

    assert res.metadata.extraction_mode == "local_fallback"
    assert any("fell back to local deterministic parser" in n for n in res.metadata.notes)
    assert res.invoice.vendor_name == "Fallback Co"
    assert res.validation.is_valid is True
