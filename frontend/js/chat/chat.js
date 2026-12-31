// Main chat renderer, task activation, tool menus, and query execution.

function renderTurns(preserveScroll = false) {
  const chat = conversations[active];
  const log = el("answer");
  const prevScrollTop = log.scrollTop;
  log.replaceChildren();
  const blogStudio = isBlogStudioChat(chat);
  const slideStudio = typeof isSlideDeckStudioChat === "function" && isSlideDeckStudioChat(chat);
  const quizStudio = typeof isQuizStudioChat === "function" && isQuizStudioChat(chat);
  const chatcard = document.querySelector(".chatcard");
  chatcard.classList.toggle("blog-studio-mode", blogStudio || slideStudio || quizStudio);
  if (blogStudio) {
    chatcard.classList.remove("empty-chat");
    renderBlogStudio(chat, log);
    return;
  }
  if (slideStudio) {
    chatcard.classList.remove("empty-chat");
    renderSlideDeckStudio(chat, log);
    return;
  }
  if (quizStudio) {
    chatcard.classList.remove("empty-chat");
    renderQuizStudio(chat, log);
    return;
  }
  const isEmpty = !chat.turns.length && !chat.pendingQuery;
  chatcard.classList.toggle("empty-chat", isEmpty);
  if (isEmpty && chat.task) {
    const empty = document.createElement("div");
    empty.className = "chat-empty welcome task-welcome";
    const compare = chat.task === "compare";
    const blog = chat.task === "blog";
    const mark = document.createElement("div");
    mark.className = "welcome-mark";
    mark.append(icon(compare ? "compare" : blog ? "blog" : "summarize"));
    const heading = document.createElement("h1");
    heading.textContent = compare
      ? "Compare documents"
      : blog
        ? "Blog writer"
        : "Summarize documents";
    const text = document.createElement("p");
    text.textContent = compare
      ? "Select at least two documents to compare prominent topics and supporting excerpts."
      : blog
        ? "Standalone agentic writer — does not fetch or cite your uploaded documents. Enter a topic, tone, and length to plan a post."
        : "Select one or more documents to extract their key passages.";
    empty.append(mark, heading, text);
    if (!blog) {
      const picker = document.createElement("div");
      picker.className = "analysis-documents";
      documents.forEach((doc) => {
        const wrap = document.createElement("div");
        wrap.className = "analysis-doc-wrap";
        const row = document.createElement("label");
        row.className = "analysis-doc";
        const check = document.createElement("input");
        check.type = "checkbox";
        check.checked = doc.selected;
        check.onchange = () => {
          doc.selected = check.checked;
          renderDocs();
          renderTurns();
        };
        const name = document.createElement("span");
        name.textContent = doc.name;
        row.append(check, name);
        const viewBtn = document.createElement("button");
        viewBtn.type = "button";
        viewBtn.className = "doc-view-btn";
        viewBtn.textContent = "View";
        viewBtn.setAttribute("aria-label", "View " + doc.name);
        viewBtn.onclick = () => openDocViewer(documents.indexOf(doc));
        wrap.append(row, viewBtn);
        picker.append(wrap);
      });
      empty.append(picker);
    }
    const controls = document.createElement("div");
    controls.className = "analysis-controls";
    if (!blog) {
      const add = document.createElement("button");
      add.type = "button";
      add.textContent = "Add documents";
      add.onclick = () => {
        toggleTools(true);
        el("docs").closest("details").open = true;
      };
      controls.append(add);
    }
    const run = document.createElement("button");
    run.type = "button";
    run.textContent = compare
      ? "Compare selected"
      : blog
        ? "Generate draft"
        : "Summarize selected";
    run.disabled = blog
      ? false
      : documents.filter((d) => d.selected).length < (compare ? 2 : 1);
    run.onclick = () => {
      if (blog) {
        el("query").value =
          el("query").value.trim() || "Write a technical blog post outline";
      } else {
        el("query").value = compare
          ? "Compare the selected documents"
          : "Summarize the selected documents";
      }
      el("ask").click();
    };
    controls.append(run);
    if (blog) {
      const opts = document.createElement("div");
      opts.className = "analysis-controls";
      opts.style.marginTop = "10px";
      opts.style.flexWrap = "wrap";
      const topic = document.createElement("input");
      topic.type = "text";
      topic.className = "mode-control";
      topic.style.maxWidth = "260px";
      topic.style.flex = "1";
      topic.placeholder = "Blog topic or headline…";
      topic.value = chat.blogTopic || "";
      topic.oninput = () => {
        chat.blogTopic = topic.value;
        el("query").value = topic.value;
        updateCount();
      };
      const tone = document.createElement("select");
      tone.className = "mode-control";
      tone.setAttribute("aria-label", "Blog tone");
      ["Clear & technical", "Executive brief", "Storytelling", "Conversational", "Professional"].forEach(
        (label) => {
          const o = document.createElement("option");
          o.value = label;
          o.textContent = label;
          if ((chat.blogTone || "Clear & technical") === label)
            o.selected = true;
          tone.append(o);
        },
      );
      tone.onchange = () => {
        chat.blogTone = tone.value;
      };
      const length = document.createElement("select");
      length.className = "mode-control";
      length.setAttribute("aria-label", "Draft length");
      [
        ["short", "Short (~300w)"],
        ["medium", "Medium (~600w)"],
        ["long", "Long (~1,000w)"],
      ].forEach(([val, label]) => {
        const o = document.createElement("option");
        o.value = val;
        o.textContent = label;
        if ((chat.blogLength || "medium") === val) o.selected = true;
        length.append(o);
      });
      length.onchange = () => {
        chat.blogLength = length.value;
      };
      opts.append(topic, tone, length);
      empty.append(opts);
    }
    empty.append(controls);
    log.append(empty);
    return;
  }
  if (isEmpty) {
    const empty = document.createElement("div");
    empty.className = "chat-empty welcome";
    const mark = document.createElement("div");
    mark.className = "welcome-mark";
    mark.textContent = "Q";
    const title = document.createElement("h1");
    title.textContent = "What would you like to explore?";
    const desc = document.createElement("p");
    desc.textContent =
      "Ask a question about your documents, search the web, or bring in a previous conversation.";
    empty.append(mark, title, desc);
    const suggestions = document.createElement("div");
    suggestions.className = "starter-list";
    [
      "How does hybrid search improve RAG?",
      "Compare the main findings across my documents",
      "Summarize my documents into key takeaways",
      "Provide a sample code to add two numbers in Python",
    ].forEach((text) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "starter";
      button.textContent = text;
      button.onclick = () => {
        if (text.startsWith("Compare")) {
          activateTask("compare", false);
          return;
        }
        if (text.startsWith("Summarize")) {
          activateTask("summarize", false);
          return;
        }
        conversations[active].task = null;
        el("query").value = text;
        updateCount();
        el("query").focus();
      };
      suggestions.append(button);
    });
    empty.append(suggestions);
    log.append(empty);
    return;
  }
  function appendTurn(query, answer, results, record) {
    const turn = document.createElement("div");
    turn.className = "chat-turn";
    const user = document.createElement("div");
    user.className = "user-message";
    user.textContent = query;
    const assistant = document.createElement("div");
    assistant.className = "assistant-message";
    const label = document.createElement("div");
    label.className = "assistant-label";
    label.textContent = "QUERYLAB";
    const content = document.createElement("div");
    content.className = "answer-text";
    content.textContent = answer;
    assistant.append(label);
    const activity = document.createElement("div");
    activity.className = "activity-line";
    if (record) {
      const dot = document.createElement("span");
      dot.className = "done-dot";
      const time = document.createElement("span");
      time.textContent =
        "Worked for " +
        (record.duration / 1000 < 1
          ? "< 1s"
          : (record.duration / 1000).toFixed(1) + "s") +
        " · " +
        results.length +
        " passages retrieved";
      activity.append(dot, time);
      assistant.append(activity);
      const trace = document.createElement("details");
      trace.className = "trace";
      const summary = document.createElement("summary");
      summary.append(
        icon("activity"),
        document.createTextNode("Retrieval activity"),
      );
      trace.append(summary);
      const list = document.createElement("ol");
      const stages = [
        "Prepared " +
          record.sourceCount +
          " selected sources" +
          (record.web ? " and web search" : ""),
        record.data.task === "compare"
          ? "Compared prominent terms and selected representative passages"
          : record.data.task === "summarize"
            ? "Selected representative passages for each document"
            : record.data.task === "blog"
              ? "Prepared standalone agentic blog brief (no RAG documents fetched)"
              : record.data.task === "research"
                ? "Ran multi-source research preview across selected inputs"
                : "Ran BM25 lexical retrieval",
        ...(record.data.web_status ? [record.data.web_status] : []),
        ...(record.data.wiki_status ? [record.data.wiki_status] : []),
        ...(record.data.arxiv_status ? [record.data.arxiv_status] : []),
        "Selected " +
          results.length +
          " evidence passages from " +
          new Set(results.map((r) => r.source)).size +
          " sources",
        "Assembled the extractive answer with source references",
      ];
      stages.forEach((stage) => {
        const li = document.createElement("li");
        li.textContent = stage;
        list.append(li);
      });
      trace.append(list);
      assistant.append(trace, content);
      if (
        record.animate &&
        !window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ) {
        record.animate = false;
        content.textContent = "";
        let pos = 0;
        function tick() {
          if (!content.isConnected) return;
          pos = Math.min(
            answer.length,
            pos + Math.max(4, Math.ceil(answer.length / 100)),
          );
          content.textContent = answer.slice(0, pos);
          if (pos < answer.length) {
            log.scrollTop = log.scrollHeight;
            setTimeout(tick, 20);
          } else log.scrollTop = log.scrollHeight;
        }
        requestAnimationFrame(tick);
      }
    } else {
      const spinner = document.createElement("span");
      spinner.className = "spinner";
      const label = document.createElement("span");
      label.id = "working-label";
      label.textContent = "Preparing selected sources…";
      activity.append(spinner, label);
      assistant.append(activity);
      const stream = document.createElement("div");
      stream.className = "answer-text";
      stream.id = "working-answer";
      renderCitedContent(
        stream,
        chat.partialAnswer || "",
        chat.partialResults || [],
        chat,
        true,
      );
      assistant.append(stream);
    }
    let readControl = null;
    if (results && !record?.regenerating) {
      const listen = document.createElement("button");
      listen.type = "button";
      listen.className = "voice-button response-voice";
      setIcon(listen, "speaker");
      listen.title = "Read aloud";
      listen.setAttribute("aria-label", "Read aloud");
      if (record?.voiceSession !== undefined)
        listen.dataset.voiceSession = record.voiceSession;
      listen.onclick = () => {
        if (record?.voiceSession === voiceSession && voicePending > 0) {
          toggleAutomaticVoice();
          return;
        }
        playPiper(answer, listen);
      };
      readControl = listen;
      syncVoiceButtons();
    }
    if (record?.regenerating) {
      activity.replaceChildren();
      const spinner = document.createElement("span");
      spinner.className = "spinner";
      const rlabel = document.createElement("span");
      rlabel.id = record.regenState.labelId;
      rlabel.textContent = "Generating a new response…";
      activity.append(spinner, rlabel);
      content.id = record.regenState.targetId;
      renderCitedContent(
        content,
        record.regenState.partialAnswer || "",
        record.regenState.partialResults || [],
        record.regenState,
        true,
      );
      assistant.append(content);
    } else if (results) {
      renderCitedContent(content, answer, results, record, false);
      const actions = document.createElement("div");
      actions.className = "response-actions";
      if (record.versions && record.versions.length > 1) {
        const slider = document.createElement("span");
        slider.className = "version-slider";
        slider.setAttribute("aria-label", "Response versions");
        const prev = document.createElement("button");
        prev.type = "button";
        prev.textContent = "‹";
        prev.title = "Previous response";
        prev.setAttribute("aria-label", "Previous response");
        prev.disabled = record.versionIndex <= 0;
        prev.onclick = () => {
          record.versionIndex = Math.max(0, record.versionIndex - 1);
          const v = record.versions[record.versionIndex];
          record.data = v.data;
          record.duration = v.duration;
          record.feedback = v.feedback || null;
          record.openCitationId = null;
          renderTurns(true);
          showResult(chat.turns.at(-1)?.data);
        };
        const count = document.createElement("span");
        count.textContent =
          record.versionIndex + 1 + " / " + record.versions.length;
        const next = document.createElement("button");
        next.type = "button";
        next.textContent = "›";
        next.title = "Next response";
        next.setAttribute("aria-label", "Next response");
        next.disabled = record.versionIndex >= record.versions.length - 1;
        next.onclick = () => {
          record.versionIndex = Math.min(
            record.versions.length - 1,
            record.versionIndex + 1,
          );
          const v = record.versions[record.versionIndex];
          record.data = v.data;
          record.duration = v.duration;
          record.feedback = v.feedback || null;
          record.openCitationId = null;
          renderTurns(true);
          showResult(chat.turns.at(-1)?.data);
        };
        slider.append(prev, count, next);
        actions.append(slider);
      }
      if (readControl) actions.append(readControl);
      function action(text, iconName, handler) {
        const button = document.createElement("button");
        button.type = "button";
        setIcon(button, iconName);
        button.title = text;
        button.setAttribute("aria-label", text);
        button.onclick = handler;
        actions.append(button);
        return button;
      }
      action("Edit output", "compose", () => openOutputEditor(answer, query, results));
      action("Copy", "copy", async () => {
        try {
          await navigator.clipboard.writeText(answer);
          el("status").textContent = "Copied";
        } catch (e) {
          el("status").textContent = "Clipboard unavailable";
        }
      });
      if (record.data.task === "blog" && answer && !answer.startsWith("Error:")) {
        action("Export blog (.md)", "download", () => {
          const rawTitle = record.data.blog_meta?.title || record.query || "blog";
          const slug = rawTitle
            .toLowerCase()
            .replace(/[^a-z0-9 _-]+/g, "")
            .trim()
            .replace(/\s+/g, "_") || "blog";
          const link = document.createElement("a");
          link.href = URL.createObjectURL(
            new Blob([answer], { type: "text/markdown;charset=utf-8" }),
          );
          link.download = slug + ".md";
          link.click();
          URL.revokeObjectURL(link.href);
          el("status").textContent = "Exported " + slug + ".md";
        });
      }
      action("Ask again", "reload", () => {
        regenerateTurn(chat, record);
      });
      const good = action("Helpful", "up", () => rate("helpful"));
      const bad = action("Not helpful", "down", () => rate("unhelpful"));
      function rate(value) {
        record.feedback = record.feedback === value ? null : value;
        if (record.versions && record.versions[record.versionIndex]) {
          record.versions[record.versionIndex].feedback = record.feedback;
        }
        good.setAttribute(
          "aria-pressed",
          String(record.feedback === "helpful"),
        );
        bad.setAttribute(
          "aria-pressed",
          String(record.feedback === "unhelpful"),
        );
        showResult(chat.turns.at(-1)?.data);
      }
      good.setAttribute("aria-pressed", String(record.feedback === "helpful"));
      bad.setAttribute("aria-pressed", String(record.feedback === "unhelpful"));
      const usage = record.data.usage;
      if (usage) {
        const stats = document.createElement("span");
        stats.className = "token-usage";
        stats.title = "Estimated tokens for query and selected answer evidence";
        const input = document.createElement("span");
        input.textContent = "↑ " + usage.input_tokens.toLocaleString();
        const output = document.createElement("span");
        output.textContent = "↓ " + usage.output_tokens.toLocaleString();
        stats.append(input, output, document.createTextNode(" est."));
        actions.append(stats);
      }
      assistant.append(actions);
    }
    turn.append(user, assistant);
    log.append(turn);
    syncVoiceButtons();
  }
  chat.turns.forEach((turn) =>
    appendTurn(turn.query, turn.data.answer, turn.data.results, turn),
  );
  if (chat.pendingQuery)
    appendTurn(
      chat.pendingQuery,
      chat.pendingTask === "blog"
        ? "Starting LangGraph Blog Writer…"
        : "Retrieving supporting passages…",
    );
  requestAnimationFrame(() => {
    log.scrollTop = preserveScroll ? prevScrollTop : log.scrollHeight;
  });
}
function updateCount() {
  const count = documents.filter((d) => d.selected).length;
  const uploaded = documents.filter((d) => !d.isSample);
  const uploadedSelected = uploaded.filter((d) => d.selected).length;
  el("docname").textContent = uploaded.length
    ? uploadedSelected + " of " + uploaded.length + " uploaded documents selected"
    : "No uploaded documents yet — use + → Add files";
  el("webchip").classList.toggle("visible", el("websearch").checked);
  el("researchchip").classList.toggle("visible", el("deepresearch").checked);
  el("wikichip").classList.toggle("visible", el("wikisearch").checked);
  el("arxivchip").classList.toggle("visible", el("arxivsearch").checked);
  const chips = el("selectedtools");
  chips.replaceChildren();
  function addChip(text, remove, type, onOpen) {
    const chip = document.createElement("span");
    chip.className = "selected-tool";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "chip-open";
    open.title = onOpen ? "View " + text : text;
    if (type) {
      const badge = document.createElement("span");
      badge.className = "file-badge " + type;
      badge.textContent =
        type === "md" ? "MD" : type === "tool" ? "TOOL" : type.toUpperCase();
      open.append(badge);
    } else {
      const badge = document.createElement("span");
      badge.className = "file-badge";
      badge.textContent = "CHAT";
      open.append(badge);
    }
    const label = document.createElement("span");
    label.textContent = text;
    open.append(label);
    open.onclick = onOpen || remove;
    const cross = document.createElement("button");
    cross.type = "button";
    cross.className = "chip-remove";
    cross.title = "Remove " + text;
    cross.setAttribute("aria-label", "Remove " + text);
    cross.textContent = "×";
    cross.onclick = remove;
    chip.append(open, cross);
    chips.append(chip);
  }
  documents.forEach((d, idx) => {
    if (!d.selected) return;
    addChip(
      d.name,
      () => {
        d.selected = false;
        renderDocs();
        if (conversations[active].task && !conversations[active].turns.length)
          renderTurns();
      },
      d.name.split(".").pop().toLowerCase(),
      () => openDocViewer(idx),
    );
  });
  const chat = conversations[active];
  syncStopControl();
  if (chat.task)
    addChip(
      chat.task === "compare"
        ? "Compare documents"
        : chat.task === "blog"
          ? "Blog writer"
          : chat.task === "slides"
            ? "Slide deck"
            : chat.task === "quiz"
              ? "Quiz studio"
              : chat.task === "research"
            ? "Deep research"
            : "Summarize documents",
      () => {
        chat.task = null;
        updateCount();
        renderTurns();
      },
      "tool",
    );
  chat.context.forEach((index) =>
    addChip("Chat: " + conversations[index].title, () => {
      chat.context = chat.context.filter((id) => id !== index);
      renderContext();
      updateCount();
    }),
  );
  el("ask").disabled = Boolean(chat.submitting);
  renderQueue();
}
setIcon(el("newchat").querySelector(".nav-symbol"), "compose");
const navIcons = {
  documents: "document",
  web: "globe",
  compare: "compare",
  summarize: "summarize",
  blog: "blog",
  slides: "slides",
  quiz: "quiz",
  research: "research",
  export: "download",
};
document.querySelectorAll("[data-tool]").forEach((nav) => {
  setIcon(nav.querySelector(".nav-symbol"), navIcons[nav.dataset.tool]);
});
function activateTask(tool, dedicated) {
  const title =
    tool === "compare"
      ? "Compare documents"
      : tool === "blog"
        ? "Blog writer"
        : tool === "slides"
          ? "Slide deck"
          : tool === "quiz"
            ? "Quiz studio"
            : tool === "research"
          ? "Deep research"
          : "Summarize documents";
  if (
    conversations[active].pending ||
    (dedicated && (conversations[active].turns.length || (conversations[active].isBlogChat && tool !== "blog") || (conversations[active].isSlideChat && tool !== "slides") || (conversations[active].isQuizChat && tool !== "quiz")))
  ) {
    conversations.push({
      title,
      turns: [],
      context: [],
      documents: [],
      task: tool,
      query: "",
      queue: [],
    });
    switchChat(conversations.length - 1);
  }
  const chat = conversations[active];
  chat.task = tool;
  if (!chat.turns.length) {
    chat.title = title;
    el("query").value = "";
    renderHistory();
    renderTurns();
  } else
    el("query").value =
      tool === "compare"
        ? "Compare the selected documents"
        : tool === "blog"
          ? ""
          : tool === "research"
            ? ""
            : "Summarize the selected documents";
  if (chat.task === "blog") {
    chat.isBlogChat = true;
    chat.blogSourceMode = chat.blogSourceMode || "web";
    chat.blogTab = chat.blogTab || "preview";
    refreshPastBlogs().then(() => {
      if (conversations[active] === chat && isBlogStudioChat(chat)) renderTurns();
    });
  }
  if (chat.task === "slides") {
    chat.isSlideChat = true;
    chat.slideSourceMode = chat.slideSourceMode || "web";
    chat.slideCount = chat.slideCount || 8;
    chat.slideTheme = chat.slideTheme || "warm_paper";
    chat.slideTab = chat.slideTab || "slides";
  }
  if (chat.task === "quiz") {
    chat.isQuizChat = true;
    chat.quizSourceMode = chat.quizSourceMode || "web";
    chat.quizNumQuestions = chat.quizNumQuestions || 8;
    chat.quizDifficulty = chat.quizDifficulty || "medium";
    chat.quizTab = chat.quizTab || "quiz";
  }
  updateCount();
  toggleTools(false);
  if (chat.turns.length && chat.task !== "blog" && chat.task !== "slides" && chat.task !== "quiz") el("query").focus();
}
document.querySelectorAll("[data-tool]").forEach((button) => {
  button.onclick = () => activateTask(button.dataset.tool, true);
});
el("pluscompare").onclick = () => activateTask("compare", false);
el("plussummarize").onclick = () => activateTask("summarize", false);
el("plusexport").onclick = () => {
  const chat = conversations[active];
  if (!chat.turns.length) {
    el("status").textContent = "Start a conversation to export it.";
    return;
  }
  const content = chat.turns
    .map((t) => "## " + t.query + "\n\n" + t.data.answer)
    .join("\n\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([content], { type: "text/markdown" }),
  );
  link.download = "querylab-conversation.md";
  link.click();
  URL.revokeObjectURL(link.href);
};
el("websearch").onchange = updateCount;
el("webchip").onclick = () => {
  el("websearch").checked = false;
  updateCount();
};
el("deepresearch").onchange = () => {
  if (el("deepresearch").checked) el("websearch").checked = true;
  updateCount();
};
el("researchchip").onclick = () => {
  el("deepresearch").checked = false;
  updateCount();
};
el("wikisearch").onchange = updateCount;
el("wikichip").onclick = () => {
  el("wikisearch").checked = false;
  updateCount();
};
el("arxivsearch").onchange = updateCount;
el("arxivchip").onclick = () => {
  el("arxivsearch").checked = false;
  updateCount();
};
const menuGroups = [...document.querySelectorAll("#toolmenu details")];
let menuCloseTimers = new WeakMap();
function openMenuGroup(group) {
  menuGroups.forEach((other) => {
    const t = menuCloseTimers.get(other);
    if (t) {
      clearTimeout(t);
      menuCloseTimers.delete(other);
    }
    other.open = other === group;
  });
}
menuGroups.forEach((group) => {
  const summary = group.querySelector("summary");
  const cancelClose = () => {
    const t = menuCloseTimers.get(group);
    if (t) {
      clearTimeout(t);
      menuCloseTimers.delete(group);
    }
  };
  group.addEventListener("pointerenter", (event) => {
    if (event.pointerType === "mouse") cancelClose();
  });
  summary.addEventListener("pointerenter", (event) => {
    if (event.pointerType === "mouse") openMenuGroup(group);
  });
  summary.addEventListener("focus", () => openMenuGroup(group));
  summary.addEventListener("click", (event) => {
    if (window.matchMedia("(hover: hover)").matches) {
      event.preventDefault();
      return;
    }
    event.preventDefault();
    openMenuGroup(group);
  });
  group.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "mouse" && !group.contains(event.relatedTarget)) {
      cancelClose();
      menuCloseTimers.set(
        group,
        setTimeout(() => {
          group.open = false;
          menuCloseTimers.delete(group);
        }, 200),
      );
    }
  });
});
function toggleTools(open) {
  el("toolmenu").classList.toggle("open", open);
  if (open) refreshSampleDocs();
  if (!open)
    el("toolmenu")
      .querySelectorAll("details")
      .forEach((group) => (group.open = false));
  el("plus").setAttribute("aria-expanded", String(open));
}
el("plus").onclick = () =>
  toggleTools(!el("toolmenu").classList.contains("open"));
document.addEventListener("click", (e) => {
  if (
    !e.target.closest(".toolwrap") &&
    !e.target.closest("[data-tool=documents]")
  )
    toggleTools(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!el("docviewer").hidden) closeDocViewer();
    else toggleTools(false);
  }
});
function buildSearchPayload(chat, query) {
  return {
    query,
    documents:
      chat.task === "blog"
        ? []
        : [
            ...documents
              .filter((x) => x.selected)
              .map(({ name, text }) => ({ name, text })),
            ...chat.context.map((index) => ({
              name: "Conversation: " + conversations[index].title,
              text: conversations[index].turns
                .map(
                  (turn) =>
                    "Question: " + turn.query + " | Answer: " + turn.data.answer,
                )
                .join(" | "),
            })),
          ],
    web:
      chat.task === "blog"
        ? false
        : el("websearch").checked || el("deepresearch").checked,
    wiki: chat.task === "blog" ? false : el("wikisearch").checked,
    arxiv: chat.task === "blog" ? false : el("arxivsearch").checked,
    task:
      chat.task === "blog"
        ? "blog"
        : chat.task || (el("deepresearch").checked ? "research" : null),
    blog_options:
      chat.task === "blog"
        ? {
            source_mode: chat.blogSourceMode || "web",
          }
        : undefined,
    research_options: el("deepresearch").checked
      ? { depth: "standard" }
      : undefined,
  };
}

function syncStopControl() {
  const button = el("stop-generation");
  const chat = conversations[active];
  const inStudio = isBlogStudioChat(chat) || (typeof isSlideDeckStudioChat === "function" && isSlideDeckStudioChat(chat)) || (typeof isQuizStudioChat === "function" && isQuizStudioChat(chat));
  button.hidden = !chat.pending || inStudio;
  el("ask").hidden = !button.hidden;
  button.disabled = Boolean(chat.stopping);
  button.title = chat.stopping ? "Stopping…" : "Stop generation";
  button.setAttribute("aria-label", button.title);
  button.onclick = () => requestStop(chat);
}

async function requestStop(chat) {
  if (!chat.jobId || chat.stopping) return;
  chat.stopping = true;
  syncStopControl();
  try {
    const response = await fetch("/api/jobs/" + encodeURIComponent(chat.jobId) + "/cancel", { method: "POST" });
    // The backend can finish before the client finishes displaying output.
    if (!response.ok && response.status !== 404) throw Error("Unable to stop generation.");
    if (conversations[active] === chat) el("status").textContent = "Stopping generation…";
  } catch (error) {
    chat.stopping = false;
    syncStopControl();
    if (conversations[active] === chat) el("status").textContent = error.message;
  }
}

function stopControl(chat) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "voice-button";
  button.textContent = chat.stopping ? "Stopping…" : "Stop";
  button.disabled = Boolean(chat.stopping);
  button.onclick = async () => {
    button.disabled = true;
    button.textContent = "Stopping…";
    await requestStop(chat);
    if (!chat.stopping) {
      button.disabled = false;
      button.textContent = "Stop";
    }
  };
  return button;
}

async function runQueuedOrNew(chat, job) {
  const { query, payload, sourceCount, web, voiceNext } = job;
  cancelVoiceQueue();
  stopSpeech();
  setVoiceReplies(Boolean(voiceNext));
  chat.pending = true;
  chat.jobId = crypto.randomUUID();
  chat.stopping = false;
  payload.job_id = chat.jobId;
  syncStopControl();
  chat.pendingQuery = query;
  chat.pendingTask = payload.task || null;
  chat.partialAnswer = "";
  chat.partialResults = [];
  chat.progressMessage = "";
  chat.workflowEvents = [];
  chat.workflowStartedAt = performance.now();
  chat.openCitationId = null;
  if (chat.turns.length === 0 && (payload.task === "blog" || payload.task === "slides" || payload.task === "quiz")) {
    chat.title = query;
    renderHistory();
  }
  if (conversations[active] === chat) {
    renderTurns();
    el("status").textContent =
      payload.task === "blog"
        ? "Routing blog topic…"
        : payload.task === "slides"
          ? "Routing slide deck topic…"
          : payload.task === "quiz"
            ? "Retrieving passages for quiz…"
            : chat.queue.length
              ? "Searching… (" + chat.queue.length + " queued)"
              : "Searching…";
  }
  const started = performance.now();
  const progress = setInterval(() => {
    const label = el("working-label");
    if (!label || conversations[active] !== chat) return;
    const elapsed = (performance.now() - started) / 1000;
    if (chat.partialAnswer) return;
    if (chat.progressMessage) {
      label.textContent = chat.progressMessage;
      return;
    }
    label.textContent =
      (payload.task === "blog"
        ? "Routing blog topic (starting LangGraph Blog Writer)…"
        : elapsed < 0.4
          ? "Preparing selected sources…"
          : web
            ? "Searching documents and the web…"
            : "Retrieving document passages…") +
      " · " +
      Math.floor(elapsed) +
      "s";
  }, 250);
  try {
    const r = await fetch("/api/search/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await consumeStream(r, chat, chat);
    const version = {
      data: d,
      duration: performance.now() - started,
      feedback: null,
      voiceSession: voiceReplies ? voiceSession : undefined,
    };
    chat.pendingQuery = null;
    chat.partialAnswer = "";
    chat.partialResults = [];
    chat.progressMessage = "";
    if (d.thread_id) chat.lastThreadId = d.thread_id;
    if (d.checkpointer) chat.lastCheckpointer = d.checkpointer;
    chat.openCitationId = null;
    chat.task = null;
    chat.turns.push({
      query,
      data: d,
      duration: version.duration,
      sourceCount,
      web,
      voiceSession: version.voiceSession,
      feedback: null,
      requestPayload: payload,
      versions: [version],
      versionIndex: 0,
      openCitationId: null,
      animate: false,
    });
    if (chat.turns.length === 1) chat.title = d.blog_meta?.title || d.slide_meta?.deck_title || d.quiz_meta?.title || query;
    renderHistory();
    renderContext();
    if (conversations[active] === chat) {
      renderTurns();
      showResult(d);
      el("status").textContent =
        d.web_status?.includes("unavailable") ||
        d.web_status?.includes("rate limit")
          ? d.web_status
          : chat.queue.length
            ? "Starting next queued query…"
            : "";
    }
  } catch (e) {
    const stopped = chat.stopping;
    const errMsg = stopped ? "Generation stopped." : e?.message || "Request failed.";
    chat.turns.push({
      query,
      data: {
        answer: stopped && chat.partialAnswer ? chat.partialAnswer + "\n\nGeneration stopped." : "Error: " + errMsg,
        results: [],
        usage: { input_tokens: 0, output_tokens: 0, estimated: true },
        task: payload.task || null,
        latency_ms: Math.round(performance.now() - started),
        web_status: "Error: " + errMsg,
        wiki_status: "",
        arxiv_status: "",
      },
      duration: performance.now() - started,
      sourceCount,
      web,
      feedback: null,
      requestPayload: payload,
      versions: [],
      versionIndex: 0,
      openCitationId: null,
      animate: false,
    });
    if (conversations[active] === chat) {
      el("status").textContent = errMsg;
      if (!el("query").value.trim()) el("query").value = query;
    }
  } finally {
    clearInterval(progress);
    chat.pending = false;
    chat.jobId = null;
    chat.stopping = false;
    chat.pendingQuery = null;
    chat.partialAnswer = "";
    chat.partialResults = [];
    chat.progressMessage = "";
    chat.openCitationId = null;
    renderHistory();
    if (conversations[active] === chat) {
      renderTurns();
      updateCount();
    }
    if (chat.queue.length) {
      const nextJob = chat.queue.shift();
      renderQueue();
      runQueuedOrNew(chat, nextJob);
    }
  }
}

async function regenerateTurn(chat, record) {
  if (chat.pending || record.regenerating) return;
  const payload = record.requestPayload || buildSearchPayload(chat, record.query);
  record.regenerating = true;
  const regenId = "regen-" + Date.now();
  record.regenState = {
    labelId: regenId + "-label",
    targetId: regenId + "-answer",
    partialAnswer: "",
    partialResults: [],
    openCitationId: null,
  };
  chat.pending = true;
  chat.jobId = crypto.randomUUID();
  chat.stopping = false;
  payload.job_id = chat.jobId;
  syncStopControl();
  if (conversations[active] === chat) {
    renderTurns(true);
    el("status").textContent = "Generating a new response…";
  }
  const started = performance.now();
  try {
    const r = await fetch("/api/search/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await consumeStream(r, chat, record.regenState);
    if (!record.versions) {
      record.versions = [
        {
          data: record.data,
          duration: record.duration,
          feedback: record.feedback || null,
          voiceSession: record.voiceSession,
        },
      ];
    }
    const newVersion = {
      data: d,
      duration: performance.now() - started,
      feedback: null,
      voiceSession: undefined,
    };
    record.versions.push(newVersion);
    record.versionIndex = record.versions.length - 1;
    record.data = d;
    record.duration = newVersion.duration;
    record.feedback = null;
    record.openCitationId = null;
    if (conversations[active] === chat) {
      showResult(chat.turns.at(-1)?.data);
      el("status").textContent =
        "Response " + (record.versionIndex + 1) + " of " + record.versions.length;
    }
  } catch (e) {
    if (conversations[active] === chat) {
      el("status").textContent = e.message;
    }
  } finally {
    record.regenerating = false;
    record.regenState = null;
    chat.pending = false;
    chat.jobId = null;
    chat.stopping = false;
    if (conversations[active] === chat) {
      renderTurns(true);
      updateCount();
    }
    if (chat.queue.length) {
      const nextJob = chat.queue.shift();
      renderQueue();
      runQueuedOrNew(chat, nextJob);
    }
  }
}

el("ask").onclick = async () => {
  const chat = conversations[active];
  if (!chat.queue) chat.queue = [];
  if (chat.submitting) return;
  chat.submitting = true;
  if (recorder) {
    el("ask").disabled = true;
    await finishRecording();
    if (conversations[active] !== chat) {
      chat.submitting = false;
      updateCount();
      return;
    }
  }
  chat.submitting = false;
  const query = el("query").value.trim();
  if (!query) {
    el("status").textContent = "Enter a question.";
    updateCount();
    return;
  }
  if (chat.task !== "blog" && !documents.some(d => d.selected) &&
      !chat.context.length && !el("websearch").checked &&
      !el("deepresearch").checked && !el("wikisearch").checked &&
      !el("arxivsearch").checked) {
    if (chat.task === "compare" || chat.task === "summarize") {
      el("status").textContent = "Select documents for this workflow.";
      updateCount();
      return;
    }
    el("websearch").checked = true;
    updateCount();
  }
  toggleTools(false);
  const job = {
    query,
    payload: buildSearchPayload(chat, query),
    sourceCount:
      documents.filter((x) => x.selected).length + chat.context.length,
    web: el("websearch").checked || el("deepresearch").checked,
    voiceNext: Boolean(chat.voiceNext),
  };
  chat.voiceNext = false;
  el("query").value = "";
  chat.query = "";
  if (chat.pending) {
    chat.queue.push(job);
    renderQueue();
    el("status").textContent =
      "Queued (" + chat.queue.length + ") — runs automatically when ready.";
    updateCount();
    return;
  }
  runQueuedOrNew(chat, job);
};
el("query").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (!el("ask").hidden && !el("ask").disabled) el("ask").click();
  }
});

// Initial boot once all deferred modules have loaded.
renderHistory();
renderContext();
renderTurns();
loadExamples();
