# Engineering Decisions & Code Walkthrough

This document explains the architectural choices behind the **Invoice and Receipt Data Extraction & Validation System** in clear, beginner-friendly terms so you can explain and defend every part of the design during your practical examination.

---

## 1. Why Python Was Selected

Python is the industry standard for document processing pipelines because:
- **Rich Document & OCR Ecosystem**: Libraries such as **PyMuPDF** (`pymupdf`) for PDF text extraction, **Pillow** (`PIL`) for image handling, and **pytesseract** for OCR integrate cleanly in pure Python.
- **Built-in Standard Library Utilities**: Python includes `re` (regular expressions), `datetime` (calendar date validation), `json`, and `csv` out of the box—minimizing third-party bloat.
- **Readability & Maintainability**: Clean modular Python code makes it easy to separate security checks, extraction, validation, and CSV export into small, testable functions.

---

## 2. Why FastAPI Was Selected

FastAPI was chosen over Flask or Django for the API layer because:
- **Native Pydantic Integration**: FastAPI automatically validates incoming JSON requests and serializes outgoing responses against our Pydantic models, returning clear HTTP `422` errors when payloads are malformed.
- **Clean File Upload Handling**: `UploadFile` and `python-multipart` allow straightforward byte-level inspection of uploaded PDFs and images before processing.
- **Automatic Interactive Documentation**: FastAPI generates live Swagger UI docs at `/docs`, making API testing and practical-exam demonstrations effortless.
- **Lightweight Static Serving**: FastAPI serves both the JSON API (`/api/*`) and the HTML/CSS/JS frontend (`/`) from a single server process.

---

## 3. Why Pydantic Is Used

Pydantic (`backend/schemas.py`) acts as the **strict data contract** between the messy real world of text documents and the clean structured world of APIs and CSV exports:
- **Guaranteed Fixed Schema**: `InvoiceData` guarantees that every output contains the exact 11 fields (`vendor_name`, `invoice_number`, `invoice_date`, `due_date`, `line_items`, `subtotal`, `tax`, `total`, `currency`, `confidence_score`, `warnings`).
- **Type & Numeric Safety**: Validators reject `NaN` or `Infinity`, strip stray whitespace, normalize currency codes to uppercase, and clamp `confidence_score` between `0.0` and `1.0`.
- **Clean Separation from Business Rules**: Notice that `InvoiceData` checks *structural* validity (is `subtotal` a finite number?), while `validator.py` checks *accounting* validity (does `subtotal + tax == total`?). This intentional split allows invalid or mismatched invoices to still be loaded, displayed side-by-side in red/amber warning banners, and reviewed by a human instead of crashing with a raw exception.

---

## 4. Why Rule-Based Validation Is Necessary Even When AI Extraction Is Used

Large Language Models (LLMs) and OCR engines are **probabilistic**—they predict likely text or JSON, which means they can:
- Misread a digit (`8` as `3`, or `1,000` as `100`),
- Hallucinate a missing subtotal, or
- Faithfully extract numbers from a vendor invoice that *actually contains a billing mistake*!

Deterministic rule-based validation (`backend/validator.py`) is **100% predictable and auditable**:
- Arithmetic rules (`sum(line_items) == subtotal` and `subtotal + tax == total` within `ROUNDING_TOLERANCE`) never hallucinate.
- Date parsing (`datetime.strptime(..., "%Y-%m-%d")`) catches impossible dates like `2026-13-45`.
- Accounting rules catch negative quantities or missing mandatory fields immediately.

In financial software, AI/heuristics are used for **reading**, while deterministic code is used for **verifying**.

---

## 5. How the Application Handles Uncertain Extraction

1. **Dual-Mode Extraction**: The app works completely offline with zero paid API keys (`local_fallback` mode) and optionally supports an external AI provider (`ai_provider` mode) via environment variables. If the AI provider fails or is disabled, it transparently logs the fallback note in `metadata.notes`.
2. **Overall & Per-Field Confidence Indicators**:
   - The parser computes an overall `confidence_score` (`0.0` to `1.0`) based on how many mandatory fields were cleanly matched.
   - `validator.py` assigns per-field confidence statuses (`high`, `medium`, `low`, `missing`). For example, a vendor name inferred from a top header line (without a `"Vendor:"` label) gets `medium` confidence, and a receipt line item without an explicit quantity gets `medium` confidence with a note that `quantity = 1` was assumed.
3. **Human Review Flagging**: Whenever `confidence_score < 0.70`, a mandatory field is missing, or any math/date rule fails, `needs_human_review` is set to `True` so the dashboard highlights the fields needing attention.

---

## 6. How the Application Prevents Incorrect Totals from Being Silently Accepted

- **Zero Silent Corrections**: `validator.py` receives an `InvoiceData` object and **never overwrites** `subtotal`, `tax`, `total`, or `line_items`.
- **Explicit Discrepancy Reporting**: If `line_sum` is `350.00` and `subtotal` is `400.00`, the system displays:
  `"Subtotal mismatch: sum of line items (350.00) does not match stated subtotal (400.00); difference = -50.00. Flagged for human review."`
- **Human-in-the-Loop Editing**: The user can inspect the original PDF/image on the left side of the dashboard, edit the fields on the right, click **Re-validate** (`POST /api/validate`), confirm the status turns `VALID`, and then export to CSV. Even if a user exports without fixing a mismatch, the exported CSV includes `validation_status`, `needs_human_review`, and `warnings` columns so downstream systems know the record had errors.

---

## 7. Beginner-Friendly Guide to Important Files and Functions

| File | Key Functions / Classes | What It Does (In Plain English) |
| :--- | :--- | :--- |
| `backend/config.py` | `Settings`, `get_settings()` | Reads settings like max file size, rounding tolerance, and optional AI keys from `.env` or environment variables. |
| `backend/schemas.py` | `LineItem`, `InvoiceData`, `ValidationReport` | Defines the exact JSON shape for an invoice and its validation report using Pydantic. |
| `backend/security.py` | `sanitize_filename()`, `detect_mime_from_bytes()`, `validate_upload()` | Checks that uploaded files are genuinely PDF, PNG, or JPG (by reading file header bytes, not just the filename), enforces size limits, and strips unsafe path characters. |
| `backend/extractor.py` | `extract_text_from_pdf()`, `extract_text_from_image()`, `parse_invoice_text_locally()`, `run_extraction_pipeline()` | Reads text from PDFs (PyMuPDF) or images (Tesseract OCR), builds the structured extraction prompt, runs AI or local regex parsing, and hands the result to the validator. |
| `backend/validator.py` | `validate_invoice()` | Runs all accounting and date checks (line sums, tax, totals, negative numbers, missing fields, confidence flags) without altering original numbers. |
| `backend/exporter.py` | `export_invoice_to_csv()`, `_safe_csv_cell()` | Turns the invoice and its line items into a downloadable CSV file using Python's `csv` module while neutralizing spreadsheet formula attacks (`=`, `+`, `@`). |
| `backend/samples_loader.py` | `list_samples()`, `resolve_sample_file()` | Safely lists and loads the 15 built-in sample PDFs and `ground_truth.json`. |
| `backend/main.py` | `extract_invoice_file()`, `extract_invoice_text()`, `revalidate_invoice()`, `export_csv()` | Connects all backend modules into clean FastAPI HTTP endpoints and serves the frontend dashboard. |
| `frontend/app.js` | `applyExtractionResponse()`, `collectInvoiceFromForm()`, `renderValidation()` | Updates the side-by-side UI, renders confidence badges and warnings, reads user edits from form inputs, and triggers re-validation or CSV download. |
| `evaluation/evaluate.py` | `run_evaluation()` | Runs all 15 sample PDFs through the real extraction pipeline, compares outputs against `samples/ground_truth.json`, and writes `evaluation/results.json`. |

---

## 8. Improvements for a Production Version

If deploying this system for high-volume enterprise accounting, the next production upgrades would be:
1. **Install & Scale OCR + Layout Models**: Run Tesseract or PaddleOCR inside worker containers with deskewing, binarization, and DPI normalization for low-quality mobile phone photos.
2. **Vision-Language / Multimodal Extraction**: Enable an optional vision-capable LLM or LayoutLM model for complex multi-page tables, merged cells, and non-English invoices.
3. **Database & Audit Trail**: Store uploaded hashes, original extractions, user edits, and reviewer timestamps in PostgreSQL for financial audit compliance.
4. **Authentication & Rate Limiting**: Add user login (OAuth2/JWT), per-tenant storage isolation, and API rate limiting before exposing the service publicly.
5. **Async Background Queue**: Offload large multi-page PDF OCR jobs to Celery/RQ workers so web requests remain fast.
