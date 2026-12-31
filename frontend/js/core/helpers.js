// Shared DOM helpers, SVG icon registry, and formatting utilities.

let documents = [];
const el = (id) => document.getElementById(id);
const icons = {
  speaker: `<path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15 8a5 5 0 0 1 0 8M18 5a9 9 0 0 1 0 14"/>`,
  stop: `<rect x="6" y="6" width="12" height="12" rx="2"/>`,
  copy: `<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>`,
  reload: `<path d="M20 11a8 8 0 1 0-2.4 5.7L20 14"/><path d="M20 4v7h-7"/>`,
  up: `<path d="M7 10v9H3v-9zM7 11l4-7c.9-1.6 3-.9 3 1v4h4.5a2 2 0 0 1 2 2.4l-1.3 6.3a2 2 0 0 1-2 1.6H7"/>`,
  down: `<path d="M7 14V5H3v9zM7 13l4 7c.9 1.6 3 .9 3-1v-4h4.5a2 2 0 0 0 2-2.4l-1.3-6.3a2 2 0 0 0-2-1.6H7"/>`,
  activity: `<path d="M4 12h4l3-7 3 14 3-7h3"/><rect x="2" y="2" width="20" height="20" rx="5"/>`,
  microphoneOff: `<path d='m3 3 18 18M9 9v3a3 3 0 0 0 5 2M9 5a3 3 0 0 1 6 1v3M5 11a7 7 0 0 0 12 5M19 11a7 7 0 0 1-.2 1.7M12 18v3M9 21h6'/>`,
  microphone: `<rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M9 21h6"/>`,
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "ui-icon");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = icons[name];
  return svg;
}
function setIcon(button, name) {
  button.replaceChildren(icon(name));
}
Object.assign(icons, {
  pause: `<path d='M9 5v14M15 5v14' stroke-width='3'/>`,
  play: `<path d='m8 5 12 7-12 7z'/>`,
  compose:
    "<path d='M14 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8'/><path d='m13 11 7-7 2 2-7 7-3 1z'/>",
  document: "<path d='M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6'/>",
  globe:
    "<circle cx='12' cy='12' r='9'/><path d='M3 12h18M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18'/>",
  compare:
    "<rect x='3' y='4' width='7' height='16' rx='2'/><rect x='14' y='4' width='7' height='16' rx='2'/><path d='M6 8h1M6 12h1M17 8h1M17 12h1'/>",
  summarize: "<path d='M4 5h16M4 10h16M4 15h10M4 20h7'/>",
  blog: "<path d='M4 4h10v4H4zM4 12h16M4 16h12M4 20h8M17 4l3 3-6 6-3 0 0-3z'/>",
  chat: "<path d='M4 5h16v11H9l-5 4V5z'/><path d='M8 9h8M8 12h6'/>",
  slides: "<rect x='3' y='4' width='18' height='12' rx='2'/><path d='M8 20h8M12 16v4M7 9h5M7 12h10'/>",
  quiz: "<rect x='4' y='3' width='16' height='18' rx='2'/><path d='M8 8h8M8 12h8M8 16h5'/><circle cx='16' cy='16' r='1.5'/>",
  research:
    "<circle cx='11' cy='11' r='6'/><path d='m20 20-4.2-4.2M11 8v6M8 11h6'/>",
  download: "<path d='M12 3v12m-5-5 5 5 5-5M4 17v4h16v-4'/>",
});

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function slugifyBlogTitle(raw) {
  return (
    String(raw || "blog")
      .toLowerCase()
      .replace(/[^a-z0-9 _-]+/g, "")
      .trim()
      .replace(/\s+/g, "_") || "blog"
  );
}

function formatDuration(ms) {
  if (!Number.isFinite(ms) || ms < 0) return "—";
  if (ms < 1000) return Math.round(ms) + " ms";
  if (ms < 59950) return (ms / 1000).toFixed(1) + " s";
  const totalSec = Math.round(ms / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return mins + "m" + (secs ? " " + secs + "s" : "");
}
function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 1024) return (bytes || 0) + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

