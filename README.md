# Invoice and Receipt Data Extraction & Validation System

A full-stack, security-hardened web application built with **Python**, **FastAPI**, **Pydantic**, **PyMuPDF**, **Tesseract OCR (`pytesseract`)**, and **HTML/CSS/JavaScript** to extract structured invoice data, audit financial totals with deterministic accounting rules, allow side-by-side human review and editing, and export clean CSV files.

---

## 1. Problem Statement and Objectives

Manual invoice and receipt entry is slow, error-prone, and vulnerable to undetected arithmetic or formatting mistakes. Even when optical character recognition (OCR) or AI models extract text, trusting extracted figures blindly creates financial risk if line-item amounts do not add up to the subtotal or if taxes are miscalculated.

**Objectives:**
- Accept PDFs, PNG/JPG images, or manually pasted invoice text through a clean web dashboard.
- Extract structured fields strictly conforming to a fixed 11-field JSON schema validated by Pydantic.
- Run without requiring any paid external AI API key (via a deterministic local fallback parser), while optionally supporting an OpenAI-compatible AI endpoint via environment variables.
- Detect arithmetic mismatches, invalid dates, missing mandatory fields, negative values, and low-confidence extractions—**never silently altering original values to hide discrepancies**.
- Display the original invoice beside editable extracted fields so a human reviewer can verify, correct, re-validate, and export results to CSV.

---

## 2. Application Architecture and Workflow

```mermaid
flowchart LR
    A["User Input (PDF / PNG / JPG / Text / Sample)"] --> B["Security Validator (Extension, Size, Magic Bytes)"]
    B --> C{"Document Type"}
    C -- "Text PDF" --> D["PyMuPDF Text Extraction"]
    C -- "Image / Scanned PDF" --> E["Pillow + Tesseract OCR (Graceful Fallback Error if Missing)"]
    C -- "Manual Text" --> F["Text Normalizer"]
    D --> G["Extraction Prompt + Parser (Optional AI or Local Fallback)"]
    E --> G
    F --> G
    G --> H["Pydantic Fixed JSON Schema (InvoiceData)"]
    H --> I["Rule-Based Validator (Sums, Tax, Dates, Negatives, Confidence)"]
    I --> J["Side-by-Side Web Dashboard (Preview + Edit + Re-validate)"]
    J --> K["Standard CSV Export (Formula-Safe)"]
```

### Project Structure

```text
invoice_data_extractor/
├── backend/
│   ├── __init__.py
│   ├── config.py           # Environment-based settings (no hardcoded secrets)
│   ├── exporter.py         # Standard csv module exporter with formula-injection protection
│   ├── extractor.py        # PyMuPDF, Tesseract OCR, prompt builder, optional AI + local fallback
│   ├── main.py             # FastAPI app, API endpoints, and static frontend serving
│   ├── samples_loader.py   # Safe loader for the 15-sample dataset and ground_truth.json
│   ├── schemas.py          # Fixed 11-field Pydantic InvoiceData model and API contracts
│   ├── security.py         # Filename sanitization, size limit, extension & magic-byte checks
│   └── validator.py        # Deterministic accounting, date, quantity, and confidence checks
├── frontend/
│   ├── index.html          # Responsive side-by-side dashboard
│   ├── styles.css          # Modern light/slate dashboard styling
│   └── app.js              # Interactive upload, sample loader, live editing, CSV download
├── samples/
│   ├── generate_samples.py # Script used to generate the 15 varied PDF invoices
│   ├── ground_truth.json   # Expected field values and validation expectations
│   └── sample_01..15.pdf   # 15 varied PDF invoices (taxed, tax-free, missing, mismatched, etc.)
├── evaluation/
│   ├── evaluate.py         # Field-level accuracy evaluation script across all 15 samples
│   └── results.json        # Actual measured evaluation output
├── tests/
│   ├── test_export.py
│   ├── test_extraction.py
│   ├── test_security_and_api.py
│   └── test_validation.py
├── .env.example
├── .gitignore
├── Dockerfile
├── render.yaml
├── requirements.txt
├── ENGINEERING_DECISIONS.md
└── README.md
```

---

## 3. Technology Stack and Rationale

| Component | Technology | Why It Was Chosen |
| :--- | :--- | :--- |
| **Language** | Python 3.12+ / 3.14 | Rich ecosystem for PDF parsing, OCR, regex/text normalization, data validation, and rapid prototyping. |
| **Backend API** | FastAPI + Uvicorn | Automatic request/response validation, clean async file uploads, built-in OpenAPI docs (`/docs`), and high performance. |
| **Data Validation** | Pydantic v2 | Enforces strict types, finite numbers, normalized strings, and a guaranteed structured JSON schema. |
| **PDF Extraction** | PyMuPDF (`pymupdf`) | Fast, self-contained C-backed PDF text and page-pixmap extraction with zero external system dependencies. |
| **Image OCR** | Tesseract + `pytesseract` + Pillow | Open-source local OCR engine; paired with graceful error handling if the Tesseract binary is not installed. |
| **Frontend** | Vanilla HTML, CSS, JavaScript | Zero build-step complexity, instant load times, native PDF/image preview, and straightforward demonstration. |
| **Data Export** | Python `csv` module | Standard-library reliability for RFC-4180 CSV generation with spreadsheet formula-injection neutralization. |
| **Testing** | `pytest` + FastAPI `TestClient` | Clean unit and integration testing across extraction, validation, security, and export modules. |

---

## 4. How Document Extraction Works

1. **Input & Security Gate**: Accepts an uploaded PDF/PNG/JPG (`POST /api/extract/file`), pasted text (`POST /api/extract/text`), or built-in sample (`POST /api/samples/{id}/extract`).
2. **PDF Text Extraction**: `extract_text_from_pdf()` reads PDFs in memory using `pymupdf.open(stream=..., filetype="pdf")`. If a PDF has fewer than 20 characters of selectable text (indicating a scanned image PDF), it automatically attempts page rendering + Tesseract OCR.
3. **Image OCR**: `extract_text_from_image()` verifies the image using Pillow, converts it to grayscale, and invokes `pytesseract.image_to_string()`. If the Tesseract binary is missing on the host, it raises `OcrUnavailableError`, returning an HTTP `422` response with clear Windows installation instructions instead of crashing.
4. **Prompt & Structured Parsing**: `build_extraction_prompt()` formats the extracted text into a strict JSON-schema prompt (`EXTRACTION_PROMPT_TEMPLATE`).
   - If `AI_PROVIDER_ENABLED=true` and a valid `AI_API_KEY` is configured via environment variables, the app queries the OpenAI-compatible Chat Completions endpoint and falls back locally if the network/API fails.
   - Otherwise (default), the application runs in **local deterministic fallback mode** (`parse_invoice_text_locally`), using structured regular expressions and layout heuristics for labeled headers, multiple date formats, currencies, table rows (`|`, spacing, `Qty x Item @ Price = Amount`, dotted receipt lines), and summary totals.

---

## 5. Pydantic Schema and Validation

The fixed output contract in `backend/schemas.py` (`InvoiceData`) enforces these exact 11 fields:

- `vendor_name`: `str | None`
- `invoice_number`: `str | None`
- `invoice_date`: `str | None` (`YYYY-MM-DD`)
- `due_date`: `str | None` (`YYYY-MM-DD`)
- `line_items`: `list[LineItem]` (`description`, `quantity`, `unit_price`, `amount`)
- `subtotal`: `float | None`
- `tax`: `float | None`
- `total`: `float | None`
- `currency`: `str | None` (3-letter ISO code)
- `confidence_score`: `float` (`0.0` to `1.0`)
- `warnings`: `list[str]`

Pydantic enforces structural integrity (finite numbers, non-empty item descriptions, normalized whitespace/currency codes, bounded `confidence_score`), while `backend/validator.py` evaluates business rules **without mutating original extracted numbers**.

---

## 6. How Total Mismatch Detection Works

`backend/validator.py` performs deterministic arithmetic checks using a configurable `ROUNDING_TOLERANCE` (default `0.02`):

1. **Line-Item Multiplication**: Checks `abs((quantity * unit_price) - amount) <= tolerance` for each line item.
2. **Line-Item Sum vs. Subtotal**: Sums all `item.amount` values and checks `abs(line_sum - subtotal) <= tolerance`.
3. **Subtotal + Tax vs. Total**: Treats `None` tax as `0.0` and checks `abs((subtotal + tax) - total) <= tolerance`.
4. **Date & Quantity Checks**: Verifies `YYYY-MM-DD` calendar validity, checks `due_date >= invoice_date`, flags missing mandatory fields (`vendor_name`, `invoice_number`, `invoice_date`, `line_items`, `subtotal`, `total`, `currency`), and flags zero/negative quantities or negative monetary amounts.

Whenever any total fails to match, the validator records a descriptive discrepancy message (showing both calculated and stated amounts plus the exact difference) and sets `needs_human_review = True` and `status_label = "NEEDS_REVIEW"`. **Original values are never silently rewritten.**

---

## 7. How Confidence Flags Work

- Each extraction assigns an overall `confidence_score` (`0.0`–`1.0`) based on how many core fields were cleanly matched and whether formats (such as dates or explicit quantities) required inference.
- `validator.py` generates per-field confidence badges (`high`, `medium`, `low`, `missing`) displayed next to every editable input in the UI:
  - **HIGH** (`>= 85%`): Explicitly labeled or unambiguously parsed and passed validation.
  - **MEDIUM** (`60%–84%`): Inferred from header position, currency symbol, or implicit receipt quantity `= 1`.
  - **LOW** (`< 60%`): Extracted value failed format or arithmetic validation (e.g., invalid date or mismatched total).
  - **MISSING**: Field was absent in the document.
- If overall `confidence_score < 0.70`, a low-confidence warning is added and the invoice is flagged for human review.

---

## 8. How to Run the Application on Windows (PowerShell)

### Step 1: Navigate to the project folder and create a virtual environment
```powershell
cd C:\Users\dhanu\.gemini\antigravity\scratch\invoice_data_extractor
python -m venv .venv
```

### Step 2: Install Python dependencies
*(Using `python -m pip` ensures compatibility even if standalone `pip.exe` is restricted by Windows Application Control policies.)*
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Step 3: (Optional) Install Tesseract OCR for PNG/JPG image invoices
PDF extraction and pasted text work out of the box without Tesseract. To enable OCR on PNG/JPG images:
1. Install Tesseract OCR for Windows (UB Mannheim build) to `C:\Program Files\Tesseract-OCR\tesseract.exe`.
2. Copy `.env.example` to `.env` and set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` (or add the folder to your system `PATH`).

### Step 4: Start the server
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

### Step 5: Open in Google Chrome
Navigate to: **http://127.0.0.1:8000**

*(Interactive Swagger API documentation is also available at `http://127.0.0.1:8000/docs`.)*

---

## 9. How to Run Tests and Evaluation

Run the full automated test suite:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Run the 15-sample evaluation script and regenerate `evaluation/results.json`:
```powershell
.\.venv\Scripts\python.exe .\evaluation\evaluate.py
```

---

## 10. Accuracy Results and Limitations

Actual results recorded in [`evaluation/results.json`](evaluation/results.json) running in `local_fallback` mode (no paid AI API key) across the 15 sample PDFs:

- **Overall Field-Level Accuracy:** `105 / 105 = 100.0%`
- **Vendor Name Accuracy:** `100.0%` (`15/15`)
- **Invoice Number Accuracy:** `100.0%` (`15/15`)
- **Invoice Date Accuracy:** `100.0%` (`15/15`)
- **Line-Item Accuracy:** `100.0%` (`15/15`)
- **Subtotal Accuracy:** `100.0%` (`15/15`)
- **Tax Accuracy:** `100.0%` (`15/15`)
- **Total Accuracy:** `100.0%` (`15/15`)
- **Validation Flag Accuracy (`VALID` vs `INVALID/NEEDS_REVIEW`):** `100.0%` (`15/15`)

### Honest Limitations
1. **Local Fallback vs. AI Accuracy**: The 100.0% score reflects our 15 generated PDF samples whose layouts align with the deterministic parser's supported patterns (`|`, spaced tables, `Qty x Item @ Price`, dotted receipt lines). Real-world third-party invoices with arbitrary multi-column tables or multi-line wrapped descriptions will have lower accuracy in local fallback mode compared to an LLM.
2. **OCR Not Benchmarked Live on This Host**: Tesseract OCR was not installed in the test environment; therefore, image OCR accuracy on photographed or skewed paper receipts is not measured in `results.json`. The OCR error-handling path and mocked OCR extraction path are verified in `tests/test_extraction.py`.
3. **Single-Line Item Rows**: The deterministic parser assumes each line item fits on one logical text line (or standard stacked 4-cell blocks) rather than multi-paragraph wrapped descriptions.

---

## 11. Security Measures

- **Extension & MIME Validation**: Only `.pdf`, `.png`, `.jpg`, `.jpeg` are accepted, verified against both declared `Content-Type` and file magic bytes (`%PDF-`, PNG header, JPEG SOI bytes).
- **Upload Size Cap**: Enforces `MAX_UPLOAD_SIZE_MB` (default `10 MB`) and rejects empty uploads (`400` / `413`).
- **Path Traversal Prevention & No Execution**: Uploaded filenames are sanitized via `Path(name).name` + allowlist regex; uploaded files are processed strictly in memory and never executed or saved under user-supplied paths.
- **CSV Formula-Injection Defense**: String cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` are prefixed with `'` during CSV export while preserving numeric values cleanly.
- **Secret Hygiene**: Optional API keys live strictly in `.env` (gitignored), `.env.example` contains placeholders only, and error handlers hide internal tracebacks from clients.

---

## 12. Deployment Instructions

### Option A: Docker
```powershell
docker build -t invoice-data-extractor .
docker run -p 8000:8000 --env-file .env.example invoice-data-extractor
```
*(The `Dockerfile` installs `tesseract-ocr` inside the container and runs Uvicorn as a non-root user.)*

### Option B: Render
Push the repository to GitHub and connect it to Render as a **Blueprint** or **Web Service** using the included [`render.yaml`](render.yaml). Set `AI_API_KEY` in the Render dashboard only if you choose to enable `AI_PROVIDER_ENABLED=true`.
