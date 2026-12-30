// Lightweight XSS-safe Markdown-to-HTML renderer for Blog Studio.

function renderInlineMarkdown(line) {
  let out = escapeHtml(line);
  // Inline code first
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  // Links [label](url) — allow only http/https
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  // Bold then italic
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return out;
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
        const langLabel = codeLang ? escapeHtml(codeLang.toUpperCase()) : "CODE";
        const codeText = escapeHtml(codeBuf.join("\n"));
        html.push(
          `<div class="blog-code-block"><div class="blog-code-head"><span>${langLabel}</span><button type="button" class="blog-code-copy" aria-label="Copy code">Copy</button></div><pre><code${codeLang ? ` class="lang-${escapeHtml(codeLang)}"` : ""}>${codeText}</code></pre></div>`,
        );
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
    const langLabel = codeLang ? escapeHtml(codeLang.toUpperCase()) : "CODE";
    html.push(
      `<div class="blog-code-block"><div class="blog-code-head"><span>${langLabel}</span><button type="button" class="blog-code-copy" aria-label="Copy code">Copy</button></div><pre><code>${escapeHtml(codeBuf.join("\n"))}</code></pre></div>`,
    );
  }
  flushList();
  flushQuote();
  flushTable();
  return html.join("\n");
}

