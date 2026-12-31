// Per-conversation state, sidebar history, chat switching, and request queue.

let conversations = [
  { title: "New conversation", turns: [], context: [], documents: [], task: null, query: "", queue: [] },
];
let active = 0;
documents = conversations[0].documents;
function renderContext() {
  const list = el("contextlist");
  list.replaceChildren();
  const chat = conversations[active];
  const eligible = conversations
    .map((conversation, index) => ({ conversation, index }))
    .filter((x) => x.index !== active && x.conversation.turns.length);
  if (!eligible.length) {
    const note = document.createElement("small");
    note.textContent = "Completed conversations appear here.";
    list.append(note);
    return;
  }
  eligible.forEach(({ conversation, index }) => {
    const row = document.createElement("label");
    row.className = "docrow";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = chat.context.includes(index);
    check.onchange = () => {
      if (check.checked) chat.context.push(index);
      else chat.context = chat.context.filter((id) => id !== index);
      updateCount();
    };
    const name = document.createElement("span");
    name.textContent = conversation.title;
    row.append(check, name);
    list.append(row);
  });
}
function historyTopicTitle(raw) {
  const title = String(raw || "New conversation").trim();
  const cleaned = title.replace(/^(?:please\s+)?(?:can you\s+|could you\s+|i want you to\s+)?(?:create|generate|write|explain|describe|provide|make|show|tell me|compare|summarize)\s+(?:me\s+)?(?:an?\s+|the\s+)?/i, "")
    .replace(/^(?:what is|what are|how does|how do|how to)\s+/i, "")
    .replace(/^(?:sample code|a blog|blog post|slide deck|a quiz|quiz)\s+(?:on|about|for|to)\s+/i, "");
  const words = (cleaned || title).split(/\s+/).filter(Boolean).slice(0, 5);
  const label = words.join(" ").replace(/[:;,?!]+$/, "");
  return label.charAt(0).toUpperCase() + label.slice(1);
}

function renderHistory() {
  const list = el("history");
  list.replaceChildren();
  const items = conversations
    .map((chat, index) => ({ chat, index }))
    .filter((item) => item.chat.turns.length || item.chat.pending || (item.chat.blogTopic && item.chat.blogTopic.trim()) || item.index === active)
    .reverse();
  items.forEach(({ chat, index }) => {
    const btn = document.createElement("button");
    const task = chat.isBlogChat ? "blog" : chat.isSlideChat ? "slides" : chat.isQuizChat ? "quiz" : "chat";
    const type = {blog: "Blog writer", slides: "Slide deck", quiz: "Quiz studio", chat: "Chat"}[task];
    const symbol = icon(task);
    symbol.classList.add("history-type-icon");
    const label = document.createElement("span");
    label.className = "history-title";
    label.textContent = historyTopicTitle(chat.title);
    btn.append(symbol, label);
    if (chat.pending) {
      const dot = document.createElement("span");
      dot.className = "history-running-dot";
      dot.setAttribute("aria-label", "Running");
      btn.append(dot);
    }
    btn.title = `${type}: ${chat.title}${chat.pending ? " (running)" : ""}`;
    btn.setAttribute("aria-label", btn.title);
    btn.className = (index === active ? "active" : "") + (chat.pending ? " is-pending" : "");
    btn.onclick = () => switchChat(index);
    list.append(btn);
  });
}
function switchChat(index) {
  cancelVoiceQueue();
  stopSpeech();
  setVoiceReplies(false);
  conversations[active].query = el("query").value;
  active = index;
  const chat = conversations[index];
  if (!Array.isArray(chat.documents)) chat.documents = [];
  documents = chat.documents;
  viewerIndex = 0;
  closeDocViewer();
  el("query").value = chat.query;
  renderHistory();
  renderContext();
  renderDocs();
  renderSampleDocs();
  renderTurns();
  showResult(chat.turns.at(-1)?.data);
  el("status").textContent = chat.pending
    ? (chat.progressMessage || (chat.pendingTask === "blog" ? "Generating blog…" : "Searching…"))
    : "";
  updateCount();
}
el("newchat").onclick = () => {
  if (!conversations[active].turns.length && !conversations[active].pending && !(conversations[active].blogTopic && conversations[active].blogTopic.trim())) {
    conversations[active].task = null;
    conversations[active].isBlogChat = false;
    conversations[active].isQuizChat = false;
    conversations[active].isSlideChat = false;
    conversations[active].title = "New conversation";
    el("query").value = "";
    renderHistory();
    renderTurns();
    updateCount();
    el("query").focus();
    return;
  }
  conversations.push({
    title: "New conversation",
    turns: [],
    context: [],
    documents: [],
    task: null,
    query: "",
    queue: [],
  });
  switchChat(conversations.length - 1);
  el("query").focus();
};

function renderQueue() {
  const strip = el("queuedqueries");
  if (!strip) return;
  const chat = conversations[active];
  const queue = chat.queue || (chat.queue = []);
  if (!queue.length) {
    strip.hidden = true;
    strip.replaceChildren();
    return;
  }
  strip.hidden = false;
  strip.replaceChildren();
  const label = document.createElement("span");
  label.className = "queue-label";
  label.textContent = "Queued (" + queue.length + ")";
  strip.append(label);
  queue.forEach((item, idx) => {
    const chip = document.createElement("span");
    chip.className = "queue-chip";
    const text = document.createElement("span");
    text.textContent = item.query;
    text.title = item.query;
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = "×";
    cancel.title = "Remove queued query";
    cancel.setAttribute("aria-label", "Remove queued query");
    cancel.onclick = () => {
      chat.queue.splice(idx, 1);
      renderQueue();
      if (conversations[active] === chat && chat.pending) {
        el("status").textContent = chat.queue.length
          ? "Searching… (" + chat.queue.length + " queued)"
          : "Searching…";
      }
    };
    chip.append(text, cancel);
    strip.append(chip);
  });
}

