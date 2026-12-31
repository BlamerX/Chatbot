// Two-phase Game-Based Quiz Studio UI (text-only MCQ, hints, streak HUD, auto-advance, Sources & Workflow).

function isQuizStudioChat(chat) {
  return (
    chat.task === "quiz" ||
    chat.pendingTask === "quiz" ||
    chat.isQuizChat === true ||
    (chat.turns.length > 0 && chat.turns[0].data?.task === "quiz")
  );
}

let activeQuizKeyHandler = null;
let activeQuizAdvanceTimer = null;

function clearQuizAdvanceTimer() {
  if (activeQuizAdvanceTimer !== null) {
    clearTimeout(activeQuizAdvanceTimer);
    activeQuizAdvanceTimer = null;
  }
}

function detachQuizKeyboardNav() {
  if (activeQuizKeyHandler) {
    document.removeEventListener("keydown", activeQuizKeyHandler);
    activeQuizKeyHandler = null;
  }
}

function buildQuizProgressRing(correctCount, answeredCount, totalCount) {
  const pct = totalCount > 0 ? Math.round((correctCount / totalCount) * 100) : 0;
  const r = 20;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - (totalCount > 0 ? Math.min(1, correctCount / totalCount) : 0));

  const wrap = document.createElement("div");
  wrap.className = "quiz-score-ring-wrap";
  wrap.setAttribute("aria-label", `Score: ${correctCount} of ${totalCount} correct`);

  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 52 52");
  svg.setAttribute("class", "quiz-score-ring");

  const track = document.createElementNS(ns, "circle");
  track.setAttribute("cx", "26");
  track.setAttribute("cy", "26");
  track.setAttribute("r", String(r));
  track.setAttribute("class", "quiz-ring-track");

  const fill = document.createElementNS(ns, "circle");
  fill.setAttribute("cx", "26");
  fill.setAttribute("cy", "26");
  fill.setAttribute("r", String(r));
  fill.setAttribute("class", "quiz-ring-fill");
  fill.setAttribute("stroke-dasharray", c.toFixed(2));
  fill.setAttribute("stroke-dashoffset", offset.toFixed(2));

  svg.append(track, fill);

  const label = document.createElement("span");
  label.className = "quiz-ring-label";
  label.textContent = pct + "%";

  const ringBox = document.createElement("div");
  ringBox.className = "quiz-ring-box";
  ringBox.append(svg, label);

  const textCol = document.createElement("div");
  textCol.className = "quiz-ring-meta";
  const scoreMain = document.createElement("strong");
  scoreMain.textContent = `${correctCount} / ${totalCount}`;
  const scoreSub = document.createElement("span");
  scoreSub.textContent = `${answeredCount} answered`;
  textCol.append(scoreMain, scoreSub);

  wrap.append(ringBox, textCol);
  return wrap;
}

function renderQuizCitationChips(citationIds, results, onJumpToSource) {
  const ids = Array.isArray(citationIds) ? citationIds : [];
  if (!ids.length) return null;
  const row = document.createElement("div");
  row.className = "quiz-citations";
  const lbl = document.createElement("span");
  lbl.className = "quiz-citations-label";
  lbl.textContent = "Sources:";
  row.append(lbl);

  ids.forEach((cid) => {
    const entry = Array.isArray(results) ? results.find((r) => Number(r.id) === Number(cid)) : null;
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "quiz-cite-chip";
    chip.textContent = `[${cid}]` + (entry?.source ? " " + String(entry.source).slice(0, 30) : "");
    chip.title = entry?.url && /^https?:\/\//.test(entry.url)
      ? `Inspect source [${cid}]: ${entry.url}`
      : `Inspect source [${cid}] in Sources tab`;
    chip.onclick = (e) => {
      e.stopPropagation();
      if (typeof onJumpToSource === "function") onJumpToSource(cid, entry);
    };
    row.append(chip);
  });
  return row;
}

function deriveQuizNodeStatuses(events, meta, isPending, isError) {
  const seen = new Set((events || []).map((e) => e.node));
  const lastNonBeat = [...(events || [])].reverse().find((e) => e.node !== "heartbeat")?.node || "";
  return (key) => {
    if (key === "start") return seen.size || isPending ? "done" : "pending";
    if (key === "end") {
      return !isPending && !isError && (seen.has("generate_quiz") || meta?.questions_count > 0)
        ? "done"
        : isError
          ? "error"
          : "pending";
    }
    if (seen.has(key)) {
      if (isPending && lastNonBeat === key) return "active";
      return "done";
    }
    if (isPending) {
      if (key === "retrieve" && lastNonBeat === "start") return "active";
      if (key === "generate_quiz" && lastNonBeat === "retrieve") return "active";
    }
    if (isError && lastNonBeat === key) return "error";
    return "pending";
  };
}

function fillQuizWorkflowContainer(container, chat, latestData, meta, latestTurn, isError) {
  container.replaceChildren();
  const isPending = Boolean(chat.pending);
  const events = isPending
    ? chat.workflowEvents || []
    : latestData?.workflow_events || chat.workflowEvents || [];
  const threadId = latestData?.thread_id || chat.lastThreadId || "";
  const mode = meta?.mode || chat.quizSourceMode || "web";
  const statusFor = deriveQuizNodeStatuses(events, meta, isPending, isError);

  const pills = document.createElement("div");
  pills.className = "blog-meta-pills";
  [
    threadId ? "Thread: " + threadId : null,
    "Graph: LangGraph StateGraph",
    "Checkpointer: " + (latestData?.checkpointer || chat.lastCheckpointer || "sqlite"),
    "Mode: " + mode,
    meta?.difficulty ? "Difficulty: " + meta.difficulty : null,
    meta?.questions_count ? meta.questions_count + " questions" : null,
    meta?.used_fallback ? "Offline fallback" : null,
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
  flowTitle.textContent = isPending ? "Live Quiz Studio Execution Graph" : "Executed Quiz Studio Workflow";
  container.append(flowTitle);

  const flow = document.createElement("div");
  flow.className = "wf-flow";
  const nodes = [
    { key: "start", title: "START", sub: chat.quizHistory?.length ? "Topic + missed concepts" : "Topic & options" },
    { key: "retrieve", title: "retrieve", sub: mode === "document" ? "doc hybrid search" : "web + RRF rerank" },
    { key: "generate_quiz", title: "generate_quiz", sub: meta?.used_fallback ? "fallback MCQ" : "structured MCQ + validation" },
    { key: "end", title: "END", sub: "quiz game deck" },
  ];
  const badgeText = { done: "Done", active: "Running", skipped: "Skipped", error: "Error", pending: "Pending" };
  nodes.forEach((n, idx) => {
    const st = statusFor(n.key);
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
      : "No live step events captured for this quiz.";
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
          "/api/threads/" + encodeURIComponent(threadId) + "/history?graph=quiz&limit=20",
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

function resetQuizSessionState(chat) {
  clearQuizAdvanceTimer();
  chat.quizHistory = [];
  chat.quizIndex = 0;
  chat.quizAnswers = {};
  chat.quizRetryIds = null;
  chat.quizMissedIds = [];
  chat.quizShowSummary = false;
  chat.quizHintOpen = {};
  chat.quizHintsUsedIds = {};
  chat.quizScore = 0;
  chat.quizStreak = 0;
  chat.quizBestStreak = 0;
  chat.quizToast = null;
}

function renderQuizStudio(chat, log) {
  detachQuizKeyboardNav();
  chat.isQuizChat = true;
  if (!chat.quizSourceMode) chat.quizSourceMode = "web";
  if (!chat.quizNumQuestions) chat.quizNumQuestions = 8;
  if (!chat.quizDifficulty) chat.quizDifficulty = "medium";
  if (!chat.quizTab || chat.quizTab === "flashcards" || chat.quizTab === "cheatsheet") {
    chat.quizTab = "quiz";
  }
  if (typeof chat.quizIndex !== "number") chat.quizIndex = 0;
  if (!chat.quizAnswers || typeof chat.quizAnswers !== "object") chat.quizAnswers = {};
  if (!Array.isArray(chat.quizMissedIds)) chat.quizMissedIds = [];
  if (typeof chat.quizShowSummary !== "boolean") chat.quizShowSummary = false;
  if (!chat.quizHintOpen || typeof chat.quizHintOpen !== "object") chat.quizHintOpen = {};
  if (!chat.quizHintsUsedIds || typeof chat.quizHintsUsedIds !== "object") chat.quizHintsUsedIds = {};
  if (typeof chat.quizScore !== "number") chat.quizScore = 0;
  if (typeof chat.quizStreak !== "number") chat.quizStreak = 0;
  if (typeof chat.quizBestStreak !== "number") chat.quizBestStreak = 0;

  const studio = document.createElement("div");
  studio.className = "blog-studio quiz-studio";

  const latestTurn = chat.turns.length ? chat.turns[chat.turns.length - 1] : null;
  const latestData = latestTurn ? latestTurn.data : null;
  const answer = latestData ? latestData.answer || "" : "";
  const isError = answer.startsWith("Error:");
  const hasQuiz = Boolean(latestData && !isError && latestData.quiz_meta);
  const meta = latestData?.quiz_meta || {};
  const allQuestions = Array.isArray(meta.questions) ? meta.questions : [];
  const results = Array.isArray(latestData?.results) ? latestData.results : [];

  const jumpToSource = (cid) => {
    clearQuizAdvanceTimer();
    chat.quizToast = null;
    chat.quizTab = "sources";
    chat.quizHighlightSourceId = Number(cid);
    renderTurns();
    requestAnimationFrame(() => {
      const target = document.getElementById("source-quiz-" + cid);
      if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  };

  const runQuizWithOptions = async (topicText, docKey, btnEl, practice = null) => {
    const queryText = (topicText || "").trim();
    if (chat.pending) {
      el("status").textContent = "This quiz is already generating — open Quiz studio for a new one.";
      return;
    }
    if (!queryText) {
      el("status").textContent = "Enter a quiz topic first.";
      return;
    }
    if (!practice) chat.quizTopic = queryText;
    chat.task = "quiz";
    chat.isQuizChat = true;
    let docPayload = [];
    if (chat.quizSourceMode === "document") {
      const key = docKey || chat.quizDocKey || "";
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
            btnEl.textContent = "Start quiz game";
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
        task: "quiz",
        quiz_options: {
          source_mode: chat.quizSourceMode,
          num_questions: Number(chat.quizNumQuestions) || 8,
          difficulty: chat.quizDifficulty || "medium",
          missed_concepts: practice?.concepts || [],
        },
      },
      sourceCount: docPayload.length,
      web: chat.quizSourceMode === "web",
      voiceNext: false,
    };
    const history = practice ? [...(chat.quizHistory || []), practice.stats] : [];
    const bestStreak = practice ? chat.quizBestStreak : 0;
    const ongoingStreak = practice ? chat.quizStreak : 0;
    chat.turns = [];
    resetQuizSessionState(chat);
    chat.quizHistory = history;
    chat.quizBestStreak = bestStreak;
    chat.quizStreak = ongoingStreak;
    chat.quizTab = "workflow";
    runQueuedOrNew(chat, job).then(() => {
      const completed = chat.turns.at(-1)?.data;
      if (completed && completed.quiz_meta && !(completed.answer || "").startsWith("Error:")) {
        chat.quizTab = "quiz";
      }
      if (conversations[active] === chat) renderTurns();
    });
  };

  // Phase 1 — Collect topic & game configuration
  if (!hasQuiz && !chat.pending && !isError) {
    clearQuizAdvanceTimer();
    const empty = document.createElement("div");
    empty.className = "chat-empty welcome task-welcome";
    empty.style.margin = "auto";
    const mark = document.createElement("div");
    mark.className = "welcome-mark";
    mark.append(icon("quiz"));
    const heading = document.createElement("h1");
    heading.textContent = "Quiz studio";
    const desc = document.createElement("p");
    desc.textContent =
      chat.quizSourceMode === "document"
        ? "Enter a topic to play a grounded, text-only multiple-choice quiz with hints, streaks, and instant feedback from your document."
        : "Enter a topic to play a grounded, text-only multiple-choice quiz with hints, streaks, and instant feedback from live web sources.";
    empty.append(mark, heading, desc);

    const row1 = document.createElement("div");
    row1.className = "analysis-controls";
    row1.style.flexWrap = "wrap";
    row1.style.marginTop = "12px";

    const topicInput = document.createElement("input");
    topicInput.type = "text";
    topicInput.className = "blog-topic-input";
    topicInput.style.maxWidth = "460px";
    topicInput.placeholder = "Enter quiz topic (required)…";
    topicInput.value = chat.quizTopic || "";
    topicInput.oninput = () => {
      chat.quizTopic = topicInput.value;
    };
    row1.append(topicInput);
    empty.append(row1);

    const row2 = document.createElement("div");
    row2.className = "analysis-controls";
    row2.style.flexWrap = "wrap";
    row2.style.marginTop = "10px";

    const sourceSel = document.createElement("select");
    sourceSel.className = "mode-control";
    sourceSel.setAttribute("aria-label", "Quiz source mode");
    [
      ["document", "Document only"],
      ["web", "Web search"],
    ].forEach(([val, lbl]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      if (chat.quizSourceMode === val) o.selected = true;
      sourceSel.append(o);
    });
    sourceSel.onchange = () => {
      chat.quizSourceMode = sourceSel.value;
      renderTurns();
    };

    const diffSel = document.createElement("select");
    diffSel.className = "mode-control";
    diffSel.setAttribute("aria-label", "Quiz difficulty");
    [
      ["easy", "Easy"],
      ["medium", "Medium"],
      ["hard", "Hard"],
    ].forEach(([val, lbl]) => {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      if (chat.quizDifficulty === val) o.selected = true;
      diffSel.append(o);
    });
    diffSel.onchange = () => {
      chat.quizDifficulty = diffSel.value;
    };

    const countSel = document.createElement("select");
    countSel.className = "mode-control";
    countSel.setAttribute("aria-label", "Number of questions");
    for (let n = 4; n <= 15; n++) {
      const o = document.createElement("option");
      o.value = String(n);
      o.textContent = n + " questions";
      if (Number(chat.quizNumQuestions) === n) o.selected = true;
      countSel.append(o);
    }
    countSel.onchange = () => {
      chat.quizNumQuestions = Number(countSel.value);
    };

    row2.append(sourceSel, diffSel, countSel);
    empty.append(row2);

    let docKeyRef = null;
    if (chat.quizSourceMode === "document") {
      const docRow = document.createElement("div");
      docRow.className = "analysis-controls";
      docRow.style.flexWrap = "wrap";
      docRow.style.marginTop = "10px";

      const docPick = document.createElement("select");
      docPick.className = "mode-control";
      docPick.setAttribute("aria-label", "Select document for quiz");
      const ph = document.createElement("option");
      ph.value = "";
      ph.textContent = "Choose document…";
      docPick.append(ph);
      documents.forEach((d, idx) => {
        const o = document.createElement("option");
        o.value = "chat:" + idx;
        o.textContent = d.name + " (uploaded)";
        if (chat.quizDocKey === "chat:" + idx) o.selected = true;
        docPick.append(o);
      });
      sampleCatalog.forEach((s) => {
        const o = document.createElement("option");
        o.value = "sample:" + s.name;
        o.textContent = s.name + " (sample)";
        if (chat.quizDocKey === "sample:" + s.name) o.selected = true;
        docPick.append(o);
      });
      if (!chat.quizDocKey && documents.length) {
        chat.quizDocKey = "chat:0";
        docPick.value = "chat:0";
      }
      docKeyRef = docPick;
      docPick.onchange = () => {
        chat.quizDocKey = docPick.value;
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
          chat.quizDocKey = "chat:" + (documents.length - 1);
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
    runBtn.textContent = "Start quiz game";
    runBtn.onclick = () =>
      runQuizWithOptions(topicInput.value, docKeyRef ? docKeyRef.value : chat.quizDocKey, runBtn);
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

  // Phase 2 — Progress / Error banner & Game Workspace
  if (isError) {
    const errHeader = document.createElement("div");
    errHeader.className = "blog-studio-header";
    const retryRow = document.createElement("div");
    retryRow.className = "blog-controls-row";
    const topicInput = document.createElement("input");
    topicInput.type = "text";
    topicInput.className = "blog-topic-input";
    topicInput.value = chat.quizTopic || "";
    topicInput.placeholder = "Quiz topic…";
    topicInput.oninput = () => {
      chat.quizTopic = topicInput.value;
    };
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "blog-generate-btn";
    retryBtn.textContent = "Retry quiz";
    retryBtn.onclick = () => runQuizWithOptions(topicInput.value, chat.quizDocKey || "", retryBtn);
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
      (chat.quizSourceMode === "document"
        ? "Extracting key passages from document…"
        : "Searching the web for grounded evidence…");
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
  toolbar.className = "blog-toolbar quiz-no-print";

  const tabs = document.createElement("div");
  tabs.className = "blog-tabs";
  const tabDefs = [
    ["quiz", "Quiz" + (allQuestions.length ? ` (${allQuestions.length})` : "")],
    ["sources", "Sources" + (results.length ? ` (${results.length})` : "")],
    ["workflow", "Workflow"],
  ];
  tabDefs.forEach(([key, label]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "blog-tab" + (chat.quizTab === key ? " active" : "");
    btn.textContent = label;
    btn.onclick = () => {
      clearQuizAdvanceTimer();
      chat.quizToast = null;
      chat.quizTab = key;
      renderTurns();
    };
    tabs.append(btn);
  });

  const actions = document.createElement("div");
  actions.className = "blog-export-actions";
  if (chat.pending) {
    const stop = stopControl(chat);
    stop.className = "blog-stop-button";
    stop.setAttribute("aria-label", "Stop quiz generation");
    actions.append(stop);
  } else {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.disabled = !hasQuiz;
    copyBtn.append(icon("copy"), document.createTextNode("Copy"));
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(answer);
        el("status").textContent = "Quiz answer key copied.";
      } catch {
        el("status").textContent = "Clipboard unavailable.";
      }
    };

    const newBtn = document.createElement("button");
    newBtn.type = "button";
    newBtn.textContent = "New topic";
    newBtn.onclick = () => {
      chat.turns = [];
      resetQuizSessionState(chat);
      renderTurns();
    };

    actions.append(copyBtn, newBtn);
  }

  toolbar.append(tabs, actions);
  workspace.append(toolbar);

  const body = document.createElement("div");
  body.className = "blog-body quiz-body";

  if (chat.quizTab === "workflow") {
    const wfWrap = document.createElement("div");
    wfWrap.id = "quiz-workflow-live";
    wfWrap.className = "wf-wrap";
    fillQuizWorkflowContainer(wfWrap, chat, latestData, meta, latestTurn, isError);
    body.append(wfWrap);
  } else if (!hasQuiz) {
    const empty = document.createElement("div");
    empty.className = "blog-empty";
    const eh = document.createElement("h2");
    eh.textContent = chat.pending ? "Building your quiz game…" : "Ready to play a quiz";
    const ep = document.createElement("p");
    ep.textContent = chat.pending
      ? "LangGraph is retrieving grounded passages and crafting multiple-choice questions with hints."
      : "Enter a topic to launch a text-only quiz game.";
    empty.append(eh, ep);
    body.append(empty);
  } else if (chat.quizTab === "sources") {
    const srcWrap = document.createElement("div");
    srcWrap.className = "quiz-sources-wrap";

    const sHead = document.createElement("div");
    sHead.className = "quiz-cs-head";
    const sCol = document.createElement("div");
    const h2 = document.createElement("h2");
    h2.textContent = meta.title || chat.quizTopic || "Quiz Sources";
    const sumP = document.createElement("p");
    sumP.className = "quiz-cs-summary";
    sumP.textContent = meta.summary || "";
    sCol.append(h2, sumP);
    const printBtn = document.createElement("button");
    printBtn.type = "button";
    printBtn.className = "quiz-secondary-btn quiz-no-print";
    printBtn.textContent = "Print sources & key";
    printBtn.onclick = () => window.print();
    sHead.append(sCol, printBtn);
    srcWrap.append(sHead);

    const sh = document.createElement("h3");
    sh.className = "wf-section-title";
    sh.textContent = `Cited Sources (${results.length})`;
    srcWrap.append(sh);
    if (!results.length) {
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = "No external or document sources attached.";
      srcWrap.append(note);
    } else {
      const list = document.createElement("div");
      list.className = "blog-source-list";
      results.forEach((s) => {
        const card = document.createElement("div");
        card.className = "blog-source-card quiz-wrap-box" + (Number(chat.quizHighlightSourceId) === Number(s.id) ? " is-highlighted" : "");
        card.id = "source-quiz-" + s.id;
        const head = document.createElement("div");
        head.className = "quiz-src-head";
        const num = document.createElement("span");
        num.className = "quiz-src-num";
        num.textContent = `[${s.id}]`;
        head.append(num);
        if (s.url && /^https?:\/\//.test(s.url)) {
          const a = document.createElement("a");
          a.href = s.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = s.source || s.url;
          head.append(a);
        } else {
          const st = document.createElement("strong");
          st.textContent = s.source || "Document excerpt";
          head.append(st);
        }
        const p = document.createElement("p");
        p.textContent = (s.provider ? s.provider + " · " : "") + (s.text || "");
        card.append(head, p);
        list.append(card);
      });
      srcWrap.append(list);
    }

    if (allQuestions.length) {
      const qh = document.createElement("h3");
      qh.className = "wf-section-title";
      qh.textContent = "Answer Key";
      srcWrap.append(qh);
      const letters = ["A", "B", "C", "D"];
      const akList = document.createElement("div");
      akList.className = "quiz-ak-list";
      allQuestions.forEach((q) => {
        const card = document.createElement("div");
        card.className = "quiz-ak-card quiz-wrap-box";
        const top = document.createElement("div");
        top.className = "quiz-ak-top";
        const qTitle = document.createElement("strong");
        qTitle.textContent = `Q${q.id}. ${q.question}`;
        const tag = document.createElement("span");
        tag.className = "quiz-tag-badge";
        tag.textContent = q.topic_tag || "Core";
        top.append(qTitle, tag);
        const ansLine = document.createElement("div");
        ansLine.className = "quiz-ak-ans";
        ansLine.textContent = `Answer: ${letters[q.correct_index]}) ${q.options[q.correct_index]}`;
        const expLine = document.createElement("p");
        expLine.textContent = q.explanation;
        card.append(top, ansLine, expLine);
        const cites = renderQuizCitationChips(q.citation_ids, results, jumpToSource);
        if (cites) card.append(cites);
        akList.append(card);
      });
      srcWrap.append(akList);
    }
    body.append(srcWrap);
  } else {
    // Pure Game-Based MCQ Board
    const activeSet =
      Array.isArray(chat.quizRetryIds) && chat.quizRetryIds.length
        ? allQuestions.filter((q) => chat.quizRetryIds.includes(q.id))
        : allQuestions;
    const totalQ = activeSet.length;
    const answeredCount = activeSet.filter((q) => chat.quizAnswers[q.id] !== undefined).length;
    const correctCount = activeSet.filter(
      (q) => chat.quizAnswers[q.id] === q.correct_index,
    ).length;
    const missedQuestions = activeSet.filter(
      (q) => chat.quizAnswers[q.id] !== undefined && chat.quizAnswers[q.id] !== q.correct_index,
    );
    const hintsUsedCount = Object.keys(chat.quizHintsUsedIds).length;
    const prior = (chat.quizHistory || []).reduce((sum, round) => ({
      answered: sum.answered + round.answered, correct: sum.correct + round.correct,
      hints: sum.hints + round.hints,
    }), { answered: 0, correct: 0, hints: 0 });
    const totalAnswered = prior.answered + answeredCount;
    const totalCorrect = prior.correct + correctCount;
    const totalHints = prior.hints + hintsUsedCount;
    const safeIdx = Math.max(0, Math.min(chat.quizIndex, Math.max(0, totalQ - 1)));
    chat.quizIndex = safeIdx;

    const header = document.createElement("div");
    header.className = "quiz-header";
    const titleCol = document.createElement("div");
    titleCol.className = "quiz-wrap-box";
    const h2 = document.createElement("h2");
    h2.textContent = meta.title || chat.quizTopic || "Quiz";
    const sub = document.createElement("p");
    sub.className = "muted";
    sub.textContent =
      (Array.isArray(chat.quizRetryIds) && chat.quizRetryIds.length
        ? `Missed round · ${totalQ} question(s)`
        : `${meta.difficulty || "medium"} · ${meta.mode || "document"} mode`) +
      (meta.used_fallback ? " · offline fallback" : "");
    titleCol.append(h2, sub);
    header.append(titleCol, buildQuizProgressRing(correctCount, answeredCount, totalQ));
    body.append(header);

    // Live Game HUD: Score, Streak, Hints Used, Progress (Q X / N)
    const hud = document.createElement("div");
    hud.className = "quiz-hud";
    [
      ["Score", `${totalCorrect} / ${totalAnswered}`, "is-score"],
      ["Streak", `${chat.quizStreak}` + (chat.quizBestStreak > 0 ? ` (best ${chat.quizBestStreak})` : ""), "is-streak"],
      ["Hints used", `${totalHints}`, "is-hint"],
      ["Progress", chat.quizShowSummary ? `Done (${totalQ} / ${totalQ})` : `Q ${safeIdx + 1} / ${totalQ}`, "is-prog"],
    ].forEach(([lbl, val, cls]) => {
      const stat = document.createElement("div");
      stat.className = "quiz-hud-stat " + cls;
      const k = document.createElement("span");
      k.className = "quiz-hud-label";
      k.textContent = lbl;
      const v = document.createElement("strong");
      v.className = "quiz-hud-value";
      v.textContent = val;
      stat.append(k, v);
      hud.append(stat);
    });
    body.append(hud);

    if (meta.used_fallback) {
      const banner = document.createElement("div");
      banner.className = "quiz-fallback-banner quiz-wrap-box";
      banner.textContent = "Offline fallback deck built strictly from your retrieved passages (LLM provider unavailable).";
      body.append(banner);
    }

    const progTrack = document.createElement("div");
    progTrack.className = "quiz-progress-track";
    const progFill = document.createElement("i");
    progFill.style.width = totalQ > 0 ? Math.round((answeredCount / totalQ) * 100) + "%" : "0%";
    progTrack.append(progFill);
    body.append(progTrack);

    if (chat.quizShowSummary && totalQ > 0) {
      clearQuizAdvanceTimer();
      const scorecard = document.createElement("section");
      scorecard.className = "quiz-summary-card quiz-wrap-box";
      const pct = Math.round((correctCount / totalQ) * 100);
      const sHead = document.createElement("h3");
      sHead.textContent =
        pct >= 80 ? "Champion round!" : pct >= 50 ? "Solid run!" : "Warm-up complete!";
      const sSub = document.createElement("p");
      sSub.textContent = `Final score: ${correctCount} / ${totalQ} (${pct}%). ${missedQuestions.length} missed.`;
      scorecard.append(sHead, sSub);

      const grid = document.createElement("div");
      grid.className = "quiz-scorecard-grid";
      [
        ["Score", `${correctCount} / ${totalQ} (${pct}%)`],
        ["Best Streak", `${chat.quizBestStreak}`],
        ["Hints Used", `${hintsUsedCount}`],
        ["Missed", `${missedQuestions.length}`],
      ].forEach(([lbl, val]) => {
        const box = document.createElement("div");
        box.className = "quiz-scorecard-stat";
        const k = document.createElement("span");
        k.textContent = lbl;
        const v = document.createElement("strong");
        v.textContent = val;
        box.append(k, v);
        grid.append(box);
      });
      scorecard.append(grid);
      const cumulative = document.createElement("p");
      cumulative.textContent = `All rounds: ${totalAnswered} answered · ${totalCorrect} correct · ${totalAnswered - totalCorrect} wrong · ${totalHints} hints used · best streak ${chat.quizBestStreak}.`;
      scorecard.append(cumulative);
      const rewards = [[3, "Bronze"], [5, "Silver"], [10, "Gold"]].filter(([n]) => chat.quizBestStreak >= n);
      if (rewards.length) {
        const badges = document.createElement("div");
        badges.className = "quiz-rewards";
        rewards.forEach(([count, name]) => {
          const badge = document.createElement("span");
          badge.textContent = `${name} · ${count} correct in a row`;
          badges.append(badge);
        });
        scorecard.append(badges);
      }

      const sBtns = document.createElement("div");
      sBtns.className = "quiz-summary-actions";
      if (missedQuestions.length > 0) {
        const retryMissedBtn = document.createElement("button");
        retryMissedBtn.type = "button";
        retryMissedBtn.className = "blog-generate-btn";
        retryMissedBtn.textContent = `Generate practice quiz (${missedQuestions.length} missed)`;
        retryMissedBtn.onclick = () => runQuizWithOptions(chat.quizTopic, chat.quizDocKey, retryMissedBtn, {
          concepts: missedQuestions.map((q) => ({ question: q.question, topic: q.topic_tag,
            chosen: q.options[chat.quizAnswers[q.id]], correct: q.options[q.correct_index], explanation: q.explanation })),
          stats: { answered: answeredCount, correct: correctCount, hints: hintsUsedCount },
        });
        sBtns.append(retryMissedBtn);
      }

      const restartBtn = document.createElement("button");
      restartBtn.type = "button";
      restartBtn.className = "quiz-secondary-btn";
      restartBtn.textContent = "Play again";
      restartBtn.onclick = () => {
        resetQuizSessionState(chat);
        renderTurns();
      };
      sBtns.append(restartBtn);

      const srcBtn = document.createElement("button");
      srcBtn.type = "button";
      srcBtn.className = "quiz-secondary-btn";
      srcBtn.textContent = "View sources & key";
      srcBtn.onclick = () => {
        chat.quizTab = "sources";
        renderTurns();
      };
      sBtns.append(srcBtn);

      scorecard.append(sBtns);

      if (missedQuestions.length > 0) {
        const missList = document.createElement("div");
        missList.className = "quiz-missed-list";
        const mh = document.createElement("h4");
        mh.textContent = "Missed Questions Review";
        missList.append(mh);
        const letters = ["A", "B", "C", "D"];
        missedQuestions.forEach((q) => {
          const item = document.createElement("div");
          item.className = "quiz-missed-item quiz-wrap-box";
          const qt = document.createElement("strong");
          qt.textContent = `Q${q.id}. ${q.question}`;
          const ans = document.createElement("div");
          ans.className = "quiz-ak-ans";
          ans.textContent = `Correct: ${letters[q.correct_index]}) ${q.options[q.correct_index]}`;
          const exp = document.createElement("p");
          exp.textContent = q.explanation;
          item.append(qt, ans, exp);
          const cites = renderQuizCitationChips(q.citation_ids, results, jumpToSource);
          if (cites) item.append(cites);
          missList.append(item);
        });
        scorecard.append(missList);
      }
      body.append(scorecard);
    } else if (totalQ > 0) {
      const q = activeSet[safeIdx];
      const chosen = chat.quizAnswers[q.id];
      const isAnswered = chosen !== undefined;
      const isCorrect = isAnswered && chosen === q.correct_index;
      const isLast = safeIdx >= totalQ - 1;
      const letters = ["A", "B", "C", "D"];
      const hintOpen = Boolean(chat.quizHintOpen[q.id]);

      const chooseOption = (idx) => {
        if (chat.quizAnswers[q.id] !== undefined) return;
        clearQuizAdvanceTimer();
        chat.quizAnswers[q.id] = idx;
        if (idx === q.correct_index) {
          chat.quizScore += 1;
          chat.quizStreak += 1;
          if (chat.quizStreak > chat.quizBestStreak) chat.quizBestStreak = chat.quizStreak;
          chat.quizMissedIds = chat.quizMissedIds.filter((id) => id !== q.id);
          const milestone = { 3: "Bronze", 5: "Silver", 10: "Gold" }[chat.quizStreak];
          chat.quizToast = milestone
            ? `Reward unlocked: ${milestone}! ${chat.quizStreak} correct in a row.`
            : chat.quizStreak >= 2
              ? `✓ Correct! Streak ×${chat.quizStreak} — next question…`
              : isLast
                ? "✓ Correct! Showing scorecard…"
                : "✓ Correct! Advancing…";
          renderTurns();
          activeQuizAdvanceTimer = setTimeout(() => {
            activeQuizAdvanceTimer = null;
            if (conversations[active] !== chat || chat.quizTab !== "quiz") return;
            chat.quizToast = null;
            if (isLast) {
              chat.quizShowSummary = true;
            } else {
              chat.quizIndex = safeIdx + 1;
            }
            renderTurns();
          }, milestone ? 1800 : 950);
        } else {
          chat.quizStreak = 0;
          chat.quizToast = null;
          if (!chat.quizMissedIds.includes(q.id)) chat.quizMissedIds.push(q.id);
          renderTurns();
        }
      };

      const card = document.createElement("section");
      card.className = "quiz-question-card quiz-wrap-box";

      const metaRow = document.createElement("div");
      metaRow.className = "quiz-q-meta";
      const metaLeft = document.createElement("div");
      metaLeft.className = "quiz-q-meta-left";
      const qNum = document.createElement("span");
      qNum.className = "quiz-q-num";
      qNum.textContent = `Q ${safeIdx + 1} / ${totalQ}`;
      const tag = document.createElement("span");
      tag.className = "quiz-tag-badge";
      tag.textContent = q.topic_tag || "Core Concept";
      metaLeft.append(qNum, tag);

      const hintBtn = document.createElement("button");
      hintBtn.type = "button";
      hintBtn.className = "quiz-hint-btn" + (hintOpen ? " is-open" : "");
      hintBtn.setAttribute("aria-expanded", String(hintOpen));
      hintBtn.textContent = hintOpen ? "Hide hint" : "Show hint";
      hintBtn.onclick = () => {
        const nextOpen = !chat.quizHintOpen[q.id];
        chat.quizHintOpen[q.id] = nextOpen;
        if (nextOpen && !chat.quizHintsUsedIds[q.id]) {
          chat.quizHintsUsedIds[q.id] = true;
        }
        renderTurns();
      };

      metaRow.append(metaLeft, hintBtn);

      const qText = document.createElement("h3");
      qText.className = "quiz-q-text quiz-wrap-box";
      qText.textContent = q.question;

      card.append(metaRow, qText);

      if (hintOpen && q.hint) {
        const hintBox = document.createElement("div");
        hintBox.className = "quiz-hint-box quiz-wrap-box";
        const hl = document.createElement("strong");
        hl.textContent = "Hint: ";
        hintBox.append(hl, document.createTextNode(q.hint));
        card.append(hintBox);
      }

      if (chat.quizToast) {
        const toast = document.createElement("div");
        toast.className = "quiz-toast quiz-wrap-box" + ([3, 5, 10].includes(chat.quizStreak) ? " is-reward" : "");
        toast.setAttribute("role", "status");
        toast.textContent = chat.quizToast;
        card.append(toast);
      }

      const optList = document.createElement("div");
      optList.className = "quiz-options";
      q.options.forEach((optText, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "quiz-option quiz-wrap-box";
        if (isAnswered) {
          btn.disabled = true;
          if (idx === q.correct_index) btn.classList.add("is-correct");
          else if (idx === chosen && chosen !== q.correct_index) btn.classList.add("is-wrong");
          else btn.classList.add("is-dim");
        }
        const badge = document.createElement("span");
        badge.className = "quiz-opt-letter";
        badge.textContent = letters[idx];
        const span = document.createElement("span");
        span.className = "quiz-opt-text quiz-wrap-box";
        span.textContent = optText;
        btn.append(badge, span);
        btn.onclick = () => chooseOption(idx);
        optList.append(btn);
      });
      card.append(optList);

      if (isAnswered && !isCorrect) {
        const expBox = document.createElement("div");
        expBox.className = "quiz-explanation is-wrong quiz-wrap-box";
        const expTitle = document.createElement("strong");
        expTitle.textContent = `✗ Incorrect — correct answer is ${letters[q.correct_index]}.`;
        const expText = document.createElement("p");
        expText.textContent = q.explanation;
        expBox.append(expTitle, expText);
        const cites = renderQuizCitationChips(q.citation_ids, results, jumpToSource);
        if (cites) expBox.append(cites);
        card.append(expBox);
      }

      const navRow = document.createElement("div");
      navRow.className = "quiz-nav-row";
      const prevBtn = document.createElement("button");
      prevBtn.type = "button";
      prevBtn.className = "quiz-secondary-btn";
      prevBtn.textContent = "← Previous";
      prevBtn.disabled = safeIdx <= 0;
      prevBtn.onclick = () => {
        clearQuizAdvanceTimer();
        chat.quizToast = null;
        if (chat.quizIndex > 0) {
          chat.quizIndex--;
          renderTurns();
        }
      };

      const rightBtns = document.createElement("div");
      rightBtns.className = "quiz-nav-right";

      const nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "blog-generate-btn";
      nextBtn.textContent = isLast ? "Finish & Scorecard" : "Next →";
      nextBtn.disabled = !isAnswered;
      nextBtn.onclick = () => {
        if (!isAnswered) return;
        clearQuizAdvanceTimer();
        chat.quizToast = null;
        if (isLast) {
          chat.quizShowSummary = true;
        } else {
          chat.quizIndex++;
        }
        renderTurns();
      };
      rightBtns.append(nextBtn);
      navRow.append(prevBtn, rightBtns);
      card.append(navRow);
      body.append(card);

      activeQuizKeyHandler = (e) => {
        if (conversations[active] !== chat || chat.quizTab !== "quiz" || chat.quizShowSummary) return;
        const tagName = (e.target?.tagName || "").toLowerCase();
        if (tagName === "input" || tagName === "textarea" || tagName === "select") return;
        if (!isAnswered && ["1", "2", "3", "4"].includes(e.key)) {
          e.preventDefault();
          chooseOption(Number(e.key) - 1);
        } else if (e.key === "h" || e.key === "H") {
          e.preventDefault();
          hintBtn.click();
        } else if (isAnswered && (e.key === "ArrowRight" || e.key === "Enter")) {
          e.preventDefault();
          nextBtn.click();
        } else if (e.key === "ArrowLeft" && chat.quizIndex > 0) {
          e.preventDefault();
          prevBtn.click();
        }
      };
      document.addEventListener("keydown", activeQuizKeyHandler);
    }
  }

  workspace.append(body);
  studio.append(workspace);
  log.append(studio);
}
