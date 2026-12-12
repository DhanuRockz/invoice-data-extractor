(() => {
  const state = {
    selectedFile: null,
    previewObjectUrl: null,
    samples: [],
    currentResponse: null,
  };

  const els = {
    runtimePill: document.getElementById("runtime-mode-pill"),
    ocrPill: document.getElementById("ocr-status-pill"),
    maxSizeLabel: document.getElementById("max-size-label"),
    dropZone: document.getElementById("drop-zone"),
    fileInput: document.getElementById("file-input"),
    selectedFileName: document.getElementById("selected-file-name"),
    extractFileBtn: document.getElementById("extract-file-btn"),
    sampleSelect: document.getElementById("sample-select"),
    sampleMeta: document.getElementById("sample-meta"),
    extractSampleBtn: document.getElementById("extract-sample-btn"),
    manualText: document.getElementById("manual-text"),
    fillDemoTextBtn: document.getElementById("fill-demo-text-btn"),
    extractTextBtn: document.getElementById("extract-text-btn"),
    loadingBar: document.getElementById("loading-bar"),
    loadingText: document.getElementById("loading-text"),
    errorBanner: document.getElementById("error-banner"),
    previewSubtitle: document.getElementById("preview-subtitle"),
    tabVisual: document.getElementById("tab-visual"),
    tabRawText: document.getElementById("tab-raw-text"),
    visualPreview: document.getElementById("visual-preview-container"),
    rawTextPreview: document.getElementById("raw-text-preview"),
    revalidateBtn: document.getElementById("revalidate-btn"),
    exportCsvBtn: document.getElementById("export-csv-btn"),
    validationBanner: document.getElementById("validation-banner"),
    validationBadge: document.getElementById("validation-status-badge"),
    confidenceBar: document.getElementById("confidence-bar"),
    confidenceValue: document.getElementById("confidence-value"),
    warningsList: document.getElementById("warnings-list"),
    lineItemsBody: document.getElementById("line-items-body"),
    addLineItemBtn: document.getElementById("add-line-item-btn"),
    checksList: document.getElementById("checks-list"),
    jsonOutput: document.getElementById("json-output"),
  };

  const fieldInputs = {
    vendor_name: document.getElementById("f-vendor_name"),
    invoice_number: document.getElementById("f-invoice_number"),
    invoice_date: document.getElementById("f-invoice_date"),
    due_date: document.getElementById("f-due_date"),
    currency: document.getElementById("f-currency"),
    subtotal: document.getElementById("f-subtotal"),
    tax: document.getElementById("f-tax"),
    total: document.getElementById("f-total"),
  };

  function showLoading(message) {
    els.errorBanner.classList.add("hidden");
    els.loadingText.textContent = message;
    els.loadingBar.classList.remove("hidden");
  }

  function hideLoading() {
    els.loadingBar.classList.add("hidden");
  }

  function showError(message) {
    els.errorBanner.textContent = message;
    els.errorBanner.classList.remove("hidden");
  }

  function clearError() {
    els.errorBanner.classList.add("hidden");
    els.errorBanner.textContent = "";
  }

  function revokePreviewUrl() {
    if (state.previewObjectUrl) {
      URL.revokeObjectURL(state.previewObjectUrl);
      state.previewObjectUrl = null;
    }
  }

  function switchPreviewTab(mode) {
    const showVisual = mode === "visual";
    els.tabVisual.classList.toggle("active", showVisual);
    els.tabRawText.classList.toggle("active", !showVisual);
    els.visualPreview.classList.toggle("hidden", !showVisual);
    els.rawTextPreview.classList.toggle("hidden", showVisual);
  }

  function renderPreviewFromFile(file) {
    revokePreviewUrl();
    const url = URL.createObjectURL(file);
    state.previewObjectUrl = url;
    els.visualPreview.innerHTML = "";
    els.previewSubtitle.textContent = `Uploaded file: ${file.name}`;

    if (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")) {
      const iframe = document.createElement("iframe");
      iframe.src = url;
      iframe.title = "Uploaded PDF Preview";
      els.visualPreview.appendChild(iframe);
    } else {
      const img = document.createElement("img");
      img.src = url;
      img.alt = "Uploaded Invoice Image Preview";
      els.visualPreview.appendChild(img);
    }
    switchPreviewTab("visual");
  }

  function renderPreviewFromSample(sample) {
    revokePreviewUrl();
    els.visualPreview.innerHTML = "";
    els.previewSubtitle.textContent = `Sample PDF: ${sample.filename}`;
    const iframe = document.createElement("iframe");
    iframe.src = `/api/samples/${encodeURIComponent(sample.sample_id)}/file`;
    iframe.title = `Preview of ${sample.title}`;
    els.visualPreview.appendChild(iframe);
    switchPreviewTab("visual");
  }

  function renderPreviewFromText(text) {
    revokePreviewUrl();
    els.visualPreview.innerHTML = "";
    els.previewSubtitle.textContent = "Manual pasted invoice text";
    const pre = document.createElement("pre");
    pre.className = "raw-text-box";
    pre.style.width = "100%";
    pre.style.minHeight = "540px";
    pre.style.background = "#ffffff";
    pre.style.color = "#0f172a";
    pre.style.border = "none";
    pre.textContent = text;
    els.visualPreview.appendChild(pre);
    switchPreviewTab("visual");
  }

  function renderLineItems(items) {
    els.lineItemsBody.innerHTML = "";
    if (!items || items.length === 0) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.className = "empty-cell";
      cell.textContent = "No line items found. Use '+ Add Line Item' to add one.";
      row.appendChild(cell);
      els.lineItemsBody.appendChild(row);
      return;
    }

    items.forEach((item) => addLineItemRow(item));
  }

  function addLineItemRow(item = { description: "", quantity: 1, unit_price: 0, amount: 0 }) {
    const emptyCell = els.lineItemsBody.querySelector(".empty-cell");
    if (emptyCell) {
      els.lineItemsBody.innerHTML = "";
    }

    const tr = document.createElement("tr");

    const tdDesc = document.createElement("td");
    const inDesc = document.createElement("input");
    inDesc.type = "text";
    inDesc.className = "li-desc";
    inDesc.value = item.description ?? "";
    tdDesc.appendChild(inDesc);

    const tdQty = document.createElement("td");
    const inQty = document.createElement("input");
    inQty.type = "number";
    inQty.step = "0.01";
    inQty.className = "li-qty";
    inQty.value = item.quantity ?? 1;
    tdQty.appendChild(inQty);

    const tdUnit = document.createElement("td");
    const inUnit = document.createElement("input");
    inUnit.type = "number";
    inUnit.step = "0.01";
    inUnit.className = "li-unit";
    inUnit.value = item.unit_price ?? 0;
    tdUnit.appendChild(inUnit);

    const tdAmt = document.createElement("td");
    const inAmt = document.createElement("input");
    inAmt.type = "number";
    inAmt.step = "0.01";
    inAmt.className = "li-amt";
    inAmt.value = item.amount ?? 0;
    tdAmt.appendChild(inAmt);

    const tdRemove = document.createElement("td");
    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "remove-row-btn";
    rmBtn.textContent = "x";
    rmBtn.title = "Remove line item";
    rmBtn.addEventListener("click", () => {
      tr.remove();
      if (els.lineItemsBody.children.length === 0) {
        renderLineItems([]);
      }
      updateJsonPreview();
    });
    tdRemove.appendChild(rmBtn);

    [inDesc, inQty, inUnit, inAmt].forEach((input) => {
      input.addEventListener("input", updateJsonPreview);
    });

    tr.append(tdDesc, tdQty, tdUnit, tdAmt, tdRemove);
    els.lineItemsBody.appendChild(tr);
  }

  function collectInvoiceFromForm() {
    const parseNum = (val) => {
      if (val === "" || val === null || val === undefined) return null;
      const num = Number(val);
      return Number.isFinite(num) ? num : null;
    };

    const lineItems = [];
    els.lineItemsBody.querySelectorAll("tr").forEach((tr) => {
      const descEl = tr.querySelector(".li-desc");
      if (!descEl) return;
      const desc = descEl.value.trim();
      if (!desc) return;
      lineItems.push({
        description: desc,
        quantity: Number(tr.querySelector(".li-qty").value || 0),
        unit_price: Number(tr.querySelector(".li-unit").value || 0),
        amount: Number(tr.querySelector(".li-amt").value || 0),
      });
    });

    const baseConf = state.currentResponse?.invoice?.confidence_score ?? 0.85;
    const baseWarnings = state.currentResponse?.invoice?.warnings ?? [];

    return {
      vendor_name: fieldInputs.vendor_name.value.trim() || null,
      invoice_number: fieldInputs.invoice_number.value.trim() || null,
      invoice_date: fieldInputs.invoice_date.value.trim() || null,
      due_date: fieldInputs.due_date.value.trim() || null,
      line_items: lineItems,
      subtotal: parseNum(fieldInputs.subtotal.value),
      tax: parseNum(fieldInputs.tax.value),
      total: parseNum(fieldInputs.total.value),
      currency: fieldInputs.currency.value.trim().toUpperCase() || null,
      confidence_score: baseConf,
      warnings: baseWarnings,
    };
  }

  function updateJsonPreview() {
    const invoice = collectInvoiceFromForm();
    els.jsonOutput.textContent = JSON.stringify(invoice, null, 2);
  }

  function renderValidation(invoice, validation) {
    els.validationBanner.classList.remove("hidden", "state-valid", "state-review", "state-invalid");
    els.validationBadge.classList.remove("badge-valid", "badge-review", "badge-invalid");

    if (validation.status_label === "VALID") {
      els.validationBanner.classList.add("state-valid");
      els.validationBadge.classList.add("badge-valid");
      els.validationBadge.textContent = "VALID";
    } else if (validation.status_label === "NEEDS_REVIEW") {
      els.validationBanner.classList.add("state-review");
      els.validationBadge.classList.add("badge-review");
      els.validationBadge.textContent = "NEEDS HUMAN REVIEW";
    } else {
      els.validationBanner.classList.add("state-invalid");
      els.validationBadge.classList.add("badge-invalid");
      els.validationBadge.textContent = "INVALID / ERRORS";
    }

    const pct = Math.round((invoice.confidence_score || 0) * 100);
    els.confidenceBar.style.width = `${pct}%`;
    els.confidenceBar.style.background =
      pct >= 80 ? "#047857" : pct >= 60 ? "#d97706" : "#b91c1c";
    els.confidenceValue.textContent = `${pct}%`;

    els.warningsList.innerHTML = "";
    if (validation.warnings.length === 0) {
      const li = document.createElement("li");
      li.textContent = "No mismatches or validation warnings detected.";
      els.warningsList.appendChild(li);
    } else {
      validation.warnings.forEach((msg) => {
        const li = document.createElement("li");
        li.textContent = msg;
        els.warningsList.appendChild(li);
      });
    }

    // Per-field confidence badges
    document.querySelectorAll("[data-conf-for]").forEach((badge) => {
      const fieldName = badge.getAttribute("data-conf-for");
      const fc = (validation.field_confidence || []).find((f) => f.field === fieldName);
      badge.className = "field-conf";
      if (!fc) {
        badge.textContent = "";
        return;
      }
      badge.classList.add(`conf-${fc.status}`);
      badge.textContent = `${fc.status.toUpperCase()} (${Math.round(fc.score * 100)}%)`;
      badge.title = fc.note;
    });

    // Rule checks breakdown
    els.checksList.innerHTML = "";
    (validation.checks || []).forEach((chk) => {
      const li = document.createElement("li");
      const icon = chk.passed ? "[PASS]" : chk.severity === "error" ? "[FAIL]" : "[WARN]";
      li.textContent = `${icon} ${chk.name}: ${chk.message}`;
      els.checksList.appendChild(li);
    });
  }

  function applyExtractionResponse(data) {
    state.currentResponse = data;
    const { invoice, validation, metadata } = data;

    fieldInputs.vendor_name.value = invoice.vendor_name ?? "";
    fieldInputs.invoice_number.value = invoice.invoice_number ?? "";
    fieldInputs.invoice_date.value = invoice.invoice_date ?? "";
    fieldInputs.due_date.value = invoice.due_date ?? "";
    fieldInputs.currency.value = invoice.currency ?? "";
    fieldInputs.subtotal.value = invoice.subtotal ?? "";
    fieldInputs.tax.value = invoice.tax ?? "";
    fieldInputs.total.value = invoice.total ?? "";

    renderLineItems(invoice.line_items);
    renderValidation(invoice, validation);

    els.rawTextPreview.textContent = metadata?.raw_text_preview || "(No raw text captured)";
    els.jsonOutput.textContent = JSON.stringify(invoice, null, 2);

    els.revalidateBtn.disabled = false;
    els.exportCsvBtn.disabled = false;
  }

  async function loadHealth() {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) return;
      const health = await res.json();
      els.maxSizeLabel.textContent = health.max_upload_size_mb;

      els.runtimePill.textContent =
        health.extraction_mode === "ai_provider"
          ? "Mode: AI Provider"
          : "Mode: Local Fallback Parser";
      els.runtimePill.className =
        health.extraction_mode === "ai_provider" ? "pill pill-ok" : "pill pill-warn";

      els.ocrPill.textContent = health.ocr_available
        ? "OCR: Tesseract Ready"
        : "OCR: Unavailable (PDF & Text Ready)";
      els.ocrPill.className = health.ocr_available ? "pill pill-ok" : "pill pill-warn";
    } catch {
      els.runtimePill.textContent = "API Disconnected";
    }
  }

  async function loadSamples() {
    try {
      const res = await fetch("/api/samples");
      if (!res.ok) throw new Error("Could not load samples");
      const samples = await res.json();
      state.samples = samples;

      els.sampleSelect.innerHTML = "";
      samples.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.sample_id;
        opt.textContent = `${s.sample_id.toUpperCase()} — ${s.title} [${s.category}]`;
        els.sampleSelect.appendChild(opt);
      });

      if (samples.length > 0) {
        els.extractSampleBtn.disabled = false;
        els.sampleMeta.textContent = samples[0].description;
      }
    } catch {
      els.sampleSelect.innerHTML = "<option value=''>Failed to load samples</option>";
    }
  }

  els.sampleSelect.addEventListener("change", () => {
    const selected = state.samples.find((s) => s.sample_id === els.sampleSelect.value);
    els.sampleMeta.textContent = selected ? selected.description : "";
  });

  function setSelectedFile(file) {
    clearError();
    state.selectedFile = file;
    els.selectedFileName.textContent = `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    els.selectedFileName.classList.remove("hidden");
    els.extractFileBtn.disabled = false;
    renderPreviewFromFile(file);
  }

  els.dropZone.addEventListener("click", () => els.fileInput.click());
  els.dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      els.fileInput.click();
    }
  });
  els.fileInput.addEventListener("change", () => {
    if (els.fileInput.files && els.fileInput.files[0]) {
      setSelectedFile(els.fileInput.files[0]);
    }
  });
  els.dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.dropZone.classList.add("drag-over");
  });
  els.dropZone.addEventListener("dragleave", () => {
    els.dropZone.classList.remove("drag-over");
  });
  els.dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    els.dropZone.classList.remove("drag-over");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setSelectedFile(e.dataTransfer.files[0]);
    }
  });

  els.extractFileBtn.addEventListener("click", async () => {
    if (!state.selectedFile) return;
    clearError();
    showLoading(`Extracting data from ${state.selectedFile.name}...`);
    try {
      const formData = new FormData();
      formData.append("file", state.selectedFile);
      const res = await fetch("/api/extract/file", {
        method: "POST",
        body: formData,
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "File extraction failed.");
      }
      renderPreviewFromFile(state.selectedFile);
      applyExtractionResponse(body);
    } catch (err) {
      showError(err.message || "Failed to extract uploaded file.");
    } finally {
      hideLoading();
    }
  });

  els.extractSampleBtn.addEventListener("click", async () => {
    const sampleId = els.sampleSelect.value;
    const sample = state.samples.find((s) => s.sample_id === sampleId);
    if (!sample) return;
    clearError();
    showLoading(`Running extraction on ${sample.filename}...`);
    try {
      renderPreviewFromSample(sample);
      const res = await fetch(`/api/samples/${encodeURIComponent(sampleId)}/extract`, {
        method: "POST",
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Sample extraction failed.");
      }
      applyExtractionResponse(body);
    } catch (err) {
      showError(err.message || "Failed to extract sample invoice.");
    } finally {
      hideLoading();
    }
  });

  els.fillDemoTextBtn.addEventListener("click", () => {
    els.manualText.value = [
      "Vendor: Horizon Electronics Supply",
      "Invoice Number: HES-2026-402",
      "Invoice Date: 2026-05-12",
      "Due Date: 2026-06-11",
      "Currency: USD",
      "",
      "Description | Qty | Unit Price | Amount",
      "Raspberry Pi 5 Kit | 3 | $85.00 | $255.00",
      "OLED Display Module | 5 | $14.00 | $70.00",
      "",
      "Subtotal: $325.00",
      "Tax (10%): $32.50",
      "Total: $357.50",
    ].join("\n");
  });

  els.extractTextBtn.addEventListener("click", async () => {
    const text = els.manualText.value.trim();
    if (text.length < 5) {
      showError("Please paste at least 5 characters of invoice text before extracting.");
      return;
    }
    clearError();
    showLoading("Extracting structured fields from pasted text...");
    try {
      renderPreviewFromText(text);
      const res = await fetch("/api/extract/text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Text extraction failed.");
      }
      applyExtractionResponse(body);
    } catch (err) {
      showError(err.message || "Failed to extract text.");
    } finally {
      hideLoading();
    }
  });

  els.revalidateBtn.addEventListener("click", async () => {
    clearError();
    showLoading("Re-validating edited invoice fields...");
    try {
      const invoice = collectInvoiceFromForm();
      const res = await fetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ invoice }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Validation failed.");
      }
      if (state.currentResponse) {
        state.currentResponse.invoice = body.invoice;
        state.currentResponse.validation = body.validation;
      }
      renderValidation(body.invoice, body.validation);
      els.jsonOutput.textContent = JSON.stringify(body.invoice, null, 2);
    } catch (err) {
      showError(err.message || "Re-validation failed.");
    } finally {
      hideLoading();
    }
  });

  els.exportCsvBtn.addEventListener("click", async () => {
    clearError();
    try {
      const invoice = collectInvoiceFromForm();
      const res = await fetch("/api/export/csv", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ invoice, include_validation_summary: true }),
      });
      if (!res.ok) {
        const body = await res.json();
        throw new Error(body.detail || "CSV export failed.");
      }
      const csvText = await res.text();
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const safeId = (invoice.invoice_number || "invoice").replace(/[^a-zA-Z0-9_-]/g, "_");
      a.href = url;
      a.download = `invoice_${safeId}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      showError(err.message || "Failed to export CSV.");
    }
  });

  els.addLineItemBtn.addEventListener("click", () => {
    addLineItemRow({ description: "New Item", quantity: 1, unit_price: 0, amount: 0 });
    updateJsonPreview();
  });

  Object.values(fieldInputs).forEach((input) => {
    input.addEventListener("input", updateJsonPreview);
  });

  els.tabVisual.addEventListener("click", () => switchPreviewTab("visual"));
  els.tabRawText.addEventListener("click", () => switchPreviewTab("raw"));

  loadHealth();
  loadSamples();
})();
