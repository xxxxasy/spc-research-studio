"use strict";
// 绘图页：左边写文字，右边自动排成流程图 / 技术路线图（排版在 Python 端完成，这里只负责画）

const DIAG_KEY = "spcDiagram.v1";
let DIAG_TEMPLATES = [], diagTimer = null, diagSeq = 0;

function escXml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
const safeColor = (c, dflt) => (/^#[0-9A-Fa-f]{6}$/.test(c || "") ? c : dflt);
const num = (v) => (Number.isFinite(+v) ? +(+v).toFixed(1) : 0);
const FONT_CSS = "font-family:Helvetica,Arial,'PingFang SC','Microsoft YaHei',sans-serif";

function shapeMarkup(n) {
  const x = num(n.x - n.w / 2), y = num(n.y - n.h / 2), w = num(n.w), h = num(n.h), cx = num(n.x), cy = num(n.y);
  const st = `fill="${safeColor(n.fill, "#FFFFFF")}" stroke="${safeColor(n.stroke, "#276650")}" stroke-width="1.4"`;
  switch (n.shape) {
    case "round": return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="10" ${st}/>`;
    case "stadium": return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${num(h / 2)}" ${st}/>`;
    case "diamond": return `<polygon points="${cx},${y} ${num(x + w)},${cy} ${cx},${num(y + h)} ${x},${cy}" ${st}/>`;
    case "circle": return `<ellipse cx="${cx}" cy="${cy}" rx="${num(w / 2)}" ry="${num(h / 2)}" ${st}/>`;
    case "io": { const k = 12; return `<polygon points="${num(x + k)},${y} ${num(x + w)},${y} ${num(x + w - k)},${num(y + h)} ${x},${num(y + h)}" ${st}/>`; }
    case "database": {
      const ry = 7, b = num(y + h - ry), t = num(y + ry);
      return `<path d="M${x},${t} A${num(w / 2)},${ry} 0 0 1 ${num(x + w)},${t} L${num(x + w)},${b} A${num(w / 2)},${ry} 0 0 1 ${x},${b} Z" ${st}/>` +
        `<path d="M${x},${t} A${num(w / 2)},${ry} 0 0 0 ${num(x + w)},${t}" fill="none" stroke="${safeColor(n.stroke, "#3A6EA5")}" stroke-width="1.4"/>`;
    }
    default: return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3" ${st}/>`;
  }
}

// 把排好的图变成 SVG 内容（纯函数，便于检查）；文字样式写在 style 里，导出时不会被统一字号覆盖
function diagramMarkup(L) {
  const fs = num(L.font || 13), lh = num(L.line_height || 18);
  const out = [`<defs><marker id="dga" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#5F6B66"/></marker></defs>`,
    `<rect x="0" y="0" width="${num(L.width)}" height="${num(L.height)}" fill="#FFFFFF"/>`];
  (L.groups || []).forEach(g => {
    out.push(`<rect x="${num(g.x)}" y="${num(g.y)}" width="${num(g.w)}" height="${num(g.h)}" rx="8" fill="${safeColor(g.fill, "#F2F7F3")}" stroke="${safeColor(g.stroke, "#9DBBA8")}" stroke-dasharray="5 3"/>`);
    out.push(`<text x="${num(g.x + 10)}" y="${num(g.y + 17)}" style="${FONT_CSS};font-size:${num(fs - 0.5)}px;font-weight:700;fill:#33413A">${escXml(g.label)}</text>`);
  });
  (L.edges || []).forEach(e => {
    const dash = e.style === "dashed" ? ` stroke-dasharray="6 4"` : "";
    const sw = e.style === "thick" ? 2.6 : 1.4;
    out.push(`<path d="${escXml(e.path)}" fill="none" stroke="#5F6B66" stroke-width="${sw}"${dash} marker-end="url(#dga)"/>`);
  });
  (L.nodes || []).forEach(n => {
    out.push(shapeMarkup(n));
    const lines = n.lines || [];
    const y0 = n.y - (lines.length - 1) * lh / 2 + fs * 0.36;
    lines.forEach((t, i) => out.push(`<text x="${num(n.x)}" y="${num(y0 + i * lh)}" text-anchor="middle" style="${FONT_CSS};font-size:${fs}px;fill:#1F2A24">${escXml(t)}</text>`));
  });
  (L.edges || []).forEach(e => {      // 箭头上的文字最后画，盖在线上
    if (!e.label) return;
    const w = [...e.label].reduce((s, c) => s + (c.charCodeAt(0) > 0x2e80 ? 1 : 0.56), 0) * (fs - 1.5) + 8;
    out.push(`<rect x="${num(e.lx - w / 2)}" y="${num(e.ly - 9)}" width="${num(w)}" height="17" rx="3" fill="#FFFFFF" fill-opacity="0.92"/>`);
    out.push(`<text x="${num(e.lx)}" y="${num(e.ly + 4)}" text-anchor="middle" style="${FONT_CSS};font-size:${num(fs - 1.5)}px;fill:#5F6B66">${escXml(e.label)}</text>`);
  });
  return out.join("");
}

function drawDiagram(L) {
  const svg = svgEl("svg", { viewBox: `0 0 ${num(L.width)} ${num(L.height)}`, role: "img", width: num(L.width), height: num(L.height), class: "diagram" });
  svg.innerHTML = diagramMarkup(L);
  return svg;
}

async function diagRender() {
  const text = $("diagText").value, msg = $("diagMsg"), out = $("diagOut"), seq = ++diagSeq;
  try { localStorage.setItem(DIAG_KEY, text); } catch (e) { /* 存不下就算了 */ }
  if (!text.trim()) { out.innerHTML = ""; msg.className = "msg"; msg.textContent = ""; return; }
  try {
    const L = await post("/api/diagram", { text });
    if (seq !== diagSeq) return;            // 只画最新一次
    out.innerHTML = "";
    out.append(figure(L.title || tr("流程图"), drawDiagram(L)));
    msg.className = "msg" + (L.warnings && L.warnings.length ? " warn" : "");
    msg.textContent = L.warnings && L.warnings.length ? L.warnings.join("；") :
      tr("已排好") + `：${L.nodes.length} ${tr("个节点")}，${L.edges.length} ${tr("条箭头")}`;
  } catch (e) {
    if (seq !== diagSeq) return;
    msg.className = "msg err"; msg.textContent = e.message;   // 出错时保留上一张图
  }
}
function diagSchedule() { clearTimeout(diagTimer); diagTimer = setTimeout(diagRender, 450); }

const tplText = (t) => (typeof LANG !== "undefined" && LANG === "en" && t.text_en ? t.text_en : t.text);
function diagLoadTemplate(key, confirmReplace) {
  const t = DIAG_TEMPLATES.find(x => x.key === key); if (!t) return;
  const box = $("diagText"), text = tplText(t);
  if (confirmReplace && box.value.trim() && box.value !== text && !confirm(tr("用模板替换当前内容？"))) return;
  box.value = text; diagRender();
}

async function diagInit() {
  if (!$("diagText")) return;
  try {
    const r = await fetch("/api/diagram/templates").then(x => x.json());
    DIAG_TEMPLATES = r.templates || [];
  } catch (e) { DIAG_TEMPLATES = []; }
  const sel = $("diagTpl"); sel.innerHTML = "";
  DIAG_TEMPLATES.forEach(t => sel.append(el("option", t.hint ? { value: t.key, title: t.hint } : { value: t.key }, t.title)));
  // 模板旁边的一句“适合画什么”
  let hint = $("diagTplHint");
  if (!hint) { hint = el("p", { class: "small", id: "diagTplHint" }); sel.insertAdjacentElement("afterend", hint); }
  const syncHint = () => { const t = DIAG_TEMPLATES.find(x => x.key === sel.value); hint.textContent = t && t.hint ? tr("适合画：") + tr(t.hint) : ""; };
  sel.addEventListener("change", syncHint); syncHint();
  if (typeof document !== "undefined") document.addEventListener("langchange", syncHint);
  $("diagLoad").onclick = () => diagLoadTemplate(sel.value, true);
  $("diagText").addEventListener("input", diagSchedule);
  $("diagText").addEventListener("change", diagRender);    // 打开项目时也会重画
  let saved = null; try { saved = localStorage.getItem(DIAG_KEY); } catch (e) { /* 无 */ }
  if (saved && saved.trim()) { $("diagText").value = saved; }
  else if (DIAG_TEMPLATES.length) { $("diagText").value = tplText(DIAG_TEMPLATES[0]); }
  const tab = $("tab-diagram");
  if (tab && !tab.classList.contains("hidden")) diagRender();
}
if (typeof document !== "undefined") document.addEventListener("pageshown", (ev) => { if (ev.detail.name === "diagram" && ev.detail.first && $("diagText")) diagRender(); });

if (typeof module !== "undefined") module.exports = { diagramMarkup, escXml };
else diagInit();
