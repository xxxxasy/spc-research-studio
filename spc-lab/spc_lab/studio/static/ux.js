"use strict";
// 界面体验（第五轮）：⌘K 命令面板、侧栏精简、控制图卡片式选择、改参数自动重算 / 结果过期提示、
// 图表悬停十字线、左侧设置可收起和拖宽、深色模式、空状态和耗时提示、快捷键清单。
// 只动界面层；计算和各页原有逻辑不变。放在各页脚本之后、页面初始化脚本之前加载。

const UX = { theme: "auto" };
const uxT = (s) => (typeof tr === "function" ? tr(s) : s);
const uxMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
const uxMod = uxMac ? "⌘" : "Ctrl+";
const uxIsTyping = (t) => !!t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ""));

if (typeof ICONS !== "undefined") Object.assign(ICONS, {
  moon: '<path d="M20 14.5A8 8 0 119.5 4a6.5 6.5 0 0010.5 10.5z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  keyboard: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M6 10h1M9.5 10h1M13 10h1M16.5 10h1M6 14h1M8.5 14h7M16.5 14h1"/>',
  history: '<path d="M4 12a8 8 0 102.3-5.6L4 8.7"/><path d="M4 4v4.7h4.7"/><path d="M12 8v4l3 2"/>',
  sidebar: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
});
if (typeof I18N_DICT !== "undefined") {
  const add = {
    "搜索页面、方法、数据集或操作…": "Search pages, methods, datasets or actions…", "搜索": "Search", "没有找到匹配的项目": "No matches",
    "页面": "Page", "控制图": "Control chart", "检验": "Test", "数据集": "Dataset", "操作": "Action",
    "↑↓ 选择 · Enter 打开 · Esc 关闭": "↑↓ select · Enter open · Esc close",
    "分析记录": "Analysis log", "深色模式": "Dark mode", "浅色模式": "Light mode", "跟随系统": "Follow system",
    "外观：跟随系统": "Appearance: follow system", "外观：浅色": "Appearance: light", "外观：深色": "Appearance: dark",
    "快捷键": "Keyboard shortcuts", "保存项目": "Save project", "打开项目": "Open project", "切换中英文": "Switch language",
    "显示或隐藏推荐下一步": "Show or hide next steps", "重新看新手引导": "Replay the tour", "收起或展开左侧设置": "Collapse or expand the settings column",
    "更多": "More", "收起": "Less", "工具": "Tools",
    "全部": "All", "选择控制图": "Choose a chart", "搜索控制图，例如 EWMA、多元、不合格": "Search charts, e.g. EWMA, multivariate, defect",
    "更换": "Change", "当前": "Current",
    "自动重算": "Auto-recalculate", "改了参数就自动重新计算（停手约半秒后）": "Recalculate automatically about half a second after you change a setting",
    "参数已改，结果还是旧的。": "Settings changed; these results are out of date.", "点这里重算": "Recalculate",
    "收起左侧设置": "Collapse the settings column", "展开左侧设置": "Expand the settings column", "拖动调整宽度": "Drag to resize",
    "填好左边的设置，点": "Fill in the settings on the left and click", "就会在这里出结果。": "to see results here.",
    "还没有结果": "No results yet", "用内置数据试一下": "Try it with built-in data", "已用时": "Elapsed",
    "第": "Point", "点": "", "打开命令面板": "Open the command palette", "打开分析记录": "Open the analysis log",
    "打开快捷键清单": "Show keyboard shortcuts", "关闭浮层或面板": "Close a popup or panel",
    "画布：拖空白处框选，Shift 加选": "Canvas: drag on empty space to box-select, Shift to add",
    "画布：按住空格拖动平移": "Canvas: hold Space and drag to pan", "画布：缩放": "Canvas: zoom",
    "画布：删除选中的节点": "Canvas: delete selected nodes", "画布：撤销 / 重做": "Canvas: undo / redo",
    "通用": "General", "画布编辑器（因果图、神经网络结构、技术路线图）": "Canvas editors (causal graph, network structure, roadmap)",
    "滚轮": "scroll", "切换深色 / 浅色": "Toggle dark / light",
    "表格：标准行距": "Tables: standard density", "表格：紧凑": "Tables: compact density", "跳到正文": "Skip to content",
  };
  for (const k in add) if (I18N_DICT[k] === undefined) I18N_DICT[k] = add[k];
}

// ---------------------------------------------------------------- 浮层（命令面板、快捷键清单共用）
function uxOverlay(cls) {
  const back = el("div", { class: "uxback hidden" }), box = el("div", { class: "uxpop " + cls, role: "dialog", "aria-modal": "true" });
  back.append(box); document.body.append(back);
  back.addEventListener("mousedown", (e) => { if (e.target === back) uxClose(back); });
  return { back, box };
}
function uxOpen(back) { back.classList.remove("hidden"); UX.open = back; }
function uxClose(back) { back.classList.add("hidden"); if (UX.open === back) UX.open = null; if (UX.lastFocus && UX.lastFocus.focus) UX.lastFocus.focus(); }

// ---------------------------------------------------------------- A1 命令面板
function uxCommands() {
  const out = [];
  const titles = typeof PAGE_TITLES !== "undefined" ? PAGE_TITLES : {};
  Object.keys(titles).forEach(p => {
    if (!document.getElementById("tab-" + p)) return;
    const m = typeof moduleOf === "function" ? moduleOf(p) : null;
    out.push({ kind: "页面", label: titles[p], hint: m && m.num ? m.num + " " + m.name : "", icon: (typeof PAGE_ICONS !== "undefined" && PAGE_ICONS[p]) || "arrow",
               run: () => goPage(p) });
  });
  const fromSelect = (id, page, kind, icn) => {
    const s = document.getElementById(id); if (!s) return;
    s.querySelectorAll("option").forEach(o => {
      if (!o.value) return;
      const g = o.parentElement && o.parentElement.tagName === "OPTGROUP" ? o.parentElement.label : "";
      out.push({ kind, label: o.textContent.trim(), hint: g, icon: icn, run: () => {
        goPage(page); s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true }));
        setTimeout(() => { s.scrollIntoView({ block: "center" }); }, 60);
      } });
    });
  };
  fromSelect("ccChart", "cc", "控制图", "chart");
  fromSelect("anTest", "analysis", "检验", "bars");
  (typeof DATASETS !== "undefined" ? DATASETS : []).forEach(d => out.push({ kind: "数据集", label: d.name || d.id, hint: d.n_rows ? d.n_rows + " × " + (d.columns ? d.columns.length : "") : "",
    icon: "table", run: () => { goPage("data"); if (typeof preview === "function") preview(d.id); } }));
  const click = (id) => () => { const b = document.getElementById(id); if (b) b.click(); };
  const acts = [
    ["保存项目", "file", click("topProjSave")], ["打开项目", "file", click("topProjOpen")],
    ["分析记录", "history", () => { if (typeof openAnalysisLog === "function") openAnalysisLog(); }, uxMod + "⇧L"],
    ["切换中英文", "route", click("langBtn")], ["显示或隐藏推荐下一步", "compass", click("nextBtn")],
    ["收起或展开左侧设置", "sidebar", () => uxToggleForm(), uxMod + "\\"],
    ["外观：跟随系统", "moon", () => uxSetTheme("auto")], ["外观：浅色", "sun", () => uxSetTheme("light")], ["外观：深色", "moon", () => uxSetTheme("dark")],
    ["表格：标准行距", "table", () => uxSetDensity("normal")], ["表格：紧凑", "table", () => uxSetDensity("compact")],
    ["快捷键", "keyboard", () => uxShowKeys(), "?"], ["重新看新手引导", "help", click("tourReplay")],
  ];
  acts.forEach(([label, icn, run, key]) => out.push({ kind: "操作", label, hint: key || "", icon: icn, run }));
  return out;
}
function uxScore(item, q) {
  if (!q) return 1;
  const hay = (item.label + " " + uxT(item.label) + " " + item.hint + " " + uxT(item.kind)).toLowerCase();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  let s = 0;
  for (const w of words) {
    const at = hay.indexOf(w);
    if (at >= 0) { s += 10 - Math.min(at, 9) / 3 + (item.label.toLowerCase().startsWith(w) ? 5 : 0); continue; }
    let j = 0; for (const ch of hay) if (ch === w[j]) j++;   // 按顺序出现的字（模糊匹配）
    if (j === w.length) { s += 2; continue; }
    return 0;
  }
  return s + (item.kind === "页面" ? 1 : 0);
}
function uxPalette() {
  if (!UX.pal) {
    const { back, box } = uxOverlay("uxpal");
    const inp = el("input", { type: "text", class: "uxpalin", placeholder: "搜索页面、方法、数据集或操作…", "aria-label": "搜索" });
    const list = el("div", { class: "uxpallist", role: "listbox" });
    const foot = el("div", { class: "uxpalfoot" }, "↑↓ 选择 · Enter 打开 · Esc 关闭");
    box.append(el("div", { class: "uxpalhead" }), list, foot);
    box.firstChild.append(icon("search"), inp);
    UX.pal = { back, inp, list, items: [], sel: 0 };
    const draw = () => {
      const q = inp.value.trim();
      const ranked = UX.pal.all.map(it => [uxScore(it, q), it]).filter(x => x[0] > 0);
      if (q) ranked.sort((a, b) => b[0] - a[0]);
      UX.pal.items = ranked.slice(0, 60).map(x => x[1]);
      UX.pal.sel = 0; list.innerHTML = "";
      if (!UX.pal.items.length) { list.append(el("div", { class: "uxpalnone" }, "没有找到匹配的项目")); return; }
      let lastKind = null;
      UX.pal.items.forEach((it, i) => {
        if (!q && it.kind !== lastKind) { list.append(el("div", { class: "uxpalgrp" }, it.kind)); lastKind = it.kind; }
        const row = el("button", { type: "button", class: "uxpalrow", role: "option", "data-i": i });
        row.append(icon(it.icon), el("span", { class: "lab" }, it.label), el("span", { class: "hint" }, it.hint || ""), el("span", { class: "kind" }, it.kind));
        row.onmouseenter = () => mark(i);
        row.onclick = () => go(i);
        list.append(row);
      });
      mark(0);
    };
    const mark = (i) => {
      const rows = list.querySelectorAll(".uxpalrow"); if (!rows.length) return;
      UX.pal.sel = (i + rows.length) % rows.length;
      rows.forEach((r, k) => { r.classList.toggle("on", k === UX.pal.sel); r.setAttribute("aria-selected", k === UX.pal.sel ? "true" : "false"); });
      const r = rows[UX.pal.sel]; if (r && r.scrollIntoView) r.scrollIntoView({ block: "nearest" });
    };
    const go = (i) => { const it = UX.pal.items[i]; uxClose(back); if (it) try { it.run(); } catch (e) { console.error(e); } };
    inp.addEventListener("input", draw);
    inp.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); mark(UX.pal.sel + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); mark(UX.pal.sel - 1); }
      else if (e.key === "Enter") { e.preventDefault(); go(UX.pal.sel); }
      else if (e.key === "Escape") { e.preventDefault(); uxClose(back); }
    });
    UX.pal.draw = draw;
  }
  UX.lastFocus = document.activeElement;
  UX.pal.all = uxCommands();
  UX.pal.inp.value = ""; UX.pal.draw();
  uxOpen(UX.pal.back); UX.pal.inp.focus();
}

// ---------------------------------------------------------------- C4 快捷键清单
function uxShowKeys() {
  if (!UX.keys) {
    const { back, box } = uxOverlay("uxkeys");
    back.classList.add("uxcenter");   // 快捷键清单是普通对话框：上下左右都居中
    const head = el("div", { class: "uxkeyshead" }); head.append(el("b", {}, "快捷键"), closeButton(() => uxClose(back)));
    box.append(head);
    const sec = (title, rows) => {
      box.append(el("h4", {}, title));
      const t = el("div", { class: "uxkeygrid" });
      rows.forEach(([k, d]) => { const kk = el("span", { class: "keys" }); k.split(" ").forEach(x => kk.append(el("kbd", {}, x))); t.append(kk, el("span", {}, d)); });
      box.append(t);
    };
    sec("通用", [[uxMod + "K", "打开命令面板"], [uxMod + "\\", "收起或展开左侧设置"], [uxMod + "⇧L", "打开分析记录"], ["?", "打开快捷键清单"], ["Esc", "关闭浮层或面板"]]);
    sec("画布编辑器（因果图、神经网络结构、技术路线图）", [["拖动", "画布：拖空白处框选，Shift 加选"], ["空格 拖动", "画布：按住空格拖动平移"],
      [uxMod + "滚轮", "画布：缩放"], ["Delete", "画布：删除选中的节点"], [uxMod + "Z " + uxMod + "⇧Z", "画布：撤销 / 重做"]]);
    UX.keys = back;
  }
  UX.lastFocus = document.activeElement;
  uxOpen(UX.keys);
}

// ---------------------------------------------------------------- 全局快捷键
document.addEventListener("keydown", (e) => {
  const mod = e.metaKey || e.ctrlKey;
  if (mod && !e.shiftKey && !e.altKey && (e.key === "k" || e.key === "K")) { e.preventDefault(); if (UX.pal && UX.open === UX.pal.back) uxClose(UX.pal.back); else uxPalette(); return; }
  if (mod && e.key === "\\") { e.preventDefault(); uxToggleForm(); return; }
  if (mod && e.shiftKey && (e.key === "l" || e.key === "L")) { e.preventDefault(); if (typeof openAnalysisLog === "function") openAnalysisLog(); return; }
  if (e.key === "Escape" && UX.open) { e.preventDefault(); e.stopPropagation(); uxClose(UX.open); return; }
  if (e.key === "?" && !mod && !uxIsTyping(e.target) && !UX.open) { e.preventDefault(); uxShowKeys(); }
}, true);

// ---------------------------------------------------------------- C1 深色模式（导出的图始终是浅色）
const UX_THEME_KEY = "spc-theme";
const UX_TOOL_SHORT = { flow: "一键流程", ai: "AI 助手", notebook: "笔记本", profile: "研究档案", help: "教程", guide: "使用指南" };
function uxApplyTheme() {
  const t = UX.theme, sys = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const dark = t === "dark" || (t === "auto" && sys);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const b = document.getElementById("uxThemeBtn");
  if (typeof FigStyle !== "undefined" && FigStyle.refresh) FigStyle.refresh();   // 期刊图版的图跟着深浅色换底
  if (b) { b.innerHTML = iconSvg(dark ? "sun" : "moon") + `<span class="uxtl">${uxT(dark ? "浅色" : "深色")}</span>`; b.title = uxT(dark ? "浅色模式" : "深色模式") + "（" + uxT(t === "auto" ? "跟随系统" : t === "dark" ? "深色模式" : "浅色模式") + "）"; }
}
function uxSetTheme(t) { UX.theme = t; lsSet(UX_THEME_KEY, t); uxApplyTheme(); }
UX.theme = (typeof lsGet === "function" ? lsGet(UX_THEME_KEY, "auto") : "auto");
uxApplyTheme();
if (window.matchMedia) { const mq = window.matchMedia("(prefers-color-scheme: dark)"); if (mq.addEventListener) mq.addEventListener("change", uxApplyTheme); }
// 表格疏密：紧凑模式行距小一号（<html data-density="compact">，样式见 console.css）；记在本机
const UX_DENSITY_KEY = "spc-density";
function uxSetDensity(d) {
  const root = document.documentElement;
  if (d === "compact") root.dataset.density = "compact"; else delete root.dataset.density;
  if (typeof lsSet === "function") lsSet(UX_DENSITY_KEY, d === "compact" ? "compact" : "normal");
}
if (typeof lsGet === "function" && lsGet(UX_DENSITY_KEY, "normal") === "compact") uxSetDensity("compact");
// 导出图片时临时换回浅色，序列化完再换回去（同步完成，屏幕上不会闪）
function uxLightDuring(fn) {
  return function () {
    const root = document.documentElement, was = root.dataset.theme;
    if (was !== "dark") return fn.apply(this, arguments);
    root.dataset.theme = "light";
    try { return fn.apply(this, arguments); } finally { root.dataset.theme = was; }
  };
}
// FigStyle.serialize 本身已在 figstyle.js 里处理深色模式；这里只管没有 FigStyle 时的旧导出函数
if (typeof svgString === "function" && typeof FigStyle === "undefined") svgString = uxLightDuring(svgString);   // eslint-disable-line no-global-assign

// ---------------------------------------------------------------- 顶栏：搜索、分析记录
function uxTopbar() {
  const acts = document.querySelector(".topactions"); if (!acts || document.getElementById("uxSearchBtn")) return;
  const s = el("button", { id: "uxSearchBtn", type: "button", class: "uxsearch", title: uxT("打开命令面板") + "（" + uxMod + "K）" });
  s.append(icon("search"), el("span", { class: "t" }, "搜索"), el("kbd", {}, uxMod + "K"));
  s.onclick = uxPalette;
  const log = el("button", { id: "uxLogBtn", type: "button", class: "btn-small uxlogbtn", title: uxT("打开分析记录") + "（" + uxMod + "⇧L）" });
  log.append(icon("history"), el("span", {}, "分析记录"), el("span", { id: "alogBadge", class: "navbadge hidden" }));
  log.onclick = () => { if (typeof openAnalysisLog === "function") openAnalysisLog(); };
  acts.prepend(s);
  const next = document.getElementById("nextBtn");
  acts.insertBefore(log, next || null);
  if (typeof analysisLogCount === "function") { const n = analysisLogCount(); const b = document.getElementById("alogBadge"); if (b && n) { b.textContent = n; b.classList.remove("hidden"); } }
}

// ---------------------------------------------------------------- A2 侧栏精简
// 每个模块只露常用的几页，其余收进“更多”（当前页总是显示）；工具箱改成侧栏底部的一排图标。
const UX_NAV_MORE = { method: ["knowledge", "opt"], empirical: ["msa", "forecast"], export: ["diagram"] };
const UX_NAVMORE_KEY = "spc-nav-more";
function uxNav() {
  const nav = document.getElementById("mainNav"); if (!nav || nav.dataset.uxslim) return;
  nav.dataset.uxslim = "1";
  const openMore = lsGet(UX_NAVMORE_KEY, {});
  Object.keys(UX_NAV_MORE).forEach(mid => {
    const mod = nav.querySelector(`.navmod[data-mod="${mid}"]`); if (!mod) return;
    const body = mod.querySelector(".modbody"); if (!body) return;
    const extras = UX_NAV_MORE[mid].map(p => body.querySelector(`button[data-tab="${p}"]`)).filter(Boolean);
    if (!extras.length) return;
    extras.forEach(b => b.classList.add("navextra"));
    const more = el("button", { type: "button", class: "navmore", "aria-expanded": "false" });
    const setMore = (open) => {
      mod.classList.toggle("moreopen", open); more.setAttribute("aria-expanded", open ? "true" : "false");
      more.innerHTML = ""; more.append(el("span", {}, open ? "收起" : "更多"), el("span", { class: "cnt" }, open ? "" : "（" + extras.length + "）"));
    };
    more.onclick = () => { const open = !mod.classList.contains("moreopen"); setMore(open); const st = lsGet(UX_NAVMORE_KEY, {}); st[mid] = open; lsSet(UX_NAVMORE_KEY, st); };
    body.append(more); setMore(!!openMore[mid]);
  });
  // 工具箱 → 底部图标行（每个图标下面有两三个字的名字）
  const tools = nav.querySelector('.navmod[data-mod="tools"]');
  const side = document.querySelector(".sidebar"), foot = side && side.querySelector(".sidefoot");
  if (tools && side) {
    const row = el("div", { class: "uxtoolrow", role: "toolbar", "aria-label": "工具" });
    tools.querySelectorAll(".modbody button[data-tab]").forEach(b => {
      const full = b.textContent.trim();
      const nb = el("button", { type: "button", "data-tab": b.dataset.tab, title: full, "aria-label": full });
      const ic = b.querySelector(".ico"); nb.append(ic ? ic.cloneNode(true) : icon("arrow"));
      nb.append(el("span", { class: "uxtl" }, UX_TOOL_SHORT[b.dataset.tab] || full));   // 图标下面直接写名字，不用等悬停提示
      row.append(nb);
    });
    const th = el("button", { type: "button", id: "uxThemeBtn", class: "uxtheme" });
    th.onclick = () => uxSetTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    th.oncontextmenu = (e) => { e.preventDefault(); uxSetTheme("auto"); };
    row.append(th);
    tools.classList.add("uxhidden");
    side.insertBefore(row, foot || null);
    uxApplyTheme();
  }
}

// ---------------------------------------------------------------- A3 控制图卡片式选择
// 把分组很多的长下拉框换成“先选类型、再挑卡片”的选择器；原下拉框还在（隐藏），各页脚本照常读写它。
const UX_GROUP_ICON = (label) => /多元/.test(label) ? "layers" : /计数|不合格|缺陷/.test(label) ? "bars" : /稀有/.test(label) ? "clock"
  : /时间加权|小偏移/.test(label) ? "curve" : /非参数/.test(label) ? "wave" : /运行|帕累托|其他/.test(label) ? "trend" : "chart";
// 弹出面板放得下就往下开，下面放不下而上面空间更大就往上开；高度限制在可见空间里，面板内部滚动，候选项始终看得见
function uxFitPane(anchor, pane, gap = 6) {
  if (!anchor || !pane || typeof window === "undefined" || !anchor.getBoundingClientRect) return "down";
  const r = anchor.getBoundingClientRect(), vh = window.innerHeight || (document.documentElement && document.documentElement.clientHeight) || 800;
  const below = vh - r.bottom - gap - 8, above = r.top - gap - 8;
  const want = Math.min(pane.scrollHeight || 0, vh * 0.6) || vh * 0.6;
  const up = below < Math.min(want, 240) && above > below;
  pane.classList.toggle("uxup", up);
  pane.style.maxHeight = Math.max(120, Math.floor(up ? above : below)) + "px";
  // 横向：和触发按钮左对齐；右边放不下就整体左移（最多移到离窗口左边 8px），面板不会伸出窗口
  pane.style.left = "";
  const vw = window.innerWidth || (document.documentElement && document.documentElement.clientWidth) || 0;
  const w = pane.offsetWidth || 0;
  if (vw && w) {
    const over = r.left + w - (vw - 8);
    if (over > 0) pane.style.left = -Math.min(over, Math.max(0, r.left - 8)) + "px";
  }
  return up ? "up" : "down";
}
function uxCardPick(sel) {
  if (!sel || sel.dataset.uxcards) return;
  sel.dataset.uxcards = "1";
  const wrap = el("div", { class: "uxpick" });
  const cur = el("button", { type: "button", class: "uxpickcur", "aria-expanded": "false" });
  const pane = el("div", { class: "uxpickpane hidden" });
  const q = el("input", { type: "text", class: "uxpickq", placeholder: "搜索控制图，例如 EWMA、多元、不合格", "aria-label": "选择控制图" });
  const chips = el("div", { class: "uxchips" }), grid = el("div", { class: "uxcards" });
  pane.append(q, chips, grid);
  sel.classList.add("uxsrc");
  sel.parentNode.insertBefore(wrap, sel.nextSibling);
  wrap.append(cur, pane);
  let group = "";
  const groups = [...sel.querySelectorAll("optgroup")].map(g => g.label);
  const split = (t) => { const m = t.match(/^(.*?)[（(](.*)[）)]\s*$/); return m ? [m[1].trim(), m[2].trim()] : [t.trim(), ""]; };
  const drawCur = () => {
    const o = sel.options[sel.selectedIndex]; cur.innerHTML = "";
    if (!o) return;
    const g = o.parentElement.tagName === "OPTGROUP" ? o.parentElement.label : "";
    const [name, desc] = split(o.textContent);
    cur.append(icon(UX_GROUP_ICON(g)), el("span", { class: "nm" }, name), el("span", { class: "ds" }, desc || g), el("span", { class: "chg" }, "更换"));
  };
  const drawChips = () => {
    chips.innerHTML = "";
    ["", ...groups].forEach(g => { const c = el("button", { type: "button", class: "uxchip" + (g === group ? " on" : "") }, g || "全部");
      c.onclick = () => { group = g; drawChips(); drawGrid(); }; chips.append(c); });
  };
  const drawGrid = () => {
    grid.innerHTML = "";
    const words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    sel.querySelectorAll("optgroup").forEach(g => {
      if (group && g.label !== group) return;
      const opts = [...g.querySelectorAll("option")].filter(o => { const h = (o.textContent + " " + uxT(o.textContent) + " " + g.label + " " + o.value).toLowerCase(); return words.every(w => h.includes(w)); });
      if (!opts.length) return;
      grid.append(el("div", { class: "uxcardgrp" }, g.label));
      opts.forEach(o => {
        const [name, desc] = split(o.textContent);
        const c = el("button", { type: "button", class: "uxcard" + (o.value === sel.value ? " on" : ""), title: o.textContent });
        c.append(icon(UX_GROUP_ICON(g.label)), el("b", {}, name), el("span", {}, desc));
        c.onclick = () => { sel.value = o.value; sel.dispatchEvent(new Event("change", { bubbles: true })); toggle(false); };
        grid.append(c); shown++;
      });
    });
    // 没有分组的选项（少见）
    [...sel.children].filter(n => n.tagName === "OPTION").forEach(o => { if (group) return;
      const c = el("button", { type: "button", class: "uxcard" + (o.value === sel.value ? " on" : "") }, o.textContent);
      c.onclick = () => { sel.value = o.value; sel.dispatchEvent(new Event("change", { bubbles: true })); toggle(false); }; grid.append(c); shown++; });
    if (!shown) grid.append(el("div", { class: "uxpalnone" }, "没有找到匹配的项目"));
  };
  const toggle = (open) => { pane.classList.toggle("hidden", !open); cur.setAttribute("aria-expanded", open ? "true" : "false"); if (open) { drawChips(); drawGrid(); uxFitPane(cur, pane); q.focus(); } };
  cur.onclick = () => toggle(pane.classList.contains("hidden"));
  q.addEventListener("input", drawGrid);
  q.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); toggle(false); cur.focus(); }
    if (e.key === "Enter") { const f = grid.querySelector(".uxcard"); if (f) { e.preventDefault(); f.click(); } } });
  document.addEventListener("mousedown", (e) => { if (!pane.classList.contains("hidden") && !wrap.contains(e.target)) toggle(false); });
  sel.addEventListener("change", drawCur);
  document.addEventListener("langchange", drawCur);
  drawCur();
}

// ---------------------------------------------------------------- B1 左侧设置可收起、可拖宽
const UX_FORMW_KEY = "spc-form-width", UX_FORMC_KEY = "spc-form-collapsed";
function uxGrid(g, page) {
  if (g.dataset.uxgrid || g.children.length < 2) return;
  const left = g.children[0];
  if (!left.querySelector(".panel")) return;
  g.dataset.uxgrid = "1"; g.dataset.page = page;
  const w = lsGet(UX_FORMW_KEY, {})[page]; if (w) g.style.setProperty("--formw", w + "px");
  if (lsGet(UX_FORMC_KEY, {})[page]) g.classList.add("formcollapsed");
  left.classList.add("uxleft");
  const tog = el("button", { type: "button", class: "uxformtog", title: uxT("收起左侧设置") + "（" + uxMod + "\\）", "aria-label": uxT("收起左侧设置"), "aria-expanded": "true" });
  tog.innerHTML = iconSvg("sidebar");
  tog.onclick = () => { g._keepForm = g.classList.contains("formcollapsed"); uxSetForm(g, !g._keepForm); };
  const grip = el("div", { class: "uxgrip", title: "拖动调整宽度", role: "separator", "aria-orientation": "vertical" });
  grip.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const x0 = e.clientX, w0 = left.getBoundingClientRect().width;
    const move = (ev) => { const nw = Math.max(260, Math.min(620, Math.round(w0 + ev.clientX - x0))); g.style.setProperty("--formw", nw + "px"); };
    const up = () => { document.removeEventListener("pointermove", move); document.removeEventListener("pointerup", up); document.body.classList.remove("uxresizing");
      const st = lsGet(UX_FORMW_KEY, {}); st[page] = Math.round(left.getBoundingClientRect().width); lsSet(UX_FORMW_KEY, st); };
    document.body.classList.add("uxresizing");
    document.addEventListener("pointermove", move); document.addEventListener("pointerup", up);
  });
  grip.addEventListener("dblclick", () => { g.style.removeProperty("--formw"); const st = lsGet(UX_FORMW_KEY, {}); delete st[page]; lsSet(UX_FORMW_KEY, st); });
  left.append(tog, grip);
  if (g.classList.contains("formcollapsed")) uxSetForm(g, true);   // 打开时已收起：按钮的提示和读屏文字也写“展开”
}
// save = false：结果出来后自动让位给图，只管这一次，不记进本机设置
function uxSetForm(g, collapsed, save = true) {
  g.classList.toggle("formcollapsed", collapsed);
  const t = g.querySelector(".uxformtog");
  if (t) { t.title = uxT(collapsed ? "展开左侧设置" : "收起左侧设置") + "（" + uxMod + "\\）"; t.setAttribute("aria-label", uxT(collapsed ? "展开左侧设置" : "收起左侧设置")); t.setAttribute("aria-expanded", collapsed ? "false" : "true"); }
  if (save) { const st = lsGet(UX_FORMC_KEY, {}); st[g.dataset.page] = collapsed; lsSet(UX_FORMC_KEY, st); }
}
function uxToggleForm() {
  const sec = document.querySelector("section.tab:not(.hidden)"); if (!sec) return;
  const g = sec.querySelector(".grid2[data-uxgrid]"); if (g) { g._keepForm = g.classList.contains("formcollapsed"); uxSetForm(g, !g._keepForm); }
}

// ---------------------------------------------------------------- A4 改参数自动重算；C2 空状态、耗时提示
// fast：计算快，改了参数（停手约半秒）自动再算一次（只在算过一次之后，且可以关掉）。
// “旧结果 / 计算中 / 这次没算成”的标记（uxstale 提示条）统一由 resultstate.js 处理：输入一改就标旧，计算成功才去掉，
// 失败时继续标旧；这里不再自己加或去掉标记。
const UX_RUN = { cc: { btn: "ccRun", fast: true }, analysis: { btn: "anRun", fast: true }, msa: { btn: "msaRun", fast: true },
  forecast: { btn: "fcRun", fast: true }, cmp: { btn: "cmpRun" }, opt: { btn: "optRun" }, alarm: { btn: "alRun" } };
const UX_AUTO_KEY = "spc-auto-recalc";
function uxRunPage(page) {
  const cfg = UX_RUN[page], sec = document.getElementById("tab-" + page);
  if (!cfg || !sec || sec.dataset.uxrun) return;
  const btn = document.getElementById(cfg.btn); if (!btn) return;
  const g = btn.closest(".grid2") || sec.querySelector(".grid2");
  const res = g && g.children[1]; if (!res) return;
  sec.dataset.uxrun = "1";
  let ran = false, timer = null, t0 = 0, tick = null;
  if (cfg.fast) {
    const lab = el("label", { class: "uxauto", title: "改了参数就自动重新计算（停手约半秒后）" });
    const cb = el("input", { type: "checkbox" }); cb.checked = lsGet(UX_AUTO_KEY, {})[page] !== false;
    cb.onchange = () => { const st = lsGet(UX_AUTO_KEY, {}); st[page] = cb.checked; lsSet(UX_AUTO_KEY, st); };
    lab.append(cb, el("span", {}, "自动重算"));
    btn.insertAdjacentElement("afterend", lab);
    cfg.cb = cb;
  }
  // 耗时提示：按钮变成不可点时开始计时，恢复时停止
  const timerEl = el("span", { class: "uxelapsed hidden" });
  btn.insertAdjacentElement("afterend", timerEl);
  new MutationObserver(() => {
    if (btn.disabled && !tick) { t0 = Date.now(); tick = setInterval(() => { const s = Math.round((Date.now() - t0) / 1000); if (s >= 2) { timerEl.textContent = uxT("已用时") + " " + s + " s"; timerEl.classList.remove("hidden"); } }, 500); res.classList.add("uxbusy"); }
    else if (!btn.disabled && tick) { clearInterval(tick); tick = null; timerEl.classList.add("hidden"); res.classList.remove("uxbusy"); }
  }).observe(btn, { attributes: true, attributeFilter: ["disabled"] });
  btn.addEventListener("click", () => { ran = true; clearTimeout(timer); });
  const left = g.children[0];
  const onEdit = (e) => {
    const t = e.target;
    if (!ran || !t || !t.closest || t.type === "file" || t.type === "password" || t.closest(".uxpick .uxpickq") || t.closest("[data-noauto]")) return;
    if (!/^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return;
    if (cfg.cb && cfg.cb.checked) {
      clearTimeout(timer);
      timer = setTimeout(() => { if (!btn.disabled && sec.offsetParent !== null) btn.click(); }, 450);
    }
  };
  left.addEventListener("change", onEdit);
  left.addEventListener("input", (e) => { if (e.target && e.target.tagName !== "SELECT" && e.target.type !== "checkbox" && e.target.type !== "radio") onEdit(e); });
}
function uxEmpty(page) {
  const cfg = UX_RUN[page], sec = document.getElementById("tab-" + page); if (!sec) return;
  const g = sec.querySelector(".grid2"); const res = g && g.children[1]; if (!res || res.dataset.uxempty) return;
  res.dataset.uxempty = "1";
  const btn = cfg && document.getElementById(cfg.btn);
  const box = el("div", { class: "uxempty" });
  box.append(icon(PAGE_ICONS && PAGE_ICONS[page] || "chart"), el("b", {}, "还没有结果"));
  if (btn) {
    const p = el("p", {}); p.append(el("span", {}, "填好左边的设置，点"), el("b", {}, "「" + btn.textContent.trim() + "」"), el("span", {}, "就会在这里出结果。"));
    box.append(p);
    const tryb = el("button", { type: "button", class: "btn-small" }, "用内置数据试一下");
    tryb.onclick = async () => {
      tryb.disabled = true;
      try { if (typeof DATASETS !== "undefined" && !DATASETS.length && typeof loadSampleData === "function") await loadSampleData(); } catch (e) { console.warn(e); }
      tryb.disabled = false; btn.click();
    };
    box.append(tryb);
  }
  res.append(box);
  const check = () => {
    const kids = [...res.children].filter(n => n !== box && !n.classList.contains("uxstale") && !n.classList.contains("rsbar") && !n.classList.contains("hidden"));
    const has = kids.some(n => n.querySelector("svg, table, .insight, canvas, img") || (n.textContent || "").trim().length > 0 && !/^(SCRIPT|STYLE)$/.test(n.tagName) && n.offsetHeight !== 0);
    box.classList.toggle("hidden", has);
  };
  new MutationObserver(check).observe(res, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
  check();
}

// ---------------------------------------------------------------- A5 图表悬停：十字线 + 数值提示，报警点对应的解读高亮
// 提示框放在指针右下 14px；右边或下边放不下时翻到指针左边或上面，始终留在窗口里（离边至少 8px）
function uxPlaceTip(tip, x, y) {
  const off = 14, vw = window.innerWidth || 0, vh = window.innerHeight || 0;
  const w = tip.offsetWidth || 0, h = tip.offsetHeight || 0;
  let left = x + off, top = y + off;
  if (vw && left + w > vw - 8) left = Math.max(8, x - off - w);
  if (vh && top + h > vh - 8) top = Math.max(8, y - off - h);
  tip.style.left = left + "px"; tip.style.top = top + "px";
}
function uxHoverInit() {
  const line = el("div", { class: "uxcross hidden" }), tip = el("div", { class: "uxtip hidden", role: "tooltip" });
  document.body.append(line, tip);
  let lastSvg = null, lastI = -1;
  const hide = () => { line.classList.add("hidden"); tip.classList.add("hidden"); uxHl(lastSvg, null); lastSvg = null; lastI = -1; };
  document.addEventListener("mousemove", (e) => {
    const svg = e.target && e.target.closest ? e.target.closest("svg") : null;
    const hv = svg && svg._hv;
    if (!hv || !hv.n || !svg.getScreenCTM) { if (lastSvg) hide(); return; }
    const m = svg.getScreenCTM(); if (!m) return;
    const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
    const p = pt.matrixTransform(m.inverse());
    if (p.x < hv.left - 4 || p.x > hv.right + 4 || p.y < hv.top - 4 || p.y > hv.bottom + 4) { if (lastSvg) hide(); return; }
    const x0 = hv.X(0), dx = hv.n > 1 ? hv.X(1) - x0 : 1;
    const i = Math.max(0, Math.min(hv.n - 1, Math.round((p.x - x0) / dx)));
    if (svg === lastSvg && i === lastI) { uxPlaceTip(tip, e.clientX, e.clientY); return; }
    lastSvg = svg; lastI = i;
    const toScreen = (x, y) => { const q = svg.createSVGPoint(); q.x = x; q.y = y; return q.matrixTransform(m); };
    const a = toScreen(hv.X(i), hv.top), b = toScreen(hv.X(i), hv.bottom);
    line.style.left = (a.x + window.scrollX) + "px"; line.style.top = (a.y + window.scrollY) + "px"; line.style.height = Math.max(0, b.y - a.y) + "px";
    line.classList.remove("hidden");
    tip.innerHTML = "";
    tip.append(el("div", { class: "uxtiphead" }, (typeof LANG !== "undefined" && LANG === "en" ? "Point " : "第 ") + hv.xLabel(i) + (typeof LANG !== "undefined" && LANG === "en" ? "" : " 点")));
    hv.series.forEach(s => { const v = s.ys && s.ys[i]; if (v === null || v === undefined || !Number.isFinite(v)) return;
      const r = el("div", { class: "uxtiprow" }); r.append(el("span", {}, uxT(s.name)), el("b", {}, typeof fmtRes === "function" ? fmtRes(v, hv.res, 4) : fmt(v, 4))); tip.append(r); });
    const f = hv.flagged && hv.flagged.get ? hv.flagged.get(i) : null;
    if (f) tip.append(el("div", { class: "uxtipbad" }, (typeof LANG !== "undefined" && LANG === "en" ? "Flagged: " : "判异：") + [].concat(f).join(", ")));
    tip.classList.remove("hidden");
    uxPlaceTip(tip, e.clientX, e.clientY);
    uxHl(svg, f ? i : null);
  }, { passive: true });
  window.addEventListener("scroll", () => { if (lastSvg) hide(); }, { passive: true });
}
// 报警点：把旁边“智能解读”里提到这个点号的句子高亮
function uxHl(svg, i) {
  document.querySelectorAll(".insight li.uxhit").forEach(li => li.classList.remove("uxhit"));
  if (!svg || i === null || i === undefined) return;
  let box = svg.closest(".figure") || svg, ins = null;
  for (let k = 0; k < 4 && box && !ins; k++) { box = box.parentElement; ins = box && box.querySelector(".insight"); }
  if (!ins) return;
  const lab = String(svg._hv.xLabel(i)), re = new RegExp("(^|[^0-9.])" + lab.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "([^0-9.]|$)");
  ins.querySelectorAll("li").forEach(li => { const t = li.textContent || ""; if (/点|point|obs|观测|样本/i.test(t) && re.test(t)) li.classList.add("uxhit"); });
}

// ---------------------------------------------------------------- 键盘和悬停的小细节
// “跳到正文”：键盘用户按 Tab 第一个看到；按下后焦点移到正文区，不改网址里的页面名
function uxSkipLink() {
  const sk = document.querySelector(".skiplink"), main = document.getElementById("main");
  if (!sk || !main) return;
  sk.textContent = uxT("跳到正文");
  sk.addEventListener("click", (e) => { e.preventDefault(); main.focus({ preventScroll: false }); });
}
// 被省略号截断的文字：悬停时补上完整内容的提示（已有 title 的不动）
function uxTruncTitles() {
  if (typeof getComputedStyle !== "function") return;
  document.addEventListener("mouseover", (e) => {
    const n = e.target && e.target.closest ? e.target.closest("td, th, span, b, div, button, a, label, small") : null;
    if (!n || n.hasAttribute("title") || n.dataset.uxtrunc || !(n.scrollWidth > n.clientWidth + 1)) return;
    if (getComputedStyle(n).textOverflow !== "ellipsis") return;
    const t = (n.textContent || "").trim();
    if (t) { n.title = t; n.dataset.uxtrunc = "1"; }
  }, { passive: true });
}
// 侧栏当前页：读屏软件读出“当前页”（样式仍用 .on）
function uxNavCurrent() {
  const mark = (name) => document.querySelectorAll(".sidebar button[data-tab]").forEach(b => {
    if (b.dataset.tab === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  document.addEventListener("pageshown", ev => mark(ev.detail && (ev.detail.nav || ev.detail.name)));
  const on = document.querySelector(".sidebar button[data-tab].on"); if (on) mark(on.dataset.tab);
}

// ---------------------------------------------------------------- 启动
function uxInit() {
  try { uxSkipLink(); } catch (e) { console.error("uxSkipLink", e); }
  try { uxTruncTitles(); } catch (e) { console.error("uxTruncTitles", e); }
  try { uxNavCurrent(); } catch (e) { console.error("uxNavCurrent", e); }
  try { uxTopbar(); } catch (e) { console.error("uxTopbar", e); }
  try { uxNav(); } catch (e) { console.error("uxNav", e); }
  try { uxCardPick(document.getElementById("ccChart")); } catch (e) { console.error("uxCardPick", e); }
  try { uxHoverInit(); } catch (e) { console.error("uxHover", e); }
  const page = (n) => {
    const sec = document.getElementById("tab-" + n); if (!sec) return;
    sec.querySelectorAll(".grid2").forEach(g => { try { uxGrid(g, n); } catch (e) { console.error(e); } });
    try { uxRunPage(n); } catch (e) { console.error(e); }
    try { uxEmpty(n); } catch (e) { console.error(e); }
  };
  document.addEventListener("pageshown", ev => page(ev.detail.name));
  Object.keys(UX_RUN).forEach(page);
  document.addEventListener("alogchange", ev => { const b = document.getElementById("alogBadge"); const n = ev.detail && (ev.detail.count ?? ev.detail);
    if (b && typeof n === "number") { b.textContent = n; b.classList.toggle("hidden", !n); } });
}
uxInit();
if (typeof Plates !== "undefined") Plates.init();
