"use strict";
/* ============================================================================================
 * diagstyle.js：流程图 / 技术路线图共用的配色主题、图标和画法（方法设计页的路线图编辑器 roadmap.js、
 * 论文导出 → 绘图页 diagram.js 都用它；Python 端 diagstyle.py 读取下面同一份 JSON，导出 draw.io / PPT 时用同样的颜色和图标）。
 *
 * 风格参照计算机视觉会议（CVPR / NeurIPS 方法总览图）和 Nature / Science 示意图的常见做法：
 * 白底、柔和圆角面板、克制的配色（每个主题只有一个强调色）、阶段用浅色底和阶段标题区分、
 * 一套线条粗细一致的小图标、细箭头小箭头头、留白充足、标题 / 副标题层次清楚，可选步骤编号。
 *
 * 数据（DIAG_STYLE_DATA，两个注释标记之间必须是合法 JSON，Python 端按标记取出来解析）：
 *   themes[id] = { name, name_en, accent, accent_soft, ink（标题字色）, body（说明字色）, muted, edge（箭头色）,
 *                  shadow（是否加柔和阴影）, phase:[底色, 字色], lane:{颜色名:[面板底色, 阶段色]}, node:{颜色名:[底色, 边框]} }
 *   颜色名：blue green orange purple red teal gray white accent（accent 即主题的强调色，用来突出“本文方法”）
 *   icons[name] = { d（24×24 线条图标路径，只用 M L C Z 绝对坐标）, zh, en }
 *
 * 接口（window.DiagStyle，node 里 require 也能用）：
 *   theme(id) themeIds() mix(a, b, t) textOn(bg, theme) nodeColors(themeId, key) laneColors(themeId, key)
 *   hasIcon(node) iconMarkup(name, x, y, size, stroke, chipFill) iconSvg(name, stroke, chipFill)
 *   badgeMarkup(cx, cy, num, theme) badgeOrder(state) defs(prefix, theme) esc(s)
 * ========================================================================================== */
const DIAG_STYLE_DATA = /*DIAGSTYLE-JSON-BEGIN*/
{
 "version": 1,
 "default": "academic",
 "metrics": {"icon_box": 24, "icon_space": 30, "badge_r": 9, "node_radius": 10, "lane_radius": 12, "title_px": 19, "subtitle_px": 12.5, "edge_w": 1.3},
 "themes": {
  "academic": {"name": "学术蓝", "name_en": "Academic blue", "accent": "#3A6BB5", "accent_soft": "#EAF1FB", "ink": "#1D2433", "body": "#4A5468", "muted": "#7F899B", "edge": "#6B7588", "shadow": true, "phase": ["#E9EEF6", "#2D4B7C"], "lane": {"blue": ["#F3F6FB", "#5B7DB8"], "green": ["#F1F7F4", "#5B9A80"], "orange": ["#FBF6EF", "#C38A4D"], "purple": ["#F5F3FA", "#8478B4"], "red": ["#FBF3F2", "#B86862"], "teal": ["#EFF6F7", "#4C96A0"], "gray": ["#F5F6F8", "#7D8696"], "white": ["#FFFFFF", "#9AA4B4"], "accent": ["#EEF3FB", "#3A6BB5"]}, "node": {"blue": ["#EDF2FA", "#7C9ACB"], "green": ["#ECF5F0", "#7AAE98"], "orange": ["#FBF1E5", "#D09D67"], "purple": ["#F1EFF8", "#9D93C6"], "red": ["#FAEDEC", "#C98480"], "teal": ["#E9F4F5", "#73AEB6"], "gray": ["#F1F3F6", "#9AA3B2"], "white": ["#FFFFFF", "#C9D1DE"], "accent": ["#EAF1FB", "#3A6BB5"]}},
  "nature": {"name": "Nature 灰绿", "name_en": "Nature grey-green", "accent": "#2E7D6B", "accent_soft": "#E7F2EE", "ink": "#1E2622", "body": "#4B5550", "muted": "#7E8883", "edge": "#6C7570", "shadow": false, "phase": ["#E8EEEB", "#2F4A40"], "lane": {"blue": ["#F3F6F7", "#64808F"], "green": ["#F1F6F3", "#5C8C74"], "orange": ["#F8F5EE", "#A88858"], "purple": ["#F5F4F7", "#857E99"], "red": ["#F8F2F1", "#A6716C"], "teal": ["#EEF5F4", "#4C8A82"], "gray": ["#F5F5F4", "#7C837E"], "white": ["#FFFFFF", "#A9B1AC"], "accent": ["#EDF5F2", "#2E7D6B"]}, "node": {"blue": ["#EEF3F5", "#8CA3AF"], "green": ["#ECF3EE", "#86A895"], "orange": ["#F6F1E7", "#BFA57E"], "purple": ["#F1F0F4", "#A39DB4"], "red": ["#F5ECEB", "#BE9490"], "teal": ["#E9F2F1", "#7FAAA4"], "gray": ["#F2F3F2", "#A2A9A4"], "white": ["#FFFFFF", "#C7CEC9"], "accent": ["#E7F2EE", "#2E7D6B"]}},
  "warm": {"name": "暖色强调", "name_en": "Warm accent", "accent": "#D2602A", "accent_soft": "#FCEEE5", "ink": "#2A2420", "body": "#5A514A", "muted": "#8C837B", "edge": "#7A716A", "shadow": true, "phase": ["#F6EEE8", "#7A3B1C"], "lane": {"blue": ["#F4F6F8", "#6B7D96"], "green": ["#F3F6F2", "#768F70"], "orange": ["#FCF5EE", "#C9824A"], "purple": ["#F6F3F6", "#927A90"], "red": ["#FBF2EF", "#C46F5C"], "teal": ["#F0F6F5", "#679590"], "gray": ["#F6F5F3", "#888179"], "white": ["#FFFFFF", "#B9B1A8"], "accent": ["#FDF1EA", "#D2602A"]}, "node": {"blue": ["#EFF2F6", "#97A6BB"], "green": ["#EFF4EE", "#9DB098"], "orange": ["#FBF0E5", "#D9A87F"], "purple": ["#F3EFF3", "#B3A1B1"], "red": ["#FAEDE9", "#D39A8C"], "teal": ["#ECF4F3", "#94B6B2"], "gray": ["#F3F2F0", "#AFA89F"], "white": ["#FFFFFF", "#D6CEC5"], "accent": ["#FCEEE5", "#D2602A"]}},
  "classic": {"name": "经典绿（旧版配色）", "name_en": "Classic green (previous colors)", "accent": "#2E7D57", "accent_soft": "#E8F3EC", "ink": "#1F2A24", "body": "#3D4943", "muted": "#66736B", "edge": "#5F6B66", "shadow": true, "phase": ["#E8F1EB", "#1F4D36"], "lane": {"blue": ["#F6F9FD", "#3A6EA5"], "green": ["#F5FAF6", "#2E7D57"], "orange": ["#FEF9F2", "#C27C1A"], "purple": ["#F9F6FC", "#7E57A8"], "red": ["#FDF7F6", "#B8433A"], "teal": ["#F4FAFA", "#2A8C88"], "gray": ["#F8F9F8", "#5F6B66"], "white": ["#FFFFFF", "#33413A"], "accent": ["#F5FAF6", "#2E7D57"]}, "node": {"blue": ["#EAF1FA", "#3A6EA5"], "green": ["#E8F3EC", "#2E7D57"], "orange": ["#FDF1E3", "#C27C1A"], "purple": ["#F2ECF8", "#7E57A8"], "red": ["#FBECEA", "#B8433A"], "gray": ["#F1F3F2", "#5F6B66"], "teal": ["#E6F4F3", "#2A8C88"], "white": ["#FFFFFF", "#33413A"], "accent": ["#E8F3EC", "#2E7D57"]}}
 },
 "icons": {
  "database": {"d": "M5,6 C5,4.56 8.13,3.4 12,3.4 C15.87,3.4 19,4.56 19,6 C19,7.44 15.87,8.6 12,8.6 C8.13,8.6 5,7.44 5,6 Z M5,6 L5,18 M19,6 L19,18 M5,12 C5,13.44 8.13,14.6 12,14.6 C15.87,14.6 19,13.44 19,12 M5,18 C5,19.44 8.13,20.6 12,20.6 C15.87,20.6 19,19.44 19,18", "zh": "数据", "en": "Data"},
  "gear": {"d": "M5.6,12 C5.6,8.47 8.47,5.6 12,5.6 C15.53,5.6 18.4,8.47 18.4,12 C18.4,15.53 15.53,18.4 12,18.4 C8.47,18.4 5.6,15.53 5.6,12 Z M9.4,12 C9.4,10.56 10.56,9.4 12,9.4 C13.44,9.4 14.6,10.56 14.6,12 C14.6,13.44 13.44,14.6 12,14.6 C10.56,14.6 9.4,13.44 9.4,12 Z M12,5.6 L12,3.1 M16.53,7.47 L18.29,5.71 M18.4,12 L20.9,12 M16.53,16.53 L18.29,18.29 M12,18.4 L12,20.9 M7.47,16.53 L5.71,18.29 M5.6,12 L3.1,12 M7.47,7.47 L5.71,5.71", "zh": "参数 / 设置", "en": "Settings"},
  "chart": {"d": "M4,3.5 L4,20 L20.5,20 M7.5,15.5 L11,11.5 L14,14 L19,7.5", "zh": "图表 / 估计", "en": "Chart"},
  "flask": {"d": "M9,3.5 L15,3.5 M10.5,3.5 L10.5,9.5 L5.2,18.4 C4.6,19.4 5.3,20.5 6.4,20.5 L17.6,20.5 C18.7,20.5 19.4,19.4 18.8,18.4 L13.5,9.5 L13.5,3.5 M7.4,14.8 L16.6,14.8", "zh": "实验", "en": "Experiment"},
  "document": {"d": "M6,3.5 L14,3.5 L18.5,8 L18.5,20.5 L6,20.5 Z M14,3.5 L14,8 L18.5,8 M9,12 L15.5,12 M9,15.5 L15.5,15.5", "zh": "文档 / 公式", "en": "Document"},
  "magnifier": {"d": "M4.2,10.5 C4.2,7.02 7.02,4.2 10.5,4.2 C13.98,4.2 16.8,7.02 16.8,10.5 C16.8,13.98 13.98,16.8 10.5,16.8 C7.02,16.8 4.2,13.98 4.2,10.5 Z M15.2,15.2 L20.5,20.5", "zh": "分析 / 解释", "en": "Analysis"},
  "network": {"d": "M9.8,5.2 C9.8,3.98 10.78,3 12,3 C13.22,3 14.2,3.98 14.2,5.2 C14.2,6.42 13.22,7.4 12,7.4 C10.78,7.4 9.8,6.42 9.8,5.2 Z M3,18 C3,16.78 3.98,15.8 5.2,15.8 C6.42,15.8 7.4,16.78 7.4,18 C7.4,19.22 6.42,20.2 5.2,20.2 C3.98,20.2 3,19.22 3,18 Z M16.6,18 C16.6,16.78 17.58,15.8 18.8,15.8 C20.02,15.8 21,16.78 21,18 C21,19.22 20.02,20.2 18.8,20.2 C17.58,20.2 16.6,19.22 16.6,18 Z M10.9,7.1 L6.3,16.1 M13.1,7.1 L17.7,16.1 M7.4,18 L16.6,18", "zh": "网络 / 因果", "en": "Network"},
  "bell": {"d": "M6.5,16.5 L6.5,11 C6.5,7.6 8.9,5 12,5 C15.1,5 17.5,7.6 17.5,11 L17.5,16.5 L19,18 L5,18 Z M10,20.3 C10.4,21.2 11.1,21.6 12,21.6 C12.9,21.6 13.6,21.2 14,20.3 M12,3 L12,5", "zh": "报警", "en": "Alarm"},
  "sigma": {"d": "M17.5,5 L6.5,5 L12.5,12 L6.5,19 L17.5,19", "zh": "统计量", "en": "Statistic"},
  "target": {"d": "M3.8,12 C3.8,7.47 7.47,3.8 12,3.8 C16.53,3.8 20.2,7.47 20.2,12 C20.2,16.53 16.53,20.2 12,20.2 C7.47,20.2 3.8,16.53 3.8,12 Z M7.4,12 C7.4,9.46 9.46,7.4 12,7.4 C14.54,7.4 16.6,9.46 16.6,12 C16.6,14.54 14.54,16.6 12,16.6 C9.46,16.6 7.4,14.54 7.4,12 Z M10.8,12 C10.8,11.34 11.34,10.8 12,10.8 C12.66,10.8 13.2,11.34 13.2,12 C13.2,12.66 12.66,13.2 12,13.2 C11.34,13.2 10.8,12.66 10.8,12 Z", "zh": "校准 / 目标", "en": "Target"},
  "bolt": {"d": "M13.5,2.8 L5.8,13.4 L11.5,13.4 L10.5,21.2 L18.2,10.6 L12.5,10.6 Z", "zh": "故障 / 冲击", "en": "Fault"},
  "layers": {"d": "M12,4 L20.5,8.5 L12,13 L3.5,8.5 Z M3.5,12.5 L12,17 L20.5,12.5 M3.5,16.5 L12,21 L20.5,16.5", "zh": "对比 / 多方法", "en": "Layers"},
  "flag": {"d": "M6,21 L6,3.5 M6,4.5 L18,4.5 L15.3,8.5 L18,12.5 L6,12.5", "zh": "结论", "en": "Conclusion"},
  "factory": {"d": "M3.5,20.5 L3.5,10.5 L8.5,13.5 L8.5,10.5 L13.5,13.5 L13.5,4 L18.5,4 L18.5,20.5 Z M7,17 L9,17 M12,17 L14,17", "zh": "工厂 / 案例", "en": "Factory"},
  "check": {"d": "M3.8,12 C3.8,7.47 7.47,3.8 12,3.8 C16.53,3.8 20.2,7.47 20.2,12 C20.2,16.53 16.53,20.2 12,20.2 C7.47,20.2 3.8,16.53 3.8,12 Z M8,12.3 L10.8,15 L16.2,9.3", "zh": "完成 / 验证", "en": "Check"}
 }
}/*DIAGSTYLE-JSON-END*/;

const DiagStyle = (function () {
  const D = DIAG_STYLE_DATA;
  const M = D.metrics;
  const ICON_SHAPES = ["rect", "round", "stadium", "io"];
  const isHex = (c) => /^#[0-9A-Fa-f]{6}$/.test(c || "");
  const n1 = (v) => (Number.isFinite(+v) ? +(+v).toFixed(1) : 0);
  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function theme(id) { return D.themes[id] || D.themes[D.default]; }
  function themeIds() { return Object.keys(D.themes); }
  // 两个颜色按 t 混合（t=0 得 a，t=1 得 b）；与 diagstyle.py 的 mix 一致
  function mix(a, b, t) {
    if (!isHex(a)) a = "#888888";
    if (!isHex(b)) b = "#FFFFFF";
    const pa = [1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16)), pb = [1, 3, 5].map(i => parseInt(b.slice(i, i + 2), 16));
    return "#" + pa.map((v, i) => Math.floor(v * (1 - t) + pb[i] * t + 0.5).toString(16).padStart(2, "0")).join("").toUpperCase();
  }
  // 深色底上写白字，浅色底上写主题的标题字色
  function textOn(bg, th) {
    if (!isHex(bg)) return (th || theme()).ink;
    const [r, g, b] = [1, 3, 5].map(i => parseInt(bg.slice(i, i + 2), 16) / 255);
    const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    return lum > 0.62 ? (th || theme()).ink : "#FFFFFF";
  }
  function nodeColors(id, key) { const t = theme(id); return (t.node[key] || t.node.white).slice(); }
  function laneColors(id, key) { const t = theme(id); return (t.lane[key] || t.lane.gray).slice(); }
  function hasIcon(n) { return !!(n && n.icon && D.icons[n.icon] && ICON_SHAPES.includes(n.shape || "round")); }
  // 图标：圆角小底块 + 线条图形；(x, y) 是左上角，size 是底块边长
  function iconMarkup(name, x, y, size, stroke, chipFill) {
    const ic = D.icons[name]; if (!ic) return "";
    const s = size * 0.72 / 24, ox = x + size * 0.14, oy = y + size * 0.14;
    return `<g class="ds-icon"><rect x="${n1(x)}" y="${n1(y)}" width="${n1(size)}" height="${n1(size)}" rx="${n1(size * 0.26)}" fill="${chipFill}"/>` +
      `<path d="${ic.d}" transform="translate(${n1(ox)},${n1(oy)}) scale(${+s.toFixed(4)})" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></g>`;
  }
  // 单独的图标 SVG 文件内容（draw.io 的图片节点用）
  function iconSvg(name, stroke, chipFill) {
    const ic = D.icons[name]; if (!ic) return "";
    return `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">` + iconMarkup(name, 0, 0, 24, stroke, chipFill) + "</svg>";
  }
  function badgeMarkup(cx, cy, num, th) {
    const r = M.badge_r;
    return `<g class="ds-badge"><circle cx="${n1(cx)}" cy="${n1(cy)}" r="${r}" fill="${th.accent}" stroke="#FFFFFF" stroke-width="1.5"/>` +
      `<text x="${n1(cx)}" y="${n1(cy + 3.6)}" text-anchor="middle" style="font-family:Helvetica,Arial,sans-serif;font-size:10.5px;font-weight:700;fill:#FFFFFF">${esc(num)}</text></g>`;
  }
  // 步骤编号的顺序：按阶段（泳道）先后；同一阶段里，泳道路线图从左到右，其他模板从上到下
  function badgeOrder(S) {
    const lanes = (S && S.lanes) || [], nodes = (S && S.nodes) || [];
    const li = {}; lanes.forEach((l, i) => { li[l.id] = i; });
    const horiz = S && S.template === "lanes";
    const rnd = (v) => Math.floor((+v || 0) + 0.5);
    const keyed = nodes.map((n, i) => [n.lane in li ? li[n.lane] : 999, rnd(horiz ? n.x : n.y), rnd(horiz ? n.y : n.x), i, n.id]);
    keyed.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3]);
    const out = {}; keyed.forEach((k, i) => { out[k[4]] = i + 1; });
    return out;
  }
  // 箭头头（小而实心）和柔和阴影；prefix 让同一页面上的几张图互不干扰
  function defs(prefix, th) {
    const arrow = (id, color) => `<marker id="${id}" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0.5,1 L10,5 L0.5,9 L2.6,5 z" fill="${color}"/></marker>`;
    return arrow(prefix + "Arrow", th.edge) + arrow(prefix + "ArrowAccent", th.accent) +
      `<filter id="${prefix}Shadow" x="-12%" y="-14%" width="124%" height="140%"><feDropShadow dx="0" dy="1.6" stdDeviation="2.2" flood-color="${th.ink}" flood-opacity="0.11"/></filter>`;
  }
  return { DATA: D, METRICS: M, ICON_SHAPES, theme, themeIds, mix, textOn, nodeColors, laneColors, hasIcon, iconMarkup, iconSvg,
    badgeMarkup, badgeOrder, defs, esc };
})();
if (typeof window !== "undefined") window.DiagStyle = DiagStyle;
if (typeof module !== "undefined") module.exports = DiagStyle;
