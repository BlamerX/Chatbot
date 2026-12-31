// Query insights metrics, live model-status tiles, and resizable sidebar.

function showResult(d) {
  const turns = conversations[active].turns;
  const input = turns.reduce(
    (sum, turn) => sum + (turn.data.usage?.input_tokens || 0),
    0,
  );
  const output = turns.reduce(
    (sum, turn) => sum + (turn.data.usage?.output_tokens || 0),
    0,
  );
  el("totalinput").textContent = input.toLocaleString();
  el("totaloutput").textContent = output.toLocaleString();
  const timeline = el("sessiontimeline");
  timeline.replaceChildren();
  const maxTokens = Math.max(
    1,
    ...turns.map(
      (turn) =>
        (turn.data.usage?.input_tokens || 0) +
        (turn.data.usage?.output_tokens || 0),
    ),
  );
  turns.slice(-40).forEach((turn) => {
    const usage = turn.data.usage || {};
    const stack = document.createElement("div");
    stack.className = "turn-stack";
    stack.title =
      (usage.input_tokens || 0) +
      " input / " +
      (usage.output_tokens || 0) +
      " output estimated tokens";
    for (const [kind, count] of [
      ["input", usage.input_tokens || 0],
      ["output", usage.output_tokens || 0],
    ]) {
      const bar = document.createElement("i");
      bar.className = kind + "-segment";
      bar.style.height =
        (count ? Math.max(2, (count / maxTokens) * 16) : 0) + "px";
      stack.append(bar);
    }
    timeline.append(stack);
  });
  const total = turns.reduce((sum, turn) => sum + turn.data.latency_ms, 0);
  el("querycount").textContent = turns.length;
  el("queryring").style.setProperty(
    "--ring-angle",
    turns.length ? Math.min(360, turns.length * 36) + "deg" : "0deg",
  );
  const chart = el("spark");
  chart.replaceChildren();
  const recent = turns.slice(-20);
  const maximum = Math.max(1, ...recent.map((turn) => turn.data.latency_ms));
  recent.forEach((turn) => {
    const bar = document.createElement("i");
    bar.style.height =
      Math.max(8, (turn.data.latency_ms / maximum) * 100) + "%";
    bar.title = formatDuration(turn.data.latency_ms);
    chart.append(bar);
  });
  el("sparklabel").textContent = recent.length
    ? recent.length + " recent queries · maximum " + formatDuration(maximum)
    : "Ask a question to see your activity.";
  el("avgtime").textContent = turns.length
    ? formatDuration(total / turns.length)
    : "—";
  el("feedbackcount").textContent = turns.filter(
    (turn) => turn.feedback,
  ).length;
  el("bm25stat").textContent = d ? formatDuration(d.latency_ms) : "—";
  el("bm25bar").style.width = d
    ? Math.min(
        100,
        Math.max(5, (d.latency_ms / Math.max(1, d.latency_ms)) * 100),
      ) + "%"
    : "0";
  el("latency").textContent = d ? formatDuration(d.latency_ms) : "—";
  el("count").textContent = d ? d.results.length : "—";
  el("score").textContent = d ? (d.results[0]?.score.toFixed(2) ?? "—") : "—";
  const hasRerank = Boolean(d?.reranker_used && !["none", "rrf_passthrough"].includes(d.reranker_used));
  const hasDense = Array.isArray(d?.hybrid_stages) && d.hybrid_stages.some((s) => s.startsWith("sqlite_dense:") && !s.includes("skipped") && !s.includes("fallback"));
  el("scorelabel").textContent = d?.task
    ? "Extractive ranking score"
    : hasRerank
    ? "Rerank score"
    : hasDense
    ? "Hybrid RRF score"
    : "Best BM25 score";
  el("methodlabel").textContent = d?.task
    ? "Extractive · measured"
    : hasRerank
    ? `Hybrid · ${d.reranker_used}`
    : hasDense
    ? "Hybrid RRF (BM25 + dense)"
    : "BM25 · measured";
  if (d) {
    el("dashboard").classList.remove("dash-updated");
    requestAnimationFrame(() => el("dashboard").classList.add("dash-updated"));
    if (d.model_used?.model) {
      const box = el("modelstatus");
      const firstTile = box?.querySelector(".model-tile");
      const nameEl = firstTile?.querySelector(".model-tile-name");
      if (nameEl) {
        nameEl.textContent = d.model_used.model;
        firstTile.title = `Text gen: ${d.model_used.model} (last used by ${d.model_used.role || "text_gen"} via ${d.model_used.provider || "llm"})`;
      }
    }
    if (typeof refreshModelStatus === "function") refreshModelStatus();
  }
}
async function refreshModelStatus() {
  const box = el("modelstatus");
  if (!box) return;
  try {
    const r = await fetch("/api/models");
    if (!r.ok) return;
    const models = (await r.json()).models || {};
    const result = conversations[active]?.turns?.at(-1)?.data;
    const used = new Set();
    if (result?.model_used?.model) used.add("text_gen");
    if (result?.results?.some(item => /^https?:\/\//i.test(item.url || ""))) used.add("web_search");
    if (result?.task === "blog" && /!\[[^\]]*\]\(images\/[a-f0-9]{20}\.jpg\)/i.test(result.answer || "")) used.add("image_gen");
    if (result?.task === "slides" && result.slide_meta?.slides?.some(slide => slide.visual?.kind === "flux_image" && /\.jpg$/i.test(slide.visual.asset_filename || ""))) used.add("image_gen");
    if (result?.hybrid_stages?.some(stage => stage.startsWith("sqlite_dense:") && !/skipped|fallback/.test(stage))) { used.add("embeddings"); used.add("vector_store"); }
    if (result?.reranker_used && !["none", "rrf_passthrough"].includes(result.reranker_used)) used.add("reranking");
    const order = [
      ["text_gen", "Text gen"],
      ["image_gen", "Image gen"],
      ["embeddings", "Embeddings"],
      ["vector_store", "Vector DB"],
      ["reranking", "Rerank"],
      ["web_search", "Web search"],
      ["stt", "Speech STT"],
      ["tts", "Speech TTS"],
    ];
    box.replaceChildren();
    order.forEach(([key, label]) => {
      const m = models[key];
      if (!m) return;
      const tile = document.createElement("div");
      const health = m.health || (m.configured ? "configured" : "unconfigured");
      const healthCls =
        health === "ok"
          ? "is-healthy"
          : health === "degraded"
          ? "is-degraded"
          : health === "error"
          ? "is-error"
          : health === "configured"
          ? "is-configured"
          : "is-pending";
      tile.className = "model-tile " + healthCls;
      if (used.has(key)) tile.classList.add("is-used");
      const statusText = m.status_label || (m.configured ? "Configured" : "Planned");
      const healthText = m.health_detail ? `\nHealth [${health}]: ${m.health_detail}` : "";
      const chainText = Array.isArray(m.fallback_chain) && m.fallback_chain.length
        ? "\nFallback: " + m.fallback_chain.map((c) => `${c.provider}/${c.model}${c.cooldown_sec ? ` (cooldown ${c.cooldown_sec}s)` : ""}`).join(" → ")
        : "";
      tile.title = `${label}: ${m.name || "—"} (${statusText})${used.has(key) ? " · Used in this conversation" : ""}${healthText}${m.notes ? "\n" + m.notes : ""}${chainText}`;

      const top = document.createElement("div");
      top.className = "model-tile-top";
      const lEl = document.createElement("span");
      lEl.className = "model-tile-label";
      lEl.textContent = label;
      const dot = document.createElement("span");
      dot.className = "model-tile-dot";
      dot.setAttribute("aria-label", `${health}: ${statusText}`);
      top.append(lEl, dot);
      const nEl = document.createElement("div");
      nEl.className = "model-tile-name";
      nEl.textContent = m.name || "—";

      tile.append(top, nEl);
      box.append(tile);
    });
  } catch (e) {
    box.replaceChildren();
  }
}

async function loadExamples() {
  renderDocs();
  await Promise.all([refreshSampleDocs(), refreshPastBlogs(), refreshModelStatus()]);
}

(function initSidebarResizer() {
  const handle = el("sidebar-resizer");
  if (!handle) return;
  const saved = Number(localStorage.getItem("querylab_sidebar_width"));
  if (Number.isFinite(saved) && saved >= 220 && saved <= 560) {
    document.documentElement.style.setProperty("--right-width", saved + "px");
  }
  let dragging = false;
  handle.addEventListener("pointerdown", (e) => {
    dragging = true;
    handle.classList.add("dragging");
    handle.setPointerCapture(e.pointerId);
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
  });
  handle.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const width = Math.max(220, Math.min(560, Math.round(e.clientX)));
    document.documentElement.style.setProperty("--right-width", width + "px");
    localStorage.setItem("querylab_sidebar_width", String(width));
  });
  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("dragging");
    document.body.style.userSelect = "";
    document.body.style.cursor = "";
  };
  handle.addEventListener("pointerup", endDrag);
  handle.addEventListener("pointercancel", endDrag);
  handle.addEventListener("dblclick", () => {
    document.documentElement.style.setProperty("--right-width", "300px");
    localStorage.setItem("querylab_sidebar_width", "300");
  });
})();
el("insighttoggle").onclick = () => {
  const body = el("insightbody");
  body.hidden = !body.hidden;
  el("insighttoggle").textContent = body.hidden ? "⌄" : "⌃";
  el("insighttoggle").setAttribute("aria-expanded", String(!body.hidden));
};
el("activitytoggle").onclick = () => {
  const body = el("activitybody");
  body.hidden = !body.hidden;
  el("activitytoggle").textContent = body.hidden ? "⌄" : "⌃";
  el("activitytoggle").setAttribute("aria-expanded", String(!body.hidden));
};
