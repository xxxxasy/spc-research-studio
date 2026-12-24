"use strict";
// 绘图页：左边写文字，右边自动排成流程图 / 技术路线图（排版在 Python 端完成，这里只负责画）。
// 画法与方法设计页的技术路线图共用 diagstyle.js：主题配色、阶段编号圆标、线条图标、图例、细箭头。
// 上面有模板库（缩略图）和配色主题选择；主题写在图的文字里（“主题 …”一行），保存、打开项目时跟着文字走。

const DIAG_KEY = "spcDiagram.v1";
const DIAG_DS = typeof DiagStyle !== "undefined" ? DiagStyle : (typeof require !== "undefined" ? require("./diagstyle.js") : null);
let DIAG_TEMPLATES = [], diagTimer = null, diagSeq = 0;
const DIAG_THUMBS = {};

function escXml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
const safeColor = (c, dflt) => (/^#[0-9A-Fa-f]{6}$/.test(c || "") ? c : dflt);
const num = (v) => (Number.isFinite(+v) ? +(+v).toFixed(1) : 0);
const FONT_CSS = DIAG_DS ? DIAG_DS.FONT_CSS : "font-family:Helvetica,Arial,'PingFang SC','Microsoft YaHei',sans-serif";

// el() 只接受文字；这里可以放子元素
function diagEl(tag, attrs, ...kids) {
  const e = el(tag, attrs || {});
  kids.forEach(k => e.append(typeof k === "string" ? document.createTextNode(k) : k));
  return e;
}
function diagEn() { return typeof LANG !== "undefined" && LANG === "en"; }

// 把排好的图变成 SVG 内容（纯函数，便于检查）。opt.prefix：箭头、阴影的编号前缀（同页多张图时各不相同）
function diagramMarkup(L, opt = {}) {
  const DS = DIAG_DS, M = DS.METRICS, th = DS.theme(L.theme), pre = opt.prefix || "dg";
  const fs = num(L.font || 13), lh = num(L.line_height || 18), body = num(fs - 0.8);
  const margin = num(L.margin || 20);
  const out = [`<defs>${DS.defs(pre, th)}</defs>`,
    `<rect x="0" y="0" width="${num(L.width)}" height="${num(L.height)}" fill="#FFFFFF"/>`];
  out.push(DS.titleMarkup(L.title || "", L.subtitle || "", margin, margin, th));
  (L.groups || []).forEach(g => {
    out.push(`<rect x="${num(g.x)}" y="${num(g.y)}" width="${num(g.w)}" height="${num(g.h)}" rx="${M.lane_radius}" fill="${safeColor(g.fill, "#F5F6F8")}" stroke="${safeColor(g.stroke, "#C9D1DE")}" stroke-width="1" stroke-dasharray="4 3"/>`);
    out.push(DS.stageHeadMarkup(g.x + 11, g.y + 18, g.label || "", g.num, th, safeColor(g.head, th.ink), { px: 13 }));
  });
  (L.edges || []).forEach(e => {
    const thick = e.style === "thick";
    const dash = e.style === "dashed" ? ` stroke-dasharray="5 4"` : "";
    out.push(`<path d="${escXml(e.path)}" fill="none" stroke="${thick ? th.accent : th.edge}" stroke-width="${thick ? 2 : M.edge_w}" stroke-linecap="round"${dash} marker-end="url(#${pre}${thick ? "ArrowAccent" : "Arrow"})"/>`);
  });
  const shadow = th.shadow ? ` filter="url(#${pre}Shadow)"` : "";
  (L.nodes || []).forEach(n => {
    const x = n.x - n.w / 2, y = n.y - n.h / 2, accent = n.color === "accent";
    out.push(DS.shapeMarkup(n.shape, x, y, n.w, n.h, safeColor(n.fill, "#FFFFFF"), safeColor(n.stroke, th.muted), accent ? M.accent_w : M.node_w, shadow));
    const icon = n.icon && DS.hasIcon(n), isp = icon ? M.icon_space : 0;
    if (icon) {      // 图标颜色：强调色节点和白 / 灰节点用强调色，其他彩色节点用自己的边框色
      const colored = n.color && n.color !== "white" && n.color !== "gray" && n.color !== "accent";
      const stroke = colored ? safeColor(n.stroke, th.accent) : th.accent;
      out.push(DS.iconMarkup(n.icon, x + 10, n.y - M.icon_box / 2, M.icon_box, stroke, DS.mix(stroke, "#FFFFFF", 0.86)));
    }
    const lines = n.lines || [], head = Math.min(+n.head || 0, lines.length);
    const y0 = n.y - (lines.length - 1) * lh / 2 + fs * 0.36 + (n.shape === "database" ? 3 : 0);
    const cx = num(n.x + isp / 2);
    lines.forEach((t, i) => {
      const st = i < head ? `font-size:${fs}px;font-weight:700;fill:${th.ink}` :
        head ? `font-size:${body}px;fill:${th.body}` : `font-size:${fs}px;font-weight:500;fill:${th.ink}`;
      out.push(`<text x="${cx}" y="${num(y0 + i * lh)}" text-anchor="middle" style="${FONT_CSS};${st}">${escXml(t)}</text>`);
    });
  });
  (L.edges || []).forEach(e => {      // 箭头上的文字最后画，白底小圆角标签盖在线上
    if (!e.label) return;
    const w = DS.textWidth(e.label, fs - 1.5) + 12;
    out.push(`<rect x="${num(e.lx - w / 2)}" y="${num(e.ly - 9)}" width="${num(w)}" height="18" rx="9" fill="#FFFFFF" fill-opacity="0.96"/>`);
    out.push(`<text x="${num(e.lx)}" y="${num(e.ly + 4)}" text-anchor="middle" style="${FONT_CSS};font-size:${num(fs - 1.5)}px;fill:${th.muted}">${escXml(e.label)}</text>`);
  });
  if (L.legend && L.legend.length && L.legend_y != null) out.push(DS.legendMarkup(L.legend, margin, L.legend_y, th));
  return out.join("");
}

function drawDiagram(L) {
  const svg = svgEl("svg", { viewBox: `0 0 ${num(L.width)} ${num(L.height)}`, role: "img", width: num(L.width), height: num(L.height), class: "diagram", "data-nofs": "1" });
  svg.innerHTML = diagramMarkup(L);
  return svg;
}

async function diagRender() {
  const text = $("diagText").value, msg = $("diagMsg"), out = $("diagOut"), seq = ++diagSeq;
  try { localStorage.setItem(DIAG_KEY, text); } catch (e) { /* 存不下就算了 */ }
  if (!text.trim()) { diagMarkStale(false); out.innerHTML = ""; msg.className = "msg"; msg.textContent = ""; return; }
  try {
    const L = await post("/api/diagram", { text });
    if (seq !== diagSeq) return;            // 只画最新一次
    diagMarkStale(false);
    out.innerHTML = "";
    out.append(figure(L.title || tr("流程图"), drawDiagram(L)));
    const th = $("diagTheme");
    if (th && L.theme && th.value !== L.theme) { th.value = L.theme; if (th.syncSwatch) th.syncSwatch(); }
    msg.className = "msg" + (L.warnings && L.warnings.length ? " warn" : "");
    msg.textContent = L.warnings && L.warnings.length ? L.warnings.join("；") :
      tr("已排好") + `：${L.nodes.length} ${tr("个节点")}，${L.edges.length} ${tr("条箭头")}`;
  } catch (e) {
    if (seq !== diagSeq) return;
    msg.className = "msg err"; msg.textContent = e.message;   // 出错时保留上一张图，但标成旧图
    diagMarkStale(true);
  }
}
// 文字写错没能重画时：上一张图变灰，上面写明这是旧图，“加入报告”和图的导出按钮先不可点（导出的会是和文字对不上的旧图）
function diagMarkStale(on) {
  const out = $("diagOut"); if (!out) return;
  const has = !!out.querySelector(".figure, svg");
  const show = on && has;
  out.classList.toggle("rs-stale", show);
  let note = $("diagStaleNote");
  if (show && !note && out.parentNode) {
    note = el("div", { id: "diagStaleNote", class: "uxstale rsnote", role: "status" }, tr("旧图：图的文字有误，没能重画；下面是上一次排好的图。改正文字后会自动重画。"));
    out.parentNode.insertBefore(note, out);
  } else if (!show && note) note.remove();
  out.querySelectorAll("button").forEach(b => {
    if (b.classList.contains("linkish")) return;
    if (show) { if (!b.dataset.diagoff) { b.dataset.diagoff = "1"; b.dataset.diagwas = b.disabled ? "1" : ""; } b.disabled = true; }
    else if (b.dataset.diagoff) { b.disabled = b.dataset.diagwas === "1"; delete b.dataset.diagoff; delete b.dataset.diagwas; }
  });
}
function diagSchedule() { clearTimeout(diagTimer); diagTimer = setTimeout(diagRender, 450); }

// ---------------------------------------------------------------- 主题：改写文字里的“主题 …”一行（没有就加在标题后面）
// 按编号或中英文名找主题（与 diagstyle.py 的 find_theme 一致）；找不到返回 null
function diagFindTheme(v) {
  if (!DIAG_DS) return null;
  const norm = (s) => String(s || "").replace(/\s+/g, "").toLowerCase();
  const low = norm(v);
  return DIAG_DS.themeIds().find(id => {
    const t = DIAG_DS.DATA.themes[id];
    const names = [id, norm(t.name), norm(t.name_en)];
    return names.concat(names.map(n => n.replace(/[（(].*$/, ""))).includes(low);
  }) || null;
}
function diagSetTheme(text, id, en) {
  const lines = String(text || "").split("\n");
  const k = lines.findIndex(l => {
    const m = l.match(/^\s*(?:主题|配色|theme)(?:\s*[:：]\s*|\s+)(.+?)\s*$/i);
    return m && !/->|==>/.test(l) && diagFindTheme(m[1].replace(/\s#.*$/, ""));
  });
  if (k >= 0) {
    const word = lines[k].trim().match(/^(主题|配色|theme)/i)[1];
    lines[k] = `${lines[k].match(/^\s*/)[0]}${word} ${id}`;
    return lines.join("\n");
  }
  if (DIAG_DS && id === DIAG_DS.DATA.default) return lines.join("\n");   // 默认主题不必写
  const word = en || /^\s*(?:title|direction)\b/im.test(text) ? "theme" : "主题";
  let at = 0;
  while (at < lines.length && /^\s*(?:标题|副标题|title|subtitle)\s*[:：]/i.test(lines[at])) at++;
  lines.splice(at, 0, `${word} ${id}`);
  return lines.join("\n");
}
function diagCurrentTheme() {
  const t = typeof document !== "undefined" ? $("diagTheme") : null;
  return t ? t.value : (DIAG_DS ? DIAG_DS.DATA.default : "academic");
}

const tplText = (t) => (diagEn() && t.text_en ? t.text_en : t.text);
function diagLoadTemplate(key, confirmReplace) {
  const t = DIAG_TEMPLATES.find(x => x.key === key); if (!t) return;
  const box = $("diagText"), text = diagSetTheme(tplText(t), diagCurrentTheme(), diagEn());
  if (confirmReplace && box.value.trim() && box.value !== text && !confirm(tr("用模板替换当前内容？"))) return;
  box.value = text; diagRender();
  const sel = $("diagTpl");
  if (sel && sel.value !== key) { sel.value = key; sel.dispatchEvent(new Event("change", { bubbles: true })); }
}

// ---------------------------------------------------------------- 模板库：缩略图 + 名称 + 适合画什么
const DIAG_FEATURED = ["method_overview", "roadmap", "framework", "comparison", "pipeline"];
async function diagThumb(t, i) {
  const theme = diagCurrentTheme(), key = `${t.key}|${diagEn() ? "en" : "zh"}|${theme}`;
  if (!DIAG_THUMBS[key]) DIAG_THUMBS[key] = post("/api/diagram", { text: diagSetTheme(tplText(t), theme, diagEn()) });
  const L = await DIAG_THUMBS[key];
  const svg = svgEl("svg", { viewBox: `0 0 ${num(L.width)} ${num(L.height)}`, role: "img", class: "diag-thumb", "data-nofs": "1",
    preserveAspectRatio: "xMidYMid meet" });
  svg.innerHTML = diagramMarkup(L, { prefix: `dgt${i}x` });
  return svg;
}
function diagRenderGallery() {
  const grid = $("diagGallery"); if (!grid) return;
  grid.innerHTML = "";
  const rank = (t) => { const i = DIAG_FEATURED.indexOf(t.key); return i < 0 ? 99 : i; };
  const order = DIAG_TEMPLATES.map((t, i) => [t, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(x => x[0]);
  order.forEach((t, i) => {
    const pic = diagEl("div", { class: "diag-pic" }, el("span", { class: "small" }, tr("正在画…")));
    const card = diagEl("button", { class: "diag-card", type: "button", title: t.hint ? tr("适合画：") + tr(t.hint) : "" },
      pic, el("div", { class: "diag-name" }, (rank(t) < 99 ? "★ " : "") + tr(t.title)),
      el("div", { class: "diag-hint small" }, t.hint ? tr(t.hint) : ""));
    card.onclick = () => diagLoadTemplate(t.key, true);
    grid.append(card);
    diagThumb(t, i).then(svg => { pic.innerHTML = ""; pic.append(svg); }).catch(() => { pic.innerHTML = ""; });
  });
}
function diagStyleOnce() {
  if ($("diag-style")) return;
  const s = el("style", { id: "diag-style" });
  s.textContent = `
#diagGallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:10px;margin:8px 0 4px;max-height:520px;overflow:auto;padding:2px}
#diagGallery .diag-card{display:flex;flex-direction:column;align-items:stretch;text-align:left;padding:8px;border:1px solid var(--border);border-radius:0;background:var(--surface);cursor:pointer;color:inherit;font:inherit;min-width:0;margin:0}
#diagGallery .diag-card:hover{border-color:var(--accent);box-shadow:var(--shadow-2)}
#diagGallery .diag-pic{height:104px;display:flex;align-items:center;justify-content:center;background:var(--surface-subtle);border-radius:0;overflow:hidden}
#diagGallery .diag-thumb{width:100%;height:100%}
#diagGallery .diag-name{font-weight:600;margin-top:6px;font-size:13px;color:var(--text-strong)}
#diagGallery .diag-hint{color:var(--text-muted);line-height:1.35;margin-top:2px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.diag-themes{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:6px 0}
.diag-themes select{width:auto;margin:0}
.diag-themes .diag-sw{display:inline-block;width:12px;height:12px;border-radius:0;vertical-align:-1px;margin-right:2px;border:1px solid var(--border)}
`;
  document.head.append(s);
}

function diagBuildControls(anchor) {
  diagStyleOnce();
  if ($("diagTheme")) return;
  const DS = DIAG_DS;
  const themeSel = el("select", { id: "diagTheme", title: tr("配色主题：换主题时整张图一起换色（写在图的文字里的“主题 …”一行）") });
  DS.themeIds().forEach(id => themeSel.append(el("option", { value: id }, DS.themeName(id, diagEn()))));
  themeSel.value = DS.DATA.default;
  const swatch = el("span", {});
  themeSel.syncSwatch = () => {
    const th = DS.theme(themeSel.value);
    swatch.innerHTML = "";
    [th.accent, th.lane.blue[1], th.lane.green[1], th.lane.orange[1]].forEach(c => swatch.append(el("span", { class: "diag-sw", style: `background:${c}` })));
  };
  themeSel.onchange = () => {
    themeSel.syncSwatch();
    const box = $("diagText");
    if (box.value.trim()) { box.value = diagSetTheme(box.value, themeSel.value, diagEn()); diagRender(); }
    const g = $("diagGalleryBox"); if (g && g.open) diagRenderGallery();
  };
  themeSel.syncSwatch();
  const row = diagEl("div", { class: "diag-themes" }, el("label", { for: "diagTheme", style: "margin:0" }, tr("主题")), themeSel, swatch);
  const gallery = diagEl("details", { class: "help", id: "diagGalleryBox" },
    el("summary", {}, tr("模板库（点缩略图套用；★ 是论文常用的五类图）")),
    el("p", { class: "small" }, tr("画法参照顶级会议方法总览图和 Nature / Science 示意图的常见做法：白底细线、统一圆角、每个主题只有一个强调色（用来突出本文方法）、阶段编号和小图标。")),
    el("div", { id: "diagGallery" }));
  gallery.addEventListener("toggle", () => { if (gallery.open) diagRenderGallery(); });
  anchor.insertAdjacentElement("afterend", gallery);
  anchor.insertAdjacentElement("afterend", row);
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
  if (DIAG_DS) diagBuildControls(sel.closest(".row") || hint);
  document.addEventListener("langchange", () => {
    syncHint();
    // 文字还是模板原样（没改过）时，换成另一种语言的模板；自己改过的不动
    const cur = $("diagText").value.trim();
    for (const t of DIAG_TEMPLATES) {
      const hit = [t.text, t.text_en].filter(Boolean).some(x => [x, diagSetTheme(x, diagCurrentTheme(), true), diagSetTheme(x, diagCurrentTheme(), false)].some(y => y.trim() === cur));
      if (hit) { $("diagText").value = diagSetTheme(tplText(t), diagCurrentTheme(), diagEn()); diagRender(); break; }
    }
    const th = $("diagTheme");
    if (th && DIAG_DS) [...th.options].forEach(o => { o.textContent = DIAG_DS.themeName(o.value, diagEn()); });
    const g = $("diagGalleryBox"); if (g && g.open) diagRenderGallery();
  });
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

if (typeof module !== "undefined") module.exports = { diagramMarkup, escXml, diagSetTheme, diagFindTheme };
else diagInit();
