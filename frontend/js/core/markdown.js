// Lightweight XSS-safe Markdown-to-HTML renderer for Blog Studio.

function renderInlineMarkdown(line) {
  let out = escapeHtml(line);
  // Render session-owned generated JPEG/SVG assets cleanly.
  out = out.replace(/!\[([^\]]*)\]\(images\/([a-f0-9]{20}\.(?:jpg|svg))\)/g, '<img class="blog-generated-image" alt="$1" src="/api/blog-images/$2" loading="lazy">');
  // Render vetted HTTPS web images retrieved via Tavily with no-referrer isolation.
  out = out.replace(/!\[([^\]]*)\]\((https:\/\/[^\s)]+)\)/g, '<img class="blog-generated-image" alt="$1" src="$2" loading="lazy" referrerpolicy="no-referrer">');
  // Inline code first
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  // Links [label](url) — allow only http/https
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  out = out.replace(/\[([^\]]+)\]\((#source-doc-\d+)\)/g, '<a href="$2" class="blog-document-citation">$1</a>');
  // Bold then italic
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return out;
}

function codeBlockMarkup(code, language = "code") {
  return `<div class="blog-code-block"><div class="blog-code-head"><span>${escapeHtml(language || "code")}</span><div class="code-actions"><button type="button" class="blog-code-copy" aria-label="Copy code">Copy</button><button type="button" class="blog-code-edit" aria-label="Edit code">Edit</button></div></div><pre><code>${escapeHtml(code)}</code></pre></div>`;
}

function bindCodeBlockActions(container) {
  container.querySelectorAll(".blog-code-block").forEach(block => {
    const code = block.querySelector("pre code").textContent;
    const language = block.querySelector(".blog-code-head span").textContent;
    const copy = block.querySelector(".blog-code-copy");
    const edit = block.querySelector(".blog-code-edit");
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(code);
        copy.textContent = "Copied";
      } catch {
        copy.textContent = "Unavailable";
      }
    };
    edit.onclick = () => openOutputEditor(code, language + " code");
  });
  bindMermaidBlocks(container);
}

function createCodeBlock(code, language) {
  const template = document.createElement("template");
  template.innerHTML = codeBlockMarkup(code, language);
  const block = template.content.firstElementChild;
  block.classList.add("chat-code-block");
  const wrapper = document.createElement("div");
  wrapper.append(block);
  bindCodeBlockActions(wrapper);
  return block;
}

function renderMarkdownToHtml(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  const html = [];
  let inCode = false;
  let codeLang = "";
  let codeBuf = [];
  let listType = null;
  let tableRows = [];
  let quoteBuf = [];

  const flushList = () => {
    if (listType) {
      html.push(`</${listType}>`);
      listType = null;
    }
  };
  const flushQuote = () => {
    if (quoteBuf.length) {
      html.push("<blockquote>" + quoteBuf.map((q) => renderInlineMarkdown(q)).join("<br>") + "</blockquote>");
      quoteBuf = [];
    }
  };
  const flushTable = () => {
    if (!tableRows.length) return;
    const rows = tableRows.filter((r) => !/^\|?\s*:?-{2,}/.test(r.trim()));
    if (rows.length) {
      html.push("<table>");
      rows.forEach((row, idx) => {
        const cells = row.replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
        const tag = idx === 0 ? "th" : "td";
        if (idx === 0) html.push("<thead>");
        if (idx === 1) html.push("<tbody>");
        html.push("<tr>" + cells.map((c) => `<${tag}>${renderInlineMarkdown(c)}</${tag}>`).join("") + "</tr>");
        if (idx === 0) html.push("</thead>");
      });
      if (rows.length > 1) html.push("</tbody>");
      html.push("</table>");
    }
    tableRows = [];
  };

  for (const raw of lines) {
    if (raw.trim().startsWith("```")) {
      flushList();
      flushQuote();
      flushTable();
      if (!inCode) {
        inCode = true;
        codeLang = raw.trim().slice(3).trim();
        codeBuf = [];
      } else {
        html.push(codeBlockMarkup(codeBuf.join("\n"), codeLang));
        inCode = false;
        codeLang = "";
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(raw);
      continue;
    }
    const trimmed = raw.trim();
    if (!trimmed) {
      flushList();
      flushQuote();
      flushTable();
      continue;
    }
    if (trimmed.startsWith("|") && trimmed.includes("|", 1)) {
      flushList();
      flushQuote();
      tableRows.push(trimmed);
      continue;
    }
    flushTable();
    if (trimmed.startsWith(">")) {
      flushList();
      quoteBuf.push(trimmed.replace(/^>\s?/, ""));
      continue;
    }
    flushQuote();
    const h = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (h) {
      flushList();
      const lvl = h[1].length;
      html.push(`<h${lvl}>${renderInlineMarkdown(h[2])}</h${lvl}>`);
      continue;
    }
    const ul = trimmed.match(/^[-*]\s+(.+)$/);
    if (ul) {
      if (listType !== "ul") {
        flushList();
        html.push("<ul>");
        listType = "ul";
      }
      html.push(`<li>${renderInlineMarkdown(ul[1])}</li>`);
      continue;
    }
    const ol = trimmed.match(/^\d+\.\s+(.+)$/);
    if (ol) {
      if (listType !== "ol") {
        flushList();
        html.push("<ol>");
        listType = "ol";
      }
      html.push(`<li>${renderInlineMarkdown(ol[1])}</li>`);
      continue;
    }
    flushList();
    html.push(`<p>${renderInlineMarkdown(trimmed)}</p>`);
  }
  if (inCode) {
    html.push(codeBlockMarkup(codeBuf.join("\n"), codeLang));
  }
  flushList();
  flushQuote();
  flushTable();
  return html.join("\n");
}



function hasGeneratedImages(content) {
  return /!\[[^\]]*\]\(images\/[a-f0-9]{20}\.jpg\)/.test(content);
}

async function exportBlogMarkdown(title, content) {
  const slug = slugifyBlogTitle(title);
  const illustrated = hasGeneratedImages(content);
  let blob;
  try {
    if (illustrated) {
      const response = await fetch("/api/blogs/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, content }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw Error(error.error || "Unable to export blog.");
      }
      blob = await response.blob();
    } else {
      blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = slug + (illustrated ? ".zip" : ".md");
    link.click();
    URL.revokeObjectURL(link.href);
    el("status").textContent = "Exported " + link.download;
  } catch (error) {
    el("status").textContent = error.message;
  }
}

// A local scratch editor for response code, text, and cited source excerpts.
function openOutputEditor(text, title = "Response", sources = []) {
  const dialog = document.createElement("dialog");
  dialog.className = "output-editor";
  const header = document.createElement("div");
  header.className = "output-editor-top";
  const heading = document.createElement("h2");
  heading.textContent = title;
  const close = document.createElement("button");
  close.type = "button";
  close.className = "voice-button";
  close.textContent = "Close";
  close.onclick = () => dialog.close();
  header.append(heading, close);
  const hint = document.createElement("p");
  hint.className = "output-editor-hint";
  hint.textContent = "Edit a local copy, then copy or download your changes.";
  const editor = document.createElement("textarea");
  editor.value = String(text || "");
  editor.setAttribute("aria-label", "Editable output");
  editor.spellcheck = false;
  const links = document.createElement("div");
  links.className = "output-editor-sources";
  for (const source of sources) {
    if (!source.url || !/^https?:\/\//i.test(source.url)) continue;
    const link = document.createElement("a");
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = source.source || source.url;
    links.append(link);
  }
  const actions = document.createElement("div");
  actions.className = "output-editor-actions";
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "voice-button";
  copy.textContent = "Copy";
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(editor.value); copy.textContent = "Copied"; }
    catch { copy.textContent = "Copy unavailable"; }
  };
  const download = document.createElement("button");
  download.type = "button";
  download.className = "voice-button";
  download.textContent = hasGeneratedImages(editor.value) ? "Download .zip" : "Download .md";
  editor.addEventListener("input", () => {
    download.textContent = hasGeneratedImages(editor.value) ? "Download .zip" : "Download .md";
  });
  download.onclick = () => exportBlogMarkdown(title, editor.value);
  actions.append(copy, download);
  dialog.append(header, hint, editor);
  if (links.childNodes.length) dialog.append(links);
  dialog.append(actions);
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.showModal();
  editor.focus();
}
