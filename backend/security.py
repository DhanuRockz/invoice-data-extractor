"""Security utilities for upload validation, filename sanitization, and size limits."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import HTTPException, status

from backend.config import Settings

# Magic byte signatures for permitted file types
PDF_MAGIC = b"%PDF-"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC_PREFIX = b"\xff\xd8\xff"

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(raw_filename: str | None) -> str:
    """Strip directories and unsafe characters from an uploaded filename."""
    if not raw_filename:
        return f"upload_{uuid.uuid4().hex[:8]}"

    # Extract basename only to prevent path traversal (e.g., ../../etc/passwd)
    base_name = Path(raw_filename).name
    cleaned = SAFE_FILENAME_RE.sub("_", base_name).strip("._")
    if not cleaned:
        return f"upload_{uuid.uuid4().hex[:8]}"

    # Limit length while preserving extension
    path_obj = Path(cleaned)
    ext = path_obj.suffix.lower()
    stem = path_obj.stem[:64] or "invoice"
    return f"{stem}{ext}"


def detect_mime_from_bytes(content: bytes) -> str | None:
    """Inspect magic bytes to identify PDF, PNG, or JPEG without executing content."""
    if content.startswith(PDF_MAGIC):
        return "application/pdf"
    if content.startswith(PNG_MAGIC):
        return "image/png"
    if content.startswith(JPEG_MAGIC_PREFIX):
        return "image/jpeg"
    return None


def validate_upload(
    *,
    filename: str | None,
    declared_content_type: str | None,
    content: bytes,
    settings: Settings,
) -> tuple[str, str]:
    """Validate uploaded file extension, size, declared MIME type, and magic bytes.

    Returns:
        Tuple of (sanitized_filename, verified_mime_type).
    Raises:
        HTTPException: When validation fails.
    """
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in settings.allowed_extensions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported file extension '{ext or 'none'}'. "
                f"Allowed extensions: {', '.join(settings.allowed_extensions)}."
            ),
        )

    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    if len(content) > settings.max_upload_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE
            if hasattr(status, "HTTP_413_CONTENT_TOO_LARGE")
            else 413,
            detail=(
                f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB."
            ),
        )

    # Normalize declared content type (e.g., image/jpg -> image/jpeg)
    normalized_declared = (declared_content_type or "").split(";")[0].strip().lower()
    if normalized_declared == "image/jpg":
        normalized_declared = "image/jpeg"

    if normalized_declared and normalized_declared not in settings.allowed_mime_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported MIME type '{normalized_declared}'. "
                f"Allowed types: {', '.join(settings.allowed_mime_types)}."
            ),
        )

    detected_mime = detect_mime_from_bytes(content)
    if detected_mime is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content does not match a valid PDF, PNG, or JPEG signature.",
        )

    expected_mime_for_ext = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }[ext]

    if detected_mime != expected_mime_for_ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"File extension '{ext}' does not match detected file signature "
                f"('{detected_mime}'). Upload rejected for safety."
            ),
        )

    if normalized_declared and normalized_declared != detected_mime:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Declared MIME type '{normalized_declared}' does not match "
                f"actual file signature '{detected_mime}'."
            ),
        )

    return safe_name, detected_mime
