// Live LangGraph workflow graph, step log, and checkpoint inspector tab.

function deriveBlogNodeStatuses(events, meta, isPending, isError) {
  const seen = new Set((events || []).map((e) => e.node));
  const lastNonBeat = [...(events || [])].reverse().find((e) => e.node !== "heartbeat")?.node || "";
  const mode = meta?.mode || "";
  const needsResearch =
    meta?.needs_research === true ||
    seen.has("research") ||
    (mode && mode !== "closed_book" && mode !== "document");
  const researchSkipped =
    (mode === "closed_book" || mode === "document") ||
    (!needsResearch && (seen.has("orchestrator") || seen.has("worker") || seen.has("reducer") || (!isPending && !isError)));

  const statusFor = (key) => {
    if (key === "start") return (seen.size || isPending) ? "done" : "pending";
    if (key === "end") return (!isPending && !isError && seen.has("reducer")) ? "done" : (isError ? "error" : "pending");
    if (key === "generate_and_place_images" && !isPending && meta?.images_planned === 0) return "skipped";
    if (key === "research" && researchSkipped && !seen.has("research")) return "skipped";
    if (seen.has(key)) {
      if (isPending && lastNonBeat === key) return "active";
      return "done";
    }
    if (isPending) {
      if (key === "router" && lastNonBeat === "start") return "active";
      if (key === "research" && lastNonBeat === "router" && !researchSkipped) return "active";
      if (key === "orchestrator" && (lastNonBeat === "research" || (lastNonBeat === "router" && researchSkipped))) return "active";
      if (key === "worker" && lastNonBeat === "orchestrator") return "active";
      if (key === "assemble_and_persist_deck" && lastNonBeat === "worker") return "active";
      if (key === "merge_content" && lastNonBeat === "worker") return "active";
      if (key === "decide_images" && lastNonBeat === "merge_content") return "active";
      if (key === "generate_and_place_images" && lastNonBeat === "decide_images") return "active";
      if (key === "reducer" && lastNonBeat === "generate_and_place_images") return "active";
    }
    if (isError && lastNonBeat === key) return "error";
    return "pending";
  };

  return statusFor;
}

function fillBlogWorkflowContainer(container, chat, latestData, answer, meta, latestTurn, isError) {
  container.replaceChildren();
  const isPending = Boolean(chat.pending);
  const events = isPending ? (chat.workflowEvents || []) : (latestData?.workflow_events || chat.workflowEvents || []);
  const threadId = latestData?.thread_id || chat.lastThreadId || "";
  const mode = meta?.mode || (isPending ? (chat.blogSourceMode === "document" ? "document" : "routing…") : "unknown");
  const statusFor = deriveBlogNodeStatuses(events, meta, isPending, isError);

  const pills = document.createElement("div");
  pills.className = "blog-meta-pills";
  [
    threadId ? "Thread: " + threadId : null,
    "Graph: LangGraph StateGraph",
    "Checkpointer: " + (latestData?.checkpointer || chat.lastCheckpointer || "sqlite"),
    "Mode: " + mode,
    meta?.tasks_count ? meta.tasks_count + " sections" : null,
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
  flowTitle.textContent = isPending ? "Live LLM Execution Graph" : "Executed LangGraph Workflow";
  container.append(flowTitle);

  const flow = document.createElement("div");
  flow.className = "wf-flow";
  const nodes = [
    { key: "start", title: "START", sub: "Input topic" },
    { key: "router", title: "router", sub: mode === "document" ? "doc extract" : "LLM route" },
    { key: "research", title: "research", sub: "web + pack" },
    { key: "orchestrator", title: "orchestrator", sub: meta?.tasks_count ? meta.tasks_count + " tasks" : "plan outline" },
    { key: "worker", title: "worker × N", sub: "parallel write" },
    { key: "merge_content", title: "merge content", sub: "combine sections" },
    { key: "decide_images", title: "visual planner", sub: "select diagrams or images" },
    { key: "generate_and_place_images", title: "visual generation", sub: "render and place visuals" },
    { key: "reducer", title: "reducer", sub: "finalize article" },
    { key: "end", title: "END", sub: "saved .md" },
  ];
  const badgeText = {
    done: "Done",
    active: "Running",
    skipped: "Skipped",
    error: "Error",
    pending: "Pending",
  };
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
      : "No live step events captured for this blog (e.g., loaded from saved file).";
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
          "/api/threads/" + encodeURIComponent(threadId) + "/history?graph=blog&limit=20",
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

