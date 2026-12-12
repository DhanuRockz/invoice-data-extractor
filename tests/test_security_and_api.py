"""Tests for upload security controls and FastAPI endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.config import SAMPLES_DIR
from backend.main import app
from backend.security import sanitize_filename

client = TestClient(app)


def test_health_and_samples_endpoints() -> None:
    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    body = health_res.json()
    assert body["status"] == "ok"
    assert "ai_api_key" not in body

    samples_res = client.get("/api/samples")
    assert samples_res.status_code == 200
    samples = samples_res.json()
    assert len(samples) == 15


def test_reject_invalid_file_extension() -> None:
    res = client.post(
        "/api/extract/file",
        files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert res.status_code == 400
    assert "Unsupported file extension" in res.json()["detail"]


def test_reject_spoofed_pdf_magic_bytes() -> None:
    res = client.post(
        "/api/extract/file",
        files={"file": ("fake.pdf", b"not actually a pdf file", "application/pdf")},
    )
    assert res.status_code == 400
    assert "does not match a valid PDF, PNG, or JPEG signature" in res.json()["detail"]


def test_reject_oversized_upload(monkeypatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    oversized = b"%PDF-" + (b"0" * (1024 * 1024 + 50))
    res = client.post(
        "/api/extract/file",
        files={"file": ("big.pdf", oversized, "application/pdf")},
    )
    assert res.status_code == 413


def test_sanitize_filename_prevents_path_traversal() -> None:
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename("..\\..\\secret\\my invoice!!.pdf") == "my_invoice_.pdf"


def test_extract_text_and_revalidate_endpoints() -> None:
    text = (
        "Vendor: Summit Tech\n"
        "Invoice #: ST-55\n"
        "Invoice Date: 2026-06-01\n"
        "Currency: USD\n"
        "Consulting | 2 | $100.00 | $200.00\n"
        "Subtotal: $200.00\n"
        "Tax: $20.00\n"
        "Total: $250.00\n"
    )
    extract_res = client.post("/api/extract/text", json={"text": text})
    assert extract_res.status_code == 200
    data = extract_res.json()
    assert data["validation"]["is_valid"] is False
    assert data["validation"]["needs_human_review"] is True

    # Simulate user correcting the total in the UI and re-validating
    edited = data["invoice"]
    edited["total"] = 220.0
    val_res = client.post("/api/validate", json={"invoice": edited})
    assert val_res.status_code == 200
    assert val_res.json()["validation"]["is_valid"] is True


def test_upload_real_sample_pdf_endpoint() -> None:
    pdf_bytes = (SAMPLES_DIR / "sample_02_nordic_design.pdf").read_bytes()
    res = client.post(
        "/api/extract/file",
        files={"file": ("sample_02_nordic_design.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["invoice"]["vendor_name"] == "Nordic Design Studio GmbH"
    assert body["invoice"]["currency"] == "EUR"
    assert body["validation"]["is_valid"] is True
