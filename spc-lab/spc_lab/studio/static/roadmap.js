"use strict";
// 方法设计 → 流程图 / 技术路线图：按“方法设计”里定好的结构（统计量定义、参数、模拟设置、因果数据集）一键生成，
// 在页面上编辑（拖动、增删节点和箭头、改文字、形状、颜色，撤销 / 重做），导出 draw.io、PowerPoint（可编辑）、SVG、PNG、PDF。
// 排版和 draw.io / PPT 文件在 Python 端（roadmap.py）完成；这里负责画图和编辑。
// 对外：window.getRoadmapState() 取出当前的图（普通 JSON，可存进项目文件）；window.setRoadmapState(state) 放回去。
// 依赖 common.js（$、el、post、svgEl、svgString、downloadSVG）；method.js 的 methodDefinition / METHOD_LIST、
// sim.js 的模拟设置控件、causal.js 存在本地的因果方程（都不存在时跳过）。

const RM_KEY = "spcRoadmap.v1";
const RM_PALETTE = {   // 与 roadmap.py 的 PALETTE 一致：[底色, 边框]
  blue: ["#EAF1FA", "#3A6EA5"], green: ["#E8F3EC", "#2E7D57"], orange: ["#FDF1E3", "#C27C1A"], purple: ["#F2ECF8", "#7E57A8"],
  red: ["#FBECEA", "#B8433A"], teal: ["#E6F4F3", "#2A8C88"], gray: ["#F1F3F2", "#5F6B66"], white: ["#FFFFFF", "#33413A"],
};
const RM_LANE_BG = {
  blue: ["#F6F9FD", "#BFD0E6"], green: ["#F5FAF6", "#BCD9C7"], orange: ["#FEF9F2", "#E8CDA3"], purple: ["#F9F6FC", "#D3C3E6"],
  red: ["#FDF7F6", "#E5BDB8"], teal: ["#F4FAFA", "#B5DAD8"], gray: ["#F8F9F8", "#CDD3D0"], white: ["#FFFFFF", "#D5DBD7"],
};
const RM_COLOR_NAMES = { blue: "蓝", green: "绿", orange: "橙", purple: "紫", red: "红", teal: "青", gray: "灰", white: "白" };
const RM_SHAPES = [["round", "圆角矩形"], ["rect", "矩形"], ["stadium", "开始 / 结束"], ["diamond", "判断（菱形）"],
  ["database", "数据（圆柱）"], ["io", "输入输出（平行四边形）"], ["circle", "圆"]];
const RM_TEMPLATES = [["lanes", "多阶段技术路线图（泳道）"], ["vertical", "竖向流程"], ["lr", "左右流程"]];
const RM_TITLE_PX = 13, RM_BODY_PX = 11.5, RM_TITLE_LH = 17, RM_BODY_LH = 15.5;
const RM_NODE_W = { vertical: 236, lanes: 156, lr: 176 };
const RM_FONT = "font-family:Helvetica,Arial,'PingFang SC','Microsoft YaHei',sans-serif";
const RM_EDGE = "#5F6B66";
const RM_NO_START = "，。、；：！？）」』》,.;:!?)%";

const RM = { state: null, sel: null, connect: false, src: null, drag: null, undo: [], redo: [], inited: false, seq: 0 };
const rmT = (s) => (typeof tr === "function" ? tr(s) : s);
const rmClone = (o) => JSON.parse(JSON.stringify(o));
const rmNum = (v) => (Number.isFinite(+v) ? +(+v).toFixed(1) : 0);
function rmEsc(s) {
  return String(s === null || s === undefined ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
const rmHex = (c, d) => (/^#[0-9A-Fa-f]{6}$/.test(c || "") ? c : d);

// ================================================================ 文字尺寸（与 roadmap.py 同一套估算）
function rmCw(ch) {
  if (ch === " ") return 0.3;
  const c = ch.codePointAt(0);
  const wide = (c >= 0x1100 && c <= 0x115F) || (c >= 0x2E80 && c <= 0xA4CF && c !== 0x303F) || (c >= 0xAC00 && c <= 0xD7A3) ||
    (c >= 0xF900 && c <= 0xFAFF) || (c >= 0xFE30 && c <= 0xFE4F) || (c >= 0xFF00 && c <= 0xFF60) || (c >= 0xFFE0 && c <= 0xFFE6) ||
    (c >= 0x20000 && c <= 0x3FFFD);
  return wide ? 1 : 0.56;
}
function rmWrap(para, widthPx, fontPx) {
  const limit = Math.max(2, widthPx / fontPx), out = [];
  let line = "", w = 0;
  for (const ch of para) {
    const cw = rmCw(ch);
    if (w + cw > limit && line && !RM_NO_START.includes(ch)) {     // 标点不放在行首
      const sp = line.lastIndexOf(" ");
      if (ch !== " " && sp > 0 && cw < 1 && [...line.slice(sp)].every(c => rmCw(c) < 1)) {
        out.push(line.slice(0, sp)); line = line.slice(sp + 1); w = [...line].reduce((s, c) => s + rmCw(c), 0);
      } else {
        out.push(line); line = ""; w = 0;
        if (ch === " ") continue;
      }
    }
    line += ch; w += cw;
  }
  out.push(line);
  return out;
}
function rmLines(text, widthPx) {
  const out = [];
  String(text || "").split("\n").forEach((p, k) => rmWrap(p, widthPx, k === 0 ? RM_TITLE_PX : RM_BODY_PX).forEach(l => out.push([l, k === 0])));
  return out.slice(0, 12).length ? out.slice(0, 12) : [["", true]];
}
function rmInner(n) {
  if (n.shape === "diamond") return n.w * 0.62;
  if (n.shape === "circle") return n.w * 0.7;
  if (n.shape === "io") return n.w - 40;
  return n.w - 22;
}
// 改了文字或形状以后按当前宽度重新算高度（菱形、圆另算）
function rmResize(n, tpl) {
  const base = RM_NODE_W[tpl] || 160;
  if (n.shape === "diamond") n.w = Math.max(n.w, base * 1.18);
  const lines = rmLines(n.text, rmInner(n));
  const th = lines.reduce((s, [, t]) => s + (t ? RM_TITLE_LH : RM_BODY_LH), 0);
  let h = Math.max(46, th + 18);
  if (n.shape === "diamond") h = Math.max(80, th * 1.7 + 26);
  else if (n.shape === "circle") { const d = Math.max(base * 0.7, th + 40); n.w = d; h = d; }
  else if (n.shape === "database") h += 14;
  n.h = rmNum(h);
}

// ================================================================ 箭头路线（与 roadmap.py 的 route 一致）
function rmRoute(a, b, flow) {
  const ax0 = a.x, ax1 = a.x + a.w, ay0 = a.y, ay1 = a.y + a.h, bx0 = b.x, bx1 = b.x + b.w, by0 = b.y, by1 = b.y + b.h;
  const ox = Math.min(ax1, bx1) - Math.max(ax0, bx0) > 0, oy = Math.min(ay1, by1) - Math.max(ay0, by0) > 0;
  const horiz = oy && !ox ? true : (ox && !oy ? false : (!ox && !oy ? flow === "LR" : false));
  const acx = (ax0 + ax1) / 2, acy = (ay0 + ay1) / 2, bcx = (bx0 + bx1) / 2, bcy = (by0 + by1) / 2;
  let p1, p2, pts;
  if (horiz) {
    [p1, p2] = bcx >= acx ? [[ax1, acy], [bx0, bcy]] : [[ax0, acy], [bx1, bcy]];
    const mx = (p1[0] + p2[0]) / 2;
    pts = Math.abs(p1[1] - p2[1]) < 0.5 ? [p1, p2] : [p1, [mx, p1[1]], [mx, p2[1]], p2];
  } else {
    [p1, p2] = bcy >= acy ? [[acx, ay1], [bcx, by0]] : [[acx, ay0], [bcx, by1]];
    const my = (p1[1] + p2[1]) / 2;
    pts = Math.abs(p1[0] - p2[0]) < 0.5 ? [p1, p2] : [p1, [p1[0], my], [p2[0], my], p2];
  }
  return { horizontal: horiz, points: pts };
}
// 折线 → 带小圆角的 SVG 路径
function rmPath(pts) {
  if (pts.length === 2) return `M${rmNum(pts[0][0])},${rmNum(pts[0][1])} L${rmNum(pts[1][0])},${rmNum(pts[1][1])}`;
  let d = `M${rmNum(pts[0][0])},${rmNum(pts[0][1])}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const [px, py] = pts[i - 1], [x, y] = pts[i], [nx, ny] = pts[i + 1];
    const r = Math.min(6, Math.hypot(x - px, y - py) / 2, Math.hypot(nx - x, ny - y) / 2);
    const ux = Math.sign(x - px), uy = Math.sign(y - py), vx = Math.sign(nx - x), vy = Math.sign(ny - y);
    d += ` L${rmNum(x - ux * r)},${rmNum(y - uy * r)} Q${rmNum(x)},${rmNum(y)} ${rmNum(x + vx * r)},${rmNum(y + vy * r)}`;
  }
  const last = pts[pts.length - 1];
  return d + ` L${rmNum(last[0])},${rmNum(last[1])}`;
}

// ================================================================ 画图（纯函数，返回 SVG 内容）
function rmShape(n, extra) {
  const x = rmNum(n.x), y = rmNum(n.y), w = rmNum(n.w), h = rmNum(n.h), cx = rmNum(n.x + n.w / 2), cy = rmNum(n.y + n.h / 2);
  const st = `fill="${rmHex(n.fill, "#FFFFFF")}" stroke="${rmHex(n.stroke, "#33413A")}" stroke-width="1.5"${extra || ""}`;
  switch (n.shape) {
    case "rect": return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="2" ${st}/>`;
    case "stadium": return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${rmNum(h / 2)}" ${st}/>`;
    case "diamond": return `<polygon points="${cx},${y} ${rmNum(x + w)},${cy} ${cx},${rmNum(y + h)} ${x},${cy}" ${st}/>`;
    case "circle": return `<ellipse cx="${cx}" cy="${cy}" rx="${rmNum(w / 2)}" ry="${rmNum(h / 2)}" ${st}/>`;
    case "io": { const k = 12; return `<polygon points="${rmNum(x + k)},${y} ${rmNum(x + w)},${y} ${rmNum(x + w - k)},${rmNum(y + h)} ${x},${rmNum(y + h)}" ${st}/>`; }
    case "database": {
      const ry = 7, b = rmNum(y + h - ry), t = rmNum(y + ry);
      return `<path d="M${x},${t} A${rmNum(w / 2)},${ry} 0 0 1 ${rmNum(x + w)},${t} L${rmNum(x + w)},${b} A${rmNum(w / 2)},${ry} 0 0 1 ${x},${b} Z" ${st}/>` +
        `<path d="M${x},${t} A${rmNum(w / 2)},${ry} 0 0 0 ${rmNum(x + w)},${t}" fill="none" stroke="${rmHex(n.stroke, "#33413A")}" stroke-width="1.5"/>`;
    }
    default: return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="9" ${st}/>`;
  }
}

function rmMarkup(S, opt = {}) {
  const sel = opt.sel || null, src = opt.src || null, live = !!opt.live;
  const out = [`<defs><marker id="rmArrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto-start-reverse"><path d="M0,0.5 L10,5 L0,9.5 z" fill="${RM_EDGE}"/></marker>` +
    `<marker id="rmArrowSel" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto-start-reverse"><path d="M0,0.5 L10,5 L0,9.5 z" fill="#D9822B"/></marker>` +
    `<filter id="rmShadow" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="1.2" stdDeviation="1.4" flood-color="#1F2A24" flood-opacity="0.13"/></filter></defs>`,
  `<rect x="0" y="0" width="${rmNum(S.width)}" height="${rmNum(S.height)}" fill="#FFFFFF"${live ? ' data-bg="1"' : ""}/>`];
  if (S.title) out.push(`<text x="24" y="40" style="${RM_FONT};font-size:18px;font-weight:700;fill:#1F2A24">${rmEsc(S.title)}</text>`);
  const lanesTpl = S.template === "lanes";
  (S.lanes || []).forEach(L => {
    const isSel = sel && sel.kind === "lane" && sel.id === L.id;
    const x = rmNum(L.x), y = rmNum(L.y), w = rmNum(L.w), h = rmNum(L.h), head = rmHex(L.stroke, "#CDD3D0");
    out.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="6" fill="${rmHex(L.fill, "#F8F9F8")}" stroke="${isSel ? "#D9822B" : head}" stroke-width="${isSel ? 2 : 1.2}"${isSel ? "" : ' stroke-dasharray="6 4"'}/><g data-lane="${rmEsc(L.id)}">`);
    if (lanesTpl) {
      out.push(`<path d="M${x + 6},${y} L${rmNum(x + 40)},${y} L${rmNum(x + 40)},${rmNum(y + h)} L${x + 6},${rmNum(y + h)} Q${x},${rmNum(y + h)} ${x},${rmNum(y + h - 6)} L${x},${y + 6} Q${x},${y} ${x + 6},${y} Z" fill="${head}" style="cursor:pointer"/>`);
      const chars = [...(L.label || "")], cx = rmNum(x + 20), step = 17, y0 = y + h / 2 - (chars.length - 1) * step / 2 + 5;
      const ascii = chars.every(c => rmCw(c) < 1);
      if (ascii) out.push(`<text transform="translate(${cx},${rmNum(y + h / 2)}) rotate(-90)" text-anchor="middle" dy="5" style="${RM_FONT};font-size:13.5px;font-weight:700;fill:#1F2A24">${rmEsc(L.label)}</text>`);
      else chars.forEach((c, i) => out.push(`<text x="${cx}" y="${rmNum(y0 + i * step)}" text-anchor="middle" style="${RM_FONT};font-size:14px;font-weight:700;fill:#1F2A24">${rmEsc(c)}</text>`));
    } else {
      out.push(`<path d="M${x + 6},${y} L${rmNum(x + w - 6)},${y} Q${rmNum(x + w)},${y} ${rmNum(x + w)},${y + 6} L${rmNum(x + w)},${y + 30} L${x},${y + 30} L${x},${y + 6} Q${x},${y} ${x + 6},${y} Z" fill="${head}" style="cursor:pointer"/>`);
      const left = S.template === "vertical";
      out.push(`<text x="${left ? x + 12 : rmNum(x + w / 2)}" y="${y + 20}" text-anchor="${left ? "start" : "middle"}" style="${RM_FONT};font-size:14px;font-weight:700;fill:#1F2A24">${rmEsc(L.label)}</text>`);
    }
    out.push("</g>");
  });
  const byId = {};
  (S.nodes || []).forEach(n => { byId[n.id] = n; });
  const labels = [];
  (S.edges || []).forEach(e => {
    const a = byId[e.src], b = byId[e.dst];
    if (!a || !b || a === b) return;
    const r = rmRoute(a, b, S.flow || "TB"), d = rmPath(r.points);
    const isSel = sel && sel.kind === "edge" && sel.id === e.id;
    out.push(`<g data-edge="${rmEsc(e.id)}">` + (live ? `<path d="${d}" fill="none" stroke="transparent" stroke-width="12" style="cursor:pointer"/>` : "") +
      `<path d="${d}" fill="none" stroke="${isSel ? "#D9822B" : RM_EDGE}" stroke-width="${isSel ? 2.4 : 1.5}"${e.dashed ? ' stroke-dasharray="6 4"' : ""} marker-end="url(#${isSel ? "rmArrowSel" : "rmArrow"})"/></g>`);
    if (e.label) {
      const pts = r.points, mid = pts.length === 4 ? [(pts[1][0] + pts[2][0]) / 2, (pts[1][1] + pts[2][1]) / 2] : [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
      labels.push([e, mid]);
    }
  });
  (S.nodes || []).forEach(n => {
    const isSel = sel && sel.kind === "node" && sel.id === n.id, isSrc = src === n.id;
    out.push(`<g data-node="${rmEsc(n.id)}" style="${live ? "cursor:move" : ""}">` + rmShape(n, ' filter="url(#rmShadow)"'));
    const lines = rmLines(n.text, rmInner(n));
    const th = lines.reduce((s, [, t]) => s + (t ? RM_TITLE_LH : RM_BODY_LH), 0);
    let yy = n.y + n.h / 2 - th / 2 + (n.shape === "database" ? 5 : 0);
    const cx = rmNum(n.x + n.w / 2);
    lines.forEach(([t, title]) => {
      const lh = title ? RM_TITLE_LH : RM_BODY_LH, fs = title ? RM_TITLE_PX : RM_BODY_PX;
      out.push(`<text x="${cx}" y="${rmNum(yy + lh * 0.72)}" text-anchor="middle" style="${RM_FONT};font-size:${fs}px;${title ? "font-weight:700;fill:#1F2A24" : "fill:#3D4943"}">${rmEsc(t)}</text>`);
      yy += lh;
    });
    if (isSel || isSrc) out.push(`<rect x="${rmNum(n.x - 4)}" y="${rmNum(n.y - 4)}" width="${rmNum(n.w + 8)}" height="${rmNum(n.h + 8)}" rx="8" fill="none" stroke="${isSrc ? "#2E7D57" : "#D9822B"}" stroke-width="1.8" stroke-dasharray="4 3"/>`);
    out.push("</g>");
  });
  labels.forEach(([e, [mx, my]]) => {
    const w = [...e.label].reduce((s, c) => s + rmCw(c), 0) * RM_BODY_PX + 10;
    out.push(`<g data-edge="${rmEsc(e.id)}"><rect x="${rmNum(mx - w / 2)}" y="${rmNum(my - 9)}" width="${rmNum(w)}" height="18" rx="3" fill="#FFFFFF" fill-opacity="0.95"/>` +
      `<text x="${rmNum(mx)}" y="${rmNum(my + 4)}" text-anchor="middle" style="${RM_FONT};font-size:${RM_BODY_PX}px;fill:#3D4943">${rmEsc(e.label)}</text></g>`);
  });
  return out.join("");
}

function rmBuildSvg(S, live) {
  const svg = svgEl("svg", { viewBox: `0 0 ${rmNum(S.width)} ${rmNum(S.height)}`, width: rmNum(S.width), height: rmNum(S.height),
    role: "img", "data-nofs": "1", class: "rm-svg" });
  svg.innerHTML = rmMarkup(S, live ? { sel: RM.sel, src: RM.src, live: true } : {});
  return svg;
}

// ================================================================ 收集“方法设计”的结构
function rmChartName(c) {
  if (!c) return "";
  const id = c.method || "";
  if (id) {
    const mine = typeof METHOD_LIST !== "undefined" && Array.isArray(METHOD_LIST) ? METHOD_LIST.find(m => m.id === id) : null;
    if (mine) return mine.name;
    const lib = typeof METHODS !== "undefined" && Array.isArray(METHODS) ? METHODS.find(m => m.key === id) : null;
    if (lib && lib.name) return String(lib.name).split(/[（(]/)[0].trim();
    return ({ hotelling_t2: "Hotelling T²", mewma: "MEWMA", mcusum: "MCUSUM" })[id] || id.toUpperCase();
  }
  return ({ ewma: "EWMA", cusum: "CUSUM", shewhart: "Shewhart", xbar: "X̄" })[c.type] || String(c.type || "").toUpperCase();
}
function rmSimSettings() {
  const v = (id) => ($(id) ? $(id).value : undefined);
  const sim = { model: v("model"), phi: v("phi"), noise: v("noise"), dim: v("dim"), ftype: v("ftype"), tau: v("tau"), target: v("target") };
  const fs = $("ftype");
  if (fs && fs.selectedOptions && fs.selectedOptions[0]) sim.fault_name = fs.selectedOptions[0].textContent.trim();
  sim.deltas = String(v("deltas") || "").split(/[,，\s]+/).map(Number).filter(Number.isFinite);
  sim.charts = [];
  if ($("charts")) [...$("charts").children].forEach(r => { try { const n = rmChartName(r.read()); if (n) sim.charts.push(n); } catch (e) { /* 跳过 */ } });
  return sim;
}
function rmMethodFrom(src) {
  if (src && src !== "editor" && typeof METHOD_LIST !== "undefined" && Array.isArray(METHOD_LIST)) {
    const m = METHOD_LIST.find(x => x.id === src);
    if (m) return { name: m.name, description: m.description || "", formula_tex: (m.formula_tex && m.formula_tex.length ? m.formula_tex : (m.latex || [])),
      params: m.params || [], direction: m.direction, dim: m.dim || 1, kind: m.kind, text: m.text || "" };
  }
  if (typeof methodDefinition === "function" && $("methodText")) { try { return methodDefinition(); } catch (e) { /* 编辑区还没准备好 */ } }
  return {};
}
function rmCollect() {
  const s = { method: rmMethodFrom($("rmSource") ? $("rmSource").value : "editor"), sim: rmSimSettings(), causal: null };
  if ($("rmCausal") && $("rmCausal").checked) {
    try { const c = JSON.parse(localStorage.getItem("spcCausal.v1") || "null"); if (c && c.text && c.text.trim()) s.causal = { text: c.text }; } catch (e) { /* 无 */ }
  }
  return s;
}

// ================================================================ 状态、撤销、保存
function rmSave() {
  try { localStorage.setItem(RM_KEY, JSON.stringify({ state: RM.state })); } catch (e) { /* 存不下就算了 */ }
  try { document.dispatchEvent(new CustomEvent("roadmapchange")); } catch (e) { /* 旧浏览器 */ }
}
function rmPush() {
  if (!RM.state) return;
  RM.undo.push(JSON.stringify(RM.state));
  if (RM.undo.length > 60) RM.undo.shift();
  RM.redo = [];
  rmSyncBtns();
}
function rmUndo() {
  if (!RM.undo.length) return;
  if (RM.state) RM.redo.push(JSON.stringify(RM.state));
  RM.state = JSON.parse(RM.undo.pop()); RM.sel = null; rmAfter();
}
function rmRedo() {
  if (!RM.redo.length) return;
  if (RM.state) RM.undo.push(JSON.stringify(RM.state));
  RM.state = JSON.parse(RM.redo.pop()); RM.sel = null; rmAfter();
}
function rmSyncBtns() {
  if ($("rmUndo")) $("rmUndo").disabled = !RM.undo.length;
  if ($("rmRedo")) $("rmRedo").disabled = !RM.redo.length;
  const has = !!(RM.state && RM.state.nodes && RM.state.nodes.length);
  document.querySelectorAll("#roadmapPanel [data-needs-graph]").forEach(b => { b.disabled = !has; });
}
// 画布大小跟着内容走（拖到左上角外面时整体右移）
function rmFit() {
  const S = RM.state; if (!S) return;
  const boxes = [...(S.lanes || []), ...(S.nodes || [])];
  if (!boxes.length) { S.width = 400; S.height = 200; return; }
  const top = S.title ? 58 : 24;
  const minX = Math.min(...boxes.map(b => b.x)), minY = Math.min(...boxes.map(b => b.y));
  const dx = minX < 24 ? 24 - minX : 0, dy = minY < top ? top - minY : 0;
  if (dx || dy) boxes.forEach(b => { b.x = rmNum(b.x + dx); b.y = rmNum(b.y + dy); });
  S.width = rmNum(Math.max(...boxes.map(b => b.x + b.w)) + 24);
  S.height = rmNum(Math.max(...boxes.map(b => b.y + b.h)) + 24);
}
function rmAfter() {
  rmFit(); rmSave(); rmDraw(); rmProps(); rmSyncBtns();
  const t = $("rmTitle"), tp = $("rmTpl");
  if (RM.state && t && document.activeElement !== t) t.value = RM.state.title || "";
  if (RM.state && tp && RM.state.template) tp.value = RM.state.template;
}
function rmMsg(text, cls) { const m = $("rmMsg"); if (m) { m.className = "msg" + (cls ? " " + cls : ""); m.textContent = text || ""; } }
function rmNode(id) { return RM.state && RM.state.nodes.find(n => n.id === id); }
function rmNewId(prefix, list) { let k = list.length + 1; while (list.some(x => x.id === prefix + k)) k++; return prefix + k; }

// ================================================================ 画到页面上并处理拖动、点击
function rmDraw() {
  const box = $("rmCanvas"); if (!box) return;
  box.innerHTML = "";
  if (!RM.state || !RM.state.nodes) {
    box.append(el("p", { class: "small rm-empty" }, rmT("还没有图。选好模板，按“从方法设计生成”，或按“+ 节点”从空白开始。")));
    return;
  }
  const svg = rmBuildSvg(RM.state, true);
  svg.addEventListener("pointerdown", rmDown);
  svg.addEventListener("dblclick", rmDbl);
  box.append(svg);
  box.classList.toggle("rm-connect", RM.connect);
}
function rmPt(svg, ev) {
  const p = svg.createSVGPoint(); p.x = ev.clientX; p.y = ev.clientY;
  const m = svg.getScreenCTM();
  return m ? p.matrixTransform(m.inverse()) : { x: ev.offsetX, y: ev.offsetY };
}
function rmHit(ev) {
  const g = ev.target && ev.target.closest ? ev.target.closest("[data-node],[data-edge],[data-lane]") : null;
  if (!g) return null;
  if (g.dataset.node) return { kind: "node", id: g.dataset.node };
  if (g.dataset.edge) return { kind: "edge", id: g.dataset.edge };
  return { kind: "lane", id: g.dataset.lane };
}
function rmDown(ev) {
  if (ev.button !== 0) return;
  const svg = ev.currentTarget, hit = rmHit(ev);
  if (RM.connect) {
    if (!hit || hit.kind !== "node") { RM.src = null; rmDraw(); return; }
    if (!RM.src) { RM.src = hit.id; rmMsg(rmT("再点箭头指向的节点（Esc 取消）。")); rmDraw(); return; }
    if (RM.src !== hit.id) {
      const S = RM.state;
      if (S.edges.some(e => e.src === RM.src && e.dst === hit.id)) rmMsg(rmT("这两个节点之间已经有这条箭头了。"), "warn");
      else {
        rmPush();
        const id = rmNewId("e", S.edges);
        S.edges.push({ id, src: RM.src, dst: hit.id, label: "", dashed: false });
        RM.sel = { kind: "edge", id };
        rmMsg(rmT("已加上箭头。继续点下一对节点，或再按“连线”退出。"), "ok");
      }
    }
    RM.src = null; rmAfter();
    return;
  }
  const same = (hit && RM.sel && hit.kind === RM.sel.kind && hit.id === RM.sel.id) || (!hit && !RM.sel);
  RM.sel = hit;
  if (hit && hit.kind === "node") {
    const n = rmNode(hit.id), p = rmPt(svg, ev);
    RM.drag = { id: n.id, ox: p.x - n.x, oy: p.y - n.y, before: JSON.stringify(RM.state), moved: false, svg };
    svg.setPointerCapture(ev.pointerId);
    svg.addEventListener("pointermove", rmMove);
    svg.addEventListener("pointerup", rmUp);
    svg.addEventListener("pointercancel", rmUp);
  }
  if (!same) { rmDrawKeep(svg); rmProps(); }
}
// 拖动时只重画 SVG 内容（不换掉元素，免得丢掉指针捕获）
function rmDrawKeep(svg) {
  svg.setAttribute("viewBox", `0 0 ${rmNum(RM.state.width)} ${rmNum(RM.state.height)}`);
  svg.setAttribute("width", rmNum(RM.state.width)); svg.setAttribute("height", rmNum(RM.state.height));
  svg.innerHTML = rmMarkup(RM.state, { sel: RM.sel, src: RM.src, live: true });
}
function rmMove(ev) {
  const D = RM.drag; if (!D) return;
  const n = rmNode(D.id); if (!n) return;
  const p = rmPt(D.svg, ev), snap = ev.altKey ? 1 : 4;
  const nx = Math.round((p.x - D.ox) / snap) * snap, ny = Math.round((p.y - D.oy) / snap) * snap;
  if (nx !== n.x || ny !== n.y) { n.x = nx; n.y = ny; D.moved = true; rmDrawKeep(D.svg); }
}
function rmUp(ev) {
  const D = RM.drag; if (!D) return;
  D.svg.removeEventListener("pointermove", rmMove); D.svg.removeEventListener("pointerup", rmUp); D.svg.removeEventListener("pointercancel", rmUp);
  try { D.svg.releasePointerCapture(ev.pointerId); } catch (e) { /* 已释放 */ }
  RM.drag = null;
  if (D.moved) {
    RM.undo.push(D.before); if (RM.undo.length > 60) RM.undo.shift(); RM.redo = [];
    rmAfter();
  }
}
function rmDbl(ev) {
  const hit = rmHit(ev) || RM.sel; if (!hit) return;
  RM.sel = hit; rmDraw(); rmProps();
  const f = $(hit.kind === "node" ? "rmNodeText" : hit.kind === "edge" ? "rmEdgeLabel" : "rmLaneLabel");
  if (f) { f.focus(); if (f.select) f.select(); }
}

// ================================================================ 属性栏：选中节点 / 箭头 / 泳道后在这里改
function rmSwatches(cur, onPick) {
  const wrap = el("span", { class: "rm-swatches" });
  Object.keys(RM_PALETTE).forEach(k => {
    const b = el("button", { type: "button", class: "rm-sw" + (cur === k ? " on" : ""), title: rmT(RM_COLOR_NAMES[k]),
      style: `background:${RM_PALETTE[k][0]};border-color:${RM_PALETTE[k][1]}` });
    b.onclick = () => onPick(k);
    wrap.append(b);
  });
  return wrap;
}
function rmProps() {
  const box = $("rmProps"); if (!box) return;
  box.innerHTML = "";
  const S = RM.state, sel = RM.sel;
  const obj = sel && S ? (sel.kind === "node" ? rmNode(sel.id) : sel.kind === "edge" ? S.edges.find(e => e.id === sel.id) : S.lanes.find(l => l.id === sel.id)) : null;
  if (!obj) {
    box.append(el("span", { class: "small" }, rmT("点一个节点、箭头或泳道标题来修改；拖动节点调整位置；双击直接改文字。Delete 删除所选，Ctrl+Z 撤销。")));
    return;
  }
  const field = (label, input) => { const d = el("label", { class: "rm-field" }); d.append(el("span", {}, rmT(label)), input); return d; };
  let snap = null;    // 连续输入时只记一次撤销
  const edit = (fn) => { if (!snap) { rmPush(); snap = true; } fn(); rmFit(); rmSave(); const svg = document.querySelector("#rmCanvas svg"); if (svg) rmDrawKeep(svg); };
  if (sel.kind === "node") {
    const ta = el("textarea", { id: "rmNodeText", rows: "3", class: "rm-text", placeholder: rmT("第一行是标题（加粗），下面几行是说明") });
    ta.value = obj.text || "";
    ta.addEventListener("input", () => edit(() => { obj.text = ta.value.slice(0, 300); rmResize(obj, S.template); }));
    ta.addEventListener("change", () => { snap = null; });
    const shp = el("select", { id: "rmNodeShape" });
    RM_SHAPES.forEach(([k, t]) => shp.append(el("option", { value: k }, rmT(t))));
    shp.value = obj.shape || "round";
    shp.onchange = () => { rmPush(); obj.shape = shp.value; if (obj.shape !== "circle" && obj.shape !== "diamond") obj.w = Math.max(RM_NODE_W[S.template] || 160, Math.min(obj.w, 320)); rmResize(obj, S.template); rmAfter(); };
    const sw = rmSwatches(obj.color, (k) => { rmPush(); obj.color = k; obj.fill = RM_PALETTE[k][0]; obj.stroke = RM_PALETTE[k][1]; rmAfter(); });
    const wIn = el("input", { type: "number", min: "60", max: "600", step: "4", value: String(Math.round(obj.w)), id: "rmNodeW", style: "width:70px" });
    wIn.onchange = () => { rmPush(); obj.w = Math.max(60, Math.min(600, +wIn.value || obj.w)); rmResize(obj, S.template); rmAfter(); };
    const del = el("button", { type: "button", class: "btn-small" }, rmT("删除节点"));
    del.onclick = rmDelete;
    box.append(field("文字", ta), field("形状", shp), field("宽度", wIn), field("颜色", sw), del);
  } else if (sel.kind === "edge") {
    const lab = el("input", { id: "rmEdgeLabel", type: "text", maxlength: "60", value: obj.label || "", placeholder: rmT("箭头上的文字（可空）") });
    lab.addEventListener("input", () => edit(() => { obj.label = lab.value; }));
    lab.addEventListener("change", () => { snap = null; });
    const dash = el("input", { type: "checkbox", id: "rmEdgeDash", style: "width:auto" }); dash.checked = !!obj.dashed;
    dash.onchange = () => { rmPush(); obj.dashed = dash.checked; rmAfter(); };
    const rev = el("button", { type: "button", class: "btn-small" }, rmT("反向"));
    rev.onclick = () => { rmPush(); [obj.src, obj.dst] = [obj.dst, obj.src]; rmAfter(); };
    const del = el("button", { type: "button", class: "btn-small" }, rmT("删除箭头"));
    del.onclick = rmDelete;
    box.append(field("文字", lab), field("虚线", dash), rev, del);
  } else {
    const lab = el("input", { id: "rmLaneLabel", type: "text", maxlength: "40", value: obj.label || "" });
    lab.addEventListener("input", () => edit(() => { obj.label = lab.value; }));
    lab.addEventListener("change", () => { snap = null; });
    const sw = rmSwatches(obj.color, (k) => { rmPush(); obj.color = k; obj.fill = RM_LANE_BG[k][0]; obj.stroke = RM_LANE_BG[k][1]; rmAfter(); });
    const del = el("button", { type: "button", class: "btn-small" }, rmT("删除泳道"));
    del.title = rmT("只删掉泳道框，里面的节点保留");
    del.onclick = rmDelete;
    box.append(field("泳道名称", lab), field("颜色", sw), del);
  }
}
function rmDelete() {
  const S = RM.state, sel = RM.sel; if (!S || !sel) return;
  rmPush();
  if (sel.kind === "node") { S.nodes = S.nodes.filter(n => n.id !== sel.id); S.edges = S.edges.filter(e => e.src !== sel.id && e.dst !== sel.id); }
  else if (sel.kind === "edge") S.edges = S.edges.filter(e => e.id !== sel.id);
  else { S.lanes = S.lanes.filter(l => l.id !== sel.id); S.nodes.forEach(n => { if (n.lane === sel.id) n.lane = null; }); }
  RM.sel = null; rmAfter();
}

// ================================================================ 工具栏的动作
function rmEmpty(tpl) {
  return { version: 1, template: tpl, flow: tpl === "lr" ? "LR" : "TB", title: rmT("技术路线图"), lanes: [], nodes: [], edges: [], width: 400, height: 200 };
}
function rmAddNode() {
  if (!RM.state) RM.state = rmEmpty($("rmTpl") ? $("rmTpl").value : "lanes");
  const S = RM.state;
  rmPush();
  const id = rmNewId("n", S.nodes);
  const ref = RM.sel && RM.sel.kind === "node" ? rmNode(RM.sel.id) : null;
  const w = RM_NODE_W[S.template] || 160;
  const n = { id, text: rmT("新步骤"), shape: "round", color: ref ? ref.color || "white" : "white", lane: ref ? ref.lane : null, x: 0, y: 0, w, h: 46 };
  [n.fill, n.stroke] = RM_PALETTE[n.color] || RM_PALETTE.white;
  if (ref) {
    if (S.flow === "LR" && S.template !== "lanes") { n.x = ref.x; n.y = ref.y + ref.h + 30; }
    else if (S.template === "lanes") { n.x = ref.x + ref.w + 46; n.y = ref.y; }
    else { n.x = ref.x; n.y = ref.y + ref.h + 34; }
  } else {
    n.x = 40 + (S.nodes.length % 5) * 24; n.y = (S.title ? 70 : 40) + (S.nodes.length % 5) * 24;
    if (S.nodes.length) { n.y = Math.max(...S.nodes.map(m => m.y + m.h)) + 30; n.x = Math.min(...S.nodes.map(m => m.x)); }
  }
  if (!n.lane && S.lanes.length) {
    const cx = n.x + n.w / 2, cy = n.y + n.h / 2;
    const L = S.lanes.find(l => cx >= l.x && cx <= l.x + l.w && cy >= l.y && cy <= l.y + l.h);
    if (L) n.lane = L.id;
  }
  rmResize(n, S.template);
  S.nodes.push(n);
  if (ref) S.edges.push({ id: rmNewId("e", S.edges), src: ref.id, dst: id, label: "", dashed: false });
  RM.sel = { kind: "node", id };
  rmAfter();
  const f = $("rmNodeText"); if (f) { f.focus(); f.select(); }
}
function rmAddLane() {
  if (!RM.state) RM.state = rmEmpty($("rmTpl") ? $("rmTpl").value : "lanes");
  const S = RM.state;
  rmPush();
  const id = rmNewId("lane", S.lanes), colors = Object.keys(RM_LANE_BG), color = colors[S.lanes.length % colors.length];
  const last = S.lanes[S.lanes.length - 1];
  const L = { id, label: rmT("新阶段"), color, fill: RM_LANE_BG[color][0], stroke: RM_LANE_BG[color][1], x: 24, y: S.title ? 58 : 24, w: 600, h: 120 };
  if (last) {
    if (S.template === "lr") { L.x = last.x + last.w + 40; L.y = last.y; L.w = last.w; L.h = last.h; }
    else { L.x = last.x; L.y = last.y + last.h + (S.template === "lanes" ? 12 : 30); L.w = last.w; L.h = S.template === "lanes" ? last.h : 120; }
  }
  S.lanes.push(L);
  RM.sel = { kind: "lane", id };
  rmAfter();
}
function rmSetConnect(on) {
  RM.connect = on; RM.src = null;
  const b = $("rmConnect"); if (b) b.classList.toggle("on", on);
  rmMsg(on ? rmT("连线：先点起点节点，再点终点节点。") : "");
  rmDraw();
}
async function rmGenerate() {
  const btn = $("rmGen"), tpl = $("rmTpl").value;
  btn.disabled = true; rmMsg(rmT("正在按方法设计生成…"));
  try {
    const r = await post("/api/roadmap/generate", { structure: rmCollect(), template: tpl, lang: typeof LANG !== "undefined" ? LANG : "zh",
      title: RM.state && RM.state.title ? RM.state.title : "" });
    if (RM.state) rmPush();
    RM.state = r.state; RM.sel = null; rmAfter();
    rmMsg(rmT("已生成。拖动节点调整位置，点节点或箭头修改；不满意可按“撤销”回到原来的图。"), "ok");
  } catch (e) { rmMsg(e.message, "err"); }
  btn.disabled = false;
}
async function rmRelayout(tpl) {
  if (!RM.state || !RM.state.nodes.length) return;
  rmMsg(rmT("正在整理布局…"));
  try {
    const r = await post("/api/roadmap/layout", { state: RM.state, template: tpl || RM.state.template });
    rmPush();
    RM.state = r.state; rmAfter();
    rmMsg(rmT("已按当前顺序重新排好（文字、颜色、箭头都保留）。"), "ok");
  } catch (e) { rmMsg(e.message, "err"); }
}
function rmB64Blob(b64, mime) { const s = atob(b64), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return new Blob([a], { type: mime }); }
function rmDownload(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: name }); document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
const rmFileName = () => ((RM.state && RM.state.title) || rmT("技术路线图")).replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 60) || "roadmap";
async function rmExport(fmt, btn) {
  if (!RM.state || !RM.state.nodes.length) { rmMsg(rmT("图里还没有节点。"), "err"); return; }
  const old = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "…"; }
  try {
    if (fmt === "drawio" || fmt === "pptx") {
      const r = await post("/api/roadmap/export", { state: RM.state, format: fmt });
      rmDownload(rmB64Blob(r.base64, r.mime), r.filename);
      rmMsg(fmt === "drawio" ? rmT("已导出 draw.io 文件：用 diagrams.net（draw.io）打开，节点、泳道和箭头都能继续编辑。")
        : rmT("已导出 PowerPoint：16:9 单页，节点是原生形状、箭头是连在形状上的连接线，文字可直接修改。"), "ok");
    } else {
      const svg = rmBuildSvg(RM.state, false), name = rmFileName();
      // 统一导出功能会读取元素的计算样式，所以先把图放进页面（看不见的位置），导出后再拿掉
      const hold = el("div", { style: "position:fixed;left:-100000px;top:0;width:10px;height:10px;overflow:hidden", "aria-hidden": "true" });
      hold.append(svg); document.body.append(hold);
      try {
        if (fmt === "svg") {
          if (typeof downloadSVG === "function") downloadSVG(svg, name);
          else rmDownload(new Blob([new XMLSerializer().serializeToString(svg)], { type: "image/svg+xml" }), name + ".svg");
        } else if (typeof FigStyle !== "undefined" && FigStyle && typeof FigStyle.download === "function") {
          await FigStyle.download(svg, name, fmt);
        } else if (typeof exportFigure === "function") {
          await exportFigure(svg, name, fmt, null);
        } else if (fmt === "png") {
          await rmPng(svg, name);
        } else throw new Error(rmT("这个版本还不能导出 PDF，请先导出 SVG 或 PNG。"));
      } finally { hold.remove(); }
    }
  } catch (e) { rmMsg(rmT("导出失败：") + e.message, "err"); }
  if (btn) { btn.disabled = false; btn.textContent = old; }
}
async function rmPng(svg, name) {      // 备用：没有统一导出功能时自己画成 2 倍分辨率的 PNG
  svg.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  const W = +svg.getAttribute("width") * 2, H = +svg.getAttribute("height") * 2;
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], { type: "image/svg+xml" }));
  try {
    const img = new Image(); img.src = url; await img.decode();
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, W, H); g.drawImage(img, 0, 0, W, H);
    const blob = await new Promise(res => c.toBlob(res, "image/png"));
    rmDownload(blob, name + ".png");
  } finally { URL.revokeObjectURL(url); }
}
function rmFillSources() {
  const sel = $("rmSource"); if (!sel) return;
  const cur = sel.value;
  sel.innerHTML = "";
  sel.append(el("option", { value: "editor" }, rmT("编辑区里正在写的统计量")));
  if (typeof METHOD_LIST !== "undefined" && Array.isArray(METHOD_LIST))
    METHOD_LIST.forEach(m => sel.append(el("option", { value: m.id }, rmT("控制图库：") + m.name)));
  if ([...sel.options].some(o => o.value === cur)) sel.value = cur;
}

// ================================================================ 对外接口（项目文件用）
function getRoadmapState() { return RM.state ? rmClone(RM.state) : null; }
function setRoadmapState(s) {
  if (s === null || s === undefined) { RM.state = null; RM.sel = null; rmSave(); rmDraw(); rmProps(); rmSyncBtns(); return true; }
  if (typeof s !== "object" || !Array.isArray(s.nodes)) return false;
  const st = rmClone(s);
  st.lanes = Array.isArray(st.lanes) ? st.lanes : []; st.edges = Array.isArray(st.edges) ? st.edges : [];
  st.template = ["lanes", "vertical", "lr"].includes(st.template) ? st.template : "lanes";
  st.flow = st.template === "lr" ? "LR" : "TB";
  if (RM.state) rmPush();
  RM.state = st; RM.sel = null;
  if ($("rmTpl")) $("rmTpl").value = st.template;
  if ($("rmTitle")) $("rmTitle").value = st.title || "";
  rmAfter();
  return true;
}

// ================================================================ 页面
function rmStyle() {
  if ($("rm-style")) return;
  const s = el("style", { id: "rm-style" });
  s.textContent = `
#roadmapPanel .rm-bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:6px 0}
#roadmapPanel .rm-bar select,#roadmapPanel .rm-bar input[type=text]{width:auto;margin:0}
#roadmapPanel .rm-bar button.on{background:var(--accent,#2f6f4f);color:#fff;border-color:transparent}
#roadmapPanel .rm-sep{width:1px;height:22px;background:#dfe5e0;margin:0 4px}
#rmCanvas{border:1px solid #e3e8e4;border-radius:8px;background:#fff;overflow:auto;max-height:720px;min-height:120px;padding:4px}
#rmCanvas svg{display:block;touch-action:none;user-select:none;-webkit-user-select:none}
#rmCanvas.rm-connect svg [data-node]{cursor:crosshair !important}
#rmCanvas .rm-empty{padding:24px;text-align:center}
#rmProps{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;min-height:38px;margin:6px 0;padding:6px 8px;border:1px dashed #dfe5e0;border-radius:8px;background:#fbfcfb}
#rmProps .rm-field{display:flex;flex-direction:column;gap:2px;font-size:12px;margin:0}
#rmProps .rm-field>span{color:var(--muted,#66736b)}
#rmProps .rm-text{width:300px;min-height:54px;font-size:13px}
#rmProps select,#rmProps input[type=text]{width:auto;margin:0}
.rm-swatches{display:flex;gap:4px}
.rm-sw{width:22px;height:22px;padding:0;border:2px solid;border-radius:5px;cursor:pointer}
.rm-sw.on{outline:2px solid #D9822B;outline-offset:1px}
`;
  document.head.append(s);
}
function rmBtn(label, fn, opts = {}) {
  const b = el("button", Object.assign({ type: "button", class: opts.cls || "btn-small" }, opts.id ? { id: opts.id } : {}), rmT(label));
  if (opts.title) b.title = rmT(opts.title);
  if (opts.needs) b.setAttribute("data-needs-graph", "1");
  b.onclick = () => fn(b);
  return b;
}
function roadmapInit() {
  const box = $("methodBox");
  if (!box || $("roadmapPanel")) return;
  rmStyle();
  const p = el("div", { class: "panel", id: "roadmapPanel" });
  p.append(el("h2", {}, rmT("流程图与技术路线图")));
  p.append(el("p", { class: "small" }, rmT("按上面定好的统计量、参数，以及“模拟”页的过程、故障和对比方法（可选加上因果数据集），自动画出研究流程或技术路线图。" +
    "可以拖动节点、增删节点和箭头、改文字、形状和颜色；导出 draw.io 或 PowerPoint 后还能继续编辑。")));
  const bar1 = el("div", { class: "rm-bar" });
  const tpl = el("select", { id: "rmTpl", title: rmT("竖向流程适合放进 Word / 论文；泳道和左右流程适合 16:9 幻灯片") });
  RM_TEMPLATES.forEach(([k, t]) => tpl.append(el("option", { value: k }, rmT(t))));
  tpl.onchange = () => { if (RM.state && RM.state.nodes.length) rmRelayout(tpl.value); };
  const src = el("select", { id: "rmSource", title: rmT("用哪个统计量生成") });
  src.addEventListener("focus", rmFillSources);
  const cl = el("label", { style: "display:flex;gap:4px;align-items:center;font-size:12.5px;margin:0" });
  cl.append(el("input", { type: "checkbox", id: "rmCausal", style: "width:auto;margin:0" }), document.createTextNode(rmT("包含因果数据集")));
  cl.title = rmT("把“因果数据集”页里的因果结构写进数据阶段");
  bar1.append(el("span", { class: "small" }, rmT("模板")), tpl, el("span", { class: "small" }, rmT("统计量")), src, cl,
    rmBtn("从方法设计生成", rmGenerate, { cls: "primary", id: "rmGen" }));
  const bar2 = el("div", { class: "rm-bar" });
  const title = el("input", { id: "rmTitle", type: "text", maxlength: "80", placeholder: rmT("图标题（可空）"), style: "width:180px" });
  let tsnap = false;
  title.addEventListener("input", () => {
    if (!RM.state) return;
    if (!tsnap) { rmPush(); tsnap = true; }
    RM.state.title = title.value; rmFit(); rmSave(); rmDraw();
  });
  title.addEventListener("change", () => { tsnap = false; });
  bar2.append(title, el("span", { class: "rm-sep" }),
    rmBtn("+ 节点", rmAddNode, { title: "选中一个节点时，新节点接在它后面并自动连上箭头" }),
    rmBtn("+ 泳道", rmAddLane),
    rmBtn("连线", () => rmSetConnect(!RM.connect), { id: "rmConnect", title: "先点起点，再点终点；Esc 退出", needs: true }),
    rmBtn("删除所选", rmDelete, { needs: true }),
    rmBtn("整理布局", () => rmRelayout(), { title: "按节点现在的先后和所在泳道重新排整齐", needs: true }),
    rmBtn("撤销", rmUndo, { id: "rmUndo" }), rmBtn("重做", rmRedo, { id: "rmRedo" }), el("span", { class: "rm-sep" }),
    rmBtn("draw.io", (b) => rmExport("drawio", b), { title: "导出 .drawio（diagrams.net 可编辑）", needs: true }),
    rmBtn("PPT", (b) => rmExport("pptx", b), { title: "导出 .pptx（16:9，原生形状和连接线，可编辑；中文字体为微软雅黑）", needs: true }),
    rmBtn("SVG", (b) => rmExport("svg", b), { needs: true }), rmBtn("PNG", (b) => rmExport("png", b), { needs: true }),
    rmBtn("PDF", (b) => rmExport("pdf", b), { needs: true }));
  p.append(bar1, bar2, el("div", { id: "rmMsg", class: "msg" }), el("div", { id: "rmProps" }), el("div", { id: "rmCanvas" }));
  box.append(p);
  rmFillSources();
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(RM_KEY) || "null"); } catch (e) { saved = null; }
  if (saved && saved.state && Array.isArray(saved.state.nodes)) {
    RM.state = saved.state; tpl.value = RM.state.template || "lanes"; title.value = RM.state.title || "";
  }
  rmFit(); rmDraw(); rmProps(); rmSyncBtns();
  RM.inited = true;
}
// 键盘：Delete 删除、Ctrl/⌘+Z 撤销、Ctrl/⌘+Shift+Z 或 Ctrl+Y 重做、Esc 取消（只在“方法设计”页、焦点不在输入框时）
function rmKeys(ev) {
  const panel = $("roadmapPanel"); if (!panel || !panel.offsetParent) return;
  const t = ev.target, typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
  const mod = ev.ctrlKey || ev.metaKey;
  if (ev.key === "Escape" && (RM.connect || RM.sel)) {
    if (RM.connect) rmSetConnect(false); else { RM.sel = null; rmDraw(); rmProps(); }
    return;
  }
  if (typing) return;
  const inPanel = panel.contains(t) || t === document.body;
  if (!inPanel) return;
  if (mod && (ev.key === "z" || ev.key === "Z")) { ev.preventDefault(); if (ev.shiftKey) rmRedo(); else rmUndo(); }
  else if (mod && (ev.key === "y" || ev.key === "Y")) { ev.preventDefault(); rmRedo(); }
  else if ((ev.key === "Delete" || ev.key === "Backspace") && RM.sel) { ev.preventDefault(); rmDelete(); }
}

if (typeof window !== "undefined") Object.assign(window, { getRoadmapState, setRoadmapState, roadmapInit });

(function roadmapAuto() {
  if (typeof document === "undefined" || !document.addEventListener) return;
  // method.js 先把 #methodBox 清空再画；这里等它画完再把面板接在后面
  const auto = () => { if (document.getElementById("methodBox") && (typeof METHOD_INITED === "undefined" || METHOD_INITED)) roadmapInit(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => setTimeout(auto, 0)); else setTimeout(auto, 0);
  document.addEventListener("pageshown", e => { if (e.detail && e.detail.name === "method") setTimeout(auto, 0); });
  document.addEventListener("keydown", rmKeys);
  document.addEventListener("langchange", () => { if ($("roadmapPanel")) { rmProps(); rmDraw(); } });
})();

if (typeof module !== "undefined") module.exports = { rmRoute, rmPath, rmMarkup, rmLines, rmWrap, rmResize, rmEsc };
