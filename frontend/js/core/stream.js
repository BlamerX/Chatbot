// NDJSON streaming parser, progress tracking, and interactive inline citations.

function renderCitedContent(container, text, results, state, isStreaming = false) {
  const scrollBox = el("answer");
  const nearBottom =
    !isStreaming ||
    scrollBox.scrollHeight - scrollBox.scrollTop - scrollBox.clientHeight < 90;
  const openId = state ? state.openCitationId : null;
  let activePreviewObj = null;
  container.replaceChildren();
  const hasResults = Array.isArray(results) && results.length > 0;
  function appendTextWithMedia(chunk) {
    // Render AI-generated session images, safe HTTPS web images, and clickable HTTPS links.
    const mediaRe = /!\[([^\]]*)\]\((images\/[a-f0-9]{20}\.(?:jpg|svg)|https:\/\/[^\s)]+)\)|\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g;
    let last = 0;
    let m;
    while ((m = mediaRe.exec(chunk)) !== null) {
      if (m.index > last) {
        container.append(document.createTextNode(chunk.slice(last, m.index)));
      }
      if (m[2]) {
        const img = document.createElement("img");
        img.className = "blog-generated-image";
        img.alt = m[1] || "Image";
        img.loading = "lazy";
        if (m[2].startsWith("images/")) {
          img.src = "/api/blog-images/" + m[2].slice(7);
        } else {
          img.src = m[2];
          img.referrerPolicy = "no-referrer";
        }
        container.append(img);
      } else if (m[4]) {
        const a = document.createElement("a");
        a.href = m[4];
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = m[3];
        container.append(a);
      }
      last = mediaRe.lastIndex;
    }
    if (last < chunk.length) {
      container.append(document.createTextNode(chunk.slice(last)));
    }
  }
  function appendProse(prose) {
  const pattern = /\[(\d+)(?::[^\]]+)?\]/g;
  const pieces = prose.split(pattern);
  pieces.forEach((piece, i) => {
    if (i % 2 === 0) {
      appendTextWithMedia(
        !isStreaming && i > 0 ? piece.replace(/^\n{2,}/, "\n") : piece,
      );
      return;
    }
    const entry = hasResults
      ? results.find((r) => String(r.id) === piece)
      : null;
    if (!entry) {
      container.append(document.createTextNode("[" + piece + "]"));
      return;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "inline-citation";
    button.textContent = piece;
    button.title = entry.source;
    button.setAttribute("aria-label", "View citation " + piece);
    const preview = document.createElement("div");
    preview.className = "inline-inspector inline-source-preview";
    const fillPreview = () => {
      preview.replaceChildren();
      const head = document.createElement("div");
      head.className = "row";
      const heading = document.createElement("strong");
      heading.textContent = "[" + entry.id + "] " + entry.source;
      const close = document.createElement("button");
      close.type = "button";
      close.className = "voice-button";
      close.textContent = "×";
      close.setAttribute("aria-label", "Close source");
      close.onclick = () => {
        preview.hidden = true;
        button.setAttribute("aria-expanded", "false");
        if (state) state.openCitationId = null;
        activePreviewObj = null;
      };
      head.append(heading, close);
      const passage = document.createElement("p");
      passage.textContent = entry.text;
      preview.append(head, passage);
      const previewActions = document.createElement("div");
      previewActions.className = "preview-actions";
      if (entry.url) {
        const link = document.createElement("a");
        link.href = entry.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "Open web source ↗";
        previewActions.append(link);
      }
      const matchIdx = documents.findIndex((d) => d.name === entry.source);
      if (matchIdx >= 0) {
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "open-doc-link";
        openBtn.textContent = "Open full document";
        openBtn.onclick = () =>
          openDocViewer(matchIdx, entry.text.slice(0, 80).trim());
        previewActions.append(openBtn);
      }
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "open-doc-link";
      edit.textContent = "Edit excerpt";
      edit.onclick = () => openOutputEditor(entry.text, entry.source, [entry]);
      previewActions.append(edit);
      if (previewActions.childNodes.length) preview.append(previewActions);
    };
    const isOpen = openId !== null && String(openId) === String(entry.id);
    if (isOpen) {
      fillPreview();
      preview.hidden = false;
      button.setAttribute("aria-expanded", "true");
      activePreviewObj = { preview, button };
    } else {
      preview.hidden = true;
      button.setAttribute("aria-expanded", "false");
    }
    button.onclick = () => {
      const wasOpen = !preview.hidden;
      if (activePreviewObj) {
        activePreviewObj.preview.hidden = true;
        activePreviewObj.button.setAttribute("aria-expanded", "false");
      }
      activePreviewObj = null;
      if (wasOpen) {
        if (state) state.openCitationId = null;
        return;
      }
      fillPreview();
      preview.hidden = false;
      button.setAttribute("aria-expanded", "true");
      if (state) state.openCitationId = String(entry.id);
      activePreviewObj = { preview, button };
    };
    container.append(button, preview);
  });
  }
  // A fenced code block is handled as literal text, so brackets inside code
  // cannot be mistaken for citations. Incomplete fences are rendered while typing.
  const fence = /(?:^|\n)(`{3,})([^\n`]*)\n([\s\S]*?)(?:\n\1(?=\n|$)|$)/g;
  let offset = 0;
  for (const match of text.matchAll(fence)) {
    appendProse(text.slice(offset, match.index));
    const language = match[2].trim() || "code";
    const code = match[3];
    container.append(createCodeBlock(code, language));
    offset = match.index + match[0].length;
  }
  appendProse(text.slice(offset));
  if (isStreaming && nearBottom) {
    scrollBox.scrollTop = scrollBox.scrollHeight;
  }
}

async function consumeStream(response, chat, streamState = null) {
  if (!response.ok) {
    const error = await response.json();
    throw Error(error.error);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "",
    answer = "",
    metadata = null,
    complete = false,
    displayed = 0;
  let spokenOffset = 0;
  const spokenSession = voiceSession;
  const state = streamState || chat;
  state.partialAnswer = "";
  state.partialResults = [];
  state.openCitationId = null;
  if (!Array.isArray(state.workflowEvents)) state.workflowEvents = [];
  if (!state.workflowStartedAt) state.workflowStartedAt = performance.now();
  function enqueueSentences(final = false) {
    if (!voiceReplies || spokenSession !== voiceSession) return;
    const remaining = answer.slice(spokenOffset);
    let end = 0;
    for (let i = 0; i < remaining.length; i++) {
      if (
        ".!?".includes(remaining[i]) &&
        i + 1 < remaining.length &&
        /\s/.test(remaining[i + 1])
      )
        end = i + 1;
    }
    if (final) end = remaining.length;
    if (end) {
      queueVoice(remaining.slice(0, end), spokenSession);
      spokenOffset += end;
    }
  }
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  function renderPartial() {
    state.partialAnswer = answer.slice(0, displayed);
    const targetId = state.targetId || "working-answer";
    const target = el(targetId);
    if (conversations[active] === chat && target) {
      renderCitedContent(
        target,
        state.partialAnswer,
        state.partialResults,
        state,
        true,
      );
    }
  }
  async function event(line) {
    if (chat.stopping) throw Error("Generation stopped.");
    if (!line.trim()) return;
    const data = JSON.parse(line);
    if (data.type === "progress") {
      state.progressMessage = data.message || "";
      const nodeKey = data.node || "step";
      const elapsedSec = Math.max(0, (performance.now() - (state.workflowStartedAt || performance.now())) / 1000);
      if (!Array.isArray(state.workflowEvents)) state.workflowEvents = [];
      if (nodeKey === "heartbeat" && state.workflowEvents.length && state.workflowEvents[state.workflowEvents.length - 1].node === "heartbeat") {
        state.workflowEvents[state.workflowEvents.length - 1] = { ts: elapsedSec, node: nodeKey, message: data.message || "" };
      } else {
        state.workflowEvents.push({ ts: elapsedSec, node: nodeKey, message: data.message || "" });
      }
      const labelId = state.labelId || "working-label";
      const label = el(labelId);
      if (label && conversations[active] === chat) {
        label.textContent = data.message || "Working…";
      }
      if (conversations[active] === chat) {
        el("status").textContent = data.message || "Working…";
        const wfLive = el("blog-workflow-live");
        if (wfLive && chat.blogTab === "workflow") {
          fillBlogWorkflowContainer(wfLive, chat, null, "", {}, null, false);
        }
        const slideWfLive = el("slide-workflow-live");
        if (slideWfLive && chat.slideTab === "workflow") {
          fillSlideWorkflowContainer(slideWfLive, chat, null, {}, null, false);
        }
        const quizWfLive = el("quiz-workflow-live");
        if (quizWfLive && chat.quizTab === "workflow") {
          fillQuizWorkflowContainer(quizWfLive, chat, null, {}, null, false);
        }
      }
    } else if (data.type === "error") {
      throw Error(data.error || "Request failed.");
    } else if (data.type === "metadata") {
      metadata = data.data;
      state.partialResults = metadata.results || [];
      const labelId = state.labelId || "working-label";
      const label = el(labelId);
      if (label && conversations[active] === chat)
        label.textContent = metadata.task === "blog"
          ? "Streaming finished blog post…"
          : metadata.task === "slides"
            ? "Streaming finished slide deck…"
            : metadata.task === "quiz"
              ? "Streaming finished quiz deck…"
              : "Preparing answer from retrieved evidence…";
    } else if (data.type === "text") {
      answer += data.text;
      enqueueSentences();
      if (reduce) {
        displayed = answer.length;
        renderPartial();
      } else {
        while (displayed < answer.length) {
          if (chat.stopping) throw Error("Generation stopped.");
          displayed = Math.min(answer.length, displayed + 3);
          renderPartial();
          await pause(24);
        }
      }
    } else if (data.type === "done") {
      complete = true;
      enqueueSentences(true);
    }
  }
  while (true) {
    const chunk = await reader.read();
    if (chat.stopping) {
      await reader.cancel();
      throw Error("Generation stopped.");
    }
    if (chunk.done) break;
    buffer += decoder.decode(chunk.value, { stream: true });
    let position;
    while ((position = buffer.indexOf("\n")) >= 0) {
      await event(buffer.slice(0, position));
      buffer = buffer.slice(position + 1);
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) await event(buffer);
  if (!metadata || !complete)
    throw Error("Search response was interrupted. Try again.");
  return { ...metadata, answer, workflow_events: [...(state.workflowEvents || [])] };
}

