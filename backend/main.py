"""FastAPI entry point for the Invoice and Receipt Data Extraction & Validation System."""

from __future__ import annotations

from fastapi import FastAPI, File, HTTPException, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config import FRONTEND_DIR, get_settings
from backend.exporter import export_invoice_to_csv
from backend.extractor import (
    EXTRACTION_PROMPT_TEMPLATE,
    ExtractionProcessingError,
    OcrUnavailableError,
    extract_from_uploaded_file,
    is_ocr_available,
    run_extraction_pipeline,
)
from backend.samples_loader import list_samples, resolve_sample_file
from backend.schemas import (
    ExportCsvRequest,
    ExtractionResponse,
    ManualTextRequest,
    SampleInfo,
    ValidateInvoiceRequest,
    ValidateInvoiceResponse,
)
from backend.security import validate_upload
from backend.validator import validate_invoice

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Modular API for extracting, validating, editing, and exporting structured "
        "invoice and receipt data from PDFs, images, and pasted text."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check() -> dict[str, object]:
    """Return runtime capability status without exposing any secret values."""
    current = get_settings()
    return {
        "status": "ok",
        "app_name": current.app_name,
        "extraction_mode": "ai_provider" if current.is_ai_configured else "local_fallback",
        "ocr_available": is_ocr_available(current),
        "max_upload_size_mb": current.max_upload_size_mb,
        "rounding_tolerance": current.rounding_tolerance,
        "allowed_extensions": list(current.allowed_extensions),
    }


@app.get("/api/prompt")
def get_extraction_prompt() -> dict[str, str]:
    """Expose the documented extraction prompt template for transparency."""
    return {"prompt_template": EXTRACTION_PROMPT_TEMPLATE}


@app.post("/api/extract/file", response_model=ExtractionResponse)
async def extract_invoice_file(file: UploadFile = File(...)) -> ExtractionResponse:
    """Validate and extract structured invoice data from an uploaded PDF, PNG, or JPG."""
    current = get_settings()
    content = await file.read()

    safe_name, verified_mime = validate_upload(
        filename=file.filename,
        declared_content_type=file.content_type,
        content=content,
        settings=current,
    )

    try:
        return extract_from_uploaded_file(
            content=content,
            mime_type=verified_mime,
            safe_filename=safe_name,
            settings=current,
        )
    except OcrUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ExtractionProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@app.post("/api/extract/text", response_model=ExtractionResponse)
def extract_invoice_text(payload: ManualTextRequest) -> ExtractionResponse:
    """Extract and validate structured invoice data from pasted text."""
    current = get_settings()
    cleaned_text = payload.text.strip()
    if not cleaned_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invoice text cannot be empty.",
        )

    return run_extraction_pipeline(
        raw_text=cleaned_text,
        source_type="text",
        filename=None,
        ocr_used=False,
        settings=current,
        initial_notes=["Processed manually pasted invoice text."],
    )


@app.post("/api/validate", response_model=ValidateInvoiceResponse)
def revalidate_invoice(payload: ValidateInvoiceRequest) -> ValidateInvoiceResponse:
    """Re-run rule-based validation after the user edits fields in the UI."""
    current = get_settings()
    # Clear old auto-generated warnings before re-evaluating edited values
    fresh_invoice = payload.invoice.model_copy(update={"warnings": []})
    validated_invoice, report = validate_invoice(
        fresh_invoice,
        rounding_tolerance=current.rounding_tolerance,
    )
    return ValidateInvoiceResponse(invoice=validated_invoice, validation=report)


@app.post("/api/export/csv")
def export_csv(payload: ExportCsvRequest) -> Response:
    """Validate and export extracted or user-edited invoice data to CSV."""
    current = get_settings()
    fresh_invoice = payload.invoice.model_copy(update={"warnings": []})
    validated_invoice, report = validate_invoice(
        fresh_invoice,
        rounding_tolerance=current.rounding_tolerance,
    )
    csv_text = export_invoice_to_csv(
        validated_invoice,
        validation=report,
        include_validation_summary=payload.include_validation_summary,
    )
    safe_id = (validated_invoice.invoice_number or "invoice").replace("/", "_").replace(" ", "_")
    filename = f"invoice_{safe_id}.csv"
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/samples", response_model=list[SampleInfo])
def get_samples() -> list[SampleInfo]:
    """List the 15 built-in sample invoices with categories and ground truth metadata."""
    return list_samples()


@app.get("/api/samples/{sample_id}/file")
def get_sample_file(sample_id: str) -> FileResponse:
    """Serve a built-in sample PDF/file so the frontend can preview it side-by-side."""
    _, file_path = resolve_sample_file(sample_id)
    media_type = "application/pdf" if file_path.suffix.lower() == ".pdf" else "text/plain"
    return FileResponse(path=file_path, media_type=media_type, filename=file_path.name)


@app.post("/api/samples/{sample_id}/extract", response_model=ExtractionResponse)
def extract_sample(sample_id: str) -> ExtractionResponse:
    """Run the extraction and validation pipeline on one of the 15 built-in samples."""
    current = get_settings()
    record, file_path = resolve_sample_file(sample_id)
    content = file_path.read_bytes()

    if file_path.suffix.lower() == ".pdf":
        result = extract_from_uploaded_file(
            content=content,
            mime_type="application/pdf",
            safe_filename=file_path.name,
            settings=current,
        )
    else:
        raw_text = content.decode("utf-8")
        result = run_extraction_pipeline(
            raw_text=raw_text,
            source_type="sample",
            filename=file_path.name,
            ocr_used=False,
            settings=current,
            initial_notes=[f"Loaded sample '{record['title']}'."],
        )

    result.metadata.source_type = "sample"
    return result


@app.exception_handler(Exception)
async def unhandled_exception_handler(_, exc: Exception) -> JSONResponse:
    """Prevent internal tracebacks from leaking to API clients."""
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An unexpected internal error occurred while processing the request."},
    )


# Serve frontend assets cleanly from /
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")
