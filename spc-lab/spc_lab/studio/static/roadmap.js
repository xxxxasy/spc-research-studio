"use strict";
// 方法设计 → 流程图 / 技术路线图：按“方法设计”里定好的结构（统计量定义、参数、模拟设置、因果数据集）一键生成，
// 在页面上编辑（拖动、增删节点和箭头、改文字、形状、颜色、图标，撤销 / 重做），选主题和模板，
// 导出 draw.io、PowerPoint（可编辑）、SVG、PNG、PDF。
// 排版和 draw.io / PPT 文件在 Python 端（roadmap.py）完成；这里负责画图和编辑。配色、图标和画法来自 diagstyle.js（DiagStyle）。
// 对外：window.getRoadmapState() 取出当前的图（普通 JSON，含主题，可存进项目文件）；window.setRoadmapState(state) 放回去。
// 保存项目 / 打开项目时经 PROJECT_HOOKS.roadmap 一起存取。
// 依赖 common.js（$、el、post、svgEl、svgString、downloadSVG）、diagstyle.js；method.js 的 methodDefinition / METHOD_LIST、
// sim.js 的模拟设置控件、causal.js 存在本地的因果方程（都不存在时跳过）。

const RM_DS = (typeof DiagStyle !== "undefined") ? DiagStyle : (typeof require === "function" ? require("./diagstyle.js") : null);
const RM_KEY = "spcRoadmap.v1";
const RM_COLOR_NAMES = { white: "白", gray: "灰", blue: "蓝", teal: "青", green: "绿", orange: "橙", red: "红", purple: "紫", accent: "强调色" };
const RM_SHAPES = [["round", "圆角矩形"], ["rect", "矩形"], ["stadium", "开始 / 结束"], ["diamond", "判断（菱形）"],
  ["database", "数据（圆柱）"], ["io", "输入输出（平行四边形）"], ["circle", "圆"]];
const RM_TEMPLATES = [["lanes", "多阶段技术路线图（泳道）"], ["lr", "流程总览图（左右，适合 CVPR 风格方法图）"],
  ["framework", "方法框架图（输入 → 方法模块 → 输出）"], ["vertical", "紧凑竖向流程（适合论文单栏）"]];
const RM_TPL_IDS = RM_TEMPLATES.map(t => t[0]);
const RM_TITLE_PX = 13, RM_BODY_PX = 11.5, RM_TITLE_LH = 17, RM_BODY_LH = 15.5;
const RM_NODE_W = { vertical: 240, lanes: 168, lr: 180, framework: 172 };
const RM_MARGIN = 24, RM_LANE_HEAD = 46, RM_PANEL_HEAD = 36;
const RM_FONT = RM_DS.FONT_CSS;
const RM_SEL = "#D9822B";
const RM_NO_START = "，。、；：！？）」』》,.;:!?)%";
const RM_DEFAULT_LEGEND = () => [{ kind: "node", key: "accent", label: rmT("本文提出的统计量") }, { kind: "edge", label: rmT("研究流程") }];

const RM = { state: null, sel: null, connect: false, src: null, drag: null, undo: [], redo: [], inited: false, seq: 0 };
const rmT = (s) => (typeof tr === "function" ? tr(s) : s);
const rmEn = () => typeof LANG !== "undefined" && LANG === "en";
const rmClone = (o) => JSON.parse(JSON.stringify(o));
const rmNum = (v) => (Number.isFinite(+v) ? +(+v).toFixed(1) : 0);
function rmEsc(s) {
  return String(s === null || s === undefined ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
const rmHex = (c, d) => (/^#[0-9A-Fa-f]{6}$/.test(c || "") ? c : d);
const rmFlow = (tpl) => (tpl === "lr" || tpl === "framework" ? "LR" : "TB");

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
const rmIconSpace = (n) => (RM_DS.hasIcon(n) ? RM_DS.METRICS.icon_space : 0);
function rmInner(n) {
  if (n.shape === "diamond") return n.w * 0.62;
  if (n.shape === "circle") return n.w * 0.7;
  if (n.shape === "io") return n.w - 40;
  return n.w - 22 - rmIconSpace(n);
}
// 改了文字、形状或图标以后按当前宽度重新算高度（菱形、圆另算）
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

// ================================================================ 主题：颜色名 → 实际颜色
function rmNodeColor(n, themeId) {
  if (n.color && RM_DS.theme(themeId).node[n.color]) [n.fill, n.stroke] = RM_DS.nodeColors(themeId, n.color);
  else if (!(rmHex(n.fill) && rmHex(n.stroke))) [n.fill, n.stroke] = RM_DS.nodeColors(themeId, "white");
}
function rmLaneColor(L, themeId) {
  if (!RM_DS.theme(themeId).lane[L.color]) L.color = "gray";
  [L.fill, L.stroke] = RM_DS.laneColors(themeId, L.color);
}
function rmApplyTheme(S, tid) {
  if (tid !== undefined) S.theme = tid;
  S.theme = RM_DS.DATA.themes[S.theme] ? S.theme : RM_DS.DATA.default;
  (S.nodes || []).forEach(n => rmNodeColor(n, S.theme));
  (S.lanes || []).forEach(L => rmLaneColor(L, S.theme));
  S.legend = RM_DS.legendItems(S.legend || [], S.theme);
  return S;
}
// 图标的线条色和底块色（与 roadmap.py 的 icon_colors 一致）
function rmIconColors(n, lane, th) {
  let stroke;
  if (n.color === "accent") stroke = th.accent;
  else if (n.color && th.node[n.color] && n.color !== "white" && n.color !== "gray") stroke = n.stroke;
  else if (lane) stroke = lane.stroke;
  else stroke = th.accent;
  return [stroke, RM_DS.mix(stroke, "#FFFFFF", 0.86)];
}

// ================================================================ 箭头路线（与 roadmap.py 的 route 一致）
function rmGap(a0, a1, b0, b1) { if (a1 <= b0) return (a1 + b0) / 2; if (b1 <= a0) return (b1 + a0) / 2; return null; }
function rmRoute(a, b, flow, la, lb) {
  const ax0 = a.x, ax1 = a.x + a.w, ay0 = a.y, ay1 = a.y + a.h, bx0 = b.x, bx1 = b.x + b.w, by0 = b.y, by1 = b.y + b.h;
  const ox = Math.min(ax1, bx1) - Math.max(ax0, bx0) > 0, oy = Math.min(ay1, by1) - Math.max(ay0, by0) > 0;
  const same = !!(la && lb && la.id === lb.id);
  let gx = null, gy = null;
  if (la && lb && !same) { gx = rmGap(la.x, la.x + la.w, lb.x, lb.x + lb.w); gy = rmGap(la.y, la.y + la.h, lb.y, lb.y + lb.h); }
  let horiz;
  if (oy && !ox) horiz = true;
  else if (ox && !oy) horiz = false;
  else if (!ox && !oy) {
    if (same) horiz = la.w >= la.h;
    else if (gx !== null && gy === null) horiz = true;
    else if (gy !== null && gx === null) horiz = false;
    else horiz = flow === "LR";
  } else horiz = false;
  const acx = (ax0 + ax1) / 2, acy = (ay0 + ay1) / 2, bcx = (bx0 + bx1) / 2, bcy = (by0 + by1) / 2;
  let p1, p2, pts;
  if (horiz) {
    [p1, p2] = bcx >= acx ? [[ax1, acy], [bx0, bcy]] : [[ax0, acy], [bx1, bcy]];
    let mx = (p1[0] + p2[0]) / 2;
    if (gx !== null && Math.min(p1[0], p2[0]) < gx && gx < Math.max(p1[0], p2[0])) mx = gx;
    pts = Math.abs(p1[1] - p2[1]) < 0.5 ? [p1, p2] : [p1, [mx, p1[1]], [mx, p2[1]], p2];
  } else {
    [p1, p2] = bcy >= acy ? [[acx, ay1], [bcx, by0]] : [[acx, ay0], [bcx, by1]];
    let my = (p1[1] + p2[1]) / 2;
    if (gy !== null && Math.min(p1[1], p2[1]) < gy && gy < Math.max(p1[1], p2[1])) my = gy;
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
function rmLaneMarkup(S, L, k, th, isSel) {
  const x = rmNum(L.x), y = rmNum(L.y), w = rmNum(L.w), h = rmNum(L.h), M = RM_DS.METRICS;
  const border = RM_DS.laneBorder(rmHex(L.stroke, th.muted));
  const out = [`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${M.lane_radius}" fill="${rmHex(L.fill, "#F5F6F8")}" ` +
    `stroke="${isSel ? RM_SEL : border}" stroke-width="${isSel ? 2 : 1}"${isSel ? "" : ' stroke-dasharray="4 3"'}/>`, `<g data-lane="${rmEsc(L.id)}" style="cursor:pointer">`];
  const color = rmHex(L.stroke, th.ink);
  if (S.template === "lanes") {      // 左侧竖排的阶段名，顶上是阶段编号
    out.push(`<rect x="${x}" y="${y}" width="${RM_LANE_HEAD}" height="${h}" fill="#FFFFFF" fill-opacity="0"/>`);
    out.push(`<path d="M${rmNum(x + RM_LANE_HEAD)},${rmNum(y + 10)} L${rmNum(x + RM_LANE_HEAD)},${rmNum(y + h - 10)}" stroke="${border}" stroke-width="1"/>`);
    out.push(RM_DS.badgeMarkup(x + RM_LANE_HEAD / 2, y + 12 + M.badge_r, k + 1, th));
    const chars = [...(L.label || "")], cx = rmNum(x + RM_LANE_HEAD / 2), step = 16;
    const midY = y + 30 + (h - 30) / 2, ascii = chars.every(c => rmCw(c) < 1);
    if (ascii) out.push(`<text transform="translate(${cx},${rmNum(midY)}) rotate(-90)" text-anchor="middle" dy="4.5" style="${RM_FONT};font-size:13px;font-weight:700;fill:${color}">${rmEsc(L.label)}</text>`);
    else chars.forEach((c, i) => out.push(`<text x="${cx}" y="${rmNum(midY - (chars.length - 1) * step / 2 + 4.8 + i * step)}" text-anchor="middle" style="${RM_FONT};font-size:13.5px;font-weight:700;fill:${color}">${rmEsc(c)}</text>`));
  } else {                          // 面板顶上一行：编号圆标 + 阶段名
    out.push(`<rect x="${x}" y="${y}" width="${w}" height="${RM_PANEL_HEAD}" fill="#FFFFFF" fill-opacity="0"/>`);
    out.push(RM_DS.stageHeadMarkup(x + 12, y + RM_PANEL_HEAD / 2, L.label || "", k + 1, th, color));
  }
  out.push("</g>");
  return out.join("");
}
function rmMarkup(S, opt = {}) {
  const sel = opt.sel || null, src = opt.src || null, live = !!opt.live, M = RM_DS.METRICS;
  const th = RM_DS.theme(S.theme);
  const out = [`<defs>${RM_DS.defs("rm", th)}<marker id="rmArrowSel" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0.5,1 L10,5 L0.5,9 L2.6,5 z" fill="${RM_SEL}"/></marker></defs>`,
    `<rect x="0" y="0" width="${rmNum(S.width)}" height="${rmNum(S.height)}" fill="#FFFFFF"${live ? ' data-bg="1"' : ""}/>`];
  out.push(RM_DS.titleMarkup(S.title || "", S.subtitle || "", RM_MARGIN, RM_MARGIN, th));
  const laneById = {};
  (S.lanes || []).forEach((L, k) => {
    laneById[L.id] = L;
    out.push(rmLaneMarkup(S, L, k, th, sel && sel.kind === "lane" && sel.id === L.id));
  });
  const byId = {};
  (S.nodes || []).forEach(n => { byId[n.id] = n; });
  const labels = [];
  (S.edges || []).forEach(e => {
    const a = byId[e.src], b = byId[e.dst];
    if (!a || !b || a === b) return;
    const r = rmRoute(a, b, S.flow || rmFlow(S.template), laneById[a.lane], laneById[b.lane]), d = rmPath(r.points);
    const isSel = sel && sel.kind === "edge" && sel.id === e.id;
    out.push(`<g data-edge="${rmEsc(e.id)}">` + (live ? `<path d="${d}" fill="none" stroke="#FFFFFF" stroke-opacity="0" stroke-width="12" style="cursor:pointer"/>` : "") +
      `<path d="${d}" fill="none" stroke="${isSel ? RM_SEL : th.edge}" stroke-width="${isSel ? 2.2 : M.edge_w}" stroke-linecap="round"${e.dashed ? ' stroke-dasharray="5 4"' : ""} marker-end="url(#${isSel ? "rmArrowSel" : "rmArrow"})"/></g>`);
    if (e.label) {
      const pts = r.points, mid = pts.length === 4 ? [(pts[1][0] + pts[2][0]) / 2, (pts[1][1] + pts[2][1]) / 2] : [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
      labels.push([e, mid]);
    }
  });
  const steps = S.steps ? RM_DS.badgeOrder(S) : {};
  const shadow = th.shadow ? ' filter="url(#rmShadow)"' : "";
  (S.nodes || []).forEach(n => {
    const isSel = sel && sel.kind === "node" && sel.id === n.id, isSrc = src === n.id;
    const accent = n.color === "accent";
    out.push(`<g data-node="${rmEsc(n.id)}" style="${live ? "cursor:move" : ""}">` +
      RM_DS.shapeMarkup(n.shape, n.x, n.y, n.w, n.h, rmHex(n.fill, "#FFFFFF"), rmHex(n.stroke, th.muted), accent ? M.accent_w : M.node_w, shadow));
    const icon = RM_DS.hasIcon(n), isp = icon ? M.icon_space : 0;
    if (icon) {
      const [stroke, chip] = rmIconColors(n, laneById[n.lane], th);
      out.push(RM_DS.iconMarkup(n.icon, n.x + 10, n.y + n.h / 2 - M.icon_box / 2, M.icon_box, stroke, chip));
    }
    const lines = rmLines(n.text, rmInner(n));
    const tht = lines.reduce((s, [, t]) => s + (t ? RM_TITLE_LH : RM_BODY_LH), 0);
    let yy = n.y + n.h / 2 - tht / 2 + (n.shape === "database" ? 5 : 0);
    const cx = rmNum(n.x + isp / 2 + n.w / 2);
    lines.forEach(([t, title]) => {
      const lh = title ? RM_TITLE_LH : RM_BODY_LH, fs = title ? RM_TITLE_PX : RM_BODY_PX;
      out.push(`<text x="${cx}" y="${rmNum(yy + lh * 0.72)}" text-anchor="middle" style="${RM_FONT};font-size:${fs}px;${title ? `font-weight:700;fill:${th.ink}` : `fill:${th.body}`}">${rmEsc(t)}</text>`);
      yy += lh;
    });
    if (steps[n.id]) out.push(RM_DS.badgeMarkup(n.x + 3, n.y + 3, steps[n.id], th, M.step_r));
    if (isSel || isSrc) out.push(`<rect x="${rmNum(n.x - 4)}" y="${rmNum(n.y - 4)}" width="${rmNum(n.w + 8)}" height="${rmNum(n.h + 8)}" rx="12" fill="none" stroke="${isSrc ? th.accent : RM_SEL}" stroke-width="1.8" stroke-dasharray="4 3"/>`);
    out.push("</g>");
  });
  labels.forEach(([e, [mx, my]]) => {
    const w = [...e.label].reduce((s, c) => s + rmCw(c), 0) * RM_BODY_PX + 12;
    out.push(`<g data-edge="${rmEsc(e.id)}"><rect x="${rmNum(mx - w / 2)}" y="${rmNum(my - 9)}" width="${rmNum(w)}" height="18" rx="9" fill="#FFFFFF" fill-opacity="0.96"/>` +
      `<text x="${rmNum(mx)}" y="${rmNum(my + 4)}" text-anchor="middle" style="${RM_FONT};font-size:${RM_BODY_PX}px;fill:${th.muted}">${rmEsc(e.label)}</text></g>`);
  });
  if (S.legend && S.legend.length) out.push(RM_DS.legendMarkup(S.legend, RM_MARGIN, S.height - RM_MARGIN - M.legend_h, th));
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
// 标题、副标题占顶部，图例占底部（与 roadmap.py 的 _normalize 一致）
function rmFit() {
  const S = RM.state; if (!S) return;
  const M = RM_DS.METRICS;
  const boxes = [...(S.lanes || []), ...(S.nodes || [])];
  const lg = RM_DS.legendSize(S.legend || []);
  const minW = Math.max(lg.w, RM_DS.textWidth(S.title || "", M.title_px), RM_DS.textWidth(S.subtitle || "", M.subtitle_px)) + 2 * RM_MARGIN;
  const legendH = lg.h ? lg.h + 10 : 0;
  const top = RM_MARGIN + RM_DS.titleHeight(S.title, S.subtitle);
  if (!boxes.length) { S.width = Math.max(400, minW); S.height = top + 160 + legendH; return; }
  const minX = Math.min(...boxes.map(b => b.x)), minY = Math.min(...boxes.map(b => b.y));
  const dx = minX < RM_MARGIN ? RM_MARGIN - minX : 0, dy = minY < top ? top - minY : 0;
  if (dx || dy) boxes.forEach(b => { b.x = rmNum(b.x + dx); b.y = rmNum(b.y + dy); });
  S.width = rmNum(Math.max(Math.max(...boxes.map(b => b.x + b.w)) + RM_MARGIN, minW));
  S.height = rmNum(Math.max(...boxes.map(b => b.y + b.h)) + RM_MARGIN + legendH);
}
function rmAfter() {
  rmFit(); rmSave(); rmDraw(); rmProps(); rmSyncBtns();
  rmSyncControls();
}
// 工具栏上的标题、副标题、模板、主题、步骤编号、图例跟着当前的图走
function rmSyncControls() {
  const S = RM.state; if (!S) return;
  const set = (id, v) => { const e = $(id); if (e && document.activeElement !== e) e.value = v; };
  set("rmTitle", S.title || ""); set("rmSubtitle", S.subtitle || "");
  if (S.template) set("rmTpl", S.template);
  set("rmTheme", S.theme || RM_DS.DATA.default);
  if ($("rmSteps")) $("rmSteps").checked = !!S.steps;
  if ($("rmLegend")) $("rmLegend").checked = !!(S.legend && S.legend.length);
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
  rmKit(box);
}
// 画布交互（canvaskit.js，没加载时跳过）：点阵、缩放按钮、小地图、框选多个节点一起拖动 / 删除、拖动吸附网格。
// 撤销 / 重做沿用这里自己的（rmUndo / rmRedo，快捷键在 rmKeys）。
function rmKit(box) {
  box = box || $("rmCanvas");
  const CK = typeof window !== "undefined" ? window.CanvasKit : null;
  if (!box || !CK || typeof CK.attach !== "function") return null;
  if (!RM.ck || RM.ck.host !== box) {
    RM.ck = CK.attach(box, {
      svg: () => box.querySelector("svg.rm-svg"),
      viewport: true, maxHeight: 680, attr: "data-node",
      bg: (svg) => svg.querySelector("rect[data-bg]"),
      isBackground: (t) => !(t && t.closest && t.closest("[data-node],[data-edge]")),
      nodes: () => (RM.state && RM.state.nodes ? RM.state.nodes.map(n => ({ id: n.id, x: n.x, y: n.y, w: n.w, h: n.h })) : []),
      canSelect: () => !RM.connect && !RM.drag,
      moveStart: () => { RM.ckBefore = JSON.stringify(RM.state); },
      move: (map) => {
        Object.keys(map).forEach(id => { const n = rmNode(id); if (n) { n.x = rmNum(map[id].x); n.y = rmNum(map[id].y); } });
        const svg = box.querySelector("svg.rm-svg"); if (svg) rmDrawKeep(svg);
      },
      moveEnd: () => {
        if (RM.ckBefore) { RM.undo.push(RM.ckBefore); if (RM.undo.length > 60) RM.undo.shift(); RM.redo = []; }
        RM.ckBefore = null; rmAfter();
      },
      select: (ids) => {
        RM.sel = ids.length === 1 ? { kind: "node", id: ids[0] } : null;
        const svg = box.querySelector("svg.rm-svg"); if (svg) rmDrawKeep(svg);
        rmProps();
      },
      remove: (ids) => {
        const S = RM.state; if (!S) return;
        const gone = new Set(ids);
        rmPush();
        S.nodes = S.nodes.filter(n => !gone.has(n.id));
        S.edges = S.edges.filter(e => !gone.has(e.src) && !gone.has(e.dst));
        RM.sel = null; rmAfter();
      },
      active: () => { const panel = $("roadmapPanel"); return !!(panel && panel.offsetParent !== null); },
      scope: () => $("roadmapPanel"),
    });
  }
  RM.ck.apply();
  return RM.ck;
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
  if (RM.ck && RM.ck.host.contains(svg)) RM.ck.apply();
}
function rmMove(ev) {
  const D = RM.drag; if (!D) return;
  const n = rmNode(D.id); if (!n) return;
  const p = rmPt(D.svg, ev), snap = ev.altKey ? 1 : (RM.ck && RM.ck.snapOn ? RM.ck.grid : 4);   // 吸附网格开着时对齐到 10 px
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
function rmSwatches(cur, onPick, lane) {
  const wrap = el("span", { class: "rm-swatches" }), tid = (RM.state && RM.state.theme) || RM_DS.DATA.default;
  Object.keys(RM_COLOR_NAMES).forEach(k => {
    const [f, s] = lane ? RM_DS.laneColors(tid, k) : RM_DS.nodeColors(tid, k);
    const b = el("button", { type: "button", class: "rm-sw" + (cur === k ? " on" : ""), title: rmT(RM_COLOR_NAMES[k]),
      style: `background:${f};border-color:${s}` });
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
    const sw = rmSwatches(obj.color, (k) => { rmPush(); obj.color = k; rmNodeColor(obj, S.theme); rmAfter(); });
    const ic = el("select", { id: "rmNodeIcon" });
    ic.append(el("option", { value: "" }, rmT("无图标")));
    Object.entries(RM_DS.DATA.icons).forEach(([k, v]) => ic.append(el("option", { value: k }, rmEn() ? v.en : v.zh)));
    ic.value = obj.icon && RM_DS.DATA.icons[obj.icon] ? obj.icon : "";
    ic.title = rmT("图标只画在矩形、圆角矩形、开始 / 结束和平行四边形里");
    ic.onchange = () => { rmPush(); if (ic.value) obj.icon = ic.value; else delete obj.icon; rmResize(obj, S.template); rmAfter(); };
    const wIn = el("input", { type: "number", min: "60", max: "600", step: "4", value: String(Math.round(obj.w)), id: "rmNodeW", style: "width:70px" });
    wIn.onchange = () => { rmPush(); obj.w = Math.max(60, Math.min(600, +wIn.value || obj.w)); rmResize(obj, S.template); rmAfter(); };
    const del = el("button", { type: "button", class: "btn-small" }, rmT("删除节点"));
    del.onclick = rmDelete;
    box.append(field("文字", ta), field("形状", shp), field("图标", ic), field("宽度", wIn), field("颜色", sw), del);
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
    const sw = rmSwatches(obj.color, (k) => { rmPush(); obj.color = k; rmLaneColor(obj, S.theme); rmAfter(); }, true);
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
  return { version: 2, template: tpl, flow: rmFlow(tpl), theme: $("rmTheme") ? $("rmTheme").value : RM_DS.DATA.default,
    title: rmT("技术路线图"), subtitle: "", legend: [], steps: false, lanes: [], nodes: [], edges: [], width: 400, height: 200 };
}
function rmAddNode() {
  if (!RM.state) RM.state = rmEmpty($("rmTpl") ? $("rmTpl").value : "lanes");
  const S = RM.state;
  rmPush();
  const id = rmNewId("n", S.nodes);
  const ref = RM.sel && RM.sel.kind === "node" ? rmNode(RM.sel.id) : null;
  const w = RM_NODE_W[S.template] || 160;
  const n = { id, text: rmT("新步骤"), shape: "round", color: ref && ref.color !== "accent" ? ref.color || "white" : "white", lane: ref ? ref.lane : null, x: 0, y: 0, w, h: 46 };
  rmNodeColor(n, S.theme);
  if (ref) {
    if (S.template === "lr" || S.template === "vertical") { n.x = ref.x; n.y = ref.y + ref.h + 30; }
    else if (S.template === "framework") { n.x = ref.x + ref.w + 40; n.y = ref.y; }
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
  const colors = ["blue", "teal", "orange", "purple", "green", "red", "gray"];
  const id = rmNewId("lane", S.lanes), color = colors[S.lanes.length % colors.length];
  const last = S.lanes[S.lanes.length - 1];
  const L = { id, label: rmT("新阶段"), color, x: RM_MARGIN, y: RM_MARGIN + RM_DS.titleHeight(S.title, S.subtitle), w: 600, h: 120 };
  rmLaneColor(L, S.theme);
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
      title: RM.state && RM.state.title ? RM.state.title : "", theme: $("rmTheme") ? $("rmTheme").value : undefined,
      steps: !!($("rmSteps") && $("rmSteps").checked) });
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
// 保存文件并返回保存结果（桌面版弹“存储为”，用户可能取消）：走公共的 saveFile，没有它时（旧页面）才自己下载
async function rmDownload(blob, name) {
  if (typeof saveFile === "function") return saveFile(blob, name, { notice: false });
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: name }); document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return { ok: true, mode: "browser", name };
}
const rmFileName = () => ((RM.state && RM.state.title) || rmT("技术路线图")).replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 60) || "roadmap";
async function rmExport(fmt, btn) {
  if (!RM.state || !RM.state.nodes.length) { rmMsg(rmT("图里还没有节点。"), "err"); return; }
  const old = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "…"; }
  try {
    if (fmt === "drawio" || fmt === "pptx") {
      const r = await post("/api/roadmap/export", { state: RM.state, format: fmt });
      const sv = await rmDownload(rmB64Blob(r.base64, r.mime), r.filename);
      // 按保存结果写：取消了或没存成就照实说，不写“已导出”
      if (!sv || !sv.ok) rmMsg(typeof saveResultText === "function" ? saveResultText(sv) : rmT("文件没有存成。"), sv && sv.cancelled ? "" : "err");
      else rmMsg((fmt === "drawio" ? rmT("已导出 draw.io 文件：用 diagrams.net（draw.io）打开，节点、泳道和箭头都能继续编辑。")
        : rmT("已导出 PowerPoint：16:9 单页，节点是原生形状、箭头是连在形状上的连接线，文字可直接修改。"))
        + (typeof saveResultText === "function" ? " " + saveResultText(sv) : ""), "ok");
    } else {
      const svg = rmBuildSvg(RM.state, false), name = rmFileName();
      // 统一导出功能会读取元素的计算样式，所以先把图放进页面（看不见的位置），导出后再拿掉
      const hold = el("div", { style: "position:fixed;left:-100000px;top:0;width:10px;height:10px;overflow:hidden", "aria-hidden": "true" });
      hold.append(svg); document.body.append(hold);
      try {
        if (fmt === "svg") {
          if (typeof downloadSVG === "function") downloadSVG(svg, name);
          else await rmDownload(new Blob([new XMLSerializer().serializeToString(svg)], { type: "image/svg+xml" }), name + ".svg");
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
    await rmDownload(blob, name + ".png");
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
// 旧版保存的图（没有主题）用默认主题重新上色；颜色名不认识的节点保留自己的颜色
function rmUpgrade(st) {
  st.lanes = Array.isArray(st.lanes) ? st.lanes : []; st.edges = Array.isArray(st.edges) ? st.edges : [];
  st.template = RM_TPL_IDS.includes(st.template) ? st.template : "lanes";
  st.flow = rmFlow(st.template);
  st.legend = Array.isArray(st.legend) ? st.legend : [];
  st.subtitle = st.subtitle || "";
  st.steps = !!st.steps;
  rmApplyTheme(st);
  return st;
}
function setRoadmapState(s) {
  if (s === null || s === undefined) { RM.state = null; RM.sel = null; rmSave(); rmDraw(); rmProps(); rmSyncBtns(); return true; }
  if (typeof s !== "object" || !Array.isArray(s.nodes)) return false;
  const st = rmUpgrade(rmClone(s));
  if (RM.state) rmPush();
  RM.state = st; RM.sel = null;
  rmAfter();
  return true;
}
// 保存项目 / 打开项目：路线图（含主题）作为项目的一部分；没带路线图的旧项目从浏览器里的记录恢复
function rmInstallProjectHook() {
  if (typeof PROJECT_HOOKS === "undefined" || PROJECT_HOOKS.roadmap) return;
  PROJECT_HOOKS.roadmap = {
    save: () => getRoadmapState(),
    load: (s) => setTimeout(() => {      // 等其他部分（包括浏览器记录）都放回去以后再画
      if (s && typeof s === "object" && Array.isArray(s.nodes)) { setRoadmapState(s); return; }
      let saved = null;
      try { saved = JSON.parse(localStorage.getItem(RM_KEY) || "null"); } catch (e) { saved = null; }
      if (saved && saved.state && Array.isArray(saved.state.nodes) && JSON.stringify(saved.state) !== JSON.stringify(RM.state)) setRoadmapState(saved.state);
    }, 0),
  };
}

// ================================================================ 页面
function rmStyle() {
  if ($("rm-style")) return;
  const s = el("style", { id: "rm-style" });
  s.textContent = `
#roadmapPanel .rm-bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:6px 0}
#roadmapPanel .rm-bar select,#roadmapPanel .rm-bar input[type=text]{width:auto;margin:0}
#roadmapPanel .rm-bar button.on{background:var(--accent);color:var(--text-on-accent);border-color:transparent}
#roadmapPanel .rm-sep{width:1px;height:22px;background:var(--border);margin:0 4px}
#rmCanvas{border:1px solid var(--border);border-radius:0;background:var(--surface);overflow:auto;max-height:720px;min-height:120px;padding:4px}
#rmCanvas svg{display:block;touch-action:none;user-select:none;-webkit-user-select:none}
#rmCanvas.rm-connect svg [data-node]{cursor:crosshair !important}
#rmCanvas .rm-empty{padding:24px;text-align:center}
#rmProps{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;min-height:38px;margin:6px 0;padding:6px 8px;border:1px dashed var(--border);border-radius:0;background:var(--surface-subtle)}
#rmProps .rm-field{display:flex;flex-direction:column;gap:2px;font-size:12px;margin:0}
#rmProps .rm-field>span{color:var(--muted)}
#rmProps .rm-text{width:300px;min-height:54px;font-size:13px}
#rmProps select,#rmProps input[type=text]{width:auto;margin:0}
.rm-swatches{display:flex;gap:4px}
.rm-sw{width:22px;height:22px;padding:0;border:2px solid;border-radius:0;cursor:pointer}
.rm-sw.on{outline:2px solid var(--warning-solid);outline-offset:1px}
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
  p.append(el("p", { class: "small" }, rmT("按上面定好的统计量、参数，以及“单条路径与 ARL”页的过程、故障和对比方法（可选加上因果数据集），自动画出研究流程或技术路线图。" +
    "可以拖动节点、增删节点和箭头、改文字、形状和颜色；导出 draw.io 或 PowerPoint 后还能继续编辑。")));
  p.append(el("p", { class: "small" }, rmT("画法参照顶级会议方法总览图和 Nature / Science 示意图的常见做法：白底细线、统一圆角、每个主题只有一个强调色（用来突出本文方法）、阶段编号和小图标。")));
  const bar1 = el("div", { class: "rm-bar" });
  const tpl = el("select", { id: "rmTpl", title: rmT("竖向流程适合放进 Word / 论文；泳道和左右流程适合 16:9 幻灯片") });
  RM_TEMPLATES.forEach(([k, t]) => tpl.append(el("option", { value: k }, rmT(t))));
  tpl.onchange = () => { if (RM.state && RM.state.nodes.length) rmRelayout(tpl.value); };
  const theme = el("select", { id: "rmTheme", title: rmT("配色主题：换主题时整张图一起换色，导出的 draw.io / PPT 也用这套颜色") });
  RM_DS.themeIds().forEach(k => theme.append(el("option", { value: k }, RM_DS.themeName(k, rmEn()))));
  theme.onchange = () => {
    if (!RM.state) return;
    rmPush(); RM.state.theme = theme.value; rmApplyTheme(RM.state); rmAfter();
  };
  const src = el("select", { id: "rmSource", title: rmT("用哪个统计量生成") });
  src.addEventListener("focus", rmFillSources);
  const cl = el("label", { style: "display:flex;gap:var(--sp1);align-items:center;font-size:12.5px;margin:0" });
  cl.append(el("input", { type: "checkbox", id: "rmCausal", style: "width:auto;margin:0" }), document.createTextNode(rmT("包含因果数据集")));
  cl.title = rmT("把“因果数据集”页里的因果结构写进数据阶段");
  bar1.append(el("span", { class: "small" }, rmT("模板")), tpl, el("span", { class: "small" }, rmT("主题")), theme,
    el("span", { class: "small" }, rmT("统计量")), src, cl, rmBtn("从方法设计生成", rmGenerate, { cls: "primary", id: "rmGen" }));
  const bar2 = el("div", { class: "rm-bar" });
  const title = el("input", { id: "rmTitle", type: "text", maxlength: "80", placeholder: rmT("图标题（可空）"), style: "width:180px" });
  let tsnap = false;
  title.addEventListener("input", () => {
    if (!RM.state) return;
    if (!tsnap) { rmPush(); tsnap = true; }
    RM.state.title = title.value; rmFit(); rmSave(); rmDraw();
  });
  title.addEventListener("change", () => { tsnap = false; });
  const sub = el("input", { id: "rmSubtitle", type: "text", maxlength: "120", placeholder: rmT("副标题（可空）"), style: "width:200px" });
  let ssnap = false;
  sub.addEventListener("input", () => {
    if (!RM.state) return;
    if (!ssnap) { rmPush(); ssnap = true; }
    RM.state.subtitle = sub.value; rmFit(); rmSave(); rmDraw();
  });
  sub.addEventListener("change", () => { ssnap = false; });
  const chk = (id, label, tip, fn) => {
    const l = el("label", { style: "display:flex;gap:var(--sp1);align-items:center;font-size:12.5px;margin:0", title: rmT(tip) });
    const c = el("input", { type: "checkbox", id, style: "width:auto;margin:0" });
    c.onchange = () => { if (!RM.state) return; rmPush(); fn(c.checked); rmAfter(); };
    l.append(c, document.createTextNode(rmT(label)));
    return l;
  };
  const steps = chk("rmSteps", "步骤编号", "在每个节点左上角标出步骤顺序（按阶段先后）", (on) => { RM.state.steps = on; });
  const legend = chk("rmLegend", "图例", "在图的左下角加图例：强调色节点 = 本文提出的统计量，箭头 = 研究流程",
    (on) => { RM.state.legend = on ? RM_DS.legendItems(RM_DEFAULT_LEGEND(), RM.state.theme) : []; });
  bar2.append(title, sub, steps, legend, el("span", { class: "rm-sep" }),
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
  if (saved && saved.state && Array.isArray(saved.state.nodes)) RM.state = rmUpgrade(saved.state);
  rmFit(); rmDraw(); rmProps(); rmSyncBtns(); rmSyncControls();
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
  const hook = () => setTimeout(rmInstallProjectHook, 0);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", hook); else hook();
  document.addEventListener("langchange", () => {
    const th = $("rmTheme");
    if (th) [...th.options].forEach(o => { o.textContent = RM_DS.themeName(o.value, rmEn()); });
    if ($("roadmapPanel")) { rmProps(); rmDraw(); }
  });
})();

if (typeof module !== "undefined") module.exports = { rmRoute, rmPath, rmMarkup, rmLines, rmWrap, rmResize, rmEsc, rmUpgrade, rmApplyTheme, RM_TEMPLATES };
