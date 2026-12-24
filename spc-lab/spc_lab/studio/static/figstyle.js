"use strict";
/* ============================================================================================
 * figstyle.js：图表样式（论文级主题）与高分辨率导出。全部是原生 JS，不依赖任何库，离线可用。
 *
 * 工作方式
 *   · 页面上的图都是手写 SVG。凡是 role="img" 的 SVG（或放在 .figure 里的 SVG），一进页面就被
 *     FigStyle.decorate() 认领：打上 data-fs 属性，按元素的颜色和形状识别出“绘图区边框、网格线、
 *     控制限、中心线、故障起点、报警点、数据序列”等角色（加 fs-* 类），调色板颜色换成 var(--fs-cN)。
 *     之后所有外观都由 <html> 上的 CSS 变量（--fs-*）和样式类（fs-paper / fs-cv / fs-journal / fs-dark）决定，
 *     换样式时不用重画，页面上所有图立刻改变。不想被认领的 SVG 加 data-nofs 属性。
 *   · 导出（SVG / PNG / PDF）先把每个元素的计算样式写进 style 属性，所以导出的文件和屏幕上一模一样。
 *
 * 给其他页面用的接口（window.FigStyle）
 *   FigStyle.theme()                 当前主题对象：{ id, name, font, tick, label, text, textStrong, axis, grid,
 *                                    plotBg, figBg, limit, center, tau, alarm, palette:[8 色], cmap, exportWidthCm, soft }
 *   FigStyle.color(i)                调色板第 i 个颜色（色盲友好；common.js 的 color(i) 已改为调用它）
 *   FigStyle.palette()               当前 8 色数组
 *   FigStyle.cmap(t, name?)          t∈[0,1] → 颜色；name 为 viridis / cividis / inferno / blues（默认随主题，感知均匀）
 *   FigStyle.diverging(v)            v∈[-1,1] → 蓝–白–红发散色（相关矩阵、系数图用）
 *   FigStyle.decorate(svg)           手动认领一张 SVG（通常不用调：自动进行）；可重复调用
 *   FigStyle.errorBar(svg, x, y1, y2, color, {cap, width})   画带端帽的误差线
 *   FigStyle.band(svg, pts, color, {opacity})               画置信带：pts = [[x, yLow, yHigh], ...]（屏幕坐标）
 *   FigStyle.annotate(svg, x, y, text, {color, above, bounds, anchor, ty})  报警点等的“标记 + 小标签”
 *   FigStyle.legend(svg, items, {x, y, dy})                 图内图例：items = [{label, color, dash, marker}]
 *   FigStyle.panelLabel(svg, "a")    给图标上子图编号 (a)；同一容器里有两张以上 .figure 时会自动编号（可在样式菜单关掉）
 *   FigStyle.serialize(svg, opts)    → 自带样式的 SVG 字符串（common.js 的 svgString 已改为调用它）
 *   FigStyle.exportBlob(svg, fmt, opts) → Promise<Blob>；fmt 为 "svg" | "png" | "jpeg" | "pdf"；
 *                                    opts = { dpi: 300, widthCm: 16, background, panelLabel }
 *   window.exportFigure(svg, fmt, opts) 同上（返回 Blob），给“项目导出”等地方用；旧的四参数写法仍然下载文件。
 *   FigStyle.download(svg, name, fmt, opts)   导出并保存（走 <a download>，桌面窗口里会弹出保存对话框）
 *   FigStyle.exportMenu(svg, name)   每张图右上角的“导出”按钮（figure() 已自动加上）
 *   FigStyle.set({preset, palette, panels, widthCm})  切换样式；会在 document 上派发 "figstylechange" 事件
 *   画图时如需和主题一致的颜色，可直接写 var(--fs-limit) / var(--fs-center) / var(--fs-tau) / var(--fs-text)
 *   / var(--fs-grid) / var(--fs-plotbg) / var(--fs-c1..8)，换样式时会自动跟着变。
 * ========================================================================================== */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const KEY = "spc-figstyle";
  const SANS = `"Helvetica Neue", Helvetica, Arial, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", sans-serif`;
  const SERIF = `"Times New Roman", Times, "Songti SC", STSong, SimSun, "Noto Serif CJK SC", "Source Han Serif SC", serif`;
  const T = (s) => (typeof tr === "function" ? tr(s) : s);

  // ---------------------------------------------------------------- 调色板与色图
  const PALETTES = {
    okabe:    { name: "Okabe–Ito（色盲友好）", colors: ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#56B4E9", "#8C6D2C", "#4D4D4D"] },
    tol:      { name: "Paul Tol 明亮（色盲友好）", colors: ["#4477AA", "#EE6677", "#228833", "#CCBB44", "#66CCEE", "#AA3377", "#BBBBBB", "#222222"] },
    tolmuted: { name: "Paul Tol 柔和（色盲友好）", colors: ["#332288", "#44AA99", "#CC6677", "#DDCC77", "#88CCEE", "#882255", "#117733", "#999933"] },
    deep:     { name: "柔和深色（CV 论文常用）", colors: ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B3", "#937860", "#DA8BC3", "#8C8C8C"] },
    neon:     { name: "深色背景用亮色", colors: ["#58A6FF", "#FFA657", "#7EE787", "#FF7B72", "#D2A8FF", "#79C0FF", "#F2CC60", "#C9D1D9"] },
    // 期刊图版：墨色、控制限蓝、赭、青绿……朱红不进调色板，只留给报警点；深色页面上换成浅一档
    plate:     { name: "期刊图版（黑、蓝、赭、青绿）", colors: ["#111111", "#0a5aa8", "#8a6100", "#1f7a5c", "#7a4b9a", "#2f8fbf", "#a0522d", "#777777"] },
    platedark: { name: "期刊图版（深色页面）", colors: ["#f2f2f2", "#7db9f2", "#e0b552", "#5cbf98", "#c7a3e6", "#8fd0ee", "#e6a27c", "#a8a8a8"] },
    classic:  { name: "原来的配色", colors: ["#276650", "#d08a3b", "#3a6ea5", "#8e5ba8", "#c0392b", "#2a9d8f", "#8a6d3b", "#5f6b66"] },
  };
  const CMAPS = {   // 均匀取样的锚点，中间线性插值（锚点取自 matplotlib 的同名色图）
    viridis: ["#440154", "#482475", "#414487", "#355f8d", "#2a788e", "#21918c", "#22a884", "#44bf70", "#7ad151", "#bddf26", "#fde725"],
    cividis: ["#00224e", "#123570", "#3b496c", "#575d6d", "#707173", "#8a8779", "#a69d75", "#c4b56c", "#e4cf5b", "#fee838", "#fee838"],
    inferno: ["#000004", "#1b0c41", "#4a0c6b", "#781c6d", "#a52c60", "#cf4446", "#ed6925", "#fb9b06", "#f7d13d", "#fcffa4", "#fcffa4"],
    blues:   ["#3f7db8", "#5a90c4", "#76a3cf", "#92b6da", "#adc9e4", "#c5d8ec", "#d8e5f2", "#e6eff8", "#f1f6fb", "#f8fafd"],   // 期刊图版：和控制限同一种蓝，不压住上面的点
    rdbu:    ["#2166ac", "#4393c3", "#92c5de", "#d1e5f0", "#f7f7f7", "#fddbc7", "#f4a582", "#d6604d", "#b2182b"],
  };

  // ---------------------------------------------------------------- 五种样式（plate 是默认，跟着页面深浅色走）
  const PLATE = { font: SANS, tick: 11.5, label: 11.5, axisW: 1, gridW: 0.8, gridDash: "none", figRadius: "0px", figShadow: "none",
    exportWidthCm: 18.2, soft: false, cmap: "blues" };
  const PRESETS = {
    plate: Object.assign({
      name: "期刊图版（默认）", desc: "白底黑线、不画外框；蓝色虚线是控制限，朱红只标报警，橙色标故障段，浅蓝带是离中心线 1–2σ、2–3σ 的范围；深色模式下屏幕上换成深底，导出仍是白底",
      text: "#555555", textStrong: "#111111", axis: "#111111", grid: "#e2e2e2", plotBg: "#ffffff", figBg: "#ffffff", figBorder: "#ffffff",
      limit: "#0a5aa8", center: "#767676", tau: "#b35c00", alarm: "#c02a12", fault: "#fbefe1", zone1: "#edf4fb", zone2: "#d8e6f4", zoneout: "#fdf2ee", palette: "plate",
      dark: { text: "#b0b0b0", textStrong: "#f2f2f2", axis: "#cfcfcf", grid: "#2f2f2f", plotBg: "#131313", figBg: "#131313", figBorder: "#131313",
        limit: "#7db9f2", center: "#9a9a9a", tau: "#f0a35e", alarm: "#ff7d63", fault: "#33271a", zone1: "#18222d", zone2: "#1e3145", zoneout: "#2a1b18", palette: "platedark" },
    }, PLATE),
    paper: {
      name: "论文简洁", desc: "白底、细坐标轴、浅网格、色盲友好配色；适合大多数论文和报告",
      font: SANS, tick: 11, label: 11, text: "#3a3f44", textStrong: "#1f2428", axis: "#5a6066", axisW: 0.8,
      grid: "#e8ebee", gridW: 0.8, gridDash: "none", plotBg: "#ffffff", figBg: "#ffffff", figBorder: "#e4e8e5",
      figRadius: "8px", figShadow: "none", limit: "#c0392b", center: "#2b6f4f", tau: "#d98c2b", palette: "okabe",
      cmap: "viridis", exportWidthCm: 16, soft: false,
    },
    cv: {
      name: "CV 论文风", desc: "浅灰蓝底、白色网格、圆角面板、柔和阴影与渐变；像计算机视觉论文里的图",
      font: SANS, tick: 11.5, label: 11.5, text: "#4a5160", textStrong: "#262b36", axis: "rgba(0,0,0,0)", axisW: 0,
      grid: "#ffffff", gridW: 1.3, gridDash: "none", plotBg: "#eef1f7", grad1: "#f4f6fb", grad2: "#e4e8f1",
      figBg: "linear-gradient(180deg,#ffffff 0%,#f7f9fc 100%)", figBorder: "#e6e9f0", figRadius: "14px",
      figShadow: "0 6px 22px rgba(30,40,70,.08), 0 1px 3px rgba(30,40,70,.06)",
      limit: "#e05a5a", center: "#3b8f6e", tau: "#f2a541", palette: "deep", cmap: "viridis", exportWidthCm: 16,
      soft: true, frameRadius: 9,
    },
    journal: {
      name: "期刊（IEEE / Elsevier）", desc: "衬线字体、黑色坐标轴；按双栏宽 18.2 cm 导出时字号约 8 pt，符合 IEEE / Elsevier 要求",
      font: SERIF, tick: 12.5, label: 12.5, text: "#000000", textStrong: "#000000", axis: "#000000", axisW: 0.9,
      grid: "#e2e2e2", gridW: 0.7, gridDash: "3 3", plotBg: "#ffffff", figBg: "#ffffff", figBorder: "#d6d6d6",
      figRadius: "2px", figShadow: "none", limit: "#b2182b", center: "#222222", tau: "#e69f00", palette: "okabe",
      cmap: "cividis", exportWidthCm: 18.2, soft: false,
    },
    dark: {
      name: "深色演示", desc: "深色背景、明亮配色；适合投影和深色幻灯片（导出宽度默认 25.4 cm，即 16:9 幻灯片宽）",
      font: SANS, tick: 11.5, label: 11.5, text: "#c9d1d9", textStrong: "#f0f3f6", axis: "#4a5563", axisW: 0.8,
      grid: "#29313b", gridW: 0.8, gridDash: "none", plotBg: "#161b22", figBg: "#0d1117", figBorder: "#30363d",
      figRadius: "12px", figShadow: "0 4px 18px rgba(0,0,0,.35)", limit: "#ff6b6b", center: "#7ee2a8", tau: "#f0b429",
      palette: "neon", cmap: "inferno", exportWidthCm: 25.4, soft: false,
    },
  };
  const WIDTHS = [[8.9, "期刊单栏 8.9 cm"], [16, "报告 16 cm"], [18.2, "IEEE 双栏 18.2 cm"], [19, "Elsevier 双栏 19 cm"], [25.4, "幻灯片 25.4 cm"]];

  const lsGet_ = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
  const prefs = Object.assign({ preset: "plate", palette: "auto", panels: true, widthCm: null }, lsGet_());
  if (!PRESETS[prefs.preset]) prefs.preset = "plate";
  if (prefs.palette !== "auto" && !PALETTES[prefs.palette]) prefs.palette = "auto";

  function theme() {
    let p = PRESETS[prefs.preset];
    const root = typeof document !== "undefined" ? document.documentElement : null;
    if (p.dark && root && root.dataset && root.dataset.theme === "dark") p = Object.assign({}, p, p.dark);
    const palId = prefs.palette === "auto" ? p.palette : prefs.palette;
    return Object.assign({ id: prefs.preset, paletteId: palId }, p, {
      palette: PALETTES[palId].colors.slice(), alarm: p.alarm || p.limit, fault: p.fault || p.tau,
      exportWidthCm: prefs.widthCm || p.exportWidthCm,
    });
  }
  const palette = () => theme().palette;
  const colorAt = (i) => { const p = palette(); return p[((i % p.length) + p.length) % p.length]; };

  // ---------------------------------------------------------------- 颜色小工具
  function parseColor(c) {
    if (!c) return null;
    c = String(c).trim().toLowerCase();
    let m = /^#([0-9a-f]{3})$/.exec(c);
    if (m) return m[1].split("").map(h => parseInt(h + h, 16));
    m = /^#([0-9a-f]{6})$/.exec(c);
    if (m) return [0, 2, 4].map(k => parseInt(m[1].slice(k, k + 2), 16));
    m = /^rgba?\(([^)]+)\)$/.exec(c);
    if (m) { const v = m[1].split(/[,\s/]+/).filter(Boolean).map(Number); if (v.length >= 3 && (v.length < 4 || v[3] > 0)) return v.slice(0, 3); }
    if (c === "white") return [255, 255, 255];
    if (c === "black") return [0, 0, 0];
    return null;
  }
  const hex2 = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0");
  const toHex = (rgb) => "#" + rgb.map(hex2).join("");
  const lum = (rgb) => (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
  const isWhite = (c) => { const v = parseColor(c); return !!v && v.every(x => x >= 250); };
  const isNeutral = (rgb) => Math.max(...rgb) - Math.min(...rgb) < 40;
  function rampAt(stops, t) {
    t = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0));
    const f = t * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(f)), u = f - i;
    const a = parseColor(stops[i]), b = parseColor(stops[i + 1]);
    return toHex(a.map((v, k) => v + (b[k] - v) * u));
  }
  const cmap = (t, name) => rampAt(CMAPS[name] || CMAPS[theme().cmap] || CMAPS.viridis, t);
  const diverging = (v) => rampAt(CMAPS.rdbu, (1 + Math.max(-1, Math.min(1, +v || 0))) / 2);

  // ---------------------------------------------------------------- 主题写进 CSS 变量
  function applyVars() {
    const th = theme(), root = document.documentElement;
    Object.keys(PRESETS).forEach(id => root.classList.toggle("fs-" + id, id === th.id));
    const vars = {
      "--fs-font": th.font, "--fs-tick": th.tick + "px", "--fs-label": th.label + "px", "--fs-text": th.text,
      "--fs-text-strong": th.textStrong, "--fs-axis": th.axis, "--fs-axisw": th.axisW, "--fs-grid": th.grid,
      "--fs-gridw": th.gridW, "--fs-griddash": th.gridDash, "--fs-plotbg": th.plotBg, "--fs-figbg": th.figBg,
      "--fs-figborder": th.figBorder, "--fs-figradius": th.figRadius, "--fs-figshadow": th.figShadow,
      "--fs-limit": th.limit, "--fs-center": th.center, "--fs-tau": th.tau, "--fs-alarm": th.alarm, "--fs-fault": th.fault,
      "--fs-zone1": th.zone1 || "transparent", "--fs-zone2": th.zone2 || "transparent", "--fs-zoneout": th.zoneout || "transparent",
      "--fs-grad1": th.grad1 || th.plotBg, "--fs-grad2": th.grad2 || th.plotBg,
    };
    th.palette.forEach((c, i) => { vars[`--fs-c${i + 1}`] = c; });
    Object.entries(vars).forEach(([k, v]) => root.style.setProperty(k, String(v)));
  }

  // ---------------------------------------------------------------- 认领 SVG：识别角色、换成主题变量
  let uid = 0;
  const isChartSvg = (s) => s && s.namespaceURI === NS && s.localName === "svg" && !s.classList.contains("icon") &&
    !s.hasAttribute("data-nofs") && !s.hasAttribute("data-fs-export") && !(s.closest && s.closest("[data-nofs]")) &&
    (s.getAttribute("role") === "img" || !!(s.parentElement && s.parentElement.classList && s.parentElement.classList.contains("figure")));
  function vbox(svg) {
    const v = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
    return v.length === 4 && v.every(Number.isFinite) ? v : [0, 0, 760, 300];
  }
  function palIndex(c) {
    if (!c) return -1;
    const v = parseColor(c); if (!v) return -1;
    const h = toHex(v);
    return palette().findIndex(p => toHex(parseColor(p)) === h);
  }
  function retag(node, vb) {
    const tag = node.localName;
    if (tag === "title" || tag === "desc" || tag === "style" || tag === "defs") return;
    if (node.closest && node.closest("defs, marker, linearGradient, radialGradient, filter, pattern, clipPath, mask")) {
      // 箭头、渐变里的颜色也跟着调色板走
      ["fill", "stroke", "stop-color"].forEach(a => { const i = palIndex(node.getAttribute(a)); if (i >= 0) node.setAttribute(a, `var(--fs-c${i + 1})`); });
      return;
    }
    const fill = node.getAttribute("fill"), stroke = node.getAttribute("stroke");
    // 1. 调色板颜色 → var(--fs-cN)：换配色时立刻生效
    let pal = false;
    ["fill", "stroke"].forEach(a => { const i = palIndex(node.getAttribute(a)); if (i >= 0) { node.setAttribute(a, `var(--fs-c${i + 1})`); pal = pal || a === "stroke"; } });
    if (node.style) ["fill", "stroke"].forEach(a => { const i = palIndex(node.style[a]); if (i >= 0) node.style[a] = `var(--fs-c${i + 1})`; });
    const cl = node.classList;
    if (tag === "text") {
      const f = node.getAttribute("fill");
      if (f) {
        const v = parseColor(f);
        if (v && isNeutral(v) && lum(v) < 0.5) node.removeAttribute("fill");          // 普通深灰文字：交给主题
        else if (!node.style.fill) node.style.fill = node.getAttribute("fill");      // 有含义的颜色（控制限、图例）：保留，盖过默认的灰色
        // 控制限的标注（UCL、LCL、h）跟着控制限的颜色走；其余 var(--bad) 的字是报警
        if (f.includes("var(--bad)") && /^\s*(UCL|LCL|UWL|LWL|h\s*=|L\s*=)/.test(node.textContent || "")) node.style.fill = "var(--fs-limit)";
      }
      if (cl.contains("axis-title")) cl.add("fs-axtitle");
      return;
    }
    const sv = parseColor(stroke), fv = parseColor(fill);
    const dash = node.getAttribute("stroke-dasharray");
    if (tag === "rect") {
      const w = +node.getAttribute("width") || 0, h = +node.getAttribute("height") || 0;
      const frameStroke = stroke && (stroke.includes("--line") || (sv && lum(sv) > 0.72 && isNeutral(sv)));
      if (isWhite(fill) && frameStroke && w >= vb[2] * 0.2 && h >= 18) { cl.add("fs-frame"); return; }
      if (isWhite(fill) && !stroke && w >= vb[2] * 0.9 && h >= vb[3] * 0.85) { cl.add("fs-bg"); return; }
    }
    if ((tag === "line" || tag === "path" || tag === "polyline") && sv && !dash && lum(sv) > 0.88 && !isWhite(stroke) && isNeutral(sv)) { cl.add("fs-grid"); return; }
    if (stroke && stroke.includes("var(--bad)") && (tag === "line" || tag === "path")) cl.add(dash && dash !== "none" ? "fs-limit" : "fs-limit-solid");
    else if (stroke && stroke.includes("var(--green)") && (tag === "line" || tag === "path")) cl.add("fs-center");
    else if (stroke && stroke.includes("var(--orange)") && (tag === "line" || tag === "path")) cl.add("fs-tau");
    if (fill && fill.includes("var(--bad)") && (tag === "circle" || tag === "path")) cl.add("fs-alarm");
    // 白色的“空心”填充、白色描边光环：改成绘图区底色，深色样式下也对
    if (tag !== "rect" || (+node.getAttribute("width") || 0) < vb[2] * 0.5) {
      if (isWhite(fill) && !node.style.fill && node.getAttribute("fill-opacity") !== "0") node.style.fill = "var(--fs-plotbg)";
    }
    if (isWhite(stroke) && !node.style.stroke) node.style.stroke = "var(--fs-plotbg)";
    else if (!pal && sv && isNeutral(sv) && lum(sv) < 0.35 && !node.style.stroke) node.style.stroke = "var(--fs-text)";   // 深灰 / 黑色线条：深色样式下变浅
    if (tag === "path" && (fill === "none" || !fill) && /var\(--fs-c/.test(node.getAttribute("stroke") || "")) cl.add("fs-series");
  }
  function softDecor(svg, th) {
    let defs = svg.querySelector(":scope > defs.fs-defs");
    const frames = svg.querySelectorAll(".fs-frame");
    if (!th.soft || !frames.length) {
      if (defs) defs.remove();
      frames.forEach(f => {
        if (f.hasAttribute("data-fs-rx")) { const r = f.getAttribute("data-fs-rx"); r ? f.setAttribute("rx", r) : f.removeAttribute("rx"); f.removeAttribute("data-fs-rx"); }
        f.style.fill = ""; f.style.filter = "";
      });
      return;
    }
    const id = svg.__fsId;
    if (!defs) {
      defs = mk("defs", { class: "fs-defs" });
      const lg = mk("linearGradient", { id: `fsg${id}`, x1: 0, y1: 0, x2: 0, y2: 1 });
      lg.append(mk("stop", { offset: 0, "stop-color": "var(--fs-grad1)" }), mk("stop", { offset: 1, "stop-color": "var(--fs-grad2)" }));
      const fl = mk("filter", { id: `fss${id}`, x: "-5%", y: "-8%", width: "110%", height: "120%" });
      fl.append(mk("feDropShadow", { dx: 0, dy: 1.5, stdDeviation: 2.2, "flood-color": "#1e2846", "flood-opacity": 0.13 }));
      defs.append(lg, fl);
      svg.prepend(defs);
    }
    frames.forEach(f => {
      if (!f.hasAttribute("data-fs-rx")) f.setAttribute("data-fs-rx", f.getAttribute("rx") || "");
      const small = (+f.getAttribute("height") || 0) < 60;
      f.setAttribute("rx", small ? 5 : th.frameRadius || 8);
      f.style.fill = `url(#fsg${id})`; f.style.filter = `url(#fss${id})`;
    });
  }
  function decorate(svg) {
    if (!isChartSvg(svg)) return svg;
    if (!svg.hasAttribute("data-fs")) svg.setAttribute("data-fs", "");
    if (!svg.__fsId) svg.__fsId = ++uid;
    const vb = vbox(svg);
    svg.querySelectorAll("*").forEach(n => { if (!n.__fsDone) { n.__fsDone = true; retag(n, vb); } });
    softDecor(svg, theme());
    return svg;
  }

  // ---------------------------------------------------------------- 子图编号 (a)(b)(c)
  const letterText = (c) => (prefs.preset === "plate" ? c : `(${c})`);   // 期刊图版：粗体 a、b、c，不加括号
  function panelLabel(svg, letter) {
    const fig = svg.closest && svg.closest(".figure");
    if (letter) svg.setAttribute("data-fs-panel", letter); else svg.removeAttribute("data-fs-panel");
    if (!fig) return;
    const head = fig.querySelector(":scope > .ftitle");
    let b = head && head.querySelector(":scope > .fs-plabel");
    if (!letter) { if (b) b.remove(); return; }
    if (head && !b) { b = document.createElement("b"); b.className = "fs-plabel"; b.setAttribute("data-noi18n", "1"); head.prepend(b); }
    const s = letterText(letter);
    if (b && b.textContent !== s) b.textContent = s;
  }
  function labelPanels(parent) {
    if (!parent || !parent.querySelectorAll) return;
    // 排成图版的结果：整个结果里的图连着编号（a、b、c…），不在每个小组里重新从 a 开始
    const main = parent.closest && parent.closest(".lay-main");
    const figs = (main ? [...main.querySelectorAll(".figure")].filter(f => f.closest(".lay-main") === main) : [...parent.querySelectorAll(":scope > .figure")]).filter(f => f.querySelector(":scope > svg"));
    const on = prefs.panels && figs.length >= 2;
    figs.forEach((f, i) => panelLabel(f.querySelector(":scope > svg"), on ? String.fromCharCode(97 + (i % 26)) : null));
  }

  // ---------------------------------------------------------------- 画图助手（给各页用）
  function mk(tag, attrs) { const e = document.createElementNS(NS, tag); Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v)); return e; }
  function errorBar(svg, x, y1, y2, col, o = {}) {
    const cap = o.cap === undefined ? 3.5 : o.cap, w = o.width || 1;
    const g = mk("g", { class: "fs-err", stroke: col, "stroke-width": w, fill: "none", "stroke-opacity": o.opacity || 0.8 });
    g.append(mk("line", { x1: x, x2: x, y1, y2 }));
    if (cap > 0) { g.append(mk("line", { x1: x - cap, x2: x + cap, y1, y2: y1 })); g.append(mk("line", { x1: x - cap, x2: x + cap, y1: y2, y2 })); }
    svg.append(g); return g;
  }
  function band(svg, pts, col, o = {}) {
    if (!pts || pts.length < 2) return null;
    const up = pts.map(p => `${p[0].toFixed(1)},${p[2].toFixed(1)}`), dn = pts.slice().reverse().map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`);
    const path = mk("path", { class: "fs-band", d: "M" + up.join("L") + "L" + dn.join("L") + "Z", fill: col, "fill-opacity": o.opacity || 0.16, stroke: "none" });
    svg.insertBefore(path, o.before || null); return path;
  }
  function annotate(svg, x, y, text, o = {}) {
    const col = o.color || "var(--fs-alarm)", b = o.bounds || vbox(svg);
    const above = o.above !== undefined ? o.above : y - b[1] > 34;
    const ty = o.ty !== undefined && o.ty < y - 14 ? o.ty : above ? y - 16 : y + 22;
    const anchor = o.anchor || (x > b[0] + b[2] - 70 ? "end" : x < b[0] + 70 ? "start" : "middle");
    const g = mk("g", { class: "fs-annot" });
    g.append(mk("line", { x1: x, x2: x, y1: above ? y - 5 : y + 5, y2: above ? ty + 3 : ty - 10, stroke: col, "stroke-width": 0.8 }));
    g.append(mk("circle", { cx: x, cy: y, r: 5, fill: "none", stroke: col, "stroke-width": 1.1 }));
    const t = mk("text", { x, y: ty, "text-anchor": anchor, class: "lbl fs-annot-lbl" }); t.style.fill = col; t.textContent = text;
    g.append(t); svg.append(g); return g;
  }
  function legend(svg, items, o = {}) {
    const x = o.x || 0, y0 = o.y || 0, dy = o.dy || 16;
    const g = mk("g", { class: "fs-legend" });
    items.forEach((it, i) => {
      const y = y0 + i * dy;
      g.append(mk("line", { x1: x, x2: x + 18, y1: y, y2: y, stroke: it.color, "stroke-width": it.width || 2, "stroke-dasharray": it.dash || "none" }));
      if (it.marker) g.append(mk("circle", { cx: x + 9, cy: y, r: 2.8, fill: it.color }));
      const t = mk("text", { x: x + 24, y: y + 4 }); t.textContent = it.label; g.append(t);
    });
    svg.append(g); return g;
  }

  // ---------------------------------------------------------------- 导出：把计算样式写进去
  const PROPS = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-opacity", "stroke-linecap",
    "stroke-linejoin", "opacity", "filter", "stop-color", "stop-opacity", "visibility"];
  const TPROPS = ["font-family", "font-size", "font-weight", "font-style", "text-anchor", "letter-spacing"];
  const SKIP = { "fill-opacity": "1", "stroke-opacity": "1", opacity: "1", "stroke-dasharray": "none", filter: "none",
    visibility: "visible", "stroke-linecap": "butt", "stroke-linejoin": "miter", "stop-opacity": "1", "font-style": "normal",
    "letter-spacing": "normal" };
  const GRAPHIC = new Set(["g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "image", "use"]);
  const fixUrl = (v) => String(v).replace(/url\((["']?)[^)"']*?#([^)"']+)\1\)/g, "url(#$2)");
  let host = null;
  function withAttached(svg, fn) {
    if (svg.isConnected) return fn(svg);
    if (!host) {
      host = document.createElement("div"); host.className = "figure fs-host"; host.setAttribute("aria-hidden", "true");
      host.style.cssText = "position:fixed;left:-20000px;top:0;width:760px;pointer-events:none;";
    }
    if (!host.isConnected) document.body.append(host);
    const parent = svg.parentNode, next = svg.nextSibling;
    host.append(svg);
    try { decorate(svg); return fn(svg); }
    finally { if (parent) parent.insertBefore(svg, next); else svg.remove(); }
  }
  function toSvgElement(src) {
    if (typeof src !== "string") return src;
    // 文字形式的图可能来自项目文件：先按白名单清理，再放进页面
    if (typeof SafeHTML !== "undefined") src = SafeHTML.svgString(src);
    const doc = new DOMParser().parseFromString(src, "image/svg+xml");
    return document.importNode(doc.documentElement, true);
  }
  function serialize(svgIn, opts = {}) {
    if (typeof svgIn === "string" && svgIn.includes("data-fs-export")) return svgIn;
    const svg = toSvgElement(svgIn);
    // 画布编辑器（canvaskit.js）：导出前去掉点阵和选中高亮、换回整张图的 viewBox，导出后放回去
    const ck = typeof window !== "undefined" && window.CanvasKit && typeof window.CanvasKit.exportPrep === "function" ? window.CanvasKit.exportPrep(svg) : null;
    // 深色模式（ux.js）：导出时临时换回浅色，计算样式按浅色写进文件；同步完成，屏幕不闪
    const root = typeof document !== "undefined" ? document.documentElement : null;
    const dark = !!(root && root.dataset && root.dataset.theme === "dark");
    if (dark) { root.dataset.theme = "light"; applyVars(); }
    try { return serializeAttached(svg, opts); } finally { if (ck) ck(); if (dark) { root.dataset.theme = "dark"; applyVars(); } }
  }
  function serializeAttached(svg, opts) {
    return withAttached(svg, (s) => {
      decorate(s);
      const th = theme();
      const clone = s.cloneNode(true);
      const src = [s, ...s.querySelectorAll("*")], dst = [clone, ...clone.querySelectorAll("*")];
      const drop = [];
      src.forEach((o, i) => {
        const c = dst[i]; if (!c) return;
        const tag = o.localName;
        if (tag === "script" || tag === "foreignObject") { drop.push(c); return; }
        if (tag === "title" || tag === "desc" || tag === "style" || tag === "defs") return;
        let cs; try { cs = getComputedStyle(o); } catch (e) { return; }
        if (cs.display === "none" && i > 0 && GRAPHIC.has(tag) && !(o.closest && o.closest("defs, marker, clipPath, mask, pattern, symbol"))) { drop.push(c); return; }
        const parts = [];
        const isText = tag === "text" || tag === "tspan" || tag === "textPath";
        (isText ? PROPS.concat(TPROPS) : PROPS).forEach(p => {
          if ((p === "stop-color" || p === "stop-opacity") && tag !== "stop") return;
          let v = cs.getPropertyValue(p); if (!v) return; v = v.trim();
          if (SKIP[p] === v) return;
          if ((p === "stroke-width") && (cs.getPropertyValue("stroke") || "none") === "none") return;
          parts.push(`${p}:${fixUrl(v)}`);
        });
        if (parts.length) c.setAttribute("style", parts.join(";"));
        else c.removeAttribute("style");
        ["fill", "stroke", "stop-color"].forEach(a => {   // 属性里的 var() 换成实际颜色，Inkscape / Illustrator 也认
          const v = c.getAttribute(a); if (v && v.includes("var(")) c.setAttribute(a, fixUrl(cs.getPropertyValue(a).trim()) || "none");
        });
        if (c.classList) { c.removeAttribute("data-fs-rx"); }
      });
      drop.forEach(n => n.remove());
      clone.querySelectorAll(".ccpt").forEach(n => n.remove());       // 只在页面上点击用的透明热区
      clone.setAttribute("xmlns", NS);
      clone.removeAttribute("data-fs");
      clone.setAttribute("data-fs-export", th.id);
      let [x0, y0, w, h] = vbox(s);
      const letter = opts.panelLabel === false ? null : (opts.panelLabel || s.getAttribute("data-fs-panel"));
      if (letter) { y0 -= 20; h += 20; }
      clone.setAttribute("viewBox", `${x0} ${y0} ${w} ${h}`);
      if (opts.widthCm) { clone.setAttribute("width", `${opts.widthCm}cm`); clone.setAttribute("height", `${(opts.widthCm * h / w).toFixed(3)}cm`); }
      else { clone.removeAttribute("width"); clone.removeAttribute("height"); }
      clone.removeAttribute("style");
      const bg = opts.background === undefined ? solidBg(th) : opts.background;
      if (bg) clone.insertBefore(mk("rect", { x: x0, y: y0, width: w, height: h, fill: bg, class: "fs-export-bg" }), clone.firstChild);
      if (letter) {
        const t = mk("text", { x: x0 + 4, y: y0 + 15 });
        t.setAttribute("style", `font-family:${th.font.replace(/"/g, "'")};font-size:${th.label + 2}px;font-weight:700;fill:${th.textStrong}`);
        t.textContent = letterText(letter); clone.append(t);
      }
      return new XMLSerializer().serializeToString(clone);
    });
  }
  const solidBg = (th) => (/gradient/.test(th.figBg) ? "#ffffff" : th.figBg);

  // ---------------------------------------------------------------- SVG → 画布 → PNG / JPEG / PDF
  function svgDims(str) {
    const m = /viewBox="\s*([-\d.eE]+)[\s,]+([-\d.eE]+)[\s,]+([\d.eE]+)[\s,]+([\d.eE]+)/.exec(str);
    return m ? [+m[3], +m[4]] : [760, 300];
  }
  async function toCanvas(str, pxW, bg) {
    const [w, h] = svgDims(str);
    let W = Math.max(50, Math.round(pxW)), H = Math.round(W * h / w);
    const MAXPX = 16.7e6;                                  // Safari / WebKit 画布的上限
    if (W * H > MAXPX) { const k = Math.sqrt(MAXPX / (W * H)); W = Math.floor(W * k); H = Math.floor(H * k); }
    const doc = new DOMParser().parseFromString(str, "image/svg+xml"), root = doc.documentElement;
    root.setAttribute("width", W); root.setAttribute("height", H);
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(root)], { type: "image/svg+xml" }));
    try {
      const img = new Image(); img.src = url;
      if (img.decode) await img.decode(); else await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error("图片生成失败")); });
      const c = document.createElement("canvas"); c.width = W; c.height = H;
      const g = c.getContext("2d"); g.fillStyle = bg || "#ffffff"; g.fillRect(0, 0, W, H); g.drawImage(img, 0, 0, W, H);
      return c;
    } finally { URL.revokeObjectURL(url); }
  }
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  function crc32(b) { let c = 0xffffffff; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }
  function pngDpi(bytes, dpi) {   // 写入 pHYs 块，Word、LaTeX 会按实际尺寸放图
    const ppm = Math.round(dpi / 0.0254), chunk = new Uint8Array(21), dv = new DataView(chunk.buffer);
    dv.setUint32(0, 9); chunk.set([0x70, 0x48, 0x59, 0x73], 4); dv.setUint32(8, ppm); dv.setUint32(12, ppm); chunk[16] = 1;
    dv.setUint32(17, crc32(chunk.subarray(4, 17)));
    const out = new Uint8Array(bytes.length + 21);
    out.set(bytes.subarray(0, 33)); out.set(chunk, 33); out.set(bytes.subarray(33), 54);
    return out;
  }
  const canvasBytes = (c, type, q) => new Promise((res, rej) => c.toBlob(b => (b ? b.arrayBuffer().then(a => res(new Uint8Array(a)), rej) : rej(new Error("图片生成失败"))), type, q));
  async function deflate(bytes) {
    const s = new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate"));
    return new Uint8Array(await new Response(s).arrayBuffer());
  }
  const pdfText = (s) => {   // PDF 文本串：UTF-16BE 十六进制，中文标题也能显示
    let h = "FEFF";
    for (const ch of String(s)) { const cp = ch.codePointAt(0);
      if (cp > 0xffff) { const v = cp - 0x10000; h += (0xd800 + (v >> 10)).toString(16).padStart(4, "0") + (0xdc00 + (v & 0x3ff)).toString(16).padStart(4, "0"); }
      else h += cp.toString(16).padStart(4, "0"); }
    return `<${h.toUpperCase()}>`;
  };
  // 单页 PDF：页面大小 = 图的实际尺寸，里面放一张高分辨率位图（无损 Flate；浏览器不支持压缩流时用 JPEG）
  async function pdfFromCanvas(canvas, wPt, hPt, title) {
    const W = canvas.width, H = canvas.height, enc = new TextEncoder();
    let data, filter;
    if (typeof CompressionStream === "function") {
      const px = canvas.getContext("2d").getImageData(0, 0, W, H).data, rgb = new Uint8Array(W * H * 3);
      for (let i = 0, j = 0; i < px.length; i += 4, j += 3) { rgb[j] = px[i]; rgb[j + 1] = px[i + 1]; rgb[j + 2] = px[i + 2]; }
      data = await deflate(rgb); filter = "/FlateDecode";
    } else { data = await canvasBytes(canvas, "image/jpeg", 0.95); filter = "/DCTDecode"; }
    const content = enc.encode(`q\n${wPt.toFixed(2)} 0 0 ${hPt.toFixed(2)} 0 0 cm\n/Im0 Do\nQ\n`);
    const objs = [
      enc.encode("<< /Type /Catalog /Pages 2 0 R >>"),
      enc.encode("<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
      enc.encode(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${wPt.toFixed(2)} ${hPt.toFixed(2)}] /Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>`),
      [enc.encode(`<< /Length ${content.length} >>\nstream\n`), content, enc.encode("\nendstream")],
      [enc.encode(`<< /Type /XObject /Subtype /Image /Width ${W} /Height ${H} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter ${filter} /Length ${data.length} >>\nstream\n`), data, enc.encode("\nendstream")],
      enc.encode(`<< /Title ${pdfText(title || "figure")} /Producer ${pdfText("SPC 科研控制台")} >>`),
    ];
    const parts = [enc.encode("%PDF-1.4\n%\xE2\xE3\xCF\xD3\n")], offs = [];
    let len = parts[0].length;
    const push = (b) => { parts.push(b); len += b.length; };
    objs.forEach((o, i) => {
      offs.push(len);
      push(enc.encode(`${i + 1} 0 obj\n`));
      (Array.isArray(o) ? o : [o]).forEach(push);
      push(enc.encode("\nendobj\n"));
    });
    const xref = len;
    let x = `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`;
    offs.forEach(o => { x += String(o).padStart(10, "0") + " 00000 n \n"; });
    x += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
    push(enc.encode(x));
    return new Blob(parts, { type: "application/pdf" });
  }
  const FORMATS = new Set(["svg", "png", "jpeg", "jpg", "pdf"]);
  async function exportBlob(svgIn, fmt = "png", opts = {}) {
    fmt = String(fmt || "png").toLowerCase();
    if (!FORMATS.has(fmt)) throw new Error(T("不支持的格式：") + fmt);
    const th = theme(), dpi = Math.max(72, Math.min(1200, +opts.dpi || 300));
    const widthCm = Math.max(3, Math.min(60, +opts.widthCm || th.exportWidthCm || 16));
    const str = serialize(svgIn, { panelLabel: opts.panelLabel, background: opts.background, widthCm: fmt === "svg" ? widthCm : null });
    if (fmt === "svg") return new Blob([str], { type: "image/svg+xml" });
    const bg = opts.background === undefined ? solidBg(th) : (opts.background || "#ffffff");
    const c = await toCanvas(str, widthCm / 2.54 * dpi, bg);
    const realDpi = c.width / (widthCm / 2.54);
    if (fmt === "png") return new Blob([pngDpi(await canvasBytes(c, "image/png"), realDpi)], { type: "image/png" });
    if (fmt === "jpeg" || fmt === "jpg") return new Blob([await canvasBytes(c, "image/jpeg", 0.95)], { type: "image/jpeg" });
    const wPt = widthCm / 2.54 * 72;
    return pdfFromCanvas(c, wPt, wPt * c.height / c.width, opts.title);
  }
  // 有公共的 saveFile（common.js）就交给它：桌面版弹“存储为”、浏览器版交给浏览器下载，并如实告诉用户保存结果
  function saveBlob(blob, name, opts) {
    if (typeof saveFile === "function") return saveFile(blob, name, opts || {});
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = url; a.download = name;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 8000);
  }
  async function download(svg, name, fmt, opts = {}) {
    const th = theme(), dpi = +opts.dpi || 300, widthCm = +opts.widthCm || th.exportWidthCm;
    const btn = opts.btn, old = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "…"; }
    try {
      const blob = await exportBlob(svg, fmt, { ...opts, dpi, widthCm, title: name });
      const ext = fmt === "jpeg" ? "jpg" : fmt;
      return await saveBlob(blob, fmt === "svg" ? `${name}.svg` : fmt === "pdf" ? `${name}.pdf` : `${name}_${dpi}dpi.${ext}`,
        opts.notice === false ? { notice: false } : {});
    } catch (e) { if (opts.notice === false) throw e; alert(T("导出失败：") + (e && e.message ? e.message : e)); }
    finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
  }

  // ---------------------------------------------------------------- 弹出菜单（导出 / 样式）
  let pop = null, popFor = null;
  function closePop() { if (pop) { pop.remove(); pop = null; } if (popFor) popFor.setAttribute("aria-expanded", "false"); popFor = null; }
  function openPop(anchor, build) {
    if (popFor === anchor) { closePop(); return; }
    closePop();
    pop = document.createElement("div"); pop.className = "fs-pop"; pop.setAttribute("role", "menu");
    build(pop);
    document.body.append(pop);
    popFor = anchor; anchor.setAttribute("aria-expanded", "true");
    placePop();
  }
  // 按触发按钮现在的位置摆放菜单（打开时，以及页面滚动后跟着按钮走）
  function placePop() {
    if (!pop || !popFor) return;
    const anchor = popFor;
    pop.style.maxHeight = "";
    const r = anchor.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight;
    // 下面放得下就往下开；放不下而上面空间更大就往上开；两边都放不下时限制高度、菜单内部滚动
    const spaceBelow = window.innerHeight - r.bottom - 12, spaceAbove = r.top - 12;
    const below = ph <= spaceBelow || spaceBelow >= spaceAbove;
    const room = Math.max(120, below ? spaceBelow : spaceAbove);
    if (ph > room) pop.style.maxHeight = `${Math.floor(room)}px`;
    const h2 = Math.min(ph, room);
    // 竖直方向：贴着按钮下沿（或上沿）4px；横向：右沿和按钮右沿对齐。两个方向都夹在窗口里（离边至少 8px）
    const top0 = below ? r.bottom + 4 : r.top - h2 - 4;
    pop.style.top = `${Math.round(Math.max(8, Math.min(window.innerHeight - h2 - 8, top0)))}px`;
    pop.style.left = `${Math.round(Math.max(8, Math.min(window.innerWidth - pw - 8, r.right - pw)))}px`;
  }
  document.addEventListener("pointerdown", (e) => { if (pop && !pop.contains(e.target) && e.target !== popFor && !(popFor && popFor.contains(e.target))) closePop(); }, true);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && pop) { closePop(); } });
  window.addEventListener("resize", closePop);
  // 页面滚动时菜单跟着按钮走，按钮滚出窗口才关。以前任何滚动（包括点菜单项前浏览器自己把它滚进视野、
  // 页面还在平滑滚动）都会把菜单关掉，第一次常点不到菜单项（g4 F0914、g3 可解释报警导出）
  document.addEventListener("scroll", (e) => {
    if (!pop || (e.target && e.target.nodeType === 1 && pop.contains(e.target))) return;
    const r = popFor && popFor.getBoundingClientRect ? popFor.getBoundingClientRect() : null;
    if (!r || popFor.isConnected === false || r.bottom < 0 || r.top > window.innerHeight || (r.width === 0 && r.height === 0)) closePop();
    else placePop();
  }, true);
  function h(tag, attrs = {}, text) {
    const e = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
    if (text !== undefined) e.textContent = text; return e;
  }
  const ptAt = (th, widthCm, vbW = 760) => (th.tick * widthCm / vbW / 2.54 * 72);
  function widthSelect(onChange) {
    const th = theme(), sel = h("select", { class: "fs-sel", "aria-label": T("导出宽度") });
    const cur = th.exportWidthCm;
    const list = WIDTHS.slice(); if (!list.some(w => w[0] === cur)) list.push([cur, `${cur} cm`]);
    list.forEach(([v, lab]) => { const o = h("option", { value: v }, T(lab)); if (v === cur) o.selected = true; sel.append(o); });
    sel.onchange = () => { set({ widthCm: +sel.value }); onChange && onChange(); };
    return sel;
  }
  function exportMenu(svg, name) {
    decorate(svg);    // 先认领，进页面时就是当前样式，不闪一下
    const b = h("button", { class: "btn-small fs-expbtn", type: "button", "aria-haspopup": "menu", "aria-expanded": "false",
      title: T("导出这张图：SVG 矢量图、300 / 600 dpi 的 PNG 或 PDF；样式和屏幕上一致") }, T("导出") + " ▾");
    b.onclick = (ev) => { ev.stopPropagation(); openPop(b, (p) => buildExport(p, svg, name, b)); };
    return b;
  }
  function buildExport(p, svg, name, anchor) {
    p.append(h("div", { class: "fs-pop-h" }, T("导出这张图")));
    const items = [["svg", 0, "SVG 矢量图（可再编辑）"], ["png", 300, "PNG · 300 dpi"], ["png", 600, "PNG · 600 dpi"],
      ["pdf", 300, "PDF · 300 dpi"], ["pdf", 600, "PDF · 600 dpi"]];
    items.forEach(([fmt, dpi, lab]) => {
      const it = h("button", { type: "button", role: "menuitem", class: "fs-item" }, T(lab));
      it.onclick = () => { closePop(); download(svg, name, fmt, { dpi: dpi || 300, btn: anchor }); };
      p.append(it);
    });
    const row = h("div", { class: "fs-pop-row" });
    const hint = h("div", { class: "fs-pop-note" });
    const upd = () => { const t2 = theme(); hint.textContent = T("刻度字号约") + ` ${ptAt(t2, t2.exportWidthCm, vbox(svg)[2]).toFixed(1)} pt · ` + T("样式：") + T(t2.name); };
    row.append(h("span", {}, T("宽度")), widthSelect(upd));
    p.append(row, hint); upd();
    const more = h("button", { type: "button", class: "fs-item fs-item-sub" }, T("换图表样式…"));
    more.onclick = () => { const a = document.getElementById("fsStyleBtn"); closePop(); if (a) a.click(); };
    p.append(more);
  }
  function styleButton() {
    const b = h("button", { id: "fsStyleBtn", class: "btn-small", type: "button", "aria-haspopup": "menu", "aria-expanded": "false",
      title: T("图表样式：论文简洁、CV 论文风、期刊、深色演示；配色和子图编号") });
    b.innerHTML = `<span class="ico"><svg class="icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-7"/></svg></span>`;
    b.append(document.createTextNode(T("图表样式")));
    b.onclick = (ev) => { ev.stopPropagation(); openPop(b, buildStyle); };
    return b;
  }
  function swatches(colors) {
    const s = h("span", { class: "fs-sw" });
    colors.slice(0, 6).forEach(c => { const i = h("i"); i.style.background = c; s.append(i); });
    return s;
  }
  function buildStyle(p) {
    const th = theme();
    p.classList.add("fs-pop-wide");
    p.append(h("div", { class: "fs-pop-h" }, T("图表样式（所有图立即生效）")));
    Object.entries(PRESETS).forEach(([id, ps]) => {
      const it = h("button", { type: "button", role: "menuitemradio", "aria-checked": String(id === th.id), class: "fs-item fs-preset" + (id === th.id ? " on" : "") });
      const thumb = h("span", { class: `fs-thumb fs-thumb-${id}` });
      const txt = h("span", { class: "fs-ptxt" });
      txt.append(h("b", {}, T(ps.name)), h("small", {}, T(ps.desc)));
      it.append(thumb, txt, swatches(PALETTES[ps.palette].colors));
      it.onclick = () => { set({ preset: id, widthCm: null }); p.innerHTML = ""; buildStyle(p); };
      p.append(it);
    });
    const row = h("div", { class: "fs-pop-row" });
    const sel = h("select", { class: "fs-sel", "aria-label": T("配色") });
    sel.append(h("option", { value: "auto" }, T("随样式") + `（${T(PALETTES[PRESETS[th.id].palette].name)}）`));
    Object.entries(PALETTES).forEach(([id, pal]) => { const o = h("option", { value: id }, T(pal.name)); if (prefs.palette === id) o.selected = true; sel.append(o); });
    sel.onchange = () => { set({ palette: sel.value }); p.innerHTML = ""; buildStyle(p); };
    row.append(h("span", {}, T("配色")), sel, swatches(th.palette));
    const row2 = h("label", { class: "fs-pop-row fs-check" });
    const cb = h("input", { type: "checkbox" }); cb.checked = !!prefs.panels;
    cb.onchange = () => set({ panels: cb.checked });
    row2.append(cb, h("span", {}, T("同一结果里有多张图时自动编号 (a)(b)(c)")));
    const row3 = h("div", { class: "fs-pop-row" });
    const ramp = h("span", { class: "fs-ramp" });
    ramp.style.background = `linear-gradient(90deg, ${CMAPS[th.cmap].join(",")})`;
    row3.append(h("span", {}, T("热图色带")), ramp, h("small", {}, th.cmap));
    p.append(row, row3, row2, h("div", { class: "fs-pop-note" }, T("导出的 SVG / PNG / PDF 和屏幕上看到的一致。设置记在本机。")));
  }

  // ---------------------------------------------------------------- 切换样式
  function set(o = {}) {
    if (o.preset && PRESETS[o.preset]) prefs.preset = o.preset;
    if (o.palette && (o.palette === "auto" || PALETTES[o.palette])) prefs.palette = o.palette;
    if (o.panels !== undefined) prefs.panels = !!o.panels;
    if (o.widthCm !== undefined) prefs.widthCm = o.widthCm ? +o.widthCm : null;
    try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { /* 存不下就算了 */ }
    refresh();
  }
  function refresh() {
    applyVars();
    const th = theme();
    document.querySelectorAll("svg[data-fs]").forEach(s => softDecor(s, th));
    document.querySelectorAll(".figure").forEach(f => { if (f.parentElement) labelPanels(f.parentElement); });
    document.dispatchEvent(new CustomEvent("figstylechange", { detail: { preset: th.id, palette: th.paletteId } }));
  }

  // ---------------------------------------------------------------- 自动认领新加入页面的图
  const pending = new Set(), parents = new Set(), legends = new Set();
  let scheduled = false;
  function schedule() { if (scheduled) return; scheduled = true; (window.requestAnimationFrame || setTimeout)(flush); }
  function flush() {
    scheduled = false;
    pending.forEach(s => { if (s.isConnected) decorate(s); }); pending.clear();
    parents.forEach(p => labelPanels(p)); parents.clear();
    legends.forEach(sp => {   // HTML 图例里的色块跟着调色板走
      const c = sp.style.getPropertyValue("--c"), i = palIndex(c);
      if (i >= 0) sp.style.setProperty("--c", `var(--fs-c${i + 1})`);
      else if (/var\(--bad\)/.test(c) && /控制限|limit|UCL|LCL/i.test(sp.textContent || "")) sp.style.setProperty("--c", "var(--fs-limit)");
    }); legends.clear();
  }
  function scan(node) {
    if (!node || node.nodeType !== 1) return;
    if (node.localName === "svg") { if (isChartSvg(node)) pending.add(node); }
    else if (node.namespaceURI === NS) { const s = node.ownerSVGElement || (node.closest && node.closest("svg")); if (s && isChartSvg(s)) pending.add(s); return; }
    if (!node.querySelectorAll) return;
    node.querySelectorAll("svg").forEach(s => { if (isChartSvg(s)) pending.add(s); });
    if (node.classList && node.classList.contains("figure") && node.parentElement) parents.add(node.parentElement);
    node.querySelectorAll(".figure").forEach(f => { if (f.parentElement) parents.add(f.parentElement); });
    if (node.matches && node.matches(".legend span")) legends.add(node);
    node.querySelectorAll(".legend span").forEach(sp => legends.add(sp));
  }
  function observe() {
    const mo = new MutationObserver((recs) => {
      let any = false;
      recs.forEach(r => {
        if (r.target && r.target.namespaceURI === NS) {
          const s = r.target.localName === "svg" ? r.target : r.target.ownerSVGElement;
          if (s && isChartSvg(s)) { pending.add(s); any = true; }
        }
        r.addedNodes.forEach(n => { if (n.nodeType === 1) { scan(n); any = true; } });
        if (r.removedNodes.length && r.target && r.target.querySelector && r.target.querySelector(":scope > .figure")) { parents.add(r.target); any = true; }
      });
      if (any) schedule();
    });
    mo.observe(document.body, { childList: true, subtree: true });
    scan(document.body); schedule();
  }
  function init() {
    applyVars();
    const ta = document.querySelector(".topactions");
    if (ta && !document.getElementById("fsStyleBtn")) {
      const lang = document.getElementById("langBtn");
      ta.insertBefore(styleButton(), lang || null);
    }
    observe();
    document.addEventListener("langchange", () => {
      const b = document.getElementById("fsStyleBtn");
      if (b) { const nb = styleButton(); b.replaceWith(nb); }
      closePop();
    });
  }

  const FigStyle = {
    PRESETS, PALETTES, CMAPS, theme, palette, color: colorAt, cmap, diverging, decorate, panelLabel, labelPanels,
    errorBar, band, annotate, legend, serialize, exportBlob, download, exportMenu, set, refresh, prefs: () => ({ ...prefs }),
    isFormat: (f) => typeof f === "string" && FORMATS.has(f.toLowerCase()),
    _internals: { parseColor, rampAt, pdfFromCanvas, pngDpi, crc32, pdfText, retag, vbox },
  };
  window.FigStyle = FigStyle;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
