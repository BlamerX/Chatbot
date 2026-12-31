// Two-phase Blog Studio UI, source mode toggle, and Markdown export.

let blogStudioTab = "preview";
let pastBlogsCatalog = [];

function isBlogStudioChat(chat) {
  return (
    chat.task === "blog" ||
    chat.pendingTask === "blog" ||
    chat.isBlogChat === true ||
    (chat.turns.length > 0 && chat.turns[0].data?.task === "blog")
  );
}

async function refreshPastBlogs() {
  try {
    const r = await fetch("/api/blogs");
    if (!r.ok) return;
    pastBlogsCatalog = (await r.json()).blogs || [];
  } catch (e) {
    pastBlogsCatalog = [];
  }
}

function renderBlogStudio(chat, log) {
  chat.isBlogChat = true;
  if (!chat.blogSourceMode) chat.blogSourceMode = "web";
  if (!chat.blogTab) chat.blogTab = "preview";
  const studio = document.createElement("div");
  studio.className = "blog-studio";

  const latestTurn = chat.turns.length ? chat.turns[chat.turns.length - 1] : null;
  const latestData = latestTurn ? latestTurn.data : null;
  const answer = latestData ? latestData.answer || "" : "";
  const isError = answer.startsWith("Error:");
  const hasBlog = Boolean(latestData && answer && !isError);
  const meta = latestData?.blog_meta || {};

  // Shared helper to kick off blog generation from either phase
  const runBlogWithOptions = async (topicText, docKey, btnEl) => {
    const queryText = (topicText || "").trim();
    if (chat.pending) {
      el("status").textContent = "This blog is already generating — open Blog writer in the sidebar for a new one.";
      return;
    }
    if (!queryText) {
      el("status").textContent = "Enter a blog topic first.";
      return;
    }
    chat.blogTopic = queryText;
    chat.task = "blog";
    chat.isBlogChat = true;
    let docPayload = [];
    if (chat.blogSourceMode === "document") {
      const key = docKey || chat.blogDocKey || "";
      if (!key) {
        el("status").textContent = "Select or upload a document first.";
        return;
      }
      if (key.startsWith("chat:")) {
        const d = (chat.documents || [])[Number(key.slice(5))];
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
            btnEl.textContent = "Generate blog";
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
        task: "blog",
        blog_options: {
          source_mode: chat.blogSourceMode,
          tone: chat.blogTone || "Clear & technical",
          length: chat.blogLength || "medium",
        },
      },
      sourceCount: docPayload.length,
      web: chat.blogSourceMode === "web",
      voiceNext: false,
    };
    chat.turns = [];
    chat.blogTab = "workflow";
    runQueuedOrNew(chat, job).then(() => {
      const completed = chat.turns.at(-1)?.data?.answer || "";
      if (completed && !completed.startsWith("Error:") && !completed.endsWith("Generation stopped.")) chat.blogTab = "preview";
      refreshPastBlogs().then(() => {
        if (conversations[active] === chat) renderTurns();
      });
    });
  };

  // Phase 1 — Clean centered welcome/input screen before generation
  if (!hasBlog && !chat.pending && !isError) {
    const empty = document.createElement("div");
    empty.className = "chat-empty welcome task-welcome";
    empty.style.margin = "auto";
    const mark = document.createElement("div");
    mark.className = "welcome-mark";
    mark.append(icon("blog"));
    const heading = document.createElement("h1");
    heading.textContent = "Blog writer";
    const desc = document.createElement("p");
    desc.textContent =
      chat.blogSourceMode === "document"
        ? "Generate a complete blog post grounded strictly in your chosen document — web search is disabled."
        : "Generate a complete blog post using live web search.";
    empty.append(mark, heading, desc);

    const row1 = document.createElement("div");
    row1.className = "analysis-controls";
    row1.style.flexWrap = "wrap";
    row1.style.marginTop = "12px";

    const topicInput = document.createElement("input");
    topicInput.type = "text";
    topicInput.className = "blog-topic-input";
    topicInput.style.maxWidth = "440px";
    topicInput.placeholder = "Blog topic or headline…";
    topicInput.value = chat.blogTopic || "";
    topicInput.oninput = () => {
      chat.blogTopic = topicInput.value;
    };
    row1.append(topicInput);
    empty.append(row1);

    const row2 = document.createElement("div");
    row2.className = "analysis-controls";
    row2.style.flexWrap = "wrap";
    row2.style.marginTop = "10px";

    const sourceSel = document.createElement("select");
    sourceSel.className = "mode-control";
    sourceSel.setAttribute("aria-label", "Blog source mode");
    [
      ["web", "Web search"],
      ["document", "Document only (no web)"],
    ].forEach(([val, lbl]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      if (chat.blogSourceMode === val) o.selected = true;
      sourceSel.append(o);
    });
    sourceSel.onchange = () => {
      chat.blogSourceMode = sourceSel.value;
      renderTurns();
    };

    const toneSel = document.createElement("select");
    toneSel.className = "mode-control";
    toneSel.setAttribute("aria-label", "Blog tone");
    ["Clear & technical", "Executive brief", "Storytelling", "Conversational", "Professional"].forEach((label) => {
      const o = document.createElement("option");
      o.value = label;
      o.textContent = label;
      if ((chat.blogTone || "Clear & technical") === label) o.selected = true;
      toneSel.append(o);
    });
    toneSel.onchange = () => {
      chat.blogTone = toneSel.value;
    };

    const lenSel = document.createElement("select");
    lenSel.className = "mode-control";
    lenSel.setAttribute("aria-label", "Blog length");
    [
      ["short", "Short (~300w)"],
      ["medium", "Medium (~600w)"],
      ["long", "Long (~1,000w)"],
    ].forEach(([val, label]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = label;
      if ((chat.blogLength || "medium") === val) o.selected = true;
      lenSel.append(o);
    });
    lenSel.onchange = () => {
      chat.blogLength = lenSel.value;
    };

    row2.append(sourceSel, toneSel, lenSel);
    empty.append(row2);

    let docKeyRef = null;
    if (chat.blogSourceMode === "document") {
      const docRow = document.createElement("div");
      docRow.className = "analysis-controls";
      docRow.style.flexWrap = "wrap";
      docRow.style.marginTop = "10px";

      const docPick = document.createElement("select");
      docPick.className = "mode-control";
      docPick.setAttribute("aria-label", "Select document for blog");
      const ph = document.createElement("option");
      ph.value = "";
      ph.textContent = "Choose document…";
      docPick.append(ph);
      documents.forEach((d, idx) => {
        const o = document.createElement("option");
        o.value = "chat:" + idx;
        o.textContent = d.name + " (uploaded)";
        if (chat.blogDocKey === "chat:" + idx) o.selected = true;
        docPick.append(o);
      });
      sampleCatalog.forEach((s) => {
        const o = document.createElement("option");
        o.value = "sample:" + s.name;
        o.textContent = s.name + " (sample)";
        if (chat.blogDocKey === "sample:" + s.name) o.selected = true;
        docPick.append(o);
      });
      if (!chat.blogDocKey && documents.length) {
        chat.blogDocKey = "chat:0";
        docPick.value = "chat:0";
      }
      docKeyRef = docPick;
      docPick.onchange = () => {
        chat.blogDocKey = docPick.value;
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
          chat.blogDocKey = "chat:" + (documents.length - 1);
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
    actionRow.style.flexWrap = "wrap";

    const runBtn = document.createElement("button");
    runBtn.type = "button";
    runBtn.className = "blog-generate-btn";
    runBtn.textContent = "Generate blog";
    runBtn.onclick = () =>
      runBlogWithOptions(topicInput.value, docKeyRef ? docKeyRef.value : chat.blogDocKey, runBtn);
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

  // Phase 2 — Full Blog Studio output/progress view once generation begins or completes
  const header = document.createElement("div");
  header.className = "blog-studio-header";

  const titlebar = document.createElement("div");
  titlebar.className = "blog-studio-titlebar";

  const brand = document.createElement("div");
  brand.className = "blog-studio-brand";
  const mark = document.createElement("div");
  mark.className = "welcome-mark";
  mark.append(icon("blog"));
  const titles = document.createElement("div");
  const h1 = document.createElement("h1");
  h1.textContent = "Blog Writer";
  const sub = document.createElement("small");
  sub.textContent =
    chat.blogSourceMode === "document"
      ? "Document mode · web search disabled · cites selected document only"
      : "Web mode · live web search";
  titles.append(h1, sub);
  brand.append(mark, titles);

  const pastWrap = document.createElement("div");
  pastWrap.className = "blog-past-wrap";
  const pastSelect = document.createElement("select");
  pastSelect.setAttribute("aria-label", "Load past blog");
  const defOpt = document.createElement("option");
  defOpt.value = "";
  defOpt.textContent = pastBlogsCatalog.length
    ? "Past blogs (" + pastBlogsCatalog.length + ")…"
    : "No saved blogs yet";
  pastSelect.append(defOpt);
  pastBlogsCatalog.forEach((b) => {
    const o = document.createElement("option");
    o.value = b.filename;
    o.textContent = b.title;
    pastSelect.append(o);
  });
  pastSelect.onchange = async () => {
    const fname = pastSelect.value;
    if (!fname) return;
    try {
      const r = await fetch("/api/blogs/" + encodeURIComponent(fname));
      const d = await r.json();
      if (!r.ok) throw Error(d.error || "Failed to load blog.");
      const titleLine = (d.content || "").split("\n").find((l) => l.startsWith("# "));
      const parsedTitle = titleLine ? titleLine.slice(2).trim() : fname.replace(/\.md$/, "");
      chat.task = "blog";
      chat.isBlogChat = true;
      chat.title = parsedTitle;
      chat.blogTopic = parsedTitle;
      chat.blogTab = "preview";
      chat.turns = [
        {
          query: parsedTitle,
          data: {
            answer: d.content,
            results: [],
            usage: {
              input_tokens: 0,
              output_tokens: Math.ceil((d.content || "").length / 4),
              estimated: true,
            },
            task: "blog",
            latency_ms: 0,
            web_status: "Loaded from saved blogs",
            blog_meta: { title: parsedTitle, mode: "saved", tasks: [] },
          },
          duration: 0,
          sourceCount: 0,
          web: false,
          feedback: null,
          versions: [],
          versionIndex: 0,
        },
      ];
      renderHistory();
      renderTurns();
    } catch (e) {
      el("status").textContent = e.message;
    }
  };
  pastWrap.append(pastSelect);
  titlebar.append(brand, pastWrap);

  const controls = document.createElement("div");
  controls.className = "blog-controls-row";

  const topic = document.createElement("input");
  topic.type = "text";
  topic.className = "blog-topic-input";
  topic.placeholder = "Enter a blog topic or headline…";
  topic.value = chat.blogTopic || "";
  topic.disabled = Boolean(chat.pending);
  topic.oninput = () => {
    chat.blogTopic = topic.value;
  };

  const sourceSelect = document.createElement("select");
  sourceSelect.className = "mode-control";
  sourceSelect.setAttribute("aria-label", "Blog source mode");
  sourceSelect.disabled = Boolean(chat.pending);
  [
    ["web", "Web search"],
    ["document", "Document only (no web)"],
  ].forEach(([val, lbl]) => {
    const o = document.createElement("option");
    o.value = val;
    o.textContent = lbl;
    if (chat.blogSourceMode === val) o.selected = true;
    sourceSelect.append(o);
  });
  sourceSelect.onchange = () => {
    chat.blogSourceMode = sourceSelect.value;
    renderTurns();
  };

  controls.append(topic, sourceSelect);

  let selectedDocRef = null;
  if (chat.blogSourceMode === "document") {
    const docPicker = document.createElement("select");
    docPicker.className = "mode-control";
    docPicker.setAttribute("aria-label", "Select document for blog");
    docPicker.disabled = Boolean(chat.pending);
    const placeholderOpt = document.createElement("option");
    placeholderOpt.value = "";
    placeholderOpt.textContent = "Choose document…";
    docPicker.append(placeholderOpt);
    documents.forEach((d, idx) => {
      const o = document.createElement("option");
      o.value = "chat:" + idx;
      o.textContent = d.name + " (uploaded)";
      if (chat.blogDocKey === "chat:" + idx) o.selected = true;
      docPicker.append(o);
    });
    sampleCatalog.forEach((s) => {
      const o = document.createElement("option");
      o.value = "sample:" + s.name;
      o.textContent = s.name + " (sample)";
      if (chat.blogDocKey === "sample:" + s.name) o.selected = true;
      docPicker.append(o);
    });
    if (!chat.blogDocKey && documents.length) {
      chat.blogDocKey = "chat:0";
      docPicker.value = "chat:0";
    }
    selectedDocRef = docPicker;
    docPicker.onchange = () => {
      chat.blogDocKey = docPicker.value;
    };

    const uploadLabel = document.createElement("label");
    uploadLabel.className = "mode-control";
    uploadLabel.style.cursor = "pointer";
    uploadLabel.textContent = "+ Upload file";
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".txt,.md,.docx,.pdf";
    fileInput.hidden = true;
    fileInput.onchange = async (e) => {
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
        chat.blogDocKey = "chat:" + (documents.length - 1);
        renderDocs();
        renderTurns();
      } catch (err) {
        el("status").textContent = err.message;
      }
      e.target.value = "";
    };
    uploadLabel.append(fileInput);
    controls.append(docPicker, uploadLabel);
  }

  const genBtn = document.createElement("button");
  genBtn.type = "button";
  genBtn.className = "blog-generate-btn";
  genBtn.textContent = chat.pending ? "Generating…" : "Generate blog";
  genBtn.disabled = Boolean(chat.pending);

  const startBlogGeneration = () =>
    runBlogWithOptions(
      topic.value,
      (selectedDocRef && selectedDocRef.value) || chat.blogDocKey || "",
      genBtn,
    );
  genBtn.onclick = startBlogGeneration;
  topic.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (!genBtn.disabled) startBlogGeneration();
    }
  });
  controls.append(genBtn);
  header.append(titlebar, controls);
  if (isError) studio.append(header);

  // --- Progress / Error banner ---
  if (chat.pending) {
    const bar = document.createElement("div");
    bar.className = "blog-progress-bar";
    const spin = document.createElement("span");
    spin.className = "spinner";
    const lbl = document.createElement("span");
    lbl.id = "working-label";
    lbl.textContent =
      chat.progressMessage ||
      (chat.blogSourceMode === "document"
        ? "Extracting key passages from document…"
        : "Routing blog topic (starting web search)…");
    bar.append(spin, lbl);
    studio.append(bar);
  } else if (isError) {
    const bar = document.createElement("div");
    bar.className = "blog-progress-bar blog-progress-error";
    bar.textContent = answer;
    studio.append(bar);
  }

  // --- Main Workspace Card ---
  const workspace = document.createElement("div");
  workspace.className = "blog-workspace";

  const toolbar = document.createElement("div");
  toolbar.className = "blog-toolbar";

  const tabs = document.createElement("div");
  tabs.className = "blog-tabs";
  const tabDefs = [
    ["preview", "Preview"],
    ["raw", "Raw Markdown"],
    ["plan", "Plan"],
    ["sources", "Sources (" + (latestData?.results?.length || 0) + ")"],
    ["workflow", "Workflow"],
  ];
  tabDefs.forEach(([key, label]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "blog-tab" + (chat.blogTab === key ? " active" : "");
    btn.textContent = label;
    btn.onclick = () => {
      chat.blogTab = key;
      renderTurns();
    };
    tabs.append(btn);
  });

  const actions = document.createElement("div");
  actions.className = "blog-export-actions";

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.disabled = !hasBlog;
  copyBtn.append(icon("copy"), document.createTextNode("Copy"));
  copyBtn.onclick = async () => {
    try {
      await navigator.clipboard.writeText(answer);
      el("status").textContent = "Blog Markdown copied.";
    } catch (e) {
      el("status").textContent = "Clipboard unavailable.";
    }
  };

  const speakBtn = document.createElement("button");
  speakBtn.type = "button";
  speakBtn.disabled = !hasBlog;
  speakBtn.append(icon("speaker"), document.createTextNode("Read"));
  speakBtn.onclick = () => playPiper(answer, speakBtn);

  const exportBtn = document.createElement("button");
  exportBtn.type = "button";
  exportBtn.className = "primary-export";
  exportBtn.disabled = !hasBlog;
  exportBtn.append(icon("download"), document.createTextNode(hasGeneratedImages(answer) ? "Export .zip" : "Export .md"));
  exportBtn.onclick = () =>
    exportBlogMarkdown(meta.title || chat.blogTopic || "blog", answer);

  if (chat.pending) {
    const stop = stopControl(chat);
    stop.className = "blog-stop-button";
    stop.setAttribute("aria-label", "Stop blog generation");
    actions.append(stop);
  } else {
    actions.append(copyBtn, speakBtn, exportBtn);
  }
  toolbar.append(tabs, actions);
  workspace.append(toolbar);

  const body = document.createElement("div");
  body.className = "blog-body";

  if (chat.blogTab === "workflow") {
    const wfWrap = document.createElement("div");
    wfWrap.id = "blog-workflow-live";
    wfWrap.className = "wf-wrap";
    fillBlogWorkflowContainer(wfWrap, chat, latestData, answer, meta, latestTurn, isError);
    body.append(wfWrap);
  } else if (!hasBlog) {
    const empty = document.createElement("div");
    empty.className = "blog-empty";
    const eh = document.createElement("h2");
    eh.textContent = chat.pending
      ? "Building your blog post…"
      : "Ready to write a complete blog post";
    const ep = document.createElement("p");
    ep.textContent = chat.pending
      ? "LangGraph is routing, gathering evidence, planning sections, writing in parallel, and assembling the finished article. You can watch live progress above."
      : chat.blogSourceMode === "document"
        ? "Select an uploaded or sample document above, enter a topic, and click Generate blog. Web search stays completely disabled."
        : "Enter any topic above and click Generate blog. It uses live web search to ground every claim.";
    empty.append(eh, ep);
    body.append(empty);
  } else if (chat.blogTab === "raw") {
    const pre = document.createElement("pre");
    pre.className = "blog-raw";
    pre.textContent = answer;
    body.append(pre);
  } else if (chat.blogTab === "plan") {
    const pills = document.createElement("div");
    pills.className = "blog-meta-pills";
    [
      meta.mode ? "Mode: " + meta.mode : null,
      meta.blog_kind ? "Kind: " + meta.blog_kind : null,
      meta.audience ? "Audience: " + meta.audience : null,
      meta.tone ? "Tone: " + meta.tone : null,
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
    const tasks = meta.tasks || [];
    if (!tasks.length) {
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = "No structured task plan attached to this blog.";
      body.append(note);
    } else {
      const tbl = document.createElement("table");
      tbl.className = "blog-plan-table";
      tbl.innerHTML = "<thead><tr><th>#</th><th>Section</th><th>Goal</th><th>Words</th><th>Flags</th></tr></thead>";
      const tb = document.createElement("tbody");
      tasks.forEach((t) => {
        const tr = document.createElement("tr");
        const flags = [
          t.requires_research ? "research" : "",
          t.requires_citations ? "citations" : "",
          t.requires_code ? "code" : "",
        ]
          .filter(Boolean)
          .join(", ") || "—";
        [t.id, t.title, t.goal, t.target_words, flags].forEach((val) => {
          const td = document.createElement("td");
          td.textContent = String(val ?? "");
          tr.append(td);
        });
        tb.append(tr);
      });
      tbl.append(tb);
      body.append(tbl);
    }
  } else if (chat.blogTab === "sources") {
    const src = latestData?.results || [];
    if (!src.length) {
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = "No external or document sources attached (evergreen closed_book mode or saved post).";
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
    const pills = document.createElement("div");
    pills.className = "blog-meta-pills";
    const wc = (answer.trim().match(/\S+/g) || []).length;
    [
      meta.mode ? "Mode: " + meta.mode : null,
      latestData?.model_used?.model ? "Model: " + latestData.model_used.model : null,
      meta.blog_kind ? meta.blog_kind : null,
      wc.toLocaleString() + " words",
      latestData?.results?.length ? latestData.results.length + " sources" : null,
      latestTurn?.duration ? (latestTurn.duration / 1000).toFixed(1) + "s" : null,
    ]
      .filter(Boolean)
      .forEach((txt) => {
        const sp = document.createElement("span");
        sp.className = "blog-pill";
        sp.textContent = txt;
        pills.append(sp);
      });
    body.append(pills);
    const article = document.createElement("article");
    article.className = "blog-article";
    article.innerHTML = renderMarkdownToHtml(answer);
    bindCodeBlockActions(article);
    article.querySelectorAll(".blog-document-citation").forEach(link => {
      link.onclick = event => {
        event.preventDefault();
        const sourceId = link.getAttribute("href").slice(1);
        chat.blogTab = "sources";
        renderTurns();
        requestAnimationFrame(() => document.getElementById(sourceId)?.scrollIntoView({ block: "center" }));
      };
    });
    body.append(article);
  }

  workspace.append(body);
  studio.append(workspace);
  log.append(studio);
}

