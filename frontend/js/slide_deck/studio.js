// Two-phase Slide Deck Studio UI, interactive slide viewer, and HTML/MD/ZIP export.

function isSlideDeckStudioChat(chat) {
  return (
    chat.task === "slides" ||
    chat.pendingTask === "slides" ||
    chat.isSlideChat === true ||
    (chat.turns.length > 0 && chat.turns[0].data?.task === "slides")
  );
}

let activeSlideKeyHandler = null;
let activeSlideAudio = null;
let slideAutoSpeakTimer = null;

function stopSlideAudio() {
  if (slideAutoSpeakTimer) {
    clearTimeout(slideAutoSpeakTimer);
    slideAutoSpeakTimer = null;
  }
  if (activeSlideAudio) {
    try {
      activeSlideAudio.pause();
      if (activeSlideAudio._blobUrl) URL.revokeObjectURL(activeSlideAudio._blobUrl);
    } catch {}
    activeSlideAudio = null;
  }
}

function shortSourceLabel(url) {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.replace(/^www\./, "");
    const firstSeg = parsed.pathname.split("/").filter(Boolean)[0] || "";
    return firstSeg ? host + "/" + firstSeg.slice(0, 20) : host;
  } catch {
    return String(url || "").slice(0, 32);
  }
}

async function playSpeakerNotes(text, btnEl, statusEl) {
  const clean = String(text || "").trim();
  if (!clean) return;
  if (activeSlideAudio && btnEl && btnEl.dataset.playing === "1") {
    stopSlideAudio();
    btnEl.dataset.playing = "0";
    btnEl.textContent = "▶ Read notes";
    return;
  }
  stopSlideAudio();
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "Loading audio…";
  }
  try {
    const r = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean.slice(0, 2000) }),
    });
    if (!r.ok) {
      let msg = "TTS unavailable.";
      try {
        const d = await r.json();
        if (d.error) msg = d.error;
      } catch {}
      throw Error(msg);
    }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audio._blobUrl = url;
    activeSlideAudio = audio;
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.dataset.playing = "1";
      btnEl.textContent = "⏹ Stop";
    }
    audio.onended = () => {
      stopSlideAudio();
      if (btnEl) {
        btnEl.dataset.playing = "0";
        btnEl.textContent = "▶ Read notes";
      }
    };
    await audio.play();
  } catch (err) {
    if (statusEl) statusEl.textContent = err.message || "Speech playback unavailable.";
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.dataset.playing = "0";
      btnEl.textContent = "▶ Read notes";
    }
  }
}

function detachSlideKeyboardNav() {
  stopSlideAudio();
  if (activeSlideKeyHandler) {
    document.removeEventListener("keydown", activeSlideKeyHandler);
    activeSlideKeyHandler = null;
  }
}

async function exportSlideDeck(format, title, deckMd, deckHtml) {
  const slug = slugifyBlogTitle(title || "slide_deck");
  try {
    const response = await fetch("/api/decks/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        format,
        title: title || "slide_deck",
        deck_md: deckMd || "",
        deck_html: deckHtml || "",
      }),
    });
    if (!response.ok) {
      let msg = "Unable to export slide deck.";
      try {
        const err = await response.json();
        if (err.error) msg = err.error;
      } catch {}
      throw Error(msg);
    }
    const blob = await response.blob();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = slug + "." + format;
    link.click();
    URL.revokeObjectURL(link.href);
    el("status").textContent = "Exported " + link.download;
  } catch (error) {
    el("status").textContent = error.message;
  }
}

function buildSafeTableElement(tableMd) {
  const lines = String(tableMd || "")
    .split("\n")
    .map((ln) => ln.trim())
    .filter((ln) => ln.startsWith("|"));
  const rows = lines.filter((ln) => !/^\|?\s*:?-{2,}/.test(ln));
  if (!rows.length) return null;
  const tbl = document.createElement("table");
  tbl.className = "slide-table";
  const thead = document.createElement("thead");
  const tbody = document.createElement("tbody");
  rows.forEach((row, idx) => {
    const tr = document.createElement("tr");
    const cells = row
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split("|")
      .map((c) => c.trim());
    cells.forEach((cell) => {
      const td = document.createElement(idx === 0 ? "th" : "td");
      td.textContent = cell;
      tr.append(td);
    });
    if (idx === 0) thead.append(tr);
    else tbody.append(tr);
  });
  tbl.append(thead);
  if (tbody.childNodes.length) tbl.append(tbody);
  return tbl;
}

function fillSlideWorkflowContainer(container, chat, latestData, meta, latestTurn, isError) {
  container.replaceChildren();
  const isPending = Boolean(chat.pending);
  const events = isPending
    ? chat.workflowEvents || []
    : latestData?.workflow_events || chat.workflowEvents || [];
  const threadId = latestData?.thread_id || chat.lastThreadId || "";
  const mode =
    meta?.mode ||
    (isPending ? (chat.slideSourceMode === "document" ? "document" : "routing…") : "unknown");
  const statusFor = deriveBlogNodeStatuses(events, meta, isPending, isError);

  const pills = document.createElement("div");
  pills.className = "blog-meta-pills";
  [
    threadId ? "Thread: " + threadId : null,
    "Graph: LangGraph StateGraph",
    "Checkpointer: " + (latestData?.checkpointer || chat.lastCheckpointer || "sqlite"),
    "Mode: " + mode,
    meta?.slides_count ? meta.slides_count + " slides" : null,
    latestData?.results?.length ? latestData.results.length + " sources" : null,
    latestTurn?.duration ? "Total: " + (latestTurn.duration / 1000).toFixed(1) + "s" : null,
  ]
    .filter(Boolean)
    .forEach((txt) => {
      const sp = document.createElement("span");
      sp.className = "blog-pill";
      sp.textContent = txt;
      pills.append(sp);
    });
  container.append(pills);

  const flowTitle = document.createElement("h3");
  flowTitle.className = "wf-section-title";
  flowTitle.textContent = isPending ? "Live Slide Deck Execution Graph" : "Executed Slide Deck Workflow";
  container.append(flowTitle);

  const flow = document.createElement("div");
  flow.className = "wf-flow";
  const allSlides = Array.isArray(meta?.slides) ? meta.slides : [];
  const kindCounts = { mermaid: 0, svg: 0, flux_image: 0 };
  allSlides.forEach((sl) => {
    const k = sl?.visual?.kind;
    if (k && k in kindCounts) kindCounts[k]++;
  });
  const visualSummary = allSlides.length
    ? `${kindCounts.mermaid} mmd · ${kindCounts.svg} svg · ${kindCounts.flux_image} flux`
    : "svg / mmd / flux";
  const reducerDone = !isPending && !isError && allSlides.length > 0;
  const nodes = [
    { key: "start", title: "START", sub: "Input topic" },
    { key: "router", title: "router", sub: mode === "document" ? "doc hybrid" : "LLM route" },
    { key: "research", title: "research", sub: latestData?.results?.length ? latestData.results.length + " sources" : "web + RRF" },
    {
      key: "orchestrator",
      title: "orchestrator",
      sub: meta?.slides_count ? meta.slides_count + " slides" : "plan deck",
    },
    { key: "worker", title: "worker × N", sub: "draft + validate visuals" },
    { key: "assemble_and_persist_deck", title: "assemble and render", sub: visualSummary, forceStatus: reducerDone ? "done" : null },
    { key: "reducer", title: "reducer", sub: "finalize deck", forceStatus: reducerDone ? "done" : null },
    { key: "end", title: "END", sub: "deck.md + html" },
  ];
  const badgeText = {
    done: "Done",
    active: "Running",
    skipped: "Skipped",
    error: "Error",
    pending: "Pending",
  };
  nodes.forEach((n, idx) => {
    const st = n.forceStatus || statusFor(n.key);
    const card = document.createElement("div");
    card.className = "wf-node is-" + st;
    const t = document.createElement("div");
    t.className = "wf-node-title";
    t.textContent = n.title;
    const s = document.createElement("div");
    s.className = "wf-node-sub";
    s.textContent = n.sub;
    const b = document.createElement("span");
    b.className = "wf-node-badge is-" + st;
    b.textContent = badgeText[st] || st;
    card.append(t, s, b);
    flow.append(card);
    if (idx < nodes.length - 1) {
      const arrow = document.createElement("span");
      arrow.className = "wf-arrow";
      arrow.textContent = "→";
      arrow.setAttribute("aria-hidden", "true");
      flow.append(arrow);
    }
  });
  container.append(flow);

  const logTitle = document.createElement("h3");
  logTitle.className = "wf-section-title";
  logTitle.textContent = "Step-by-step Execution Log";
  container.append(logTitle);

  if (!events.length) {
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = isPending
      ? "Waiting for first LangGraph node update…"
      : "No live step events captured for this deck.";
    container.append(note);
  } else {
    const list = document.createElement("ol");
    list.className = "wf-log";
    events.forEach((ev) => {
      const li = document.createElement("li");
      li.className = "wf-log-row" + (ev.node === "heartbeat" ? " is-heartbeat" : "");
      const ts = document.createElement("span");
      ts.className = "wf-log-ts";
      ts.textContent = "+" + Number(ev.ts || 0).toFixed(1) + "s";
      const nd = document.createElement("span");
      nd.className = "wf-log-node";
      nd.textContent = ev.node || "step";
      const msg = document.createElement("span");
      msg.className = "wf-log-msg";
      msg.textContent = ev.message || "";
      li.append(ts, nd, msg);
      list.append(li);
    });
    container.append(list);
  }

  if (threadId) {
    const cpHead = document.createElement("div");
    cpHead.className = "wf-cp-head";
    const cpTitle = document.createElement("h3");
    cpTitle.className = "wf-section-title";
    cpTitle.style.margin = "0";
    cpTitle.textContent = "LangGraph Checkpoints";
    const cpBtn = document.createElement("button");
    cpBtn.type = "button";
    cpBtn.className = "wf-cp-btn";
    cpBtn.textContent = "Load checkpoint history";
    const cpOut = document.createElement("div");
    cpOut.className = "wf-checkpoints";
    cpBtn.onclick = async () => {
      cpBtn.disabled = true;
      cpBtn.textContent = "Loading…";
      cpOut.replaceChildren();
      try {
        const r = await fetch(
          "/api/threads/" + encodeURIComponent(threadId) + "/history?graph=slides&limit=20",
        );
        const d = await r.json();
        if (!r.ok) throw Error(d.error || "Checkpoints unavailable.");
        (d.history || []).forEach((snap) => {
          const det = document.createElement("details");
          det.className = "wf-cp-card";
          const sum = document.createElement("summary");
          const step = snap.metadata?.step ?? "?";
          const src = snap.metadata?.source ?? "loop";
          const nxt = (snap.next || []).length ? "next: " + snap.next.join(", ") : "END";
          sum.textContent = `Step ${step} (${src}) · ${nxt} · ${String(snap.checkpoint_id || "").slice(0, 8)}`;
          const pre = document.createElement("pre");
          pre.textContent = JSON.stringify(snap.values || {}, null, 2);
          det.append(sum, pre);
          cpOut.append(det);
        });
        cpBtn.textContent = "Refresh checkpoints (" + (d.count || 0) + ")";
      } catch (err) {
        const errP = document.createElement("p");
        errP.className = "muted";
        errP.textContent = err.message;
        cpOut.append(errP);
        cpBtn.textContent = "Retry load";
      } finally {
        cpBtn.disabled = false;
      }
    };
    cpHead.append(cpTitle, cpBtn);
    container.append(cpHead, cpOut);
  }
}

function renderSlideDeckStudio(chat, log) {
  detachSlideKeyboardNav();
  chat.isSlideChat = true;
  if (!chat.slideSourceMode) chat.slideSourceMode = "web";
  if (!chat.slideCount) chat.slideCount = 8;
  if (!chat.slideTheme) chat.slideTheme = "warm_paper";
  if (!chat.slideTab) chat.slideTab = "slides";
  if (typeof chat.slideIndex !== "number") chat.slideIndex = 0;
  if (typeof chat.showSlideNotes !== "boolean") chat.showSlideNotes = true;
  if (typeof chat.slideMuted !== "boolean") chat.slideMuted = true;

  const studio = document.createElement("div");
  studio.className = "blog-studio slide-studio";

  const latestTurn = chat.turns.length ? chat.turns[chat.turns.length - 1] : null;
  const latestData = latestTurn ? latestTurn.data : null;
  const answer = latestData ? latestData.answer || "" : "";
  const isError = answer.startsWith("Error:");
  const hasDeck = Boolean(latestData && answer && !isError);
  const meta = latestData?.slide_meta || {};
  const slides = Array.isArray(meta.slides) ? meta.slides : [];
  const activeTheme = meta.theme || chat.slideTheme || "warm_paper";

  const runDeckWithOptions = async (topicText, docKey, btnEl) => {
    const queryText = (topicText || "").trim();
    if (chat.pending) {
      el("status").textContent = "This slide deck is already generating — open Slide deck in the sidebar for a new one.";
      return;
    }
    if (!queryText) {
      el("status").textContent = "Enter a presentation topic first.";
      return;
    }
    chat.slideTopic = queryText;
    chat.task = "slides";
    chat.isSlideChat = true;
    let docPayload = [];
    if (chat.slideSourceMode === "document") {
      const key = docKey || chat.slideDocKey || "";
      if (!key) {
        el("status").textContent = "Select or upload a document first.";
        return;
      }
      if (key.startsWith("chat:")) {
        const d = (documents || [])[Number(key.slice(5))];
        if (d) docPayload = [{ name: d.name, text: d.text }];
      } else if (key.startsWith("sample:")) {
        const sname = key.slice(7);
        if (btnEl) {
          btnEl.disabled = true;
          btnEl.textContent = "Loading doc…";
        }
        try {
          const r = await fetch("/api/samples/load", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: sname }),
          });
          const res = await r.json();
          if (!r.ok) throw Error(res.error || "Unable to load sample document.");
          docPayload = [{ name: res.document.name, text: res.document.text }];
        } catch (err) {
          if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = "Generate slide deck";
          }
          el("status").textContent = err.message;
          return;
        }
      }
      if (!docPayload.length) {
        el("status").textContent = "Selected document could not be loaded.";
        return;
      }
    }

    const job = {
      query: queryText,
      payload: {
        query: queryText,
        documents: docPayload,
        web: false,
        wiki: false,
        arxiv: false,
        task: "slides",
        slide_options: {
          source_mode: chat.slideSourceMode,
          slide_count: Number(chat.slideCount) || 8,
          audience: (chat.slideAudience || "").trim(),
          theme: chat.slideTheme || "warm_paper",
        },
      },
      sourceCount: docPayload.length,
      web: chat.slideSourceMode === "web",
      voiceNext: false,
    };
    chat.turns = [];
    chat.slideIndex = 0;
    chat.slideTab = "workflow";
    runQueuedOrNew(chat, job).then(() => {
      const completed = chat.turns.at(-1)?.data?.answer || "";
      if (completed && !completed.startsWith("Error:") && !completed.endsWith("Generation stopped.")) {
        chat.slideTab = "slides";
      }
      if (conversations[active] === chat) renderTurns();
    });
  };

  // Phase 1 — Welcome / configuration screen
  if (!hasDeck && !chat.pending && !isError) {
    const empty = document.createElement("div");
    empty.className = "chat-empty welcome task-welcome";
    empty.style.margin = "auto";
    const mark = document.createElement("div");
    mark.className = "welcome-mark";
    mark.append(icon("slides"));
    const heading = document.createElement("h1");
    heading.textContent = "Slide deck";
    const desc = document.createElement("p");
    desc.textContent =
      chat.slideSourceMode === "document"
        ? "Generate an interactive presentation grounded strictly in your selected document — web search is disabled."
        : "Generate an interactive slide deck with structured visuals, speaker notes, and HTML/Markdown/ZIP export.";
    empty.append(mark, heading, desc);

    const row1 = document.createElement("div");
    row1.className = "analysis-controls";
    row1.style.flexWrap = "wrap";
    row1.style.marginTop = "12px";

    const topicInput = document.createElement("input");
    topicInput.type = "text";
    topicInput.className = "blog-topic-input";
    topicInput.style.maxWidth = "460px";
    topicInput.placeholder = "Presentation topic or title…";
    topicInput.value = chat.slideTopic || "";
    topicInput.oninput = () => {
      chat.slideTopic = topicInput.value;
    };
    row1.append(topicInput);
    empty.append(row1);

    const row2 = document.createElement("div");
    row2.className = "analysis-controls";
    row2.style.flexWrap = "wrap";
    row2.style.marginTop = "10px";

    const sourceSel = document.createElement("select");
    sourceSel.className = "mode-control";
    sourceSel.setAttribute("aria-label", "Slide deck source mode");
    [
      ["web", "Web search"],
      ["document", "Document only (no web)"],
    ].forEach(([val, lbl]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      if (chat.slideSourceMode === val) o.selected = true;
      sourceSel.append(o);
    });
    sourceSel.onchange = () => {
      chat.slideSourceMode = sourceSel.value;
      renderTurns();
    };

    const countSel = document.createElement("select");
    countSel.className = "mode-control";
    countSel.setAttribute("aria-label", "Slide count");
    for (let n = 4; n <= 12; n++) {
      const o = document.createElement("option");
      o.value = String(n);
      o.textContent = n + " slides";
      if (Number(chat.slideCount) === n) o.selected = true;
      countSel.append(o);
    }
    countSel.onchange = () => {
      chat.slideCount = Number(countSel.value);
    };

    const themeSel = document.createElement("select");
    themeSel.className = "mode-control";
    themeSel.setAttribute("aria-label", "Slide theme");
    [
      ["warm_paper", "Warm Paper"],
      ["slate_dark", "Slate Dark"],
      ["clean_light", "Clean Light"],
    ].forEach(([val, lbl]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      if (chat.slideTheme === val) o.selected = true;
      themeSel.append(o);
    });
    themeSel.onchange = () => {
      chat.slideTheme = themeSel.value;
    };

    const audienceInput = document.createElement("input");
    audienceInput.type = "text";
    audienceInput.className = "mode-control";
    audienceInput.style.maxWidth = "210px";
    audienceInput.placeholder = "Audience (optional)";
    audienceInput.value = chat.slideAudience || "";
    audienceInput.oninput = () => {
      chat.slideAudience = audienceInput.value;
    };

    row2.append(sourceSel, countSel, themeSel, audienceInput);
    empty.append(row2);

    let docKeyRef = null;
    if (chat.slideSourceMode === "document") {
      const docRow = document.createElement("div");
      docRow.className = "analysis-controls";
      docRow.style.flexWrap = "wrap";
      docRow.style.marginTop = "10px";

      const docPick = document.createElement("select");
      docPick.className = "mode-control";
      docPick.setAttribute("aria-label", "Select document for slide deck");
      const ph = document.createElement("option");
      ph.value = "";
      ph.textContent = "Choose document…";
      docPick.append(ph);
      documents.forEach((d, idx) => {
        const o = document.createElement("option");
        o.value = "chat:" + idx;
        o.textContent = d.name + " (uploaded)";
        if (chat.slideDocKey === "chat:" + idx) o.selected = true;
        docPick.append(o);
      });
      sampleCatalog.forEach((s) => {
        const o = document.createElement("option");
        o.value = "sample:" + s.name;
        o.textContent = s.name + " (sample)";
        if (chat.slideDocKey === "sample:" + s.name) o.selected = true;
        docPick.append(o);
      });
      if (!chat.slideDocKey && documents.length) {
        chat.slideDocKey = "chat:0";
        docPick.value = "chat:0";
      }
      docKeyRef = docPick;
      docPick.onchange = () => {
        chat.slideDocKey = docPick.value;
      };

      const upLbl = document.createElement("label");
      upLbl.className = "mode-control";
      upLbl.style.cursor = "pointer";
      upLbl.textContent = "+ Upload file";
      const fIn = document.createElement("input");
      fIn.type = "file";
      fIn.accept = ".txt,.md,.docx,.pdf";
      fIn.hidden = true;
      fIn.onchange = async (e) => {
        const f = e.target.files?.[0];
        if (!f) return;
        const form = new FormData();
        form.append("files", f);
        el("status").textContent = "Extracting " + f.name + "…";
        try {
          const r = await fetch("/api/extract", { method: "POST", body: form });
          const d = await r.json();
          if (!r.ok) throw Error(d.error || "Unable to read document.");
          documents.push(...d.documents.map((x) => ({ ...x, selected: true })));
          chat.slideDocKey = "chat:" + (documents.length - 1);
          renderDocs();
          renderTurns();
        } catch (err) {
          el("status").textContent = err.message;
        }
        e.target.value = "";
      };
      upLbl.append(fIn);
      docRow.append(docPick, upLbl);
      empty.append(docRow);
    }

    const actionRow = document.createElement("div");
    actionRow.className = "analysis-controls";
    actionRow.style.marginTop = "14px";
    const runBtn = document.createElement("button");
    runBtn.type = "button";
    runBtn.className = "blog-generate-btn";
    runBtn.textContent = "Generate slide deck";
    runBtn.onclick = () =>
      runDeckWithOptions(topicInput.value, docKeyRef ? docKeyRef.value : chat.slideDocKey, runBtn);
    topicInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        runBtn.click();
      }
    });
    actionRow.append(runBtn);
    empty.append(actionRow);
    log.append(empty);
    return;
  }

  // Phase 2 — Progress / error banner & Slide Deck Workspace
  if (isError) {
    const errHeader = document.createElement("div");
    errHeader.className = "blog-studio-header";
    const retryRow = document.createElement("div");
    retryRow.className = "blog-controls-row";
    const topicInput = document.createElement("input");
    topicInput.type = "text";
    topicInput.className = "blog-topic-input";
    topicInput.value = chat.slideTopic || "";
    topicInput.placeholder = "Presentation topic or title…";
    topicInput.oninput = () => {
      chat.slideTopic = topicInput.value;
    };
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "blog-generate-btn";
    retryBtn.textContent = "Retry deck";
    retryBtn.onclick = () => runDeckWithOptions(topicInput.value, chat.slideDocKey || "", retryBtn);
    retryRow.append(topicInput, retryBtn);
    errHeader.append(retryRow);
    studio.append(errHeader);
  }

  if (chat.pending) {
    const bar = document.createElement("div");
    bar.className = "blog-progress-bar";
    const spin = document.createElement("span");
    spin.className = "spinner";
    const lbl = document.createElement("span");
    lbl.id = "working-label";
    lbl.textContent =
      chat.progressMessage ||
      (chat.slideSourceMode === "document"
        ? "Extracting key passages from document…"
        : "Routing slide deck topic…");
    bar.append(spin, lbl);
    studio.append(bar);
  } else if (isError) {
    const bar = document.createElement("div");
    bar.className = "blog-progress-bar blog-progress-error";
    bar.textContent = answer;
    studio.append(bar);
  }

  const workspace = document.createElement("div");
  workspace.className = "blog-workspace";

  const toolbar = document.createElement("div");
  toolbar.className = "blog-toolbar";

  const tabs = document.createElement("div");
  tabs.className = "blog-tabs";
  const tabDefs = [
    ["slides", "Slides" + (slides.length ? " (" + slides.length + ")" : "")],
    ["outline", "Outline"],
    ["raw", "Raw Markdown"],
    ["sources", "Sources (" + (latestData?.results?.length || 0) + ")"],
    ["workflow", "Workflow"],
  ];
  tabDefs.forEach(([key, label]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "blog-tab" + (chat.slideTab === key ? " active" : "");
    btn.textContent = label;
    btn.onclick = () => {
      chat.slideTab = key;
      renderTurns();
    };
    tabs.append(btn);
  });

  const actions = document.createElement("div");
  actions.className = "blog-export-actions";
  const deckTitle = meta.deck_title || chat.slideTopic || "slide_deck";
  const deckHtml = meta.deck_html || "";

  if (chat.pending) {
    const stop = stopControl(chat);
    stop.className = "blog-stop-button";
    stop.setAttribute("aria-label", "Stop slide deck generation");
    actions.append(stop);
  } else {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.disabled = !hasDeck;
    copyBtn.append(icon("copy"), document.createTextNode("Copy"));
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(answer);
        el("status").textContent = "Deck Markdown copied.";
      } catch {
        el("status").textContent = "Clipboard unavailable.";
      }
    };

    const htmlBtn = document.createElement("button");
    htmlBtn.type = "button";
    htmlBtn.className = "primary-export";
    htmlBtn.disabled = !hasDeck;
    htmlBtn.append(icon("download"), document.createTextNode(".html"));
    htmlBtn.onclick = () => exportSlideDeck("html", deckTitle, answer, deckHtml);

    const mdBtn = document.createElement("button");
    mdBtn.type = "button";
    mdBtn.disabled = !hasDeck;
    mdBtn.textContent = ".md";
    mdBtn.onclick = () => exportSlideDeck("md", deckTitle, answer, deckHtml);

    const zipBtn = document.createElement("button");
    zipBtn.type = "button";
    zipBtn.disabled = !hasDeck;
    zipBtn.textContent = ".zip";
    zipBtn.onclick = () => exportSlideDeck("zip", deckTitle, answer, deckHtml);

    actions.append(copyBtn, htmlBtn, mdBtn, zipBtn);
  }

  toolbar.append(tabs, actions);
  workspace.append(toolbar);

  const body = document.createElement("div");
  body.className = "blog-body";

  if (chat.slideTab === "workflow") {
    const wfWrap = document.createElement("div");
    wfWrap.id = "slide-workflow-live";
    wfWrap.className = "wf-wrap";
    fillSlideWorkflowContainer(wfWrap, chat, latestData, meta, latestTurn, isError);
    body.append(wfWrap);
  } else if (!hasDeck) {
    const empty = document.createElement("div");
    empty.className = "blog-empty";
    const eh = document.createElement("h2");
    eh.textContent = chat.pending ? "Building your slide deck…" : "Ready to generate a slide deck";
    const ep = document.createElement("p");
    ep.textContent = chat.pending
      ? "LangGraph is routing, researching, outlining slides, drafting content and visuals in parallel, and assembling deck.md + deck.html."
      : "Enter a topic and generate a deck to preview interactive slides.";
    empty.append(eh, ep);
    body.append(empty);
  } else if (chat.slideTab === "raw") {
    const pre = document.createElement("pre");
    pre.className = "blog-raw";
    pre.textContent = answer;
    body.append(pre);
  } else if (chat.slideTab === "outline") {
    const pills = document.createElement("div");
    pills.className = "blog-meta-pills";
    [
      meta.mode ? "Mode: " + meta.mode : null,
      meta.audience ? "Audience: " + meta.audience : null,
      activeTheme ? "Theme: " + activeTheme : null,
      slides.length ? slides.length + " slides" : null,
      latestTurn?.duration ? "Time: " + (latestTurn.duration / 1000).toFixed(1) + "s" : null,
    ]
      .filter(Boolean)
      .forEach((txt) => {
        const sp = document.createElement("span");
        sp.className = "blog-pill";
        sp.textContent = txt;
        pills.append(sp);
      });
    body.append(pills);
    const planSlides = meta.plan_slides || [];
    if (!planSlides.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No structured slide outline attached.";
      body.append(p);
    } else {
      const tbl = document.createElement("table");
      tbl.className = "blog-plan-table";
      tbl.innerHTML =
        "<thead><tr><th>#</th><th>Title</th><th>Layout</th><th>Goal</th><th>Visual</th></tr></thead>";
      const tb = document.createElement("tbody");
      planSlides.forEach((s) => {
        const tr = document.createElement("tr");
        [s.id, s.title, s.layout, s.goal, s.preferred_visual_kind || "svg"].forEach((val) => {
          const td = document.createElement("td");
          td.textContent = String(val ?? "");
          tr.append(td);
        });
        tb.append(tr);
      });
      tbl.append(tb);
      body.append(tbl);
    }
  } else if (chat.slideTab === "sources") {
    const src = latestData?.results || [];
    if (!src.length) {
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = "No external or document sources attached (closed_book evergreen mode).";
      body.append(note);
    } else {
      const list = document.createElement("div");
      list.className = "blog-source-list";
      src.forEach((s) => {
        const card = document.createElement("div");
        card.className = "blog-source-card";
        if (/^#source-doc-\d+$/.test(s.url || "")) card.id = s.url.slice(1);
        if (s.url && /^https?:\/\//.test(s.url)) {
          const a = document.createElement("a");
          a.href = s.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = s.source || s.url;
          card.append(a);
        } else {
          const st = document.createElement("strong");
          st.textContent = s.source || "Source";
          card.append(st);
        }
        const p = document.createElement("p");
        p.textContent = (s.provider ? s.provider + " · " : "") + (s.text || "");
        card.append(p);
        list.append(card);
      });
      body.append(list);
    }
  } else {
    // Interactive Slides viewer
    if (!slides.length) {
      const article = document.createElement("article");
      article.className = "blog-article";
      article.innerHTML = renderMarkdownToHtml(answer);
      body.append(article);
    } else {
      const safeIdx = Math.max(0, Math.min(chat.slideIndex, slides.length - 1));
      chat.slideIndex = safeIdx;
      const slide = slides[safeIdx];

      const deckHeader = document.createElement("div");
      deckHeader.className = "slide-deck-header";
      const h2 = document.createElement("h2");
      h2.textContent = deckTitle;
      deckHeader.append(h2);
      if (meta.subtitle) {
        const sub = document.createElement("p");
        sub.className = "muted";
        sub.textContent = meta.subtitle;
        deckHeader.append(sub);
      }
      body.append(deckHeader);

      const progTrack = document.createElement("div");
      progTrack.className = "slide-progress-track";
      const progFill = document.createElement("i");
      progFill.style.width = ((safeIdx + 1) / slides.length) * 100 + "%";
      progTrack.append(progFill);
      body.append(progTrack);

      const card = document.createElement("section");
      card.className = "slide-card-preview theme-" + activeTheme;

      const kicker = document.createElement("div");
      kicker.className = "slide-kicker slide-kicker-row";
      const kLeft = document.createElement("span");
      kLeft.textContent =
        "Slide " + (safeIdx + 1) + " / " + slides.length +
        (slide.visual?.kind ? " · " + slide.visual.kind : "");
      const kRight = document.createElement("div");
      kRight.className = "slide-kicker-actions";
      const notesBtn = document.createElement("button");
      notesBtn.type = "button";
      notesBtn.className = "slide-tts-btn";
      notesBtn.textContent = chat.showSlideNotes ? "Hide notes" : "Notes";
      notesBtn.onclick = () => {
        chat.showSlideNotes = !chat.showSlideNotes;
        renderTurns();
      };
      kRight.append(notesBtn);
      kicker.append(kLeft, kRight);
      const headline = document.createElement("h3");
      headline.className = "slide-headline";
      headline.textContent = slide.headline || "Slide " + (safeIdx + 1);
      card.append(kicker, headline);

      // In-slide Previous / Next overlay arrows (no cluttered bottom bar!)
      const edgePrev = document.createElement("button");
      edgePrev.type = "button";
      edgePrev.className = "slide-edge-nav is-prev";
      edgePrev.textContent = "‹";
      edgePrev.title = "Previous slide (← or drag right)";
      edgePrev.setAttribute("aria-label", "Previous slide");
      edgePrev.disabled = safeIdx <= 0;
      edgePrev.onclick = (e) => {
        e.stopPropagation();
        if (chat.slideIndex > 0) {
          chat.slideIndex--;
          renderTurns();
        }
      };

      const edgeNext = document.createElement("button");
      edgeNext.type = "button";
      edgeNext.className = "slide-edge-nav is-next";
      edgeNext.textContent = "›";
      edgeNext.title = "Next slide (→ or drag left)";
      edgeNext.setAttribute("aria-label", "Next slide");
      edgeNext.disabled = safeIdx >= slides.length - 1;
      edgeNext.onclick = (e) => {
        e.stopPropagation();
        if (chat.slideIndex < slides.length - 1) {
          chat.slideIndex++;
          renderTurns();
        }
      };
      card.append(edgePrev, edgeNext);

      const grid = document.createElement("div");
      grid.className = "slide-grid-preview";

      const textCol = document.createElement("div");
      textCol.className = "slide-text-col";
      if (Array.isArray(slide.bullets) && slide.bullets.length) {
        const ul = document.createElement("ul");
        ul.className = "slide-bullets";
        slide.bullets.forEach((b) => {
          const li = document.createElement("li");
          li.textContent = String(b);
          ul.append(li);
        });
        textCol.append(ul);
      }
      const tbl = buildSafeTableElement(slide.table_markdown);
      if (tbl) textCol.append(tbl);

      if (Array.isArray(slide.source_refs) && slide.source_refs.length) {
        const refs = document.createElement("div");
        refs.className = "slide-refs";
        const lbl = document.createElement("strong");
        lbl.textContent = "Sources: ";
        refs.append(lbl);
        slide.source_refs.forEach((ref, i) => {
          if (i > 0) refs.append(document.createTextNode(" · "));
          const r = String(ref || "");
          if (/^https?:\/\//.test(r)) {
            const a = document.createElement("a");
            a.href = r;
            a.title = r;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            a.textContent = shortSourceLabel(r) + " ↗";
            refs.append(a);
          } else if (/^#source-doc-\d+$/.test(r)) {
            const a = document.createElement("a");
            a.href = r;
            a.textContent = r;
            a.onclick = (ev) => {
              ev.preventDefault();
              chat.slideTab = "sources";
              renderTurns();
              requestAnimationFrame(() => document.getElementById(r.slice(1))?.scrollIntoView({ block: "center" }));
            };
            refs.append(a);
          }
        });
        textCol.append(refs);
      }

      const mediaCol = document.createElement("div");
      mediaCol.className = "slide-media-col";
      const vis = slide.visual || {};
      const fig = document.createElement("figure");
      fig.className = "slide-visual-box";
      if (vis.kind === "mermaid" && vis.diagram_code) {
        const head = document.createElement("div");
        head.className = "slide-mermaid-head";
        const tag = document.createElement("span");
        tag.textContent = "mermaid diagram";
        const mActions = document.createElement("div");
        mActions.className = "slide-mermaid-actions";
        const toggleCode = document.createElement("button");
        toggleCode.type = "button";
        toggleCode.textContent = "Code";
        const copyCode = document.createElement("button");
        copyCode.type = "button";
        copyCode.textContent = "Copy";
        copyCode.onclick = async () => {
          try {
            await navigator.clipboard.writeText(vis.diagram_code);
            copyCode.textContent = "Copied";
          } catch {
            copyCode.textContent = "Unavailable";
          }
        };
        mActions.append(toggleCode, copyCode);
        head.append(tag, mActions);

        const renderBox = document.createElement("div");
        renderBox.className = "slide-mermaid-render";
        renderBox.textContent = "Rendering diagram…";

        const pre = document.createElement("pre");
        pre.className = "slide-mermaid-code";
        pre.textContent = vis.diagram_code;
        pre.hidden = true;

        toggleCode.onclick = () => {
          pre.hidden = !pre.hidden;
          renderBox.hidden = !pre.hidden;
          toggleCode.textContent = pre.hidden ? "Code" : "Diagram";
        };
        fig.append(head, renderBox, pre);

        renderMermaidInto(renderBox, vis.diagram_code, activeTheme === "slate_dark" ? "dark" : "default")
          .catch(() => {
            if (!renderBox.isConnected) return;
            renderBox.hidden = true;
            pre.hidden = false;
            toggleCode.textContent = "Diagram";
            tag.textContent = "Mermaid source (render unavailable)";
          });
      } else if (vis.asset_filename && /^[a-f0-9]{20}\.(?:jpg|svg)$/.test(vis.asset_filename)) {
        const img = document.createElement("img");
        img.src = "/api/deck-images/" + vis.asset_filename;
        img.alt = vis.alt || slide.headline || "Slide visual";
        img.loading = "lazy";
        fig.append(img);
      }
      if (vis.caption) {
        const cap = document.createElement("figcaption");
        cap.textContent = vis.caption;
        fig.append(cap);
      }
      mediaCol.append(fig);

      grid.append(textCol, mediaCol);
      card.append(grid);
      body.append(card);

      let readBtnRef = null;
      if (slide.speaker_notes && chat.showSlideNotes) {
        const notes = document.createElement("aside");
        notes.className = "slide-speaker-notes";
        const nHead = document.createElement("div");
        nHead.className = "slide-notes-head";
        const strong = document.createElement("strong");
        strong.textContent = "Speaker notes";
        const nActions = document.createElement("div");
        nActions.className = "slide-notes-actions";

        const readBtn = document.createElement("button");
        readBtn.type = "button";
        readBtn.className = "slide-tts-btn";
        readBtn.textContent = "▶ Read notes";
        readBtn.onclick = () => playSpeakerNotes(slide.speaker_notes, readBtn, el("status"));
        readBtnRef = readBtn;

        const muteBtn = document.createElement("button");
        muteBtn.type = "button";
        muteBtn.className = "slide-tts-btn" + (chat.slideMuted ? " is-muted" : "");
        muteBtn.textContent = chat.slideMuted ? "🔇 Muted" : "🔊 Auto-read";
        muteBtn.title = "Toggle automatic Piper TTS playback when changing slides";
        muteBtn.onclick = () => {
          chat.slideMuted = !chat.slideMuted;
          muteBtn.classList.toggle("is-muted", chat.slideMuted);
          muteBtn.textContent = chat.slideMuted ? "🔇 Muted" : "🔊 Auto-read";
          if (chat.slideMuted) {
            stopSlideAudio();
            if (readBtnRef) {
              readBtnRef.dataset.playing = "0";
              readBtnRef.textContent = "▶ Read notes";
            }
          } else {
            playSpeakerNotes(slide.speaker_notes, readBtnRef, el("status"));
          }
        };

        nActions.append(readBtn, muteBtn);
        nHead.append(strong, nActions);
        const np = document.createElement("p");
        np.textContent = slide.speaker_notes;
        notes.append(nHead, np);
        body.append(notes);

        if (!chat.slideMuted) {
          slideAutoSpeakTimer = setTimeout(() => {
            if (conversations[active] === chat && !chat.slideMuted && chat.slideTab === "slides") {
              playSpeakerNotes(slide.speaker_notes, readBtnRef, el("status"));
            }
          }, 180);
        }
      }

      activeSlideKeyHandler = (e) => {
        if (conversations[active] !== chat || chat.slideTab !== "slides") return;
        const tag = (e.target?.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea" || tag === "select") return;
        if (e.key === "ArrowRight" && chat.slideIndex < slides.length - 1) {
          e.preventDefault();
          chat.slideIndex++;
          renderTurns();
        } else if (e.key === "ArrowLeft" && chat.slideIndex > 0) {
          e.preventDefault();
          chat.slideIndex--;
          renderTurns();
        } else if (e.key === "n" || e.key === "N") {
          chat.showSlideNotes = !chat.showSlideNotes;
          renderTurns();
        }
      };
      document.addEventListener("keydown", activeSlideKeyHandler);
    }
  }

  workspace.append(body);
  studio.append(workspace);
  log.append(studio);
}
