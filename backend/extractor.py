"""Document text extraction (PyMuPDF / Tesseract OCR) and structured invoice parsing."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
from datetime import datetime
from typing import Any

import pymupdf  # PyMuPDF
import httpx
import pytesseract
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from backend.config import Settings
from backend.schemas import (
    ExtractionMetadata,
    ExtractionResponse,
    InvoiceData,
    LineItem,
)
from backend.validator import validate_invoice

EXTRACTION_PROMPT_TEMPLATE = """You are a strict financial document parser.
Extract structured invoice/receipt data from the document text below and return ONLY valid JSON matching this exact schema:
{
  "vendor_name": string | null,
  "invoice_number": string | null,
  "invoice_date": "YYYY-MM-DD" | null,
  "due_date": "YYYY-MM-DD" | null,
  "line_items": [
    {
      "description": string,
      "quantity": number,
      "unit_price": number,
      "amount": number
    }
  ],
  "subtotal": number | null,
  "tax": number | null,
  "total": number | null,
  "currency": string | null,
  "confidence_score": number (0.0 to 1.0),
  "warnings": [string]
}

Rules:
1. Return null for any field not present in the document. Never guess missing numbers.
2. Never alter or recalculate subtotal, tax, total, or line item amounts to hide math discrepancies.
3. Convert valid dates to YYYY-MM-DD; if a date in the document is malformed, preserve it verbatim and add a warning.
4. Use 3-letter ISO currency codes (USD, EUR, GBP, INR, CAD, AUD).
5. Output valid JSON only, with no markdown fences or commentary.

DOCUMENT TEXT:
<<<INVOICE_TEXT>>>
"""


class OcrUnavailableError(RuntimeError):
    """Raised when image OCR is requested but Tesseract OCR is not available."""


class ExtractionProcessingError(RuntimeError):
    """Raised when a document cannot be decoded or read safely."""


def resolve_tesseract_binary(settings: Settings) -> str | None:
    """Locate the Tesseract executable if installed on the host."""
    candidates = [
        settings.tesseract_cmd,
        shutil.which("tesseract") or "",
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def is_ocr_available(settings: Settings) -> bool:
    """Return True if Tesseract OCR binary is accessible."""
    return resolve_tesseract_binary(settings) is not None


def extract_text_from_pdf(content: bytes, settings: Settings) -> tuple[str, bool, list[str]]:
    """Extract text from PDF bytes using PyMuPDF, falling back to OCR if scanned."""
    notes: list[str] = []
    ocr_used = False
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:  # pragma: no cover - defensive guard
        raise ExtractionProcessingError(f"Failed to read PDF file: {exc}") from exc

    try:
        page_texts: list[str] = []
        for page in doc:
            page_texts.append(page.get_text("text"))
        combined = "\n".join(page_texts).strip()

        if len(combined) >= 20:
            notes.append(f"Extracted text from {len(doc)} PDF page(s) using PyMuPDF.")
            return combined, ocr_used, notes

        # Scanned / image-only PDF fallback
        tesseract_bin = resolve_tesseract_binary(settings)
        if not tesseract_bin:
            raise OcrUnavailableError(
                "This PDF contains no selectable text (likely a scanned image PDF), "
                "and Tesseract OCR is not installed or configured. Install Tesseract OCR "
                "or paste the invoice text manually."
            )

        pytesseract.pytesseract.tesseract_cmd = tesseract_bin
        ocr_pages: list[str] = []
        for page in doc:
            pix = page.get_pixmap(dpi=200)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            ocr_pages.append(pytesseract.image_to_string(img))
        ocr_text = "\n".join(ocr_pages).strip()
        ocr_used = True
        notes.append(
            f"PDF contained minimal selectable text; ran Tesseract OCR on {len(doc)} page(s)."
        )
        return ocr_text, ocr_used, notes
    finally:
        doc.close()


def extract_text_from_image(content: bytes, settings: Settings) -> tuple[str, list[str]]:
    """Extract text from PNG/JPEG image bytes using Pillow + pytesseract."""
    tesseract_bin = resolve_tesseract_binary(settings)
    if not tesseract_bin:
        raise OcrUnavailableError(
            "Tesseract OCR is not installed or not found on PATH. "
            "On Windows, install Tesseract OCR (https://github.com/UB-Mannheim/tesseract/wiki) "
            "and set TESSERACT_CMD in .env (e.g. C:\\Program Files\\Tesseract-OCR\\tesseract.exe), "
            "or upload a text-based PDF / paste invoice text manually."
        )

    try:
        with Image.open(io.BytesIO(content)) as raw_img:
            raw_img.verify()
        with Image.open(io.BytesIO(content)) as img:
            grayscale = img.convert("L")
            pytesseract.pytesseract.tesseract_cmd = tesseract_bin
            text = pytesseract.image_to_string(grayscale).strip()
    except UnidentifiedImageError as exc:
        raise ExtractionProcessingError("Uploaded file is not a valid image.") from exc
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailableError(
            "Tesseract OCR binary could not be executed. Verify TESSERACT_CMD in .env."
        ) from exc
    except Exception as exc:
        raise ExtractionProcessingError(f"OCR processing failed: {exc}") from exc

    return text, ["Extracted text from image using Pillow + Tesseract OCR."]


def build_extraction_prompt(raw_text: str) -> str:
    """Populate the documented extraction prompt with invoice text."""
    return EXTRACTION_PROMPT_TEMPLATE.replace("<<<INVOICE_TEXT>>>", raw_text.strip())


def extract_with_ai_provider(raw_text: str, settings: Settings) -> tuple[InvoiceData, list[str]]:
    """Call an optional OpenAI-compatible endpoint using env-configured credentials."""
    prompt = build_extraction_prompt(raw_text)
    headers = {
        "Authorization": f"Bearer {settings.ai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.ai_model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": "Return valid JSON only."},
            {"role": "user", "content": prompt},
        ],
    }

    url = f"{settings.ai_base_url}/chat/completions"
    with httpx.Client(timeout=settings.ai_timeout_seconds) as client:
        response = client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

    content = data["choices"][0]["message"]["content"].strip()
    # Strip optional markdown code fences if a provider includes them
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()

    parsed_dict = json.loads(content)
    invoice = InvoiceData.model_validate(parsed_dict)
    return invoice, [f"Extracted structured fields via AI provider ({settings.ai_model})."]


# ---------------------------------------------------------------------------
# Local deterministic rule/regex fallback parser (no paid API required)
# ---------------------------------------------------------------------------

CURRENCY_SYMBOL_MAP = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "¥": "JPY",
}
CURRENCY_CODE_RE = re.compile(r"\b(USD|EUR|GBP|INR|CAD|AUD|JPY|CHF|SGD)\b", re.IGNORECASE)

MONEY_RE = re.compile(
    r"(?:[-+]?\s*[$€£₹¥]?\s*[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)"
)

SKIP_HEADER_RE = re.compile(
    r"^(?:(?:tax|commercial|service|supply|rental|freelance|gst\s+tax)\s+invoice|"
    r"(?:payment|subscription)\s+receipt|(?:billing|shipping)\s+statement|"
    r"invoice|receipt|bill\s+to|ship\s+to|sold\s+to|currency\b|"
    r"statement|page\s+\d+|date\b|invoice\s*(?:no|num|number|#)|due\s*date|subtotal|total|"
    r"description|qty|quantity|unit\s*price|amount|terms|notes)\b",
    re.IGNORECASE,
)

SUMMARY_LINE_RE = re.compile(
    r"^(?:sub\s*-?\s*total|subtotal|grand\s+total|total\s+due|"
    r"amount\s+due|balance\s+due|invoice\s+total|sales\s+tax|"
    r"(?:tax|vat|gst|hst|total|discount|shipping|freight|handling|paid|balance)"
    r"(?:\s*\([^)]*\))?\s*[:\-])",
    re.IGNORECASE,
)

DATE_TOKEN_PATTERNS = [
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{4}/\d{2}/\d{2})\b"), "%Y/%m/%d"),
    (re.compile(r"\b(\d{2}/\d{2}/\d{4})\b"), "%m/%d/%Y"),
    (re.compile(r"\b(\d{2}-\d{2}-\d{4})\b"), "%d-%m-%Y"),
    (re.compile(r"\b(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\b"), None),
    (re.compile(r"\b([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b"), None),
]


def _clean_money(raw: str) -> float | None:
    cleaned = re.sub(r"[$€£₹¥,\s]", "", raw)
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def _normalize_date_string(raw_fragment: str) -> tuple[str | None, bool]:
    """Attempt to normalize a date token to YYYY-MM-DD.

    Returns:
        (date_str, is_valid_iso)
    """
    text = raw_fragment.strip()
    if not text:
        return None, False

    # First check explicit numeric patterns, including malformed ISO-like tokens (e.g. 2026-13-45)
    malformed_iso = re.search(r"\b(\d{4}-\d{1,2}-\d{1,2})\b", text)
    if malformed_iso:
        candidate = malformed_iso.group(1)
        try:
            dt = datetime.strptime(candidate, "%Y-%m-%d")
            return dt.strftime("%Y-%m-%d"), True
        except ValueError:
            return candidate, False

    slash_ymd = re.search(r"\b(\d{4}/\d{1,2}/\d{1,2})\b", text)
    if slash_ymd:
        candidate = slash_ymd.group(1)
        try:
            dt = datetime.strptime(candidate, "%Y/%m/%d")
            return dt.strftime("%Y-%m-%d"), True
        except ValueError:
            return candidate, False

    slash_dmy_or_mdy = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
    if slash_dmy_or_mdy:
        first, second, year = slash_dmy_or_mdy.groups()
        candidate = f"{first}/{second}/{year}"
        # Prefer DD/MM/YYYY when first > 12, else MM/DD/YYYY then DD/MM/YYYY
        formats = ["%d/%m/%Y", "%m/%d/%Y"] if int(first) > 12 else ["%m/%d/%Y", "%d/%m/%Y"]
        for fmt in formats:
            try:
                dt = datetime.strptime(candidate, fmt)
                return dt.strftime("%Y-%m-%d"), True
            except ValueError:
                continue
        return candidate, False

    dash_dmy = re.search(r"\b(\d{1,2}-\d{1,2}-\d{4})\b", text)
    if dash_dmy:
        candidate = dash_dmy.group(1)
        for fmt in ("%d-%m-%Y", "%m-%d-%Y"):
            try:
                dt = datetime.strptime(candidate, fmt)
                return dt.strftime("%Y-%m-%d"), True
            except ValueError:
                continue
        return candidate, False

    # Textual month formats
    for pat in (
        r"\b(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\b",
        r"\b([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b",
    ):
        match = re.search(pat, text)
        if match:
            candidate = match.group(1).replace(",", "")
            for fmt in ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y"):
                try:
                    dt = datetime.strptime(candidate, fmt)
                    return dt.strftime("%Y-%m-%d"), True
                except ValueError:
                    continue
            return match.group(1), False

    # If the labeled line contains an explicit invalid date token like "TBD" or "32-Jan-2026"
    token = text.split()[0].strip(",;")
    if re.search(r"\d", token) or token.upper() in {"INVALID", "TBD", "N/A"}:
        return token, False
    return None, False


def _extract_vendor_name(lines: list[str]) -> tuple[str | None, float]:
    labeled_re = re.compile(
        r"^(?:vendor(?:\s+name)?|supplier|merchant|company|from|billed\s+by|seller)\s*[:\-]\s*(.+)$",
        re.IGNORECASE,
    )
    for line in lines[:20]:
        m = labeled_re.match(line)
        if m:
            val = m.group(1).strip()
            if val and val.lower() not in {"n/a", "none", "unknown"}:
                return val, 0.92

    # Fallback: first non-boilerplate header line in top 6 lines
    for line in lines[:6]:
        if len(line) < 2 or len(line) > 80:
            continue
        if SKIP_HEADER_RE.match(line) or SUMMARY_LINE_RE.match(line):
            continue
        if "|" in line or ":" in line:
            continue
        if re.match(r"^[\d\W]+$", line):
            continue
        # Avoid picking address/email/phone lines as vendor name
        if "@" in line or re.search(r"\b(?:tel|phone|fax|street|ave|road|zip)\b", line, re.I):
            continue
        return line, 0.72

    return None, 0.0


def _extract_invoice_number(text: str) -> tuple[str | None, float]:
    patterns = [
        r"(?:invoice\s*(?:number|no\.?|#)|inv\s*(?:no\.?|#)|receipt\s*(?:number|no\.?|#)|bill\s*(?:number|no\.?|#))\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9\-_/]{1,35})",
        r"(?:reference\s*(?:no\.?|#)?)\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9\-_/]{1,35})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            candidate = m.group(1).strip().rstrip(".,;")
            if candidate.lower() not in {"date", "due", "total", "none", "n/a"}:
                return candidate, 0.92
    return None, 0.0


def _extract_dates(lines: list[str], full_text: str) -> tuple[str | None, bool, str | None, bool]:
    invoice_date: str | None = None
    inv_valid = False
    due_date: str | None = None
    due_valid = False

    inv_label_re = re.compile(
        r"^(?:invoice\s*date|issue\s*date|bill\s*date|receipt\s*date|date\s*of\s*issue|date)\s*[:\-]\s*(.+)$",
        re.IGNORECASE,
    )
    due_label_re = re.compile(
        r"^(?:due\s*date|payment\s*due(?:\s*date)?|pay\s*by)\s*[:\-]\s*(.+)$",
        re.IGNORECASE,
    )

    for line in lines:
        if due_date is None:
            m_due = due_label_re.match(line)
            if m_due:
                due_date, due_valid = _normalize_date_string(m_due.group(1))
                continue
        if invoice_date is None:
            m_inv = inv_label_re.match(line)
            if m_inv:
                invoice_date, inv_valid = _normalize_date_string(m_inv.group(1))
                continue

    # Inline fallback if labels appeared mid-line (e.g., "Invoice Date: 2026-01-10   Due Date: 2026-02-10")
    if invoice_date is None:
        m = re.search(
            r"(?:invoice\s*date|issue\s*date|date)\s*[:\-]\s*([^\n|]{4,30})",
            full_text,
            re.IGNORECASE,
        )
        if m:
            fragment = re.split(r"\s{2,}|\bdue\s*date\b", m.group(1), flags=re.IGNORECASE)[0]
            invoice_date, inv_valid = _normalize_date_string(fragment)

    if due_date is None:
        m = re.search(
            r"(?:due\s*date|payment\s*due)\s*[:\-]\s*([^\n|]{4,30})",
            full_text,
            re.IGNORECASE,
        )
        if m:
            due_date, due_valid = _normalize_date_string(m.group(1))

    return invoice_date, inv_valid, due_date, due_valid


def _extract_currency(text: str) -> tuple[str | None, float, list[str]]:
    notes: list[str] = []
    # Explicit Currency: XXX label takes precedence
    labeled = re.search(r"\bcurrency\s*[:\-]\s*([A-Za-z]{3})\b", text, re.IGNORECASE)
    if labeled:
        return labeled.group(1).upper(), 0.95, notes

    code_match = CURRENCY_CODE_RE.search(text)
    if code_match:
        return code_match.group(1).upper(), 0.9, notes

    for symbol, code in CURRENCY_SYMBOL_MAP.items():
        if symbol in text:
            notes.append(f"Currency '{code}' inferred from '{symbol}' symbol.")
            return code, 0.78, notes

    return None, 0.0, notes


def _extract_summary_amounts(lines: list[str]) -> tuple[float | None, float | None, float | None]:
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None

    subtotal_re = re.compile(
        r"^(?:sub\s*-?\s*total|subtotal|net\s+amount)\b[^:\d\-]*[:\-]?\s*(.+)$",
        re.IGNORECASE,
    )
    tax_re = re.compile(
        r"^(?:sales\s+tax|tax|vat|gst|hst)\b(?:\s*\([^)]*\))?\s*[:\-]?\s*(.+)$",
        re.IGNORECASE,
    )
    total_re = re.compile(
        r"^(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|invoice\s+total|total(?:\s+amount)?)\b"
        r"(?:\s*\([^)]*\))?\s*[:\-]?\s*(.+)$",
        re.IGNORECASE,
    )

    for line in lines:
        if subtotal is None:
            m_sub = subtotal_re.match(line)
            if m_sub:
                nums = MONEY_RE.findall(m_sub.group(1))
                if nums:
                    subtotal = _clean_money(nums[-1])
                continue

        if tax is None:
            m_tax = tax_re.match(line)
            if m_tax and "tax invoice" not in line.lower() and "tax id" not in line.lower():
                nums = MONEY_RE.findall(m_tax.group(1))
                if nums:
                    tax = _clean_money(nums[-1])
                continue

        m_tot = total_re.match(line)
        if m_tot and "subtotal" not in line.lower():
            nums = MONEY_RE.findall(m_tot.group(1))
            if nums:
                total = _clean_money(nums[-1])

    return subtotal, tax, total


def _extract_line_items(lines: list[str]) -> tuple[list[LineItem], float, list[str]]:
    items: list[LineItem] = []
    notes: list[str] = []
    used_implicit_qty = False

    # Pattern A: Pipe-delimited "Desc | Qty | Unit Price | Amount"
    num_cell = r"[-+]?\s*[$€£₹¥]?\s*[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
    pipe_re = re.compile(
        rf"^(.+?)\s*\|\s*([-+]?\d+(?:\.\d+)?)\s*\|\s*({num_cell})\s*\|\s*({num_cell})$"
    )
    # Pattern B: "2 x Desc @ 25.00 = 50.00" or "2 x Desc @ $25.00 $50.00"
    qty_at_re = re.compile(
        rf"^([-+]?\d+(?:\.\d+)?)\s*[xX×]\s+(.+?)\s*@\s*({num_cell})\s*(?:=|\s)\s*({num_cell})$"
    )
    # Pattern C: "Desc   2   50.00   100.00" or "Desc   2 x 50.00   100.00"
    table_re = re.compile(
        rf"^(.+?)\s{{2,}}([-+]?\d+(?:\.\d+)?)\s*(?:[xX×])?\s+({num_cell})\s+({num_cell})$"
    )
    # Pattern D: Single-space fallback with explicit currency symbols on last two numbers:
    # "Cloud Hosting Plan 3 $40.00 $120.00"
    curr_cell = r"[-+]?\s*[$€£₹¥]\s*[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
    currency_cols_re = re.compile(
        rf"^(.+?)\s+([-+]?\d+(?:\.\d+)?)\s+({curr_cell})\s+({curr_cell})$"
    )
    # Pattern E: Multi-line PDF extraction where PyMuPDF outputs cells on consecutive lines
    # Handled after single-line pass if needed, or via receipt pattern:
    # "Coffee Beans (1kg) ...... $18.50" or "Consulting Fee   $500.00"
    receipt_re = re.compile(
        r"^([A-Za-z][A-Za-z0-9\s\-/()&,.']{2,65}?)(?:\s*\.{2,}\s*|\s{2,})([$€£₹¥]\s*[-+]?[\d,]+(?:\.\d{1,2})?)$"
    )

    header_row_re = re.compile(
        r"^(?:item|description|service|product)\b.*\b(?:qty|quantity|price|rate|amount|total)\b",
        re.IGNORECASE,
    )

    in_table = False
    for line in lines:
        if header_row_re.match(line):
            in_table = True
            continue
        if SUMMARY_LINE_RE.match(line):
            in_table = False
            continue
        if re.match(r"^[-=_*]{3,}$", line):
            continue

        matched = False
        for regex, order in (
            (pipe_re, "desc_qty_unit_amt"),
            (table_re, "desc_qty_unit_amt"),
            (currency_cols_re, "desc_qty_unit_amt"),
            (qty_at_re, "qty_desc_unit_amt"),
        ):
            m = regex.match(line)
            if not m:
                continue
            if order == "desc_qty_unit_amt":
                desc, qty_s, unit_s, amt_s = m.groups()
            else:
                qty_s, desc, unit_s, amt_s = m.groups()

            desc_clean = desc.strip(" -|:\t")
            if SUMMARY_LINE_RE.match(desc_clean) or not desc_clean:
                continue

            qty_val = _clean_money(qty_s)
            unit_val = _clean_money(unit_s)
            amt_val = _clean_money(amt_s)
            if qty_val is not None and unit_val is not None and amt_val is not None:
                items.append(
                    LineItem(
                        description=desc_clean,
                        quantity=qty_val,
                        unit_price=unit_val,
                        amount=amt_val,
                    )
                )
                matched = True
                break

        if matched:
            continue

        # Receipt / two-column item (no explicit qty/unit_price)
        if in_table or "..." in line or re.search(r"\s{3,}[$€£₹¥]", line):
            m_rec = receipt_re.match(line)
            if m_rec:
                desc_clean = m_rec.group(1).strip(" .-|:\t")
                amt_val = _clean_money(m_rec.group(2))
                if (
                    desc_clean
                    and amt_val is not None
                    and not SUMMARY_LINE_RE.match(desc_clean)
                    and not re.search(r"^(?:invoice|date|due|bill|ship|phone|email|tax\s*id)", desc_clean, re.I)
                ):
                    items.append(
                        LineItem(
                            description=desc_clean,
                            quantity=1.0,
                            unit_price=amt_val,
                            amount=amt_val,
                        )
                    )
                    used_implicit_qty = True

    # Fallback: handle PyMuPDF block layout where table cells are stacked vertically
    # e.g. Description \n Qty \n Unit Price \n Amount
    if not items:
        items.extend(_extract_stacked_pdf_table_items(lines))

    if not items:
        return [], 0.0, ["No line items could be parsed from the document."]
    if used_implicit_qty:
        notes.append("Some receipt items lacked explicit quantity/unit price; assumed quantity=1.")
        return items, 0.72, notes
    return items, 0.88, notes


def _extract_stacked_pdf_table_items(lines: list[str]) -> list[LineItem]:
    """Handle PDF tables where PyMuPDF emits one cell per line."""
    items: list[LineItem] = []
    # Find start after header block containing "Amount" or "Total"
    start_idx = 0
    for idx, line in enumerate(lines):
        if line.strip().lower() in {"amount", "line total", "total"} and idx < 25:
            start_idx = idx + 1
            break

    i = start_idx
    while i + 3 < len(lines):
        desc = lines[i].strip()
        if SUMMARY_LINE_RE.match(desc):
            break
        q_raw, u_raw, a_raw = lines[i + 1].strip(), lines[i + 2].strip(), lines[i + 3].strip()
        if (
            re.match(r"^[-+]?\d+(?:\.\d+)?$", q_raw)
            and re.match(r"^[$€£₹¥]?\s*[-+]?[\d,]+(?:\.\d{1,2})?$", u_raw)
            and re.match(r"^[$€£₹¥]?\s*[-+]?[\d,]+(?:\.\d{1,2})?$", a_raw)
            and not SUMMARY_LINE_RE.match(desc)
            and re.search(r"[A-Za-z]", desc)
        ):
            q_val = _clean_money(q_raw)
            u_val = _clean_money(u_raw)
            a_val = _clean_money(a_raw)
            if q_val is not None and u_val is not None and a_val is not None:
                items.append(
                    LineItem(
                        description=desc,
                        quantity=q_val,
                        unit_price=u_val,
                        amount=a_val,
                    )
                )
                i += 4
                continue
        i += 1
    return items


def parse_invoice_text_locally(
    raw_text: str,
) -> tuple[InvoiceData, list[str], dict[str, tuple[str, float, str]]]:
    """Deterministic regex/heuristic parser used when no external AI key is active."""
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    notes: list[str] = [
        "Parsed in local deterministic fallback mode (no paid AI API required). "
        "Fallback rules handle standard layouts well, though irregular documents may need manual review."
    ]
    warnings: list[str] = []
    overrides: dict[str, tuple[str, float, str]] = {}

    vendor_name, vendor_conf = _extract_vendor_name(lines)
    if vendor_name:
        overrides["vendor_name"] = (
            "high" if vendor_conf >= 0.85 else "medium",
            vendor_conf,
            "Matched labeled vendor field." if vendor_conf >= 0.85 else "Inferred from document header.",
        )

    invoice_number, inv_num_conf = _extract_invoice_number(raw_text)
    if invoice_number:
        overrides["invoice_number"] = ("high", inv_num_conf, "Matched invoice/receipt identifier.")

    invoice_date, inv_date_valid, due_date, due_date_valid = _extract_dates(lines, raw_text)
    if invoice_date:
        if inv_date_valid:
            overrides["invoice_date"] = ("high", 0.92, "Parsed and normalized to YYYY-MM-DD.")
        else:
            overrides["invoice_date"] = ("low", 0.35, "Date token extracted but format is invalid.")

    if due_date:
        if due_date_valid:
            overrides["due_date"] = ("high", 0.9, "Parsed and normalized to YYYY-MM-DD.")
        else:
            overrides["due_date"] = ("low", 0.35, "Due date token extracted but format is invalid.")

    currency, curr_conf, curr_notes = _extract_currency(raw_text)
    notes.extend(curr_notes)
    if currency:
        overrides["currency"] = (
            "high" if curr_conf >= 0.85 else "medium",
            curr_conf,
            curr_notes[0] if curr_notes else "Matched explicit ISO currency code.",
        )

    line_items, items_conf, item_notes = _extract_line_items(lines)
    notes.extend(item_notes)
    if line_items:
        overrides["line_items"] = (
            "high" if items_conf >= 0.85 else "medium",
            items_conf,
            item_notes[0] if item_notes else "Parsed structured line-item rows.",
        )

    subtotal, tax, total = _extract_summary_amounts(lines)

    # Compute honest confidence score from extracted completeness
    core_scores = [
        vendor_conf,
        inv_num_conf,
        0.92 if (invoice_date and inv_date_valid) else (0.35 if invoice_date else 0.0),
        curr_conf,
        items_conf,
        0.92 if subtotal is not None else 0.0,
        0.92 if total is not None else 0.0,
    ]
    overall_confidence = round(sum(core_scores) / len(core_scores), 2)

    invoice = InvoiceData(
        vendor_name=vendor_name,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        due_date=due_date,
        line_items=line_items,
        subtotal=subtotal,
        tax=tax,
        total=total,
        currency=currency,
        confidence_score=overall_confidence,
        warnings=warnings,
    )
    return invoice, notes, overrides


def run_extraction_pipeline(
    *,
    raw_text: str,
    source_type: str,
    filename: str | None,
    ocr_used: bool,
    settings: Settings,
    initial_notes: list[str] | None = None,
) -> ExtractionResponse:
    """Execute steps 4-7 of the extraction pipeline: prompt -> parse -> validate -> respond."""
    notes = list(initial_notes or [])
    prompt_used = build_extraction_prompt(raw_text)
    overrides: dict[str, tuple[str, float, str]] = {}
    extraction_mode = "local_fallback"

    if settings.is_ai_configured:
        try:
            parsed_invoice, ai_notes = extract_with_ai_provider(raw_text, settings)
            notes.extend(ai_notes)
            extraction_mode = "ai_provider"
        except (httpx.HTTPError, json.JSONDecodeError, ValidationError, KeyError, ValueError) as exc:
            notes.append(
                f"External AI provider failed ({exc}); fell back to local deterministic parser."
            )
            parsed_invoice, fallback_notes, overrides = parse_invoice_text_locally(raw_text)
            notes.extend(fallback_notes)
    else:
        parsed_invoice, fallback_notes, overrides = parse_invoice_text_locally(raw_text)
        notes.extend(fallback_notes)

    validated_invoice, validation_report = validate_invoice(
        parsed_invoice,
        rounding_tolerance=settings.rounding_tolerance,
        field_confidence_overrides=overrides,
    )

    preview = raw_text[:4000]
    metadata = ExtractionMetadata(
        source_type=source_type,  # type: ignore[arg-type]
        extraction_mode=extraction_mode,  # type: ignore[arg-type]
        ocr_used=ocr_used,
        ocr_available=is_ocr_available(settings),
        filename=filename,
        raw_text_preview=preview,
        prompt_used=prompt_used,
        notes=notes,
    )
    return ExtractionResponse(
        invoice=validated_invoice,
        validation=validation_report,
        metadata=metadata,
    )


def extract_from_uploaded_file(
    *,
    content: bytes,
    mime_type: str,
    safe_filename: str,
    settings: Settings,
) -> ExtractionResponse:
    """Extract text from a validated PDF or image file and run the pipeline."""
    if mime_type == "application/pdf":
        raw_text, ocr_used, notes = extract_text_from_pdf(content, settings)
        source_type = "pdf"
    elif mime_type in {"image/png", "image/jpeg"}:
        raw_text, notes = extract_text_from_image(content, settings)
        ocr_used = True
        source_type = "image"
    else:
        raise ExtractionProcessingError(f"Unsupported MIME type: {mime_type}")

    if not raw_text.strip():
        raise ExtractionProcessingError(
            "No readable text was found in the uploaded document."
        )

    return run_extraction_pipeline(
        raw_text=raw_text,
        source_type=source_type,
        filename=safe_filename,
        ocr_used=ocr_used,
        settings=settings,
        initial_notes=notes,
    )
