// Uploaded document list, dynamic Sample Docs loader, and file upload handler.

function renderDocs() {
  const list = el("docs");
  list.replaceChildren();
  documents.forEach((d, idx) => {
    if (d.isSample) return;
    const wrap = document.createElement("div");
    wrap.className = "docrow-wrap";
    const row = document.createElement("label");
    row.className = "docrow";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = d.selected;
    check.onchange = () => {
      d.selected = check.checked;
      updateCount();
      if (conversations[active].task && !conversations[active].turns.length)
        renderTurns();
    };
    const span = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = d.name;
    const type = document.createElement("small");
    type.textContent = d.name.split(".").pop().toUpperCase() + " · searchable";
    span.append(name, type);
    row.append(check, span);
    const viewBtn = document.createElement("button");
    viewBtn.type = "button";
    viewBtn.className = "doc-view-btn";
    viewBtn.textContent = "View";
    viewBtn.setAttribute("aria-label", "View " + d.name);
    viewBtn.onclick = (event) => {
      event.preventDefault();
      event.stopPropagation();
      openDocViewer(idx);
    };
    wrap.append(row, viewBtn);
    list.append(wrap);
  });
  updateCount();
  if (!el("docviewer").hidden) renderDocViewer();
  if (typeof renderSampleDocs === "function" && el("sampledocs")) renderSampleDocs();
}
let sampleCatalog = [];
let sampleLoading = new Set();

function renderSampleDocs() {
  const list = el("sampledocs");
  const statusEl = el("samplestatus");
  if (!list) return;
  list.replaceChildren();
  if (!sampleCatalog.length) {
    if (statusEl) statusEl.textContent = "No files found in Sample Docs folder.";
    return;
  }
  if (statusEl) statusEl.textContent = "Optional — select to attach to this chat only.";
  sampleCatalog.forEach((item) => {
    const existing = documents.find((d) => d.isSample && d.name === item.name);
    const isLoading = sampleLoading.has(item.name);
    const wrap = document.createElement("div");
    wrap.className = "docrow-wrap";
    const row = document.createElement("label");
    row.className = "docrow";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = Boolean(existing && existing.selected);
    check.disabled = isLoading;
    check.onchange = async () => {
      const targetChat = conversations[active];
      if (!check.checked) {
        const idx = targetChat.documents.findIndex((d) => d.isSample && d.name === item.name);
        if (idx >= 0) targetChat.documents.splice(idx, 1);
        if (conversations[active] === targetChat) {
          renderDocs();
          renderSampleDocs();
          if (targetChat.task && !targetChat.turns.length) renderTurns();
        }
        return;
      }
      sampleLoading.add(item.name);
      renderSampleDocs();
      el("status").textContent = "Loading " + item.name + "…";
      try {
        const r = await fetch("/api/samples/load", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: item.name }),
        });
        const d = await r.json();
        if (!r.ok) throw Error(d.error || "Unable to load sample document.");
        const loaded = d.document;
        const already = targetChat.documents.find((x) => x.isSample && x.name === loaded.name);
        if (already) {
          already.text = loaded.text;
          already.selected = true;
        } else {
          targetChat.documents.push({
            name: loaded.name,
            text: loaded.text,
            selected: true,
            isSample: true,
          });
        }
        if (conversations[active] === targetChat) {
          el("status").textContent = loaded.truncated
            ? "Loaded " + (loaded.pages_loaded || "partial") + " of " + (loaded.total_pages || "?") + " pages (size limit)."
            : "Added " + loaded.name;
          renderDocs();
          if (targetChat.task && !targetChat.turns.length) renderTurns();
        }
      } catch (e) {
        if (conversations[active] === targetChat) el("status").textContent = e.message;
      } finally {
        sampleLoading.delete(item.name);
        renderSampleDocs();
      }
    };
    const span = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = item.name;
    const meta = document.createElement("small");
    meta.textContent =
      (item.ext || "FILE").toUpperCase() +
      " · " +
      formatBytes(item.size_bytes) +
      (isLoading ? " · loading…" : "");
    span.append(name, meta);
    row.append(check, span);
    const viewBtn = document.createElement("button");
    viewBtn.type = "button";
    viewBtn.className = "doc-view-btn";
    viewBtn.textContent = "View";
    viewBtn.disabled = isLoading;
    viewBtn.setAttribute("aria-label", "View " + item.name);
    viewBtn.onclick = async (event) => {
      event.preventDefault();
      event.stopPropagation();
      const targetChat = conversations[active];
      const existingIdx = targetChat.documents.findIndex(
        (d) => d.isSample && d.name === item.name,
      );
      if (existingIdx >= 0) {
        openDocViewer(existingIdx);
        return;
      }
      sampleLoading.add(item.name);
      renderSampleDocs();
      el("status").textContent = "Loading " + item.name + "…";
      try {
        const r = await fetch("/api/samples/load", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: item.name }),
        });
        const d = await r.json();
        if (!r.ok) throw Error(d.error || "Unable to load sample document.");
        const loaded = d.document;
        if (conversations[active] === targetChat) {
          el("status").textContent = loaded.truncated
            ? "Loaded " + (loaded.pages_loaded || "partial") + " of " + (loaded.total_pages || "?") + " pages (size limit)."
            : "";
          openSamplePreview(loaded);
        }
      } catch (e) {
        if (conversations[active] === targetChat) el("status").textContent = e.message;
      } finally {
        sampleLoading.delete(item.name);
        renderSampleDocs();
      }
    };
    wrap.append(row, viewBtn);
    list.append(wrap);
  });
}

async function refreshSampleDocs() {
  try {
    const r = await fetch("/api/samples");
    if (!r.ok) throw Error("Could not list sample documents");
    sampleCatalog = (await r.json()).documents || [];
    renderSampleDocs();
  } catch (e) {
    const statusEl = el("samplestatus");
    if (statusEl) statusEl.textContent = e.message;
  }
}

el("file").addEventListener("change", async (e) => {
  const files = [...e.target.files];
  if (!files.length) return;
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  el("status").textContent = "Extracting " + files.length + " file(s)…";
  try {
    const r = await fetch("/api/extract", { method: "POST", body: form });
    const d = await r.json();
    if (!r.ok) throw Error(d.error);
    documents.push(...d.documents.map((x) => ({ ...x, selected: true })));
    renderDocs();
    if (conversations[active].task && !conversations[active].turns.length)
      renderTurns();
    el("status").textContent = "Documents ready";
  } catch (e) {
    el("status").textContent = e.message;
  }
  e.target.value = "";
});
