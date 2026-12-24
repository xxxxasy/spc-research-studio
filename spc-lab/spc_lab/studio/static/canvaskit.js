"use strict";
// canvaskit.js：三个画布编辑器（因果图 causal.js、神经网络结构 nnarch.js、技术路线图 roadmap.js）共用的一套交互，
// 仿 xyflow / React Flow：点阵网格背景、右下角缩放按钮（放大、缩小、适应画布）、左下角小地图（点击或拖动跳过去）、
// 拖动节点时吸附到 10 px 网格（可开关，按住 Alt 临时关闭）、在空白处拖出框选多个节点（一起拖动；Delete 删除）、
// 统一的撤销 / 重做快捷键（⌘/Ctrl+Z，⌘/Ctrl+Shift+Z 或 Ctrl+Y）。
//
// 用法（编辑器在第一次画图时懒加载，window.CanvasKit 不存在就什么都不做）：
//   const kit = CanvasKit.attach(host, {
//     svg: () => 当前的 <svg>（编辑器重画时可以换成新元素）,
//     viewport: true/false   true = 由这里决定图的显示大小（宽度占满、高度按内容，最多 maxHeight）；false = 沿用编辑器自己的大小
//     attr: "data-node"      节点元素上记录 id 的属性
//     nodes: () => [{ id, x, y, w, h }]   节点的外框（左上角 + 宽高，SVG 坐标），用于框选和小地图
//     move(map), moveStart(), moveEnd(moved)   多选拖动：map[id] = 新的左上角 {x, y}（没有 move 就不能拖动，也不显示吸附开关）
//     remove(ids), current() → ids            Delete 删除多选的节点；没有多选时删 current() 给出的（编辑器自己的单选）
//     select(ids)                              框选结束后告诉编辑器（一个节点时按编辑器自己的单选处理）
//     undo(), redo()  或  snapshot(), restore(s)   撤销：编辑器已有撤销就给前两个；否则给后两个，由这里按快照记录
//     bg: (svg) => 背景矩形（点阵画在它上面；默认找 [data-ck-bg] 或 [data-bg]）
//     isBackground(target), canSelect(), active(), scope()（快捷键生效的范围）, noDrag（选择器）
//   });
//   编辑器每次画完调用 kit.apply()；单个节点拖动时用 kit.snap(v, ev) 取吸附后的坐标；改模型前调用 kit.record()（快照撤销时）。
// 导出：figstyle.js 的 serialize 在克隆前调用 CanvasKit.exportPrep(svg)：暂时拿掉点阵、选中高亮，换回整张图的 viewBox，
// 克隆后再放回去 —— 导出的图里没有点阵、小地图、缩放按钮，也不受当前缩放影响。小地图和按钮本来就在 SVG 外面（HTML）。
(function (root) {
  const NS = "http://www.w3.org/2000/svg";
  const PREF_KEY = "spcCanvasKit.v1";
  const ZMIN = 0.2, ZMAX = 5, STEP = 1.25, DOT_GAP = 20;
  const T = (s) => (typeof tr === "function" ? tr(s) : s);
  let uid = 0;
  const kits = [];

  function loadPrefs() {
    const d = { snap: true, minimap: true };
    try { return Object.assign(d, JSON.parse(root.localStorage.getItem(PREF_KEY) || "{}")); } catch (e) { return d; }
  }
  function savePrefs(p) { try { root.localStorage.setItem(PREF_KEY, JSON.stringify(p)); } catch (e) { /* 存不下就算了 */ } }
  const reducedMotion = () => {
    try { return !!(root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches); } catch (e) { return false; }
  };
  const parseBox = (s) => {
    const v = String(s || "").trim().split(/[\s,]+/).map(Number);
    return v.length === 4 && v.every(Number.isFinite) && v[2] > 0 && v[3] > 0 ? v : null;
  };
  const fmt = (v) => v.map((x) => +(+x).toFixed(2)).join(" ");
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  function svgNode(tag, attrs) {
    const e = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach((k) => e.setAttribute(k, attrs[k]));
    return e;
  }
  function htmlNode(tag, attrs) {
    const e = document.createElement(tag);
    Object.keys(attrs || {}).forEach((k) => e.setAttribute(k, attrs[k]));
    return e;
  }
  const typing = (t) => !!(t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable));
  function toUser(svg, x, y) {
    try {
      const m = svg.getScreenCTM(), pt = svg.createSVGPoint();
      pt.x = x; pt.y = y;
      if (m) { const q = pt.matrixTransform(m.inverse()); if (Number.isFinite(q.x) && Number.isFinite(q.y)) return { x: q.x, y: q.y }; }
    } catch (e) { /* 旧浏览器 / 测试环境 */ }
    return { x, y };
  }
  function rectOf(e) {
    try { if (e && typeof e.getBoundingClientRect === "function") return e.getBoundingClientRect(); } catch (err) { /* 无 */ }
    return null;
  }
  function innerWidth(e) {
    const w = e && e.clientWidth;
    if (!w) return 0;
    let pad = 0;
    try { const cs = root.getComputedStyle(e); pad = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0); } catch (err) { /* 无 */ }
    return Math.max(0, w - pad);
  }
  // 按钮上的小图标（线条风格，与 console.css 的 .icon 一致）
  const ICONS = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    minus: '<path d="M5 12h14"/>',
    fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    snap: '<circle cx="6" cy="6" r="1.2"/><circle cx="12" cy="6" r="1.2"/><circle cx="18" cy="6" r="1.2"/><circle cx="6" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="18" cy="12" r="1.2"/><circle cx="6" cy="18" r="1.2"/><circle cx="12" cy="18" r="1.2"/><circle cx="18" cy="18" r="1.2"/>',
    map: '<path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z"/><path d="M9 4v14M15 6v14"/>',
    hand: '<g transform="translate(1.7 0.5)"><path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V12m0-1V4.5a1.5 1.5 0 0 1 3 0V12m0-6.5a1.5 1.5 0 0 1 3 0V14a6 6 0 0 1-6 6h-.6a6 6 0 0 1-4.9-2.6L4 14.5a1.6 1.6 0 0 1 2.5-2L8 14"/></g>',
  };
  const iconSvg = (k) => `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[k]}</svg>`;

  class Kit {
    constructor(host, o) {
      this.host = host;
      this.o = Object.assign({ grid: 10, attr: "data-node", maxHeight: 640, minHeight: 180, viewport: false }, o || {});
      this.id = ++uid;
      this.p = loadPrefs();
      this.z = null;             // null = 自动适应；否则 { z 倍数, cx, cy 视野中心 }
      this.sel = new Set();      // 框选出来的多个节点
      this.fit = null; this.lastSvg = null; this.lastSet = null; this.bgEl = null; this.bgOrig = null;
      this.hand = false; this.space = false; this.hover = false; this.act = null; this.suppress = false;
      this.undoStack = []; this.redoStack = [];
      this.grid = this.o.grid;
      host.__ckKit = this;
      host.classList.add("ck-host");
      this.buildUi();
      this.listen();
    }
    get snapOn() { return !!this.p.snap && !!this.o.move; }
    svg() { return (this.o.svg ? this.o.svg() : this.host.querySelector("svg")) || null; }
    snap(v, ev) {
      if (!this.p.snap || (ev && ev.altKey)) return v;
      return Math.round(v / this.grid) * this.grid;
    }

    // ---------------------------------------------------------------- 界面：缩放按钮、小地图、框选框
    buildUi() {
      const c = htmlNode("div", { class: "ck-controls", role: "toolbar", "aria-label": T("画布") });
      const btn = (key, icon, title, fn, toggle) => {
        const b = htmlNode("button", { type: "button", class: "ck-btn", "data-ck": key, title: T(title), "aria-label": T(title) });
        if (toggle) b.setAttribute("aria-pressed", "false");
        b.innerHTML = iconSvg(icon);
        b.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); fn(); });
        c.append(b);
        return b;
      };
      btn("in", "plus", "放大（⌘/Ctrl + 滚轮或双指捏合也可缩放）", () => this.zoomBy(STEP, null, true));
      btn("out", "minus", "缩小", () => this.zoomBy(1 / STEP, null, true));
      btn("fit", "fit", "适应画布：显示整张图", () => this.fitView(true));
      this.snapBtn = this.o.move ? btn("snap", "snap", "吸附网格：拖动节点时对齐到 10 px 网格（按住 Alt 临时关闭）", () => this.setPref("snap", !this.p.snap), true) : null;
      this.mapBtn = btn("map", "map", "显示 / 隐藏小地图", () => this.setPref("minimap", !this.p.minimap), true);
      this.handBtn = btn("hand", "hand", "拖动画布：打开后在空白处拖动来平移（也可以按住空格拖动，或用鼠标中键）", () => this.setHand(!this.hand), true);
      this.controls = c;
      const m = htmlNode("div", { class: "ck-minimap", title: T("小地图：点击或拖动，跳到那一块") });
      this.miniSvg = svgNode("svg", { viewBox: "0 0 160 100", preserveAspectRatio: "xMidYMid meet", role: "img", "aria-label": T("小地图") });
      m.append(this.miniSvg);
      this.minimap = m;
      this.band = htmlNode("div", { class: "ck-band hidden" });
      [c, m].forEach((n) => ["pointerdown", "click", "dblclick", "wheel"].forEach((t) => n.addEventListener(t, (ev) => ev.stopPropagation())));
      m.addEventListener("pointerdown", (ev) => this.miniDown(ev));
      this.syncButtons();
    }
    syncButtons() {
      const on = (b, v) => { if (b) { b.classList.toggle("on", !!v); b.setAttribute("aria-pressed", v ? "true" : "false"); } };
      on(this.snapBtn, this.p.snap); on(this.mapBtn, this.p.minimap); on(this.handBtn, this.hand);
      this.minimap.classList.toggle("hidden", !this.p.minimap);
      this.host.classList.toggle("ck-hand", this.hand || this.space);
    }
    setPref(k, v) { this.p[k] = v; savePrefs(this.p); kits.forEach((x) => { x.p[k] = v; x.syncButtons(); }); this.drawMini(); }
    setHand(v) { this.hand = !!v; this.syncButtons(); }
    mountUi() {
      [this.controls, this.minimap, this.band].forEach((n) => { if (n.parentNode !== this.host) this.host.append(n); });
    }

    // ---------------------------------------------------------------- 视野
    // 基本视野：没缩放时显示的范围。viewport 模式下宽度占满宿主、最多 1:1、高度不超过 maxHeight
    baseBox(svg) {
      const f = this.fit;
      if (!this.o.viewport) return f.slice();
      const cw = innerWidth(this.host);
      if (!cw) return this.vpBase || f.slice();
      const s = Math.min(1, cw / f[2], this.o.maxHeight / f[3]);
      const H = Math.max(this.o.minHeight, Math.round(f[3] * s));
      const w = cw / s, h = H / s, cx = f[0] + f[2] / 2, cy = f[1] + f[3] / 2;
      svg.style.width = "100%"; svg.style.maxWidth = "none"; svg.style.height = H + "px";
      this.vpBase = [cx - w / 2, cy - h / 2, w, h];
      return this.vpBase;
    }
    viewOf(base) {
      if (!this.z) return base;
      const w = base[2] / this.z.z, h = base[3] / this.z.z;
      return [this.z.cx - w / 2, this.z.cy - h / 2, w, h];
    }
    ensureZ() {
      if (this.z || !this.fit) return;
      const b = this.base || this.fit;
      this.z = { z: 1, cx: b[0] + b[2] / 2, cy: b[1] + b[3] / 2 };
    }
    // 编辑器画完后调用：记下编辑器给的 viewBox（整张图），换成当前视野，补上点阵、选中高亮和小地图
    apply(fromAnim) {
      if (!fromAnim) this.anim = null;
      const svg = this.svg();
      if (!svg || !svg.getAttribute) return;
      const cur = svg.getAttribute("viewBox");
      if (svg !== this.lastSvg || cur !== this.lastSet) {
        const f = parseBox(cur); if (f) this.fit = f;
        if (svg !== this.lastSvg) { this.lastSvg = svg; svg.__ckKit = this; }
      }
      if (!this.fit) return;
      svg.setAttribute("data-ck-fit", fmt(this.fit));
      this.base = this.baseBox(svg);
      const v = this.viewOf(this.base);
      this.lastSet = fmt(v);
      svg.setAttribute("viewBox", this.lastSet);
      this.view = v;
      this.decorate(svg, v);
      this.mountUi();
      this.drawMini();
    }
    decorate(svg, v) {
      // 背景矩形铺满视野（缩小时四周也能点、也有点阵）；导出前 exportPrep 会换回原来的大小
      const bg = this.o.bg ? this.o.bg(svg) : svg.querySelector("[data-ck-bg]") || svg.querySelector("rect[data-bg]");
      if (bg !== this.bgEl) { this.bgEl = bg || null; this.bgOrig = bg ? ["x", "y", "width", "height"].map((k) => bg.getAttribute(k)) : null; }
      if (bg && this.bgOrig) {
        const o = this.bgOrig.map(Number), x0 = Math.min(v[0], o[0] || 0), y0 = Math.min(v[1], o[1] || 0);
        const x1 = Math.max(v[0] + v[2], (o[0] || 0) + (o[2] || 0)), y1 = Math.max(v[1] + v[3], (o[1] || 0) + (o[3] || 0));
        bg.setAttribute("x", +x0.toFixed(2)); bg.setAttribute("y", +y0.toFixed(2));
        bg.setAttribute("width", +(x1 - x0).toFixed(2)); bg.setAttribute("height", +(y1 - y0).toFixed(2));
      }
      // 点阵：只在页面上，类名 ck-ui，导出时去掉
      let dots = null;
      Array.prototype.forEach.call(svg.children || [], (c) => { if (c.classList && c.classList.contains("ck-dots")) dots = c; });
      const pid = "ckdots" + this.id;
      if (!dots) {
        dots = svgNode("g", { class: "ck-ui ck-dots", "pointer-events": "none", "aria-hidden": "true" });
        const defs = svgNode("defs", {});
        const pat = svgNode("pattern", { id: pid, width: DOT_GAP, height: DOT_GAP, patternUnits: "userSpaceOnUse" });
        pat.append(svgNode("circle", { cx: DOT_GAP / 2, cy: DOT_GAP / 2, r: 1, class: "ck-dot" }));
        defs.append(pat);
        dots.append(defs, svgNode("rect", { class: "ck-dotfill", fill: `url(#${pid})` }));
        if (bg && bg.parentNode === svg) bg.insertAdjacentElement ? bg.insertAdjacentElement("afterend", dots) : svg.insertBefore(dots, bg.nextSibling);
        else svg.prepend(dots);
      }
      // 点距跟着缩放走：屏幕上至少约 10 px 一个点，点的大小在屏幕上保持约 1 px
      const sr = rectOf(svg), px = sr && sr.width ? sr.width / v[2] : 1;
      let gap = DOT_GAP; while (gap * px < 10 && gap < 1e6) gap *= 2;
      const pat = dots.querySelector("pattern"), dot = dots.querySelector("circle");
      if (pat) { pat.setAttribute("width", gap); pat.setAttribute("height", gap); }
      if (dot) { dot.setAttribute("cx", gap / 2); dot.setAttribute("cy", gap / 2); dot.setAttribute("r", +clamp(1 / px, 0.3, 40).toFixed(3)); }
      const r = dots.querySelector("rect.ck-dotfill") || dots.querySelector("rect");
      if (r) { r.setAttribute("x", v[0]); r.setAttribute("y", v[1]); r.setAttribute("width", v[2]); r.setAttribute("height", v[3]); }
      // 多选高亮
      const a = this.o.attr;
      svg.querySelectorAll(`[${a}]`).forEach((n) => n.classList.toggle("ck-sel", this.sel.has(n.getAttribute(a))));
    }
    setView(v) {
      const svg = this.svg(); if (!svg) return;
      this.lastSet = fmt(v); svg.setAttribute("viewBox", this.lastSet); this.view = v;
      this.decorate(svg, v); this.drawMini();
    }
    // 动画切换视野（系统设置了“减少动态效果”时直接跳过去）
    animateTo() {
      const from = this.view;
      this.apply();
      const to = this.view, token = {};
      if (!from || !to || reducedMotion() || typeof root.requestAnimationFrame !== "function") return;
      this.anim = token;
      const t0 = Date.now(), D = 180;
      this.setView(from);
      const step = () => {
        if (this.anim !== token) return;                   // 期间编辑器重画或又点了按钮：放弃这次动画
        const k = Math.min(1, (Date.now() - t0) / D), e = 1 - Math.pow(1 - k, 3);
        if (k >= 1) { this.anim = null; this.apply(); return; }
        this.setView(from.map((a, i) => a + (to[i] - a) * e));
        root.requestAnimationFrame(step);
      };
      root.requestAnimationFrame(step);
    }
    zoomBy(f, at, animate) {
      if (!this.fit) return;
      this.ensureZ();
      const z0 = this.z.z, z1 = clamp(z0 * f, ZMIN, ZMAX);
      if (z1 === z0) return;
      if (at) { this.z.cx = at.x + (this.z.cx - at.x) * z0 / z1; this.z.cy = at.y + (this.z.cy - at.y) * z0 / z1; }
      this.z.z = z1;
      if (animate) this.animateTo(); else this.apply();
    }
    fitView(animate) { this.z = null; if (animate) this.animateTo(); else this.apply(); }
    panPx(dx, dy) {
      const svg = this.svg(); if (!svg || !this.view) return;
      this.ensureZ();
      const r = rectOf(svg), k = r && r.width ? this.view[2] / r.width : 1;
      this.z.cx -= dx * k; this.z.cy -= dy * k;
      this.apply();
    }
    centerAt(x, y) { if (!this.fit) return; this.ensureZ(); this.z.cx = x; this.z.cy = y; this.apply(); }

    // ---------------------------------------------------------------- 小地图
    miniBox() {
      const f = this.fit, v = this.view || f;
      const x0 = Math.min(f[0], v[0]), y0 = Math.min(f[1], v[1]);
      const x1 = Math.max(f[0] + f[2], v[0] + v[2]), y1 = Math.max(f[1] + f[3], v[1] + v[3]);
      const pad = Math.max(x1 - x0, y1 - y0) * 0.04;
      return [x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad];
    }
    drawMini() {
      if (!this.fit || !this.p.minimap) return;
      // 整张图都看得见时不用小地图（窄窗口里它会压住第一层）；放大、拖动后才出现
      const f0 = this.fit, v0 = this.view || f0, e0 = f0[2] * 0.002;
      this.minimap.classList.toggle("ck-whole", v0[0] <= f0[0] + e0 && v0[1] <= f0[1] + e0 && v0[0] + v0[2] >= f0[0] + f0[2] - e0 && v0[1] + v0[3] >= f0[1] + f0[3] - e0);
      const s = this.miniSvg, mb = this.miniBox();
      s.setAttribute("viewBox", fmt(mb));
      s.textContent = "";
      const sw = mb[2] / 160;
      s.append(svgNode("rect", { x: this.fit[0], y: this.fit[1], width: this.fit[2], height: this.fit[3], class: "ck-mini-page" }));
      let nodes = [];
      try { nodes = this.o.nodes ? this.o.nodes() || [] : []; } catch (e) { nodes = []; }
      nodes.forEach((n) => {
        if (![n.x, n.y, n.w, n.h].every(Number.isFinite)) return;
        s.append(svgNode("rect", { x: n.x, y: n.y, width: Math.max(n.w, sw * 3), height: Math.max(n.h, sw * 3), rx: Math.min(n.w, n.h) * 0.2,
          class: "ck-mini-node" + (this.sel.has(String(n.id)) ? " on" : "") }));
      });
      const v = this.view || this.fit;
      s.append(svgNode("rect", { x: v[0], y: v[1], width: v[2], height: v[3], class: "ck-mini-view", "stroke-width": sw * 1.5 }));
    }
    miniDown(ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      ev.preventDefault();
      const go = (e) => { const p = toUser(this.miniSvg, e.clientX, e.clientY); this.centerAt(p.x, p.y); };
      go(ev);
      this.track((e) => go(e), () => {});
    }

    // ---------------------------------------------------------------- 指针：平移、框选、多选拖动
    listen() {
      const h = this.host;
      h.addEventListener("pointerdown", (ev) => this.down(ev), true);
      // 拖动、框选结束后浏览器会补发一次 click：只吞掉紧跟着的、落在图上的那一次
      h.addEventListener("click", (ev) => {
        const svg = this.svg();
        if (this.suppress && Date.now() < this.suppress && svg && svg.contains(ev.target)) { ev.stopPropagation(); ev.preventDefault(); }
        this.suppress = false;
      }, true);
      h.addEventListener("pointerenter", () => { this.hover = true; });
      h.addEventListener("pointerleave", () => { this.hover = false; });
      h.addEventListener("wheel", (ev) => {
        if (!(ev.ctrlKey || ev.metaKey)) return;          // 普通滚轮照常滚动页面；⌘/Ctrl + 滚轮、触控板捏合缩放
        const svg = this.svg(); if (!svg || !this.fit) return;
        ev.preventDefault();
        this.zoomBy(Math.exp(-clamp(ev.deltaY, -60, 60) * 0.01), toUser(svg, ev.clientX, ev.clientY), false);
      }, { passive: false });
      // Safari / 桌面窗口（WebKit）的触控板捏合
      let g0 = 1;
      h.addEventListener("gesturestart", (ev) => { ev.preventDefault(); g0 = 1; });
      h.addEventListener("gesturechange", (ev) => {
        ev.preventDefault();
        const svg = this.svg(); if (!svg || !ev.scale) return;
        this.zoomBy(ev.scale / g0, toUser(svg, ev.clientX, ev.clientY), false); g0 = ev.scale;
      });
      if (typeof root.ResizeObserver === "function") {
        let w = -1;
        new root.ResizeObserver(() => {
          const cw = innerWidth(h);
          if (cw && cw !== w) { w = cw; if (this.o.viewport && this.fit) this.apply(); }
        }).observe(h);
      }
    }
    track(move, up) {
      const mv = (e) => move(e);
      const fin = (e) => {
        document.removeEventListener("pointermove", mv); document.removeEventListener("pointerup", fin); document.removeEventListener("pointercancel", fin);
        this.host.classList.remove("ck-grabbing");
        up(e);
      };
      document.addEventListener("pointermove", mv); document.addEventListener("pointerup", fin); document.addEventListener("pointercancel", fin);
    }
    nodeAt(t) {
      const n = t && t.closest ? t.closest(`[${this.o.attr}]`) : null;
      return n ? n.getAttribute(this.o.attr) : null;
    }
    isBg(t, svg) {
      if (this.o.isBackground) return !!this.o.isBackground(t);
      return t === svg || !!(t && t.closest && t.closest("[data-ck-bg],[data-bg],.ck-dots"));
    }
    down(ev) {
      const svg = this.svg();
      if (!svg || !svg.contains(ev.target)) return;
      this.suppress = false;
      const can = this.o.canSelect ? this.o.canSelect() : true;
      if (ev.button === 1 || (ev.button === 0 && (this.hand || this.space))) {   // 平移
        ev.preventDefault(); ev.stopPropagation();
        let x = ev.clientX, y = ev.clientY, moved = false;
        this.host.classList.add("ck-grabbing");
        this.track((e) => { this.panPx(e.clientX - x, e.clientY - y); x = e.clientX; y = e.clientY; moved = true; },
          () => { if (moved) this.suppressClick(); });
        return;
      }
      if (ev.button !== undefined && ev.button !== 0) return;
      if (!can) return;
      const id = this.nodeAt(ev.target);
      if (id !== null) {
        if (this.sel.size > 1 && this.sel.has(id) && this.o.move && !(this.o.noDrag && ev.target.closest && ev.target.closest(this.o.noDrag))) {
          ev.preventDefault(); ev.stopPropagation();
          this.groupDrag(ev, svg, id);
        } else if (this.sel.size) { this.sel.clear(); this.apply(); }
        return;
      }
      if (!this.isBg(ev.target, svg)) return;
      // 空白处：框选（不阻止编辑器自己的“点空白取消选中”）
      if (!ev.shiftKey && this.sel.size) { this.sel.clear(); this.apply(); }
      this.boxSelect(ev, svg);
    }
    groupDrag(ev, svg, id) {
      const start = {};
      (this.o.nodes() || []).forEach((n) => { if (this.sel.has(String(n.id))) start[n.id] = { x: n.x, y: n.y }; });
      const p0 = toUser(svg, ev.clientX, ev.clientY);
      let moved = false;
      this.host.classList.add("ck-grabbing");
      this.track((e) => {
        const p = toUser(svg, e.clientX, e.clientY);
        let dx = p.x - p0.x, dy = p.y - p0.y;
        if (!moved && Math.hypot(dx, dy) < 3) return;
        if (!moved) { moved = true; if (this.o.moveStart) this.o.moveStart(); }
        dx = this.snap(dx, e); dy = this.snap(dy, e);
        const map = {};
        Object.keys(start).forEach((k) => { map[k] = { x: start[k].x + dx, y: start[k].y + dy }; });
        this.o.move(map);
      }, () => {
        if (moved) { this.suppressClick(); if (this.o.moveEnd) this.o.moveEnd(true); return; }
        this.sel.clear();                                  // 只是点了一下：改成单选这个节点
        if (this.o.select) this.o.select([id]); else this.apply();
      });
    }
    boxSelect(ev, svg) {
      const hr = rectOf(this.host), sx = ev.clientX, sy = ev.clientY, add = !!ev.shiftKey;
      const p0 = toUser(svg, sx, sy);
      const before = new Set(this.sel);
      let on = false;
      const b = this.band;
      this.track((e) => {
        if (!on && Math.hypot(e.clientX - sx, e.clientY - sy) < 4) return;
        on = true;
        if (hr) {
          const sl = this.host.scrollLeft || 0, st = this.host.scrollTop || 0;
          b.style.left = (Math.min(sx, e.clientX) - hr.left + sl) + "px"; b.style.top = (Math.min(sy, e.clientY) - hr.top + st) + "px";
          b.style.width = Math.abs(e.clientX - sx) + "px"; b.style.height = Math.abs(e.clientY - sy) + "px";
          b.classList.remove("hidden");
        }
        this.pick(p0, toUser(svg, e.clientX, e.clientY), add ? before : null, false);
      }, (e) => {
        b.classList.add("hidden");
        if (!on) return;
        this.suppressClick();
        this.pick(p0, toUser(svg, e.clientX, e.clientY), add ? before : null, true);
      });
    }
    pick(a, c, keep, done) {
      const x0 = Math.min(a.x, c.x), x1 = Math.max(a.x, c.x), y0 = Math.min(a.y, c.y), y1 = Math.max(a.y, c.y);
      const ids = new Set(keep || []);
      (this.o.nodes() || []).forEach((n) => {
        if (n.x < x1 && n.x + n.w > x0 && n.y < y1 && n.y + n.h > y0) ids.add(String(n.id));   // 框碰到就算选中
      });
      this.sel = ids;
      if (!done) { const svg = this.svg(); if (svg && this.view) this.decorate(svg, this.view); this.drawMini(); return; }
      const list = [...ids];
      if (list.length === 1) this.sel.clear();                // 只框到一个：交给编辑器自己的单选（属性栏等）
      if (this.o.select) this.o.select(list); else this.apply();
    }
    suppressClick() { this.suppress = Date.now() + 400; }
    selected() { return [...this.sel]; }
    clearSelection() { if (this.sel.size) { this.sel.clear(); this.apply(); } }

    // ---------------------------------------------------------------- 撤销（快照）
    record() {
      if (!this.o.snapshot) return;
      try { this.undoStack.push(JSON.stringify(this.o.snapshot())); } catch (e) { return; }
      if (this.undoStack.length > 60) this.undoStack.shift();
      this.redoStack = [];
    }
    discard() { this.undoStack.pop(); }
    canUndo() { return this.o.undo ? true : this.undoStack.length > 0; }
    undo() {
      if (this.o.undo) { this.o.undo(); return; }
      if (!this.undoStack.length || !this.o.restore) return;
      this.redoStack.push(JSON.stringify(this.o.snapshot()));
      this.sel.clear();
      this.o.restore(JSON.parse(this.undoStack.pop()));
    }
    redo() {
      if (this.o.redo) { this.o.redo(); return; }
      if (!this.redoStack.length || !this.o.restore) return;
      this.undoStack.push(JSON.stringify(this.o.snapshot()));
      this.sel.clear();
      this.o.restore(JSON.parse(this.redoStack.pop()));
    }
    active() {
      if (!this.host.isConnected) return false;
      if (this.o.active && !this.o.active()) return false;
      return this.host.offsetParent !== null;          // 页面没显示时 offsetParent 为 null（测试环境里是 undefined）
    }
    // 焦点在页面别处（例如另一个面板的按钮）时不响应 Delete、撤销，免得误删
    inScope(t) {
      if (!t || t === document || t === document.body || t === document.documentElement || !t.nodeType) return true;
      if (this.host.contains(t)) return true;
      const sc = this.o.scope ? this.o.scope() : null;
      return !!(sc && sc.contains(t));
    }
    key(ev) {
      const k = ev.key, mod = ev.ctrlKey || ev.metaKey;
      if (k === " " || k === "Spacebar") {
        if (!this.hover || typing(ev.target)) return false;
        if (ev.type === "keydown") { ev.preventDefault(); if (!this.space) { this.space = true; this.syncButtons(); } }
        return true;
      }
      if (ev.type !== "keydown" || ev.defaultPrevented || typing(ev.target) || !this.inScope(ev.target)) return false;
      if (mod && (k === "z" || k === "Z") && (this.o.undo || this.o.snapshot)) { ev.preventDefault(); if (ev.shiftKey) this.redo(); else this.undo(); return true; }
      if (mod && (k === "y" || k === "Y") && (this.o.redo || this.o.snapshot)) { ev.preventDefault(); this.redo(); return true; }
      if ((k === "Delete" || k === "Backspace") && this.o.remove && !mod) {
        const ids = this.sel.size ? [...this.sel] : (this.o.current ? this.o.current() || [] : []);
        if (!ids.length) return false;
        ev.preventDefault(); this.sel.clear(); this.o.remove(ids); return true;
      }
      if (k === "Escape" && this.sel.size) { this.sel.clear(); this.apply(); }
      return false;
    }
  }

  function onKey(ev) {
    for (const k of kits) {
      if (ev.type === "keyup") { if ((ev.key === " " || ev.key === "Spacebar") && k.space) { k.space = false; k.syncButtons(); } continue; }
      if (k.active() && k.key(ev)) return;
    }
  }
  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("keydown", onKey);
    document.addEventListener("keyup", onKey);
  }

  function attach(host, opts) {
    if (!host) return null;
    if (host.__ckKit && kits.includes(host.__ckKit)) { Object.assign(host.__ckKit.o, opts || {}); return host.__ckKit; }
    const k = new Kit(host, opts);
    for (let i = kits.length - 1; i >= 0; i--) if (!kits[i].host.isConnected) kits.splice(i, 1);   // 页面重建后丢掉旧的
    kits.push(k);
    return k;
  }

  // 导出前：拿掉点阵（.ck-ui）、选中高亮，背景矩形和 viewBox 换回整张图；返回放回去的函数（figstyle.js 的 serialize 调用）
  function exportPrep(svg) {
    if (!svg || !svg.getAttribute || !svg.hasAttribute("data-ck-fit")) return null;
    const vb = svg.getAttribute("viewBox"), fit = svg.getAttribute("data-ck-fit"), kit = svg.__ckKit;
    const ui = [...svg.querySelectorAll(".ck-ui")].map((n) => { const p = n.parentNode, i = p ? [...p.childNodes].indexOf(n) : -1; return [n, p, i]; });
    ui.forEach(([n]) => n.remove());
    const sel = [...svg.querySelectorAll(".ck-sel")];
    sel.forEach((n) => n.classList.remove("ck-sel"));
    const bg = kit && kit.bgEl && kit.bgOrig && svg.contains(kit.bgEl) ? kit.bgEl : null;
    const bgNow = bg ? ["x", "y", "width", "height"].map((k) => bg.getAttribute(k)) : null;
    if (bg) ["x", "y", "width", "height"].forEach((k, i) => { if (kit.bgOrig[i] === null) bg.removeAttribute(k); else bg.setAttribute(k, kit.bgOrig[i]); });
    svg.setAttribute("viewBox", fit);
    svg.removeAttribute("data-ck-fit");
    return function restore() {
      svg.setAttribute("viewBox", vb); svg.setAttribute("data-ck-fit", fit);
      if (bg) ["x", "y", "width", "height"].forEach((k, i) => bg.setAttribute(k, bgNow[i]));
      ui.forEach(([n, p, i]) => { if (!p) return; const ref = p.childNodes[i] || null; if (ref) p.insertBefore(n, ref); else p.append(n); });
      sel.forEach((n) => n.classList.add("ck-sel"));
    };
  }

  root.CanvasKit = { attach, exportPrep, version: 1, _kits: kits };

  if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, {
    "画布": "Canvas",
    "放大（⌘/Ctrl + 滚轮或双指捏合也可缩放）": "Zoom in (⌘/Ctrl + scroll or pinch also zooms)",
    "缩小": "Zoom out",
    "适应画布：显示整张图": "Fit view: show the whole diagram",
    "吸附网格：拖动节点时对齐到 10 px 网格（按住 Alt 临时关闭）": "Snap to grid: dragged nodes align to a 10 px grid (hold Alt to turn off temporarily)",
    "显示 / 隐藏小地图": "Show / hide minimap",
    "拖动画布：打开后在空白处拖动来平移（也可以按住空格拖动，或用鼠标中键）": "Pan mode: drag empty space to pan (or hold Space and drag, or use the middle mouse button)",
    "小地图：点击或拖动，跳到那一块": "Minimap: click or drag to jump there",
    "小地图": "Minimap",
    "已撤销。": "Undone.",
  });
})(typeof window !== "undefined" ? window : globalThis);
