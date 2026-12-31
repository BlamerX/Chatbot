// One Mermaid renderer shared by slide, article and chat previews.
let mermaidLoadPromise = null;
let mermaidRenderSeq = 0;
let mermaidRenderQueue = Promise.resolve();
const mermaidRepairCache = new Map();
function normalizeMermaidCode(raw) {
  let code = String(raw || "").trim();
  code = code.replace(/^```(?:mermaid)?\s*|\s*```$/gi, "").trim();
  code = code.replace(/%n/g, "\n").replace(/\\n/g, "\n");
  code = code.replace(/<br\s*\/?>/gi, "\n");
  code = code.replace(/;\s*/g, "\n");
  code = code.replace(/^((?:flowchart|graph)\s+(?:TB|TD|BT|RL|LR))\s+(?=\S)/i, "$1\n");
  code = code.replace(/[ \t]{2,}(?=[A-Za-z_][A-Za-z0-9_]*\[[^\]\n]*\](?:[ \t]{2,}|[ \t]*$))/gm, "\n");
  code = code.replace(/[ \t]{2,}(?=[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]\n]*\]|\([^\n)]*\)|\{[^\n}]*\})?[ \t]*(?:-->|---|-\.->|==>|--))/g, "\n");
  code = code.replace(/\s+(?=(?:style|classDef|class|subgraph)\b)/g, "\n");
  // Safely quote bracket labels that contain unquoted special characters like /, &, (), or :
  code = code.replace(/\[([^\]"\n]+)\]/g, (full, inner) => {
    const t = inner.trim();
    if (!t || /^https?:/.test(t)) return full;
    if (/[&()/:]/.test(t)) return '["' + t.replace(/"/g, "'") + '"]';
    return full;
  });
  code = code.replace(/^(\s*subgraph\s+[\w-]+\s*\["[^"\n]+")\s*$/gm, "$1]");
  return code
    .split("\n")
    .map((l) => l.trimEnd())
    .filter((l) => l.trim().length > 0)
    .join("\n")
    .trim();
}

function ensureMermaidLoaded() {
  if (window.mermaid) return Promise.resolve(window.mermaid);
  if (mermaidLoadPromise) return mermaidLoadPromise;
  mermaidLoadPromise = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js";
    s.async = true;
    s.onload = () => {
      try {
        window.mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          flowchart: { htmlLabels: false, curve: "linear", nodeSpacing: 45, rankSpacing: 60, padding: 12, useMaxWidth: true },
        });
        resolve(window.mermaid);
      } catch (e) {
        reject(e);
      }
    };
    s.onerror = () => {
      mermaidLoadPromise = null;
      s.remove();
      reject(new Error("Mermaid CDN unavailable."));
    };
    document.head.append(s);
  });
  return mermaidLoadPromise;
}


function renderMermaidInto(container, source, theme = "default") {
  const render = async () => {
    const mm = await ensureMermaidLoaded();
    mm.initialize({ startOnLoad: false, securityLevel: "strict", theme,
      flowchart: { htmlLabels: false, curve: "linear", nodeSpacing: 45, rankSpacing: 60, padding: 12, useMaxWidth: true } });
    let code = String(source || "").trim();
    try {
      await mm.parse(code);
    } catch {
      code = normalizeMermaidCode(code);
      try {
        await mm.parse(code);
      } catch (error) {
        const original = code;
        if (!mermaidRepairCache.has(original)) {
          mermaidRepairCache.set(original, (async () => {
            const response = await fetch('/api/mermaid/repair', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ source: original.slice(0, 6000), parser_error: String(error.message || error).slice(0, 500) }),
              signal: AbortSignal.timeout(45000),
            });
            if (!response.ok) throw new Error('Diagram correction unavailable.');
            const data = await response.json();
            await mm.parse(data.diagram_code);
            return data.diagram_code;
          })());
        }
        code = await mermaidRepairCache.get(original);
      }
    }
    const { svg } = await mm.render("ql_mermaid_" + (++mermaidRenderSeq), code);
    const parsed = new DOMParser().parseFromString(svg, "image/svg+xml");
    if (parsed.querySelector("parsererror") || parsed.documentElement.localName !== "svg") throw new Error("Invalid diagram SVG.");
    if (container.isConnected) container.replaceChildren(document.importNode(parsed.documentElement, true));
  };
  const job = mermaidRenderQueue.then(render);
  mermaidRenderQueue = job.catch(() => {});
  return job;
}

function bindMermaidBlocks(container) {
  container.querySelectorAll('.blog-code-block').forEach(block => {
    const language = block.querySelector('.blog-code-head span')?.textContent?.trim().toLowerCase();
    if (language !== 'mermaid' || block.dataset.diagramBound) return;
    block.dataset.diagramBound = 'true';
    const pre = block.querySelector('pre');
    const source = pre.textContent;
    const diagram = document.createElement('div');
    diagram.className = 'shared-mermaid-render';
    diagram.textContent = 'Rendering diagram…';
    pre.hidden = true;
    block.insertBefore(diagram, pre);
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.textContent = 'Source';
    toggle.onclick = () => {
      pre.hidden = !pre.hidden;
      diagram.hidden = !pre.hidden;
      toggle.textContent = pre.hidden ? 'Source' : 'Diagram';
    };
    block.querySelector('.code-actions').prepend(toggle);
    renderMermaidInto(diagram, source).catch(() => {
      diagram.textContent = 'Diagram unavailable. View source to inspect it.';
      pre.hidden = false;
      toggle.textContent = 'Diagram';
    });
  });
}
