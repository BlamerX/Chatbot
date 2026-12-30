// Full-screen document preview modal with live in-document search.

let viewerIndex = 0;
let previewDoc = null;
function activeViewerDoc() {
  return previewDoc || documents[viewerIndex];
}
function renderDocViewerBody() {
  const body = el("docviewerbody");
  const hitsEl = el("docviewerhits");
  const doc = activeViewerDoc();
  if (!doc) {
    body.replaceChildren();
    const empty = document.createElement("div");
    empty.className = "doc-viewer-empty";
    empty.textContent =
      "No documents loaded yet. Use + → Add files or Load examples.";
    body.append(empty);
    hitsEl.textContent = "";
    return;
  }
  const needle = el("docviewersearch").value.trim();
  body.replaceChildren();
  if (!needle) {
    body.textContent = doc.text;
    hitsEl.textContent = "";
    return;
  }
  const lowerText = doc.text.toLowerCase();
  const lowerNeedle = needle.toLowerCase();
  let pos = 0,
    count = 0,
    firstMark = null;
  while (pos < doc.text.length) {
    const idx = lowerText.indexOf(lowerNeedle, pos);
    if (idx < 0) {
      body.append(document.createTextNode(doc.text.slice(pos)));
      break;
    }
    if (idx > pos)
      body.append(document.createTextNode(doc.text.slice(pos, idx)));
    const mark = document.createElement("mark");
    mark.textContent = doc.text.slice(idx, idx + needle.length);
    if (!firstMark) firstMark = mark;
    body.append(mark);
    count++;
    pos = idx + needle.length;
  }
  hitsEl.textContent = count
    ? count + " match" + (count === 1 ? "" : "es")
    : "No matches";
  if (firstMark)
    requestAnimationFrame(() =>
      firstMark.scrollIntoView({ block: "center", behavior: "smooth" }),
    );
}
function renderDocViewer() {
  const list = el("docviewerlist");
  list.replaceChildren();
  if (!documents.length && !previewDoc) {
    viewerIndex = 0;
    el("docviewertitle").textContent = "No documents loaded";
    el("docviewerbadge").textContent = "DOC";
    el("docviewerbadge").className = "file-badge";
    el("docviewermeta").textContent = "";
    el("docviewertoggle").disabled = true;
    el("docviewercopy").disabled = true;
    renderDocViewerBody();
    return;
  }
  if (!previewDoc && (viewerIndex < 0 || viewerIndex >= documents.length)) viewerIndex = 0;
  documents.forEach((doc, idx) => {
    const ext = doc.name.split(".").pop().toLowerCase();
    const item = document.createElement("button");
    item.type = "button";
    item.className = "doc-viewer-item" + (idx === viewerIndex ? " active" : "");
    item.title = doc.name;
    const badge = document.createElement("span");
    badge.className = "file-badge " + ext;
    badge.textContent = ext === "md" ? "MD" : ext.toUpperCase();
    const name = document.createElement("span");
    name.className = "doc-item-name";
    name.textContent = doc.name;
    item.append(badge, name);
    item.onclick = () => {
      viewerIndex = idx;
      renderDocViewer();
    };
    list.append(item);
  });
  const doc = activeViewerDoc();
  const ext = doc.name.split(".").pop().toLowerCase();
  el("docviewerbadge").className = "file-badge " + ext;
  el("docviewerbadge").textContent = ext === "md" ? "MD" : ext.toUpperCase();
  el("docviewertitle").textContent = doc.name;
  const words = (doc.text.trim().match(/\S+/g) || []).length;
  const estTokens = Math.ceil(doc.text.length / 4);
  el("docviewermeta").textContent =
    words.toLocaleString() +
    " words · " +
    doc.text.length.toLocaleString() +
    " chars · ~" +
    estTokens.toLocaleString() +
    " est. tokens";
  el("docviewertoggle").disabled = false;
  el("docviewercopy").disabled = false;
  el("docviewertoggle").setAttribute("aria-pressed", String(doc.selected));
  el("docviewertoggle").textContent = doc.selected
    ? "Included in chat"
    : "Include in chat";
  renderDocViewerBody();
}
function openDocViewer(index = 0, searchTerm = "") {
  previewDoc = null;
  toggleTools(false);
  viewerIndex = documents.length
    ? Math.max(0, Math.min(index, documents.length - 1))
    : 0;
  el("docviewersearch").value = searchTerm;
  el("docviewer").hidden = false;
  renderDocViewer();
  if (searchTerm) el("docviewersearch").focus();
  else el("docviewerclose").focus();
}
function openSamplePreview(loaded) {
  previewDoc = { ...loaded, selected: false, isSample: true };
  toggleTools(false);
  el("docviewersearch").value = "";
  el("docviewer").hidden = false;
  renderDocViewer();
  el("docviewerclose").focus();
}
function closeDocViewer() {
  previewDoc = null;
  el("docviewer").hidden = true;
}
el("docviewerclose").onclick = closeDocViewer;
el("docviewer").addEventListener("click", (event) => {
  if (event.target === el("docviewer")) closeDocViewer();
});
el("docviewersearch").addEventListener("input", renderDocViewerBody);
el("docviewertoggle").onclick = () => {
  if (previewDoc) {
    const existingIdx = documents.findIndex((d) => d.isSample && d.name === previewDoc.name);
    if (existingIdx >= 0) {
      documents[existingIdx].selected = true;
      viewerIndex = existingIdx;
    } else {
      documents.push({ ...previewDoc, selected: true, isSample: true });
      viewerIndex = documents.length - 1;
    }
    previewDoc = null;
    renderDocs();
    if (conversations[active].task && !conversations[active].turns.length)
      renderTurns();
    return;
  }
  const doc = documents[viewerIndex];
  if (!doc) return;
  doc.selected = !doc.selected;
  renderDocs();
  if (conversations[active].task && !conversations[active].turns.length)
    renderTurns();
};
el("docviewercopy").onclick = async () => {
  const doc = activeViewerDoc();
  if (!doc) return;
  try {
    await navigator.clipboard.writeText(doc.text);
    el("docviewercopy").textContent = "Copied!";
    setTimeout(() => {
      if (el("docviewercopy")) el("docviewercopy").textContent = "Copy text";
    }, 1400);
  } catch (e) {
    el("status").textContent = "Clipboard unavailable";
  }
};
