"use strict";
// 预设数据结构（文献常用的过程设定）、结构图示与故障可视化
//   SV.faultIcon(type)            故障类型的小图示（阶跃、漂移、方差变大……）
//   SV.faultGallery(...)          故障类型图示选择条（点图示即选中该故障）
//   SV.vizFigure(viz, title)      结构图示：相关热图 + 网络图 / 滞后依赖与 ACF / 廓线 / 密度 / 计数分布 / 分层框图 / 因果图
//   SV.faultView(sample, opts)    样本路径：在控段、故障起点 τ、故障窗口底色；受影响变量橙色，未受影响灰色
//   SV.corrPair(names, a, b)      故障前 / 故障后的相关热图
//   SV.datasetView(ds, out)       数据页预览里的“结构与故障”视图（模拟数据）
(function () {
  if (typeof document === "undefined" || typeof svgEl !== "function") return;
  const SV = window.SV = window.SV || {};
  const INK = "var(--ink)", MUTED = "var(--muted)", LINE = "var(--line)", OR = "var(--orange)", BAD = "var(--bad)",
        GR = "var(--green)", BLUE = "var(--info)";
  const en = () => typeof LANG !== "undefined" && LANG === "en";
  const T = (s) => (typeof tr === "function" ? tr(s) : s);

  function txt(x, y, s, attrs = {}) {
    const t = svgEl("text", Object.assign({ x, y }, attrs)); t.textContent = s; return t;
  }
  // 数学排版：$...$ 里写 LaTeX 子集，交给 MathText（mathtext.js）；没加载时退回纯文字
  const MT = () => (typeof MathText !== "undefined" && MathText ? MathText : null);
  const strip = (s) => String(s == null ? "" : s).replace(/\$([^$]*)\$/g, (_, m) => m.replace(/\\(mathrm|text)\{([^}]*)\}/g, "$2").replace(/\\([A-Za-z]+)/g, "$1").replace(/[{}]/g, ""));
  function mtxt(x, y, s, attrs = {}) {             // SVG 文字（真正的上下标，导出后仍然正确）
    const t = svgEl("text", Object.assign({ x, y }, attrs)), M = MT();
    if (M) M.svg(t, String(s)); else t.textContent = strip(s);
    return t;
  }
  function mhtml(node, s) {                         // HTML（先翻译再排版）
    const v = T(String(s == null ? "" : s)), M = MT();
    if (M) node.innerHTML = M.html(v); else node.textContent = strip(v);
    return node;
  }
  const mplain = (s) => { const M = MT(); return M ? M.plain(String(s)) : strip(s); };
  // 图下说明（在 SVG 外面，导出的图里没有这些句子）
  function cap(s, cls = "sv-cap") {
    const parts = (Array.isArray(s) ? s : [s]).map(x => T(String(x)));
    return mhtml(el("p", { class: cls, "data-noi18n": "" }), parts.join(en() ? " " : ""));
  }
  // 变量名的数学写法：x12 → x₁₂，F_A → F_A（正体下标），b0_hat → β̂₀
  const HAT = { b0_hat: "$\\hat{\\beta}_0$", b1_hat: "$\\hat{\\beta}_1$", sd_hat: "$\\hat{\\sigma}$", mean_hat: "$\\hat{\\mu}$", mid_hat: "$\\hat{\\mu}_{\\mathrm{mid}}$", x: "$x$" };
  function nameTex(nm) {
    const s = String(nm); let m;
    if (HAT[s]) return HAT[s];
    if ((m = /^([A-Za-z])(\d{1,3})$/.exec(s))) return `$${m[1]}_{${m[2]}}$`;
    if ((m = /^([A-Za-z]{1,2})_([A-Za-z0-9]{1,3})$/.exec(s))) return `$\\mathrm{${m[1]}}_{\\mathrm{${m[2]}}}$`;
    return s.replace(/\$/g, "");
  }
  const fx = (v, d = 2) => { const s = (+v).toFixed(d); return s === "-0.00" ? "0.00" : s; };
  let UID = 0;
  function arrowDefs(svg, list) {                   // 每张图自己的箭头（id 不和别的图冲突）
    const defs = svgEl("defs"), ids = {}; UID++;
    list.forEach(([key, col]) => { const id = `sv${key}${UID}`; ids[key] = id;
      const m = svgEl("marker", { id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto" });
      m.append(svgEl("path", { d: "M0,0 L10,5 L0,10 z", fill: col })); defs.append(m); });
    svg.append(defs); return ids;
  }
  function swatches(svg, xRight, y, items) {        // 图例：色块 + 短标签，从右往左排
    let x = xRight;
    items.slice().reverse().forEach(([col, label]) => {
      const w = 10 + label.length * (/[一-鿿]/.test(label) ? 10 : 5.6);
      svg.append(txt(x, y, label, { "text-anchor": "end", style: "font-size:10px" }));
      svg.append(svgEl("rect", { x: x - w - 12, y: y - 8, width: 9, height: 9, fill: col, "fill-opacity": 0.85 }));
      x -= w + 22;
    });
  }
  function style() {
    if ($("sv-style")) return;
    const s = el("style", { id: "sv-style" });
    s.textContent = `
.sv-gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:6px;margin:8px 0 4px}
.sv-fbtn{display:flex;flex-direction:column;align-items:center;gap:2px;padding:4px 4px 5px;font-size:11.5px;line-height:1.25;
  border:1px solid var(--line);border-radius:0;background:var(--surface);color:var(--ink);cursor:pointer;text-align:center}
.sv-fbtn svg{width:100%;height:30px}
.sv-fbtn:hover{border-color:var(--green2)}
.sv-fbtn.on{border-color:var(--green);background:var(--mint2);box-shadow:0 0 0 1px var(--green) inset}
.sv-fbtn[disabled]{opacity:.38;cursor:not-allowed}
.sv-wrap{display:grid;grid-template-columns:300px minmax(0,1fr);gap:16px;align-items:start}
@media (max-width:1099px){.sv-wrap{grid-template-columns:1fr}}
.sv-list{display:flex;flex-direction:column;gap:4px;max-height:760px;overflow:auto;padding-right:2px}
.sv-grp{font-size:12px;color:var(--muted);margin:8px 2px 2px}
.sv-card{display:flex;gap:8px;align-items:center;text-align:left;padding:5px 8px;border:1px solid var(--line);border-radius:0;background:var(--surface);cursor:pointer;font-size:13px}
.sv-card svg{width:54px;height:34px;flex:none}
.sv-card.on{border-color:var(--green);background:var(--mint2);box-shadow:0 0 0 1px var(--green) inset}
.sv-card small{display:block;color:var(--muted);font-size:11px}
.sv-refs{font-size:12px;color:var(--muted);margin:4px 0 8px;padding-left:18px}
.sv-refs li{margin:2px 0}
.sv-row{display:flex;gap:10px;flex-wrap:wrap}
.sv-row>div{flex:1 1 120px;min-width:110px}
.sv-two{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px}
.sv-note{font-size:12px;color:var(--muted);margin:2px 0 6px}
.sv-box{border:1px dashed var(--line);border-radius:0;padding:6px 10px;margin:8px 0}
.sv-box>summary{cursor:pointer;font-size:13px;font-weight:600;color:var(--dark)}
.sv-cap{font-size:12px;color:var(--muted);margin:2px 0 8px;line-height:1.55}
.sv-ed{display:flex;flex-direction:column;gap:6px;margin:6px 0 4px}
.sv-ed h5{margin:6px 0 0;font-size:12.5px;color:var(--dark)}
.sv-edrow{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:13px}
.sv-edrow input[type=number]{width:92px}
.sv-edrow select{width:auto;min-width:64px}
.sv-edrow .lab{min-width:150px}
.sv-eq{font-size:13px;padding:5px 9px;background:var(--mint2);border-radius:0;overflow-x:auto;line-height:1.7}
.sv-tag{display:inline-block;font-size:11px;font-weight:600;padding:0 7px;margin-left:8px;border-radius:0;background:var(--warning-bg);color:var(--warning-text)}
.sv-tag[hidden]{display:none}
svg .sv-hot{cursor:pointer}
svg .sv-hot:hover{opacity:.7}
`;
    document.head.append(s);
  }
  style();

  // ================================================================ 故障类型小图示
  function noise(n, seed) {
    let s = seed >>> 0; const out = [];
    for (let i = 0; i < n; i++) { s = (s * 1664525 + 1013904223) >>> 0; const u1 = (s + 1) / 4294967297; s = (s * 1664525 + 1013904223) >>> 0; const u2 = (s + 1) / 4294967297;
      out.push(Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2)); }
    return out;
  }
  const ICON_N = 44, ICON_TAU = 20;
  function iconSeries(type) {
    const n = ICON_N, k0 = ICON_TAU, e = noise(n, 7).map(v => v * 0.28), e2 = noise(n, 31).map(v => v * 0.28);
    const a = e.slice(), b = null;
    const after = (f) => { for (let i = k0; i < n; i++) a[i] = f(i - k0 + 1, i); };
    switch (type) {
      case "mean_shift": case "sparse_shift": after((k, i) => e[i] + 1.3); break;
      case "sd_scale": case "variance_scale": after((k, i) => e[i] * 2.6); break;
      case "meas_error": after((k, i) => e[i] + noise(n, 99)[i] * 0.55); break;
      case "drift": after((k, i) => e[i] + k * 0.07); break;
      case "quad_drift": after((k, i) => e[i] + (k / 12) ** 2 * 0.7); break;
      case "exp_drift": after((k, i) => e[i] + (Math.exp(k / 9) - 1) * 0.12); break;
      case "cyclic": after((k, i) => e[i] + Math.sin(2 * Math.PI * k / 8) * 1.0); break;
      case "sawtooth": after((k, i) => e[i] + (k % 2 ? 0.9 : -0.9)); break;
      case "spike": after((k, i) => e[i] + ([3, 9, 16, 21].includes(k) ? (k % 2 ? 2.1 : -2.1) : 0)); break;
      case "mixture": after((k, i) => e[i] + ([1, 2, 5, 6, 7, 11, 14, 15, 19, 22].includes(k) ? 1.4 : 0)); break;
      case "ar_change": { let x = 0; after((k, i) => { x = 0.88 * x + e[i] * 0.55; return x * 1.6; }); break; }
      case "shape_change": after((k, i) => e[i] * 0.8 + ([4, 13, 20].includes(k) ? (k % 2 ? 1.9 : -1.7) : 0)); break;
      case "corr_change": case "sequential": {
        const c = noise(n, 3).map(v => v * 0.3), x = c.map((v, i) => v + e[i] * 0.25), y = c.map((v, i) => v + e2[i] * 0.25 - 0.0);
        if (type === "corr_change") for (let i = k0; i < n; i++) y[i] = -c[i] + e2[i] * 0.25;
        else { for (let i = k0; i < n; i++) x[i] += 1.1; for (let i = k0 + 10; i < n; i++) y[i] += 1.1; }
        return { a: x.map(v => v + 0.9), b: y.map(v => v - 0.9) };
      }
      default: break;
    }
    return { a, b };
  }
  function faultIcon(type, opts = {}) {
    const W = opts.w || 96, H = opts.h || 32, P = 3;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-hidden": "true" });
    if (type === "profile_slope" || type === "profile_shape") {
      const xs = [...Array(12).keys()].map(i => i / 11);
      const f0 = type === "profile_slope" ? (x => 0.2 + 0.5 * x) : (x => 0.15 + 0.7 / (1 + Math.exp(-10 * (x - 0.5))));
      const f1 = type === "profile_slope" ? (x => 0.2 + 0.85 * x) : (x => f0(x) + 0.28 * Math.exp(-0.5 * ((x - 0.5) / 0.12) ** 2));
      const X = x => P + (W - 2 * P) * x, Y = v => H - P - (H - 2 * P) * v;
      const path = f => xs.map((x, i) => `${i ? "L" : "M"}${X(x).toFixed(1)},${Y(f(x)).toFixed(1)}`).join("");
      svg.append(svgEl("path", { d: path(f0), fill: "none", stroke: MUTED, "stroke-width": 1.4 }),
                 svgEl("path", { d: path(f1), fill: "none", stroke: OR, "stroke-width": 1.6 }));
      return svg;
    }
    const s = iconSeries(type), n = ICON_N, all = [...s.a, ...(s.b || [])];
    let lo = Math.min(...all), hi = Math.max(...all); if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    const X = i => P + (W - 2 * P) * i / (n - 1), Y = v => P + (H - 2 * P) * (1 - (v - lo) / (hi - lo));
    if (type !== "none") {
      svg.append(svgEl("rect", { x: X(ICON_TAU - 0.5), y: 0, width: W - X(ICON_TAU - 0.5), height: H, fill: OR, "fill-opacity": 0.1 }));
      svg.append(svgEl("line", { x1: X(ICON_TAU - 0.5), x2: X(ICON_TAU - 0.5), y1: 1, y2: H - 1, stroke: OR, "stroke-dasharray": "2 2", "stroke-width": 0.8 }));
    }
    const seg = (arr, a, b, col, w) => arr.slice(a, b).map((v, j) => `${j ? "L" : "M"}${X(a + j).toFixed(1)},${Y(v).toFixed(1)}`).join("");
    [[s.a, GR], [s.b, BLUE]].forEach(([arr, col]) => {
      if (!arr) return;
      const cut = type === "none" ? n : ICON_TAU;
      svg.append(svgEl("path", { d: seg(arr, 0, Math.min(n, cut + 1)), fill: "none", stroke: s.b ? col : MUTED, "stroke-width": 1.2 }));
      if (cut < n) svg.append(svgEl("path", { d: seg(arr, cut, n), fill: "none", stroke: s.b ? col : OR, "stroke-width": 1.4 }));
    });
    return svg;
  }
  SV.faultIcon = faultIcon;

  // 故障图示选择条。items: [{type, name, disabled, tip}]；onPick(type)
  function faultGallery(items, current, onPick) {
    const box = el("div", { class: "sv-gal", role: "listbox", "aria-label": "故障类型图示" });
    const btns = {};
    items.forEach(it => {
      const b = el("button", { type: "button", class: "sv-fbtn", title: it.tip || it.name, "data-ftype": it.type, role: "option" });
      b.append(faultIcon(it.type), el("span", {}, it.name));
      if (it.disabled) b.disabled = true;
      b.onclick = () => { set(it.type); onPick(it.type); };
      btns[it.type] = b; box.append(b);
    });
    function set(t) { Object.entries(btns).forEach(([k, b]) => { b.classList.toggle("on", k === t); b.setAttribute("aria-selected", k === t ? "true" : "false"); }); }
    set(current);
    box.set = set;
    box.disable = (fn) => Object.entries(btns).forEach(([k, b]) => { b.disabled = !!fn(k); });
    return box;
  }
  SV.faultGallery = faultGallery;

  // ================================================================ 结构图示
  // 图里只放变量名、滞后和系数这类短标签；解释性的句子都在图下的说明里（cap），导出的图保持干净。
  const heatColor = (v) => v == null ? "#f1f3f1"
    : v >= 0 ? `rgba(39,102,80,${(0.08 + Math.abs(v) * 0.82).toFixed(3)})` : `rgba(192,57,43,${(0.08 + Math.abs(v) * 0.82).toFixed(3)})`;

  // opts.onPair(i, j, v)：点格子改这一对变量的相关系数（只在数据页的预览里给）；opts.edited：[[i, j]] 改过的格子加黑框
  function heatmap(names, M, { size = 300, title, affected = [], edited = [], onPair } = {}) {
    const p = names.length, L = p > 14 ? 24 : 36, Tp = title ? 18 : 4, cell = Math.max(3, (size - L) / p);
    const W = L + cell * p + 4, H = Tp + L + cell * p + 4;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    if (title) svg.append(mtxt(L, 13, title, { class: "lbl", fill: INK }));
    const showNum = p <= 8, showLab = p <= 30, aff = new Set(affected);
    const tex = names.map(nameTex), pl = tex.map(mplain);
    for (let i = 0; i < p; i++) for (let j = 0; j < p; j++) {
      const v = M[i][j], x = L + j * cell, y = Tp + L + i * cell;
      const r = svgEl("rect", { x, y, width: cell, height: cell, fill: heatColor(v), stroke: "#fff", "stroke-width": p > 30 ? 0 : 0.6 });
      const tt = svgEl("title"); tt.textContent = `${pl[i]} × ${pl[j]}：${v == null ? "—" : v.toFixed(3)}`; r.append(tt);
      if (onPair && i !== j) { r.setAttribute("class", "sv-hot"); r.addEventListener("click", () => onPair(i, j, v)); }
      svg.append(r);
      if (showNum && v != null) {
        const t = txt(x + cell / 2, y + cell / 2 + 4, fx(v), { "text-anchor": "middle", style: `font-size:${Math.min(11, cell / 3.4)}px;fill:${Math.abs(v) > 0.55 ? "#fff" : "#4a564f"};pointer-events:none` });
        svg.append(t);
      }
    }
    (edited || []).forEach(([i, j]) => [[i, j], [j, i]].forEach(([a, b]) => {
      if (a < p && b < p) svg.append(svgEl("rect", { x: L + b * cell + 0.8, y: Tp + L + a * cell + 0.8, width: cell - 1.6, height: cell - 1.6, fill: "none", stroke: INK, "stroke-width": 1.6, "pointer-events": "none" }));
    }));
    if (showLab) tex.forEach((nm, i) => {
      const fs = Math.min(11.5, cell * 0.8), col = aff.has(names[i]) ? OR : MUTED;
      svg.append(mtxt(L - 3, Tp + L + i * cell + cell / 2 + fs / 3, nm, { "text-anchor": "end", style: `font-size:${fs}px;fill:${col}` }));
      svg.append(mtxt(0, 0, nm, { "text-anchor": "start", style: `font-size:${fs}px;fill:${col}`, transform: `translate(${L + i * cell + cell / 2 + fs / 3},${Tp + L - 3}) rotate(-90)` }));
    });
    return svg;
  }

  function network(names, M, { size = 300, affected = [], thr = 0.15, onPair } = {}) {
    const p = names.length, W = size, H = size, cx = W / 2, cy = H / 2, R = W / 2 - 30;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    const pos = names.map((_, i) => [cx + R * Math.cos(-Math.PI / 2 + 2 * Math.PI * i / p), cy + R * Math.sin(-Math.PI / 2 + 2 * Math.PI * i / p)]);
    const pl = names.map(n => mplain(nameTex(n)));
    const edges = [];
    for (let i = 0; i < p; i++) for (let j = i + 1; j < p; j++) { const v = M[i][j]; if (v != null && Math.abs(v) >= thr) edges.push([i, j, v]); }
    edges.sort((a, b) => Math.abs(a[2]) - Math.abs(b[2]));
    edges.forEach(([i, j, v]) => {
      const l = svgEl("line", { x1: pos[i][0], y1: pos[i][1], x2: pos[j][0], y2: pos[j][1], stroke: v >= 0 ? GR : BAD,
        "stroke-opacity": (0.25 + 0.7 * Math.abs(v)).toFixed(2), "stroke-width": (0.6 + 3.2 * Math.abs(v)).toFixed(2) });
      const tt = svgEl("title"); tt.textContent = `${pl[i]} — ${pl[j]}：ρ = ${v.toFixed(3)}`; l.append(tt);
      if (onPair) { l.setAttribute("class", "sv-hot"); l.addEventListener("click", () => onPair(i, j, v)); }
      svg.append(l);
    });
    const aff = new Set(affected), r = p > 20 ? 6 : p > 10 ? 9 : 13;
    names.forEach((nm, i) => {
      const a = aff.has(nm);
      svg.append(svgEl("circle", { cx: pos[i][0], cy: pos[i][1], r, fill: a ? "#fbf1e3" : "#fff", stroke: a ? OR : GR, "stroke-width": a ? 2 : 1.4 }));
      if (p <= 20) svg.append(mtxt(pos[i][0], pos[i][1] + 3.8, nameTex(nm), { "text-anchor": "middle", style: `font-size:${p > 10 ? 9 : 11}px;fill:${INK};pointer-events:none` }));
    });
    return svg;
  }

  // 滞后依赖图：x 行（或潜在过程 μ 行）+ 白噪声 a 行；AR 箭头指向 x_t（滞后 1 期在相邻时刻之间都画），MA 为紫色虚线。
  // 没有 AR / MA 时画 x_{t−1}, x_t, x_{t+1} 三个互不相连的节点，各自只由当期噪声决定。
  // opts.onCoef(kind, k)：点系数直接改（只在数据页的预览里给）。
  function lagDiagram(v, opts = {}) {
    const ar = (v.ar || []).map(Number), ma = (v.ma || []).map(Number), noise = !!v.noise;
    const p = ar.length, q = ma.length, indep = !p && !q;
    const K = indep ? 3 : Math.max(3, Math.max(p, q) + 1), last = K - 1;
    const offs = indep && !noise ? [-1, 0, 1] : [...Array(K).keys()].map(i => i - last);
    const sub = (o) => o === 0 ? "t" : o > 0 ? `t+${o}` : `t-${-o}`;
    const r = 20, ra = 16, colW = K > 5 ? 88 : 112, L = noise ? 66 : 46;
    const arcs = ar.map((c, k) => k >= 1 && Math.abs(c) > 1e-12 && last - (k + 1) >= 0);
    const kMax = arcs.reduce((m, on, k) => on ? k + 1 : m, 0);
    const arcH = (k) => 18 + 16 * (k - 1);
    const yX = 30 + (kMax >= 2 ? arcH(kMax) + 8 : 0) + r, aDx = noise ? -44 : 0, yA = noise ? yX + 74 : yX + 84, yO = yX + 148;
    const W = 2 * L + colW * last + (noise ? 44 : 0), H = (noise ? yO : yA) + r + 10;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    const ids = arrowDefs(svg, [["G", "#7b877e"], ["P", "#8e5ba8"], ["B", "#5d7fa3"]]);
    const cx = (i) => L + i * colW;
    const node = (x, y, label, col, rr = r) => {
      svg.append(svgEl("circle", { cx: x, cy: y, r: rr, fill: "#fff", stroke: col, "stroke-width": 1.5 }));
      svg.append(mtxt(x, y + 4.5, label, { "text-anchor": "middle", style: `font-size:${rr < r ? 11 : 12.5}px;fill:${INK}` }));
    };
    const line = (x1, y1, x2, y2, { r1 = r, r2 = r, col = "#7b877e", mk = "G", dash, w = 1.4 } = {}) => {
      const dx = x2 - x1, dy = y2 - y1, d = Math.hypot(dx, dy) || 1, ux = dx / d, uy = dy / d;
      svg.append(svgEl("line", { x1: x1 + ux * r1, y1: y1 + uy * r1, x2: x2 - ux * (r2 + 2), y2: y2 - uy * (r2 + 2), stroke: col, "stroke-width": w,
        "marker-end": `url(#${ids[mk]})`, "stroke-dasharray": dash || "none" }));
    };
    const label = (x, y, s, kind, k, col = INK) => {
      // 白色描边做底（paint-order），压在线上也看得清；导出后同样有效
      const t = mtxt(x, y, s, { "text-anchor": "middle", style: `font-size:11.5px;fill:${col};paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round` });
      if (opts.onCoef && kind) { t.setAttribute("class", "sv-hot"); t.addEventListener("click", () => opts.onCoef(kind, k)); }
      svg.append(t);
    };
    const base = noise ? "\\mu" : "x";
    offs.forEach((o, i) => node(cx(i), yX, `$${base}_{${sub(o)}}$`, GR));
    offs.forEach((o, i) => { node(cx(i) + aDx, yA, `$a_{${sub(o)}}$`, "#b9c3bc", ra); line(cx(i) + aDx, yA, cx(i), yX, { r1: ra }); });
    if (noise) offs.forEach((o, i) => {
      node(cx(i), yO, `$x_{${sub(o)}}$`, BLUE); node(cx(i) + 46, yO, `$\\varepsilon_{${sub(o)}}$`, "#b9c3bc", ra);
      line(cx(i), yX, cx(i), yO, { col: "#5d7fa3", mk: "B" }); line(cx(i) + 46, yO, cx(i), yO, { r1: ra, col: "#5d7fa3", mk: "B" });
    });
    // AR：滞后 1 期
    if (p >= 1 && Math.abs(ar[0]) > 1e-12) {
      for (let i = 1; i <= last; i++) line(cx(i - 1), yX, cx(i), yX);
      label((cx(last - 1) + cx(last)) / 2, yX - 8, `$\\phi_1 = ${fx(ar[0])}$`, "ar", 0);
    } else if (p >= 1) label((cx(last - 1) + cx(last)) / 2, yX - 8, "$\\phi_1 = 0$", "ar", 0, MUTED);
    if (v.ar_after && v.ar_after.length) label((cx(last - 1) + cx(last)) / 2, yX + 18, `$\\phi_1^{*} = ${fx(v.ar_after[0])}$`, null, 0, OR);
    // AR：滞后 k ≥ 2 期，画成 x 行上方指向 x_t 的弧
    ar.forEach((c, k) => {
      if (k === 0) return;
      const lag = k + 1, i0 = last - lag;
      if (i0 < 0) return;
      if (!arcs[k]) { label((cx(i0) + cx(last)) / 2, yX - r - 6 - (lag - 1) * 4, `$\\phi_{${lag}} = 0$`, "ar", k, MUTED); return; }
      const x1 = cx(i0) + 7, x2 = cx(last) - 7, y0 = yX - r + 2, h = arcH(lag), mx = (x1 + x2) / 2;
      svg.append(svgEl("path", { d: `M${x1},${y0} Q${mx},${y0 - 2 * h} ${x2},${y0}`, fill: "none", stroke: "#7b877e", "stroke-width": 1.3, "marker-end": `url(#${ids.G})` }));
      label(mx, y0 - h - 5, `$\\phi_{${lag}} = ${fx(c)}$`, "ar", k);
    });
    // MA：a_{t−j} → x_t（紫色虚线，系数 −θ_j）
    ma.forEach((c, j) => {
      const i0 = last - (j + 1);
      if (i0 < 0) return;
      const xa = cx(i0) + aDx, xb = cx(last);
      if (Math.abs(c) > 1e-12) line(xa, yA, xb, yX, { r1: ra, col: "#8e5ba8", mk: "P", dash: "4 3" });
      // 标签放在源节点后面第一个列间空隙里：不同滞后的标签各占一个空隙，不会叠在一起
      const fr = Math.min(0.5, (colW / 2 - aDx) / Math.max(xb - xa, 1)), lx = xa + (xb - xa) * fr, ly = yA + (yX - yA) * fr;
      label(lx, ly + 4, `$-\\theta_{${j + 1}} = ${fx(-c)}$`, "ma", j, Math.abs(c) > 1e-12 ? "#8e5ba8" : MUTED);
    });
    return svg;
  }

  function acfBars(acf, after) {
    const W = 380, H = 150, L = 40, R = 8, Tp = 10, B = 28, n = acf.length;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    const X = k => L + (W - L - R) * (k + 0.5) / n, Y = v => Tp + (H - Tp - B) * (1 - (v + 1) / 2);
    svg.append(svgEl("rect", { x: L, y: Tp, width: W - L - R, height: H - Tp - B, fill: "#fff", stroke: "#dfe5e0" }));
    [-1, -0.5, 0, 0.5, 1].forEach(v => { svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: v === 0 ? "#b9c3bc" : "#eef2ef" }));
      svg.append(txt(L - 4, Y(v) + 4, v.toFixed(1), { "text-anchor": "end" })); });
    const bw = (W - L - R) / n * (after ? 0.32 : 0.5);
    acf.forEach((v, k) => { if (v == null) return;
      svg.append(svgEl("rect", { x: after ? X(k) - bw - 1 : X(k) - bw / 2, y: Math.min(Y(v), Y(0)), width: bw, height: Math.abs(Y(v) - Y(0)), fill: GR, "fill-opacity": 0.85 })); });
    if (after) after.forEach((v, k) => { if (v == null) return;
      svg.append(svgEl("rect", { x: X(k) + 1, y: Math.min(Y(v), Y(0)), width: bw, height: Math.abs(Y(v) - Y(0)), fill: OR, "fill-opacity": 0.85 })); });
    [0, 5, 10, 15].forEach(k => { if (k < n) svg.append(txt(X(k), H - 14, k, { "text-anchor": "middle" })); });
    svg.append(mtxt((L + W - R) / 2, H - 1, en() ? "Lag $k$" : "滞后 $k$", { "text-anchor": "middle", style: "font-size:10.5px" }));
    svg.append(mtxt(0, 0, "$\\rho_k$", { "text-anchor": "middle", style: "font-size:11px", transform: `translate(11,${(Tp + H - B) / 2}) rotate(-90)` }));
    if (after) swatches(svg, W - R - 4, Tp + 13, [[GR, en() ? "before" : "故障前"], [OR, en() ? "after" : "故障后"]]);
    return svg;
  }

  function linesPlot({ x, lines, xlab = "", band, height = 200 }) {
    // lines: [{y, color, width, dash, label, opacity}]；label 可以含 $...$
    const W = 380, H = height, L = 40, R = 10, Tp = 8, B = 28;
    const all = lines.flatMap(l => l.y).filter(Number.isFinite).concat(band ? band.flatMap(b => [b.lo, b.hi].flat()) : []).filter(Number.isFinite);
    let lo = Math.min(...all), hi = Math.max(...all); if (hi - lo < 1e-12) { hi += 1; lo -= 1; }
    const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    const x0 = Math.min(...x), x1 = Math.max(...x);
    const X = v => L + (W - L - R) * (x1 === x0 ? 0.5 : (v - x0) / (x1 - x0)), Y = v => Tp + (H - Tp - B) * (1 - (v - lo) / (hi - lo));
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    svg.append(svgEl("rect", { x: L, y: Tp, width: W - L - R, height: H - Tp - B, fill: "#fff", stroke: "#dfe5e0" }));
    for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4;
      svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
      svg.append(txt(L - 4, Y(v) + 4, Math.abs(hi - lo) < 0.5 ? v.toFixed(3) : v.toFixed(1), { "text-anchor": "end" })); }
    [x0, (x0 + x1) / 2, x1].forEach(v => svg.append(txt(X(v), H - 15, +v.toFixed(2), { "text-anchor": "middle" })));
    if (xlab) svg.append(mtxt((L + W - R) / 2, H - 1, xlab, { "text-anchor": "middle", style: "font-size:10.5px" }));
    (band || []).forEach(b => {
      const up = x.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(b.hi[i]).toFixed(1)}`).join("");
      const dn = x.map((v, i) => `L${X(x[x.length - 1 - i]).toFixed(1)},${Y(b.lo[x.length - 1 - i]).toFixed(1)}`).join("");
      svg.append(svgEl("path", { d: up + dn + "Z", fill: b.color, "fill-opacity": 0.12, stroke: "none" }));
    });
    lines.forEach(l => {
      const d = l.y.map((v, i) => `${i ? "L" : "M"}${X(x[i]).toFixed(1)},${Y(v).toFixed(1)}`).join("");
      svg.append(svgEl("path", { d, fill: "none", stroke: l.color, "stroke-width": l.width || 1.6, "stroke-dasharray": l.dash || "none", "stroke-opacity": l.opacity ?? 1 }));
      if (l.dots) l.y.forEach((v, i) => svg.append(svgEl("circle", { cx: X(x[i]), cy: Y(v), r: 2.2, fill: l.color, "fill-opacity": l.opacity ?? 1 })));
    });
    const leg = lines.filter(l => l.label);
    leg.forEach((l, i) => { const y = Tp + 14 + i * 14;
      svg.append(svgEl("line", { x1: L + 8, x2: L + 26, y1: y - 4, y2: y - 4, stroke: l.color, "stroke-width": 2, "stroke-dasharray": l.dash || "none" }));
      svg.append(mtxt(L + 30, y, l.label, { style: "font-size:10px" })); });
    return svg;
  }

  function pmfBars(v) {
    const W = 380, H = 190, L = 40, R = 10, Tp = 10, B = 28, ks = v.k, n = ks.length;
    const hi = Math.max(...v.ic, ...(v.oc || [0])) * 1.1 || 1;
    const X = i => L + (W - L - R) * (i + 0.5) / n, Y = p => Tp + (H - Tp - B) * (1 - p / hi);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    svg.append(svgEl("rect", { x: L, y: Tp, width: W - L - R, height: H - Tp - B, fill: "#fff", stroke: "#dfe5e0" }));
    const bw = (W - L - R) / n * (v.oc ? 0.4 : 0.7);
    v.ic.forEach((p, i) => svg.append(svgEl("rect", { x: X(i) - (v.oc ? bw : bw / 2), y: Y(p), width: bw, height: Y(0) - Y(p), fill: GR, "fill-opacity": 0.85 })));
    if (v.oc) v.oc.forEach((p, i) => svg.append(svgEl("rect", { x: X(i), y: Y(p), width: bw, height: Y(0) - Y(p), fill: OR, "fill-opacity": 0.85 })));
    const step = Math.max(1, Math.ceil(n / 8));
    ks.forEach((k, i) => { if (i % step === 0) svg.append(txt(X(i), H - 15, k, { "text-anchor": "middle" })); });
    svg.append(mtxt((L + W - R) / 2, H - 1, en() ? (v.label_en || "Count") : (v.label_zh || ""), { "text-anchor": "middle", style: "font-size:10.5px" }));
    swatches(svg, W - R - 4, Tp + 13, v.oc ? [[GR, en() ? "in control" : "在控"], [OR, en() ? "after fault" : "故障后"]] : [[GR, en() ? "in control" : "在控"]]);
    return svg;
  }

  function graphView(v) {
    // 因果图 / 分层框图（只读）：节点位置用服务器给的分层布局，分层框图再加每层的底框
    const pos = {};
    if (v.kind === "layers") {
      const colW = 150, rowH = 52;
      v.layers.forEach((ly, c) => ly.vars.forEach((nm, r) => { pos[nm] = { x: 70 + c * colW, y: 64 + r * rowH }; }));
    } else Object.entries(v.layout || {}).forEach(([k, p]) => { pos[k] = { x: p.x, y: p.y }; });
    const ps = Object.values(pos), R = v.kind === "layers" ? 18 : 22;
    const minX = Math.min(...ps.map(p => p.x)) - 60, maxX = Math.max(...ps.map(p => p.x)) + 60;
    const minY = Math.min(...ps.map(p => p.y)) - 52, maxY = Math.max(...ps.map(p => p.y)) + 40;
    const svg = svgEl("svg", { viewBox: `${minX} ${minY} ${maxX - minX} ${maxY - minY}`, role: "img" });
    svg.append(svgEl("rect", { x: minX, y: minY, width: maxX - minX, height: maxY - minY, fill: "#fff" }));
    const ids = arrowDefs(svg, [["G", "#8a958d"], ["O", "#bd8351"]]);
    if (v.kind === "layers") v.layers.forEach((ly, c) => {
      const xs = ly.vars.map(n => pos[n]);
      const x = xs[0].x - 56, y = minY + 22, h = Math.max(...xs.map(p => p.y)) - y + 34;
      svg.append(svgEl("rect", { x, y, width: 112, height: h, rx: 10, fill: "var(--mint2)", stroke: "#cfdcd3" }));
      svg.append(txt(x + 56, minY + 16, en() ? ly.name_en : ly.name_zh, { "text-anchor": "middle", style: `font-size:12px;font-weight:600;fill:${INK}` }));
    });
    const onset = v.onset || {}, roots = new Set(v.roots || []), sensor = v.mode === "sensor";
    const hot = (e) => !sensor && onset[e.from] !== undefined && onset[e.to] !== undefined && !roots.has(e.to);
    (v.edges || []).forEach(e => {
      const a = pos[e.from], b = pos[e.to]; if (!a || !b) return;
      const h = hot(e), col = h ? "#bd8351" : "#8a958d", mk = `url(#${h ? ids.O : ids.G})`;
      if (e.from === e.to) {
        if (v.kind === "layers") return;                     // 分层框图里省略各变量自身的滞后项（见图下说明）
        svg.append(svgEl("path", { d: `M${a.x - 8},${a.y - R + 2} C${a.x - 26},${a.y - R - 30} ${a.x + 26},${a.y - R - 30} ${a.x + 8},${a.y - R + 2}`, fill: "none", stroke: col, "stroke-width": 1.1, "stroke-dasharray": "4 3", "marker-end": mk }));
        return;
      }
      const dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy) || 1, ux = dx / L, uy = dy / L;
      const lag = (e.lag || 0) > 0, off = lag ? 18 : 0, cx = (a.x + b.x) / 2 - uy * off, cy = (a.y + b.y) / 2 + ux * off;
      svg.append(svgEl("path", { d: `M${a.x + ux * R},${a.y + uy * R} Q${cx},${cy} ${b.x - ux * (R + 2)},${b.y - uy * (R + 2)}`, fill: "none", stroke: col, "stroke-width": h ? 2.2 : 1.3, "stroke-dasharray": lag ? "5 3" : "none", "marker-end": mk }));
    });
    Object.entries(pos).forEach(([nm, p]) => {
      const isRoot = roots.has(nm), hit = onset[nm] !== undefined && !isRoot;
      const g = svgEl("g");
      g.append(svgEl("circle", { cx: p.x, cy: p.y, r: R, fill: isRoot ? "#fdecea" : hit ? "#fbf1e3" : "#fff", stroke: isRoot ? BAD : hit ? OR : GR, "stroke-width": isRoot || hit ? 2 : 1.4 }));
      const tex = nameTex(nm), lab = tex !== nm ? tex : (nm.length > 6 ? nm.slice(0, 5) + "…" : nm);
      g.append(mtxt(p.x, p.y + 4, lab, { "text-anchor": "middle", style: `font-size:${v.kind === "layers" ? 11 : 12.5}px;fill:${INK}` }));
      if (isRoot) g.append(txt(p.x, p.y - R - 4, sensor ? (en() ? "sensor fault" : "传感器故障") : (en() ? "root cause" : "根因"), { "text-anchor": "middle", style: `font-size:10px;font-weight:600;fill:${BAD}` }));
      else if (hit) g.append(mtxt(p.x + R - 2, p.y - R + 2, `$t = ${onset[nm]}$`, { "text-anchor": "start", style: `font-size:9.5px;fill:${OR}` }));
      const tt = svgEl("title"); tt.textContent = (v.labels && v.labels[nm] ? `${nm}：${v.labels[nm]}` : nm) + (onset[nm] !== undefined ? `，自 t=${onset[nm]} 起受故障影响` : ""); g.append(tt);
      svg.append(g);
    });
    return svg;
  }

  // 结构图示 → 一个或几个 figure（标题 + 导出菜单）+ 图下说明。
  // opts.onPair / opts.onCoef：数据页预览里点图直接编辑结构（见 makeEditor）
  function vizFigure(v, title = "结构图示", opts = {}) {
    const box = el("div", { class: "sv-viz" });
    if (!v) return box;
    const caps = [];
    if (v.kind === "corr") {
      const two = el("div", { class: "sv-two" });
      if (v.matrix_after) {
        two.append(figure("故障前的相关矩阵", heatmap(v.names, v.matrix, { affected: v.affected, edited: v.edited, onPair: opts.onPair })),
                   figure("故障后的相关矩阵", heatmap(v.names, v.matrix_after, { affected: v.affected })));
      } else {
        two.append(figure(title + "：相关热图", heatmap(v.names, v.matrix, { affected: v.affected, edited: v.edited, onPair: opts.onPair })),
                   figure(title + "：相关网络图", network(v.names, v.matrix, { affected: v.affected, onPair: opts.onPair })));
        caps.push(en() ? "Network edges: $|\\rho| \\ge 0.15$; green positive, red negative, thicker means stronger."
                       : "网络图只画 $|\\rho| \\ge 0.15$ 的边：绿色为正相关、红色为负相关，线越粗相关越强。");
      }
      box.append(two);
      if (v.affected && v.affected.length && v.affected.length < v.names.length)
        caps.push((en() ? "Orange marks the variables hit by the fault: " : "橙色标出的是故障作用的变量：") + v.affected.map(nameTex).join("、") + "。");
      if ((v.edited || []).length) caps.push(en() ? "Cells with a black frame are the correlations you edited." : "黑框标出的是你改过的相关系数。");
      if (opts.onPair) caps.push(en() ? "Click a cell or an edge to edit that correlation." : "点热图的格子或网络图的连线，可以直接改这一对变量的相关系数。");
    } else if (v.kind === "ts") {
      const ar = v.ar || [], ma = v.ma || [], wide = Math.max(ar.length, ma.length) >= 4;
      const two = el("div", { class: wide ? "" : "sv-two" });
      two.append(figure(title + "：滞后依赖图", lagDiagram(v, { onCoef: opts.onCoef })), figure(title + "：自相关函数", acfBars(v.acf, v.acf_after)));
      box.append(two);
      if (!ar.length && !ma.length) caps.push(en() ? "Independent over time: $x_t$ depends only on the current noise $a_t$; there are no arrows between time points."
                                              : "各时刻相互独立：$x_t$ 只由当期噪声 $a_t$ 决定，不同时刻之间没有箭头。");
      else caps.push(en() ? "Solid arrows: autoregressive terms ($\\phi_k$ from $x_{t-k}$ to $x_t$); purple dashed: moving-average terms ($-\\theta_j$ from $a_{t-j}$); $a_t$ is white noise; the mean $\\mu$ is omitted."
                          : "实线箭头：自回归项（系数 $\\phi_k$，从 $x_{t-k}$ 指向 $x_t$）；紫色虚线：移动平均项（系数 $-\\theta_j$，从 $a_{t-j}$ 指向 $x_t$）；$a_t$ 为白噪声，图中省略均值 $\\mu$。");
      if (v.noise) caps.push(en() ? "$\\mu_t$ is the latent autocorrelated process; the observation is $x_t = \\mu_t + \\varepsilon_t$ with independent error $\\varepsilon_t$."
                                  : "$\\mu_t$ 是潜在的自相关过程，观测值 $x_t=\\mu_t+\\varepsilon_t$ 再叠加独立误差 $\\varepsilon_t$。");
      if (v.ar_after) caps.push(en() ? "Orange $\\phi_1^{*}$: the lag-1 coefficient after the fault ($t \\ge \\tau$); orange bars: the ACF after the fault."
                                     : "橙色 $\\phi_1^{*}$ 是故障后（$t \\ge \\tau$）滞后 1 期的系数；右图橙色柱为故障后的自相关。");
      caps.push(en() ? "Right: theoretical autocorrelation $\\rho_k$ at lag $k$." : "右图：理论自相关 $\\rho_k$（滞后 $k$ 期）。");
      if (v.edited && v.marginal_sd != null) caps.push((en() ? "Edited structure: " : "结构已编辑：") + (v.custom_desc || "") + (en() ? "; marginal SD " : "；边际标准差 ") + `$\\sigma_x \\approx ${(+v.marginal_sd).toFixed(3)}$。`);
      if (opts.onCoef) caps.push(en() ? "Click a coefficient in the diagram to edit it." : "点图里的系数可以直接修改。");
    } else if (v.kind === "density") {
      const lines = [{ y: v.normal, color: "#9aa39d", dash: "5 3", width: 1.3, label: en() ? "standard normal" : "标准正态" }, { y: v.pdf, color: GR, width: 2, label: en() ? "this distribution" : "本分布（标准化）" }];
      box.append(figure(title + "：密度与正态对比", linesPlot({ x: v.z, lines, xlab: "$(x-\\mu)/\\sigma$", height: 190 })));
    } else if (v.kind === "pmf") {
      box.append(figure(title + "：计数分布", pmfBars(v)));
      if (v.oc) caps.push(en() ? "Orange: the distribution once the fault reaches its full size $\\delta$." : "橙色为故障达到满幅 $\\delta$ 时的分布。");
    } else if (v.kind === "profile") {
      const lines = (v.samples || []).map(y => ({ y, color: "#9aa39d", width: 0.9, opacity: 0.7, dots: true }));
      lines.push({ y: v.ic, color: GR, width: 2.2, label: en() ? "in-control mean profile" : "在控廓线（均值）" });
      const band = [{ lo: v.ic.map(y => y - 2 * v.sigma), hi: v.ic.map(y => y + 2 * v.sigma), color: GR }];
      if (v.oc) { lines.push({ y: v.oc, color: OR, width: 2.2, dash: "6 3", label: en() ? "after the fault" : "故障后" });
        if (v.oc_sd && v.oc_sd !== v.sigma) band.push({ lo: v.oc.map(y => y - 2 * v.oc_sd), hi: v.oc.map(y => y + 2 * v.oc_sd), color: OR }); }
      (v.rows || []).forEach(r => lines.push({ y: r.y, color: r.after ? OR : "#5f6b66", width: 1, opacity: 0.9, dots: true }));
      box.append(figure(title + "：廓线形状", linesPlot({ x: v.x, lines, band, xlab: "$x$", height: 210 })));
      caps.push((en() ? "Shaded band: $\\pm 2\\sigma$ around the mean profile; grey dots: a few simulated profiles."
                      : "底色为在控廓线 $\\pm 2\\sigma$ 的范围；灰色点线是几条随机廓线。") + (v.oc && v.oc_label_zh && v.oc_label_zh !== "故障后" && !en() ? `橙色虚线为${v.oc_label_zh}的廓线。` : ""));
    } else if (v.kind === "layers" || v.kind === "dag") {
      box.append(figure(title + (v.kind === "layers" ? "：分层过程框图" : "：因果图"), graphView(v)));
      caps.push("实线：同期影响；虚线：滞后一期以上的影响。");
      if (v.kind === "layers") caps.push("各变量自身的滞后（自回归）项没有画出。");
      if ((v.roots || []).length) caps.push("红圈是故障根因，橙色是受影响的下游变量和传播路径（数字为开始受影响的时刻）。");
    }
    if (v.note_zh) caps.push(pickLang(v, "note_zh"));
    if (v.custom_desc && v.kind !== "ts") caps.push((en() ? "Edited structure: " : "结构已编辑：") + v.custom_desc);
    if (caps.length) box.append(cap(caps));
    return box;
  }
  SV.vizFigure = vizFigure;
  SV.heatmap = heatmap;
  SV.lagDiagram = lagDiagram;
  SV.nameTex = nameTex;

  // ================================================================ 故障视图：样本路径
  // s: {t, vars, series, ic, tau, onset, total_vars}
  function faultPaths(s, { height = 64, showIc = true } = {}) {
    const names = s.vars || Object.keys(s.series || {}), k = names.length, W = 760, PH = height + 22;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${k * PH + 16}`, role: "img" });
    const t = s.t, n = t.length, onset = s.onset || {}, tau = s.tau;
    const tMin = t[0], tMax = t[n - 1];
    const X = (tt) => 50 + (W - 58) * (tMax === tMin ? 0 : (tt - tMin) / (tMax - tMin));
    names.forEach((nm, idx) => {
      const ys = s.series[nm], ic = showIc && s.ic ? s.ic[nm] : null;
      const all = ys.concat(ic || []).filter(Number.isFinite);
      let lo = Math.min(...all), hi = Math.max(...all); if (hi - lo < 1e-12) { hi += 1; lo -= 1; }
      const y0 = idx * PH, T0 = y0 + 18, B0 = y0 + 18 + height;
      const Y = v => T0 + (B0 - T0) * (1 - (v - lo) / (hi - lo));
      svg.append(svgEl("rect", { x: 50, y: T0, width: W - 58, height: B0 - T0, fill: "#fff", stroke: "#dfe5e0" }));
      const on = onset[nm], hit = on !== undefined && on <= tMax;
      if (tau && tau <= tMax) {
        svg.append(svgEl("rect", { x: X(tau), y: T0, width: W - 8 - X(tau), height: B0 - T0, fill: OR, "fill-opacity": hit ? 0.1 : 0.04 }));
        svg.append(svgEl("line", { x1: X(tau), x2: X(tau), y1: T0, y2: B0, stroke: OR, "stroke-dasharray": "4 3" }));
      }
      if (hit && on !== tau) svg.append(svgEl("line", { x1: X(on), x2: X(on), y1: T0, y2: B0, stroke: BAD, "stroke-dasharray": "2 2" }));
      const path = (arr, a, b) => { let d = ""; for (let i = a; i < b; i++) { if (!Number.isFinite(arr[i])) continue; d += `${d ? "L" : "M"}${X(t[i]).toFixed(1)},${Y(arr[i]).toFixed(1)}`; } return d; };
      if (ic) svg.append(svgEl("path", { d: path(ic, 0, n), fill: "none", stroke: "#a9b3ad", "stroke-width": 1, "stroke-dasharray": "3 2" }));
      let cut = n; if (hit) { cut = t.findIndex(v => v >= on); if (cut < 0) cut = n; }
      if (cut > 0) svg.append(svgEl("path", { d: path(ys, 0, Math.min(n, cut + 1)), fill: "none", stroke: hit ? "var(--c1)" : "#7d8a82", "stroke-width": 1.2 }));
      if (hit && cut < n) svg.append(svgEl("path", { d: path(ys, Math.max(0, cut), n), fill: "none", stroke: OR, "stroke-width": 1.5 }));
      const status = hit ? (on === tau ? (en() ? "  (affected)" : "（受影响）") : (en() ? `  (affected from $t = ${on}$)` : `（自 $t = ${on}$ 起受影响）`))
                         : (tau ? (en() ? "  (not affected)" : "（未受影响）") : "");
      svg.append(mtxt(50, y0 + 13, nameTex(nm) + status, { style: `font-size:11.5px;fill:${hit ? "#8a5a1f" : INK}` }));
      svg.append(txt(46, T0 + 8, (+hi).toFixed(2), { "text-anchor": "end", style: "font-size:9.5px" }));
      svg.append(txt(46, B0, (+lo).toFixed(2), { "text-anchor": "end", style: "font-size:9.5px" }));
    });
    const yb = k * PH + 12;
    [tMin, Math.round((tMin + tMax) / 2), tMax].forEach(v => svg.append(txt(X(v), yb, v, { "text-anchor": "middle", style: "font-size:10px" })));
    if (tau && tau <= tMax) svg.append(mtxt(X(tau) + 4, yb, `$\\tau = ${tau}$`, { style: `font-size:10px;fill:${OR}` }));
    return svg;
  }
  function faultView(s, opts = {}) {
    const box = el("div", { class: "sv-fview" });
    if (!s || !s.series) return box;
    const title = opts.title || "样本路径：故障从哪里、怎样进入数据";
    box.append(figure(title, faultPaths(s, opts)));
    const leg = [];
    if (s.tau) leg.push(en() ? "The orange dashed line is the change point $\\tau$ and the light-orange band is the fault window ($\\tau$ to the end); affected variables turn orange after the fault, unaffected ones stay grey."
                             : "橙色虚线为故障起点 $\\tau$，右侧浅橙底色为故障窗口（$\\tau$ 到序列末尾）；受影响变量在故障后画成橙色，未受影响变量保持灰色。");
    if (s.ic && opts.showIc !== false) leg.push(en() ? "The thin grey dashed line is the fault-free path with the same seed; the gap between the lines is the fault itself."
                                                    : "灰色细虚线是同一随机种子下的无故障路径，两条线的差就是故障本身。");
    if (s.total_vars && s.total_vars > (s.vars || []).length) leg.push(en() ? `${s.total_vars} variables in total; showing the affected ones and the first few unaffected (${(s.vars || []).length}).`
                                                                          : `共 ${s.total_vars} 个变量，这里画受影响的和前几个未受影响的 ${(s.vars || []).length} 个。`);
    if (Object.values(s.onset || {}).some(v => s.tau && v !== s.tau)) leg.push(en() ? "The thin dashed line marks when that variable starts to be affected (sequential or causal delay)."
                                                                                    : "细虚线标出该变量开始受影响的时刻（依次传播或因果传播的滞后）。");
    if (leg.length) box.append(cap(leg, "sv-note"));
    return box;
  }
  SV.faultView = faultView;
  function corrPair(names, a, b, titles = ["故障前（样本相关）", "故障后（样本相关）"]) {
    const two = el("div", { class: "sv-two" });
    if (a) two.append(figure(titles[0], heatmap(names, a, { size: 260 })));
    if (b) two.append(figure(titles[1], heatmap(names, b, { size: 260 })));
    return two;
  }
  SV.corrPair = corrPair;

  // ================================================================ 预设结构的小缩略图
  function thumb(s) {
    const W = 54, H = 34, svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true" });
    svg.append(svgEl("rect", { x: 0.5, y: 0.5, width: W - 1, height: H - 1, rx: 5, fill: "#fff", stroke: "#dfe5e0" }));
    const k = s.key, v = s.viz;
    if (v === "corr") {
      const p = 6;
      for (let i = 0; i < p; i++) for (let j = 0; j < p; j++) {
        let r = i === j ? 1 : k === "mvn_cs" ? 0.5 : k === "mvn_block" ? (Math.floor(i / 2) === Math.floor(j / 2) ? 0.75 : 0.08) : Math.pow(0.6, Math.abs(i - j));
        if (k === "hd_sparse" && i === j && (i === 1 || i === 4)) r = -1;
        svg.append(svgEl("rect", { x: 14 + j * 4.3, y: 4 + i * 4.3, width: 4.1, height: 4.1, fill: r < 0 ? "#bd8351" : heatColor(r) }));
      }
    } else if (v === "ts") {
      const e = noise(24, k.length * 7), y = []; let x = 0;
      const phi = k === "iid_normal" ? 0 : k === "arma11" ? 0.7 : 0.8;
      e.forEach(z => { x = phi * x + z * 0.6; y.push(x); });
      const lo = Math.min(...y), hi = Math.max(...y);
      svg.append(svgEl("path", { d: y.map((v2, i) => `${i ? "L" : "M"}${(4 + i * 2).toFixed(1)},${(5 + 24 * (1 - (v2 - lo) / (hi - lo || 1))).toFixed(1)}`).join(""), fill: "none", stroke: GR, "stroke-width": 1.2 }));
    } else if (v === "density") {
      const z = [...Array(31).keys()].map(i => -3 + i * 0.2);
      const f = k === "nonnormal_t" ? (q => Math.pow(1 + q * q / 3, -2)) : (q => { const y2 = q + 1.4; return y2 > 0 ? y2 * Math.exp(-y2 * 1.4) * 2.6 : 0; });
      const g = q => Math.exp(-q * q / 2);
      const P = (fn, col, dash) => svg.append(svgEl("path", { d: z.map((q, i) => `${i ? "L" : "M"}${(4 + i * 1.53).toFixed(1)},${(30 - 24 * fn(q)).toFixed(1)}`).join(""), fill: "none", stroke: col, "stroke-width": 1.2, "stroke-dasharray": dash || "none" }));
      P(g, "#9aa39d", "2 2"); P(f, GR);
    } else if (v === "pmf") {
      const h = k === "poisson" ? [2, 6, 10, 12, 10, 7, 4, 2, 1] : [1, 4, 9, 13, 11, 6, 3, 1, 0.5];
      h.forEach((q, i) => svg.append(svgEl("rect", { x: 6 + i * 5, y: 30 - q * 2, width: 3.6, height: q * 2, fill: GR })));
    } else if (v === "profile") {
      const f = k === "linear_profile" ? (x => 0.15 + 0.6 * x) : (x => 0.1 + 0.75 / (1 + Math.exp(-10 * (x - 0.5))));
      const xs = [...Array(11).keys()].map(i => i / 10);
      svg.append(svgEl("path", { d: xs.map((x, i) => `${i ? "L" : "M"}${(5 + x * 44).toFixed(1)},${(31 - 27 * f(x)).toFixed(1)}`).join(""), fill: "none", stroke: GR, "stroke-width": 1.5 }));
      xs.forEach((x, i) => { if (i % 2 === 0) svg.append(svgEl("circle", { cx: 5 + x * 44, cy: 31 - 27 * (f(x) + (i % 4 ? 0.06 : -0.05)), r: 1.4, fill: "#7d8a82" })); });
    } else if (v === "layers") {
      [0, 1, 2, 3, 4].forEach(i => { svg.append(svgEl("rect", { x: 3 + i * 10.2, y: 8, width: 8, height: 18, rx: 2, fill: "var(--mint)", stroke: GR, "stroke-width": 0.8 }));
        if (i < 4) svg.append(svgEl("line", { x1: 11 + i * 10.2, x2: 13.2 + i * 10.2, y1: 17, y2: 17, stroke: GR, "stroke-width": 1 })); });
    } else if (v === "dag") {
      const P2 = [[10, 17], [27, 8], [27, 26], [44, 17]];
      [[0, 1], [0, 2], [1, 3], [2, 3]].forEach(([a, b]) => svg.append(svgEl("line", { x1: P2[a][0], y1: P2[a][1], x2: P2[b][0], y2: P2[b][1], stroke: "#8a958d", "stroke-width": 1 })));
      P2.forEach(([x, y], i) => svg.append(svgEl("circle", { cx: x, cy: y, r: 4.2, fill: i ? "#fff" : "#fdecea", stroke: i ? GR : BAD, "stroke-width": 1.2 })));
    }
    return svg;
  }

  // ================================================================ 数据页：预设结构选择器
  let CAT = null;
  const ST = { key: null, params: {}, fault: null, timer: null, seq: 0, custom: null, customKey: null };
  const sName = (s) => en() ? s.name_en : s.name_zh;
  const fName = (t) => CAT && CAT.faults[t] ? (en() ? CAT.faults[t].name_en : CAT.faults[t].name_zh) : (t === "none" ? zhEn("无故障", "No fault") : t);

  async function loadCatalog() {
    if (CAT) return CAT;
    CAT = await post("/api/structures/catalog", {});
    return CAT;
  }

  function numInput(id, p, value) {
    const d = el("div");
    d.append(mhtml(el("label", { for: id, "data-noi18n": "" }), en() ? p.label_en : p.label_zh));
    let inp;
    if (p.kind === "choice") {
      inp = el("select", { id });
      (p.options || p.choices).forEach(c => inp.append(el("option", { value: c.key || c }, c.name || c)));
      inp.value = value;
    } else {
      inp = el("input", { id, type: "number", step: p.kind === "int" ? "1" : "any", value });
      if (p.lo !== null && p.lo !== undefined) inp.min = p.lo;
      if (p.hi !== null && p.hi !== undefined) inp.max = p.hi;
    }
    if (p.help_zh) inp.title = mplain(pickLang(p, "help_zh"));
    d.append(inp); d.input = inp;
    return d;
  }

  // ================================================================ 数据页：编辑结构（结构图示下方，可收起）
  // 时间序列预设（独立正态、AR(1)、AR(1)+误差、ARMA(1,1)）→ ARMA(p, q) + 测量噪声：增删 AR / MA 滞后、改系数和噪声标准差；
  // 多元正态预设 → 逐对改相关系数（点热图格子或网络图连线；改成 0 即删掉这条边，0 改成非 0 即加一条边）。
  // 编辑结果作为 params.custom 发给服务器，预览和生成都按它来，并记进数据集元信息（同一种子可精确重现）。
  const TS_OVERRIDDEN = ["phi", "theta", "psi", "sigma"];
  const r3 = (v) => Math.round(v * 1000) / 1000;
  // AR 平稳性（Durbin–Levinson 逆推偏自相关：所有 |κ| < 1 才平稳），给即时提示用；最终以服务器检查为准
  function arStationary(ar) {
    let a = ar.slice();
    for (let m = a.length; m >= 1; m--) {
      const k = a[m - 1];
      if (!(Math.abs(k) < 1)) return false;
      const b = [];
      for (let i = 0; i < m - 1; i++) b.push((a[i] + k * a[m - 2 - i]) / (1 - k * k));
      a = b;
    }
    return true;
  }
  SV.arStationary = arStationary;
  function armaTex(m) {
    // 拼 LaTeX：每段字面量自成一体（$...$ 成对），下标用 U 拼，避免出现 $ 外的“y_t”式原文
    const U = "_", lag = (b, k) => b + U + "{t-" + k + "}";
    const term = (c, v, first) => { const a = r3(Math.abs(c)); return (c < 0 ? (first ? "-" : " - ") : (first ? "" : " + ")) + a + "\\," + v; };
    let rhs = "";
    m.ar.forEach((c, k) => { if (c) rhs += term(c, lag("y", k + 1), !rhs); });
    rhs += (rhs ? " + " : "") + "a" + U + "t";
    m.ma.forEach((c, j) => { if (c) rhs += term(-c, lag("a", j + 1), false); });
    const se = +m.sigma_e > 0;
    let out = (se ? "$x_t = \\mu + y_t + \\varepsilon_t$" : "$x_t = \\mu + y_t$") + "，" + "$y_t = " + rhs + "$" + "，";
    out += "$a_t \\sim N(0,\\," + r3(m.sigma_a) + "^2)$";
    if (se) out += "，" + "$\\varepsilon_t \\sim N(0,\\," + r3(m.sigma_e) + "^2)$";
    return out;
  }
  SV.armaTex = armaTex;

  function makeEditor(s, ctx) {
    const kind = s.editable || null;
    const box = el("details", { class: "sv-box sv-edit", id: "svEdit" });
    const sum = el("summary", {}, "编辑结构（改动直接用于生成的数据）");
    const tag = el("span", { class: "sv-tag", hidden: "" }, "已编辑");
    sum.append(tag); box.append(sum);
    const body = el("div", { class: "sv-ed" }); box.append(body);
    const msg = el("div", { class: "msg", "data-noi18n": "" });
    const api = { box, refresh() {}, onPair() {}, onCoef() {}, showError() {}, clearError() {} };
    if (!kind) {
      const why = s.viz === "density" ? "非正态结构的形状由上面的分布参数决定，这里不提供逐项编辑；要改自相关结构，请选“自相关”组里的结构。"
        : s.viz === "pmf" ? "计数结构只有速率（或不合格品率）一个参数，直接改上面的“结构参数”即可。"
        : s.viz === "profile" ? "廓线的截距、斜率、形状等系数就在上面的“结构参数”里改。"
        : "这类因果结构请到“因果数据集”页画图、改方程：可以增删边、点边上的系数修改。";
      body.append(cap(why, "sv-note"));
      return api;
    }
    const mine = () => ST.customKey === s.key && ST.custom;
    const setTag = () => { if (mine()) tag.removeAttribute("hidden"); else tag.setAttribute("hidden", ""); };
    const showErr = (t) => { msg.className = "msg err"; mhtml(msg, t); };
    const clearErr = () => { msg.className = "msg"; msg.textContent = ""; };
    api.showError = (t) => { if (mine()) { box.open = true; showErr(t); } };
    api.clearError = () => { if (mine() && msg.classList.contains("err")) clearErr(); };
    const resetBtn = el("button", { type: "button", class: "btn-small" }, "恢复为预设结构");
    resetBtn.onclick = () => { ST.custom = null; ST.customKey = null; clearErr(); lockPreset(false); setTag(); state = null; render(); ctx.schedule(); };
    function lockPreset(on) {
      if (kind !== "arma") return;
      TS_OVERRIDDEN.forEach(k => { const i = ctx.inputs[k]; if (!i) return; i.disabled = on; i.title = on ? "已由下面的“编辑结构”接管；按“恢复为预设结构”后再用" : ""; });
    }
    let state = null, lastViz = null;

    // ---------------------------------------------------------------- 时间序列：ARMA(p, q) + 测量噪声
    function armaFrom(v) {
      const m = (v && v.model) || { ar: [], ma: [], sigma_a: 1, sigma_e: 0 };
      return { ar: m.ar.map(r3), ma: m.ma.map(r3), sigma_a: r3(m.sigma_a), sigma_e: r3(m.sigma_e || 0) };
    }
    function commitArma() {
      const bad = [];
      if ([...state.ar, ...state.ma].some(c => !Number.isFinite(c) || Math.abs(c) > 10)) bad.push("系数须是绝对值不超过 10 的数。");
      if (!(state.sigma_a > 0)) bad.push("白噪声标准差 $\\sigma_a$ 须是正数。");
      if (!(state.sigma_e >= 0)) bad.push("测量噪声标准差 $\\sigma_\\varepsilon$ 须 ≥ 0（0 表示没有测量噪声）。");
      if (!bad.length && !arStationary(state.ar)) bad.push("AR 部分不平稳，序列会越来越发散。只有一个滞后时要求 $|\\phi_1| < 1$；几个滞后时，各 $\\phi$ 加起来的绝对值太大最容易出问题。请减小 $\\phi$ 的绝对值或删掉一个滞后。");
      ST.custom = { ar: state.ar.slice(), ma: state.ma.slice(), sigma_a: state.sigma_a, sigma_e: state.sigma_e };
      ST.customKey = s.key; lockPreset(true); setTag();
      if (bad.length) showErr(bad.join("")); else clearErr();
      if (eqLine) mhtml(eqLine, armaTex(state));
      resetBtn.disabled = false;
      if (!bad.length) ctx.schedule();
    }
    let eqLine = null;
    const numIn = (val, onv, attrs = {}) => {
      const i = el("input", Object.assign({ type: "number", step: "0.05", value: String(val) }, attrs));
      const go = () => { const x = i.value.trim() === "" ? NaN : +i.value; onv(x); };
      i.addEventListener("change", go); i.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); go(); } });
      return i;
    };
    function renderArma() {
      body.innerHTML = "";
      body.append(cap("起点是上面预设参数对应的模型（边际标准差不变）。改动后，预览和生成的数据都按这里的模型；上面“结构参数”里的 $\\phi$、$\\theta$、$\\psi$、$\\sigma$ 暂时不起作用，均值 $\\mu$ 仍然有效。也可以直接点图里的系数。", "sv-note"));
      eqLine = mhtml(el("div", { class: "sv-eq", "data-noi18n": "" }), armaTex(state));
      body.append(eqLine);
      const section = (title, arr, sym, kindKey, coefNote) => {
        body.append(el("h5", {}, title));
        arr.forEach((c, k) => {
          const row = el("div", { class: "sv-edrow" });
          const lab = mhtml(el("label", { class: "lab", for: `sv_ed_${kindKey}${k}`, "data-noi18n": "" }), en() ? `$\\${sym}_{${k + 1}}$ (lag ${k + 1})` : `$\\${sym}_{${k + 1}}$（滞后 ${k + 1} 期${coefNote}）`);
          const inp = numIn(c, (x) => { arr[k] = x; commitArma(); }, { id: `sv_ed_${kindKey}${k}`, "data-ed": `${kindKey}${k}` });
          const del = el("button", { type: "button", class: "btn-small", title: "删掉这个滞后" }, "删去");
          del.onclick = () => { arr.splice(k, 1); commitArma(); renderArma(); };
          row.append(lab, inp, del); body.append(row);
        });
        if (!arr.length) body.append(el("p", { class: "sv-note" }, "（没有）"));
        const add = el("button", { type: "button", class: "btn-small", "data-add": kindKey }, kindKey === "ar" ? "+ 加一个 AR 滞后" : "+ 加一个 MA 滞后");
        add.disabled = arr.length >= 10;
        add.onclick = () => { arr.push(0); commitArma(); renderArma(); const i = $(`sv_ed_${kindKey}${arr.length - 1}`); if (i) i.focus(); };
        body.append(add);
      };
      section("自回归（AR）项", state.ar, "phi", "ar", "");
      section("移动平均（MA）项", state.ma, "theta", "ma", "，Box–Jenkins 记号，图中箭头上的系数为 $-\\theta$");
      body.append(el("h5", {}, "噪声"));
      const rowA = el("div", { class: "sv-edrow" });
      rowA.append(mhtml(el("label", { class: "lab", for: "sv_ed_sa", "data-noi18n": "" }), "白噪声标准差 $\\sigma_a$"),
                  numIn(state.sigma_a, (x) => { state.sigma_a = x; commitArma(); }, { id: "sv_ed_sa", min: "0", step: "0.1" }));
      const rowE = el("div", { class: "sv-edrow" });
      rowE.append(mhtml(el("label", { class: "lab", for: "sv_ed_se", "data-noi18n": "" }), "测量噪声标准差 $\\sigma_\\varepsilon$（0 表示没有）"),
                  numIn(state.sigma_e, (x) => { state.sigma_e = x; commitArma(); }, { id: "sv_ed_se", min: "0", step: "0.1" }));
      body.append(rowA, rowE);
      const acts = el("div", { class: "sv-edrow" }); resetBtn.disabled = !mine(); acts.append(resetBtn);
      body.append(acts, msg);
    }

    // ---------------------------------------------------------------- 多元：逐对改相关系数
    let selA = null, selB = null, valIn = null;
    const pNow = () => Math.max(2, Math.round(+((ctx.inputs.p && ctx.inputs.p.value) || 2)));
    function commitCorr() {
      const edges = [...state.entries()].map(([k, r]) => { const [i, j] = k.split(",").map(Number); return [i, j, r]; });
      ST.custom = edges.length ? { edges } : null; ST.customKey = edges.length ? s.key : null;
      setTag(); clearErr(); renderCorr(); ctx.schedule();
    }
    function applyPair() {
      const i = +selA.value, j = +selB.value, r = valIn.value.trim() === "" ? NaN : +valIn.value;
      if (i === j) { showErr("请选两个不同的变量（变量和自己的相关系数固定为 1）。"); return; }
      if (!Number.isFinite(r) || Math.abs(r) >= 1) { showErr("相关系数须在 −1 和 1 之间（不含端点）。"); valIn.focus(); return; }
      state.set(`${Math.min(i, j)},${Math.max(i, j)}`, r3(r)); commitCorr();
    }
    function renderCorr() {
      body.innerHTML = "";
      const p = pNow();
      body.append(cap("点上面热图里的格子（或网络图里的连线）就能改这一对变量的相关系数。改成 0 等于删掉这条边；原来是 0 的改成非 0，就是加一条边。改动叠加在预设结构上，改完会检查相关矩阵是否正定。", "sv-note"));
      const row = el("div", { class: "sv-edrow" });
      selA = el("select", { id: "sv_ed_i", "aria-label": "变量 i" }); selB = el("select", { id: "sv_ed_j", "aria-label": "变量 j" });
      for (let k = 0; k < p; k++) { selA.append(el("option", { value: k }, mplain(`$x_{${k + 1}}$`))); selB.append(el("option", { value: k }, mplain(`$x_{${k + 1}}$`))); }
      selB.value = "1";
      valIn = el("input", { id: "sv_ed_r", type: "number", step: "0.05", min: "-0.99", max: "0.99", value: "0" });
      valIn.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); applyPair(); } });
      const fill = () => { const v = lastViz && lastViz.matrix && lastViz.matrix[+selA.value] ? lastViz.matrix[+selA.value][+selB.value] : null; if (v != null) valIn.value = String(v); };
      selA.onchange = fill; selB.onchange = fill; fill();
      const set = el("button", { type: "button", class: "btn-small primary" }, "设定");
      set.onclick = applyPair;
      const cut = el("button", { type: "button", class: "btn-small" }, "删掉这条边");
      cut.onclick = () => { valIn.value = "0"; applyPair(); };
      row.append(el("span", {}, "变量"), selA, el("span", {}, "与"), selB, mhtml(el("span", { "data-noi18n": "" }), "的相关系数 $\\rho$"), valIn, set, cut);
      body.append(row);
      if (state.size) {
        body.append(el("h5", {}, "已改动"));
        const pre = {};
        ((lastViz && lastViz.edited) || []).forEach(([i, j], k) => { pre[`${i},${j}`] = (lastViz.preset_values || [])[k]; });
        [...state.entries()].forEach(([key, r]) => {
          const [i, j] = key.split(",").map(Number);
          const it = el("div", { class: "sv-edrow" });
          const was = pre[key];
          it.append(mhtml(el("span", { class: "lab", "data-noi18n": "" }), `$\\rho_{${i + 1},${j + 1}} = ${r}$` + (was != null ? (en() ? ` (preset ${was})` : `（预设 ${was}）`) : "")));
          const undo = el("button", { type: "button", class: "btn-small" }, "撤销");
          undo.onclick = () => { state.delete(key); commitCorr(); };
          it.append(undo); body.append(it);
        });
      }
      const acts = el("div", { class: "sv-edrow" }); resetBtn.disabled = !mine(); acts.append(resetBtn);
      body.append(acts, msg);
    }

    function render() {
      if (kind === "arma") { if (!state) state = mine() ? { ar: ST.custom.ar.slice(), ma: ST.custom.ma.slice(), sigma_a: ST.custom.sigma_a, sigma_e: ST.custom.sigma_e } : armaFrom(lastViz); renderArma(); }
      else { if (!state) state = new Map(mine() ? ST.custom.edges.map(([i, j, r]) => [`${i},${j}`, r]) : []); renderCorr(); }
    }
    api.refresh = (v) => {
      lastViz = v;
      if (kind === "arma") { if (!mine()) { state = armaFrom(v); renderArma(); } }
      else {
        const p = (v && v.names) ? v.names.length : pNow();
        const drop = [...state.keys()].filter(k => k.split(",").some(x => +x >= p));
        if (drop.length) { drop.forEach(k => state.delete(k)); const keep = [...state.entries()];
          ST.custom = keep.length ? { edges: keep.map(([k, r]) => [...k.split(",").map(Number), r]) } : null; ST.customKey = keep.length ? s.key : null;
          setTag(); ctx.schedule(); }
        renderCorr();
        if (drop.length) showErr(`变量个数减少了，删掉了 ${drop.length} 处涉及已不存在变量的改动。`);
      }
    };
    api.onPair = (i, j, v) => {
      if (kind !== "corr") return;
      box.open = true;
      if (!selA) renderCorr();
      selA.value = String(Math.min(i, j)); selB.value = String(Math.max(i, j));
      valIn.value = v == null ? "0" : String(v);
      valIn.focus(); if (valIn.select) valIn.select();
    };
    api.onCoef = (which, k) => {
      if (kind !== "arma") return;
      box.open = true;
      if (!body.querySelector("[data-ed]")) renderArma();
      const inp = $(`sv_ed_${which}${k}`);
      if (inp) { inp.focus(); if (inp.select) inp.select(); }
    };
    render(); lockPreset(!!mine()); setTag();
    return api;
  }

  function structPicker(box) {
    box.innerHTML = "";
    const wrap = el("div", { class: "sv-wrap" }), list = el("div", { class: "sv-list", role: "listbox", "aria-label": "预设数据结构" });
    const main = el("div", { class: "sv-main" });
    wrap.append(list, main); box.append(wrap);
    let lastGroup = null;
    const cards = {};
    CAT.structures.forEach(s => {
      if (s.group !== lastGroup) { list.append(el("div", { class: "sv-grp" }, pickLang(s, "group"))); lastGroup = s.group; }
      const c = el("button", { type: "button", class: "sv-card", role: "option", "data-skey": s.key, title: mplain(en() ? s.desc_en : s.desc_zh) });
      const lab = el("span", {}); lab.append(document.createTextNode(sName(s)));
      lab.append(el("small", {}, s.refs.length ? s.refs.map(r => r.text.split(".")[0].split("(")[0].replace(/,\s*$/, "").trim().split(",")[0] + (r.text.match(/\((\d{4})\)/) ? ` ${r.text.match(/\((\d{4})\)/)[1]}` : "")).join("；") : ""));
      c.append(thumb(s), lab);
      c.onclick = () => select(s.key);
      cards[s.key] = c; list.append(c);
    });
    function select(key) {
      ST.key = key; Object.entries(cards).forEach(([k, c]) => { c.classList.toggle("on", k === key); c.setAttribute("aria-selected", k === key ? "true" : "false"); });
      try { localStorage.setItem("sv-struct", key); } catch (e) { /* 忽略 */ }
      renderMain(main, CAT.structures.find(s => s.key === key));
    }
    let first = null; try { first = localStorage.getItem("sv-struct"); } catch (e) { /* 忽略 */ }
    select(CAT.structures.some(s => s.key === first) ? first : CAT.structures[0].key);
  }

  function renderMain(main, s) {
    main.innerHTML = "";
    if (ST.customKey !== s.key) { ST.custom = null; ST.customKey = null; }
    main.append(el("h3", { style: "margin:0 0 var(--sp1)" }, sName(s)));
    main.append(mhtml(el("p", { class: "small", style: "margin:0 0 var(--sp1)", "data-noi18n": "" }), en() ? s.desc_en : s.desc_zh));
    if (s.charts_zh) main.append(el("p", { class: "small", style: "margin:0" }, zhEn("常配合的控制图：" + s.charts_zh, "Charts often used with it: " + (s.charts_en || s.charts_zh))));
    const refs = el("ul", { class: "sv-refs" }); s.refs.forEach(r => refs.append(el("li", {}, r.text)));
    main.append(el("div", { class: "small", style: "margin-top:var(--sp2)" }, "出处："), refs);
    if (s.key === "causal_sem" || s.key === "te_like") {
      const b = el("button", { type: "button", class: "btn-small" }, "在“因果数据集”页自己画图、改方程 →");
      b.onclick = () => { if (typeof goPage === "function") goPage("causal"); };
      main.append(el("div", { style: "margin:0 0 var(--sp2)" }, b));
    }
    // 参数
    const pbox = el("div", { class: "sv-row" }), inputs = {};
    s.params.forEach(p => {
      const pp = p.key === "template" ? Object.assign({}, p, { options: s.templates }) : p;
      const w = numInput("sv_p_" + p.key, pp, p.default);
      inputs[p.key] = w.input; pbox.append(w);
    });
    if (s.params.length) main.append(el("h4", { style: "margin:var(--sp3) 0 0" }, "结构参数"), pbox);
    // 只有真的没有参数时才说“没有需要调的参数”（以前跟在“有没有模板”后面，等相关多元正态这类有 p、ρ 的结构也这么写）
    else main.append(el("p", { class: "small" }, "这个结构没有需要调的参数（系数固定为示意值）。"));
    if (inputs.template) inputs.template.addEventListener("change", () => { if (fin.root) fin.root.innerHTML = ""; });
    // 故障
    main.append(el("h4", { style: "margin:var(--sp3) 0 0" }, "故障"));
    const types = ["none", ...s.faults];
    const fsel = el("select", { id: "sv_ftype", "aria-label": "故障类型" });
    types.forEach(t => fsel.append(el("option", { value: t }, fName(t))));
    const gal = faultGallery(types.map(t => ({ type: t, name: fName(t), tip: pickLang(CAT.faults[t] || {}, "hint_zh") || "" })), s.default_fault.type, (t) => { fsel.value = t; buildFaultParams(); schedule(); });
    fsel.value = s.default_fault.type;
    fsel.onchange = () => { gal.set(fsel.value); buildFaultParams(); schedule(); };
    const fparams = el("div", { class: "sv-row" }), fhint = el("p", { class: "sv-note", "data-noi18n": "" });
    const selRow = el("div", { class: "sv-row" }), selBox = el("div");
    selBox.append(el("label", { for: "sv_ftype" }, "故障类型（也可以直接点上面的图示）"), fsel);
    selRow.append(selBox);
    main.append(gal, selRow, fparams, fhint);
    const fin = {};
    function buildFaultParams() {
      fparams.innerHTML = ""; Object.keys(fin).forEach(k => delete fin[k]);
      const t = fsel.value, meta = CAT.faults[t];
      mhtml(fhint, meta ? pickLang(meta, "hint_zh") : "无故障：生成在控数据。");
      if (!meta) return;
      const df = s.default_fault.type === t ? s.default_fault : {};
      meta.params.forEach(p => {
        const def = df[p.key] !== undefined ? df[p.key] : (p.key === "tau" ? Math.round(+(inputs._n ? inputs._n.value : 500) / 2) : p.default);
        const w = numInput("sv_f_" + p.key, p, def); fin[p.key] = w.input; fparams.append(w);
      });
      if (s.viz === "corr" && !["corr_change"].includes(t)) {
        const d = el("div"); d.append(el("label", { for: "sv_f_vars" }, t === "sequential" ? "按顺序的变量（从 1 起，逗号分隔）" : "作用的变量（从 1 起，逗号分隔）"));
        const inp = el("input", { id: "sv_f_vars", type: "text", value: (df.vars || [0]).map(v => v + 1).join(", ") }); d.append(inp); fin.vars = inp; fparams.append(d);
      }
      if (s.viz === "layers" || s.viz === "dag") {
        const names = s.viz === "layers" ? s.roots : null;
        const d = el("div"); d.append(el("label", { for: "sv_f_root" }, "故障根因变量"));
        const rs = el("select", { id: "sv_f_root" }); d.append(rs); fin.root = rs; fparams.append(d);
        const fill = (vs) => { rs.innerHTML = ""; vs.forEach(v => rs.append(el("option", { value: v }, v))); rs.value = vs.includes(df.root) ? df.root : vs[0]; };
        if (names) fill(names); else rs.fill = fill;
        const d2 = el("div"); d2.append(el("label", { for: "sv_f_mode" }, "故障方式"));
        const ms = el("select", { id: "sv_f_mode" }); [["propagate", "过程故障（沿方程传播）"], ["sensor", "传感器故障（只改观测值）"]].forEach(([v, tx]) => ms.append(el("option", { value: v }, tx)));
        d2.append(ms); fin.mode = ms; fparams.append(d2);
      }
      fparams.querySelectorAll("input,select").forEach(i => { i.addEventListener("input", schedule); i.addEventListener("change", schedule); });
    }
    // 生成设置
    const gbox = el("div", { class: "sv-row" });
    const nW = numInput("sv_n", { label_zh: "行数（时刻数 / 廓线条数）", label_en: "Rows", kind: "int", lo: 10, hi: 100000 }, 500);
    const seedW = numInput("sv_seed", { label_zh: "随机种子", label_en: "Seed", kind: "int", lo: 0 }, 1);
    inputs._n = nW.input; inputs._seed = seedW.input;
    gbox.append(nW, seedW);
    const nameIn = el("input", { id: "sv_name", placeholder: "可不填，自动按结构和故障命名" });
    main.append(el("h4", { style: "margin:var(--sp3) 0 0" }, "生成"), gbox, el("label", { for: "sv_name" }, "名称（可不填）"), nameIn);
    const btn = el("button", { type: "button", class: "primary", id: "svGen" }, "按此结构生成数据集");
    const msg = el("div", { class: "msg" }), acts = el("div", { class: "actions" });
    acts.append(btn); main.append(acts, msg);
    // 预览
    const prevMsg = el("div", { class: "msg", "data-noi18n": "" }), vizOut = el("div"), pathOut = el("div");
    const prevHead = el("h4", { style: "margin:var(--sp3) 0 0" }, "预览（随参数实时更新；200 个点、同一种子，τ 按比例换算）");
    const editor = makeEditor(s, { inputs, schedule: () => schedule() });
    main.append(prevHead, prevMsg, vizOut, editor.box, pathOut);
    buildFaultParams();
    function readReq(nOverride) {
      const params = {};
      // 空框 = 用这个结构的默认值（不发给后端），不再当成 0
      s.params.forEach(p => { const v = p.kind === "choice" ? inputs[p.key].value : numIn(inputs[p.key], undefined); if (v !== undefined) params[p.key] = v; });
      if (ST.custom && ST.customKey === s.key) params.custom = JSON.parse(JSON.stringify(ST.custom));
      let fault = null;
      if (fsel.value !== "none") {
        fault = { type: fsel.value };
        Object.entries(fin).forEach(([k, inp]) => {
          // 按数值换算（不用 parseInt）：1.5 不再被截成 1，由后端报“须为整数”
          if (k === "vars") fault.vars = inp.value.split(/[,，\s]+/).filter(Boolean).map(x => Number(x) - 1);
          else if (k === "root" || k === "mode") { if (inp.value) fault[k] = inp.value; }
          else { const v = numIn(inp, undefined); if (v !== undefined) fault[k] = v; }
        });
      }
      const n = numIn(inputs._n, undefined);
      if (nOverride && fault && fault.tau) {
        // 预览用 200 点：把 τ 按比例放到预览序列里，故障形状不变
        const pn = nOverride; fault = Object.assign({}, fault, { tau: Math.max(2, Math.min(pn - 5, Math.round(fault.tau * pn / Math.max(n || 1, 1)))) });
        if (fault.seq_gap) fault.seq_gap = Math.max(1, Math.round(fault.seq_gap * pn / Math.max(n || 1, 1)));
      }
      return { structure: s.key, params, fault, n: nOverride || n, seed: numIn(inputs._seed, undefined) };
    }
    function schedule() { clearTimeout(ST.timer); ST.timer = setTimeout(runPreview, 280); }
    async function runPreview() {
      const my = ++ST.seq;
      prevMsg.className = "msg"; prevMsg.textContent = "正在预览……";
      try {
        const r = await post("/api/structures/preview", readReq(200));
        if (my !== ST.seq) return;
        prevMsg.className = "msg"; mhtml(prevMsg, (r.warnings || []).length ? "⚠ " + r.warnings.join("；") : zhEn(`故障：${r.fault_desc}`, `Fault: ${r.fault_desc_en || r.fault_desc}`));
        if (fin.root && fin.root.fill && r.viz && r.viz.nodes) { const keep = fin.root.value; fin.root.fill(r.viz.nodes); if (r.viz.nodes.includes(keep)) fin.root.value = keep; }
        editor.refresh(r.viz); editor.clearError();
        vizOut.innerHTML = ""; vizOut.append(vizFigure(r.viz, "结构图示", { onPair: editor.onPair, onCoef: editor.onCoef }));
        pathOut.innerHTML = ""; pathOut.append(faultView(r.sample, { title: "故障预览：同一种子下有故障（彩色）与无故障（灰色虚线）的样本路径" }));
        if (r.sample.corr_before) pathOut.append(corrPair(r.sample.corr_names, r.sample.corr_before, r.sample.corr_after));
      } catch (e) { if (my === ST.seq) { prevMsg.className = "msg err"; mhtml(prevMsg, e.message); editor.showError(e.message); } }
    }
    main.querySelectorAll("input,select").forEach(i => { if (i === nameIn || editor.box.contains(i)) return; i.addEventListener("input", schedule); i.addEventListener("change", schedule); });
    btn.onclick = async () => {
      busy(btn, msg, "正在生成……");
      try {
        const req = readReq(); req.name = nameIn.value;
        const r = await post("/api/structures/simulate", req);
        if (typeof setDatasets === "function") setDatasets(r.datasets);
        btn.disabled = false; msg.className = "msg";
        msg.textContent = `已生成“${r.dataset.name}”（${r.dataset.rows} 行）。` + (req.params.custom ? "用的是编辑后的结构，已记进数据集元信息。" : "") + "下面“数据集”里可以看到它的结构图和故障视图。";
        if (typeof preview === "function") preview(r.dataset.id);
      } catch (e) { btn.disabled = false; msg.className = "msg err"; mhtml(msg, e.message); }
    };
    runPreview();
  }

  async function initDataPage() {
    const box = $("structBox"); if (!box) return;
    try { await loadCatalog(); structPicker(box); }
    catch (e) { box.append(el("p", { class: "msg err" }, "预设结构目录取不到：" + e.message)); }
  }

  // ================================================================ 数据页：数据集预览里的“结构与故障”视图
  SV.datasetView = function (d, out) {
    if (!d || !out) return;
    const m = d.meta || {};
    if (!(d.source === "simulated" && (m.tau || m.generator || m.request))) return;
    const holder = el("div", { class: "sv-dsview" });
    out.append(holder);
    post("/api/structures/dataset_view", { dataset: d.id }).then(r => {
      const det = el("details", { class: "sv-box", open: "" });
      det.append(el("summary", {}, r.tau ? "结构与故障视图：故障从哪里、怎样进入了这份数据" : "结构视图"));
      if (r.fault) det.append(cap(zhEn("故障：" + r.fault, "Fault: " + (r.fault_en || r.fault)), "sv-note"));
      if (r.viz) det.append(vizFigure(r.viz, "数据结构"));
      det.append(faultView({ t: r.t, vars: r.vars, series: r.series, tau: r.tau, onset: r.onset, total_vars: r.total_vars },
        { title: r.rows > r.t.length ? `各变量序列（共 ${r.rows} 行，均匀抽 ${r.t.length} 个点画图）` : "各变量序列" }));
      if (r.corr_before) det.append(corrPair(r.corr_names, r.corr_before, r.corr_after, ["故障前（t < τ）的样本相关", "故障后（t ≥ τ）的样本相关"]));
      holder.append(det);
    }).catch(() => { /* 不是本模块能画的数据集就不显示 */ });
  };

  // ================================================================ “单条路径与 ARL”页：故障图示选择条、过程结构图、故障预览
  let SIM = { timer: null, seq: 0, gal: null };
  function simReadable() { return typeof base === "function" && typeof faultBase === "function" && $("ftype"); }
  async function initSimPage() {
    if (!$("ftype") || !$("faultDesc")) return;
    let cat = [];
    try { cat = ((await getJSON("/api/faults")) || {}).faults || []; } catch (e) { return; }
    const items = cat.map(f => ({ type: f.type, name: pickLang(f, "name_zh"), tip: pickLang(f, "desc_zh"), mv: f.multivariate_only }));
    const gal = faultGallery(items, $("ftype").value, (t) => {
      const sel = $("ftype");
      if (![...sel.options].some(o => o.value === t)) sel.append(el("option", { value: t }, t));
      sel.value = t; sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    SIM.gal = gal;
    const syncDisabled = () => { const mv = +($("dim").value || 1) > 1; gal.disable(t => (items.find(i => i.type === t) || {}).mv && !mv); };
    $("ftype").after(gal);
    $("ftype").addEventListener("change", () => gal.set($("ftype").value));
    if ($("dim")) $("dim").addEventListener("change", syncDisabled);
    syncDisabled();
    // 过程结构图（第 2 步面板）+ 故障预览（第 3 步面板）
    const procPanel = $("mvBox") ? $("mvBox").closest(".panel") : null;
    const procOut = el("details", { class: "sv-box", id: "svProcViz" });
    procOut.append(el("summary", {}, "过程结构图示（相关热图 / 网络图、自相关、分布形状）"));
    const procBody = el("div"), pMsg = el("div", { class: "msg" }); procOut.append(pMsg, procBody);
    if (procPanel) procPanel.append(procOut);
    // 默认收起（占地方、平时用不上）；打开或收起记在本机，下次照旧
    const FP_KEY = "spc-fault-preview-open";
    const fOut = el("details", { class: "sv-box", id: "svFaultPrev" });
    if (lsGet(FP_KEY, false)) fOut.open = true;
    fOut.append(el("summary", {}, "故障预览：加入这个故障后数据长什么样（点开查看）"));
    const ctl = el("label", { class: "check", style: "margin:var(--sp1) 0" }); const ic = el("input", { type: "checkbox", style: "width:auto" }); ic.checked = true;
    ctl.append(ic, document.createTextNode("同时画同一种子下的无故障路径（灰色虚线）"));
    const fBody = el("div"), fMsg = el("div", { class: "msg" });
    fOut.append(ctl, fMsg, fBody);
    $("faultDesc").after(fOut);
    let last = null;
    // 紧凑视图：只画出问题的变量，再加一个没受影响的变量作对照
    const compactVars = (r) => {
      const hit = new Set(Object.keys(r.onset || {}));
      const keep = r.vars.filter(v => hit.has(v));
      const calm = r.vars.find(v => !hit.has(v));
      if (calm) keep.push(calm);
      return keep.length ? keep : r.vars.slice(0, 2);
    };
    const draw = () => {
      if (!last) return;
      fBody.innerHTML = "";
      const vs = compactVars(last);
      const note = vs.length < last.total_vars ? zhEn(`；只画出问题的变量和 1 个对照变量，共 ${last.total_vars} 个变量`, `; only the affected variables and 1 reference variable are drawn, out of ${last.total_vars}`) : "";
      fBody.append(faultView({ t: last.t, vars: vs, series: last.series, ic: ic.checked ? last.ic : null, tau: last.tau, onset: last.onset, total_vars: last.total_vars },
        { title: zhEn(`故障预览（${last.n} 点，种子同第 4 步；${last.fault_desc}${note}）`, `Fault preview (${last.n} points, same seed as step 4; ${last.fault_desc_en || last.fault_desc}${note})`), showIc: ic.checked, height: vs.length > 3 ? 46 : 60 }));
      if (last.corr_before && last.tau) {
        const hm = el("details", { class: "sv-box" });
        hm.append(el("summary", {}, "故障前后的相关热图"), corrPair(last.corr_names, last.corr_before, last.corr_after));
        fBody.append(hm);
      }
      procBody.innerHTML = ""; procBody.append(vizFigure(last.process_viz, "过程结构"));
    };
    ic.onchange = draw;
    fOut.addEventListener("toggle", () => { lsSet(FP_KEY, fOut.open); if (fOut.open) run(); });
    // 过程结构图和故障预览用同一次计算：只点开“过程结构图示”时也要算（F0669：以前要再点开故障预览才有图）
    procOut.addEventListener("toggle", () => { if (procOut.open) run(); });
    async function run() {
      if (!simReadable() || !(fOut.open || procOut.open)) return;     // 两个都收起时不算，省时间
      const my = ++SIM.seq;
      try {
        const b = base(), f = faultBase(); f.delta = numIn("delta", undefined);
        const r = await post("/api/fault/preview", { process: b.process, fault: f, seed: b.seed });
        if (my !== SIM.seq) return;
        [fMsg, pMsg].forEach(m => { m.className = "msg"; m.textContent = ""; }); last = r; draw();
      } catch (e) { if (my === SIM.seq) [fMsg, pMsg].forEach(m => { m.className = "msg err"; m.textContent = e.message; }); }
    }
    const schedule = () => { clearTimeout(SIM.timer); SIM.timer = setTimeout(run, 350); };
    const settings = $("simSettings") || document;
    settings.addEventListener("input", (ev) => { if (!ev.target.closest || !ev.target.closest("#charts")) schedule(); });
    settings.addEventListener("change", (ev) => { if (!ev.target.closest || !ev.target.closest("#charts")) schedule(); });
    if ($("preset")) $("preset").addEventListener("change", () => setTimeout(() => { gal.set($("ftype").value); syncDisabled(); schedule(); }, 50));
    if ($("seed")) $("seed").addEventListener("change", schedule);
    setTimeout(() => { gal.set($("ftype").value); syncDisabled(); run(); }, 600);
  }

  // ================================================================ “因果数据集”页：故障类型图示条（故障的样本路径预览该页已有）
  function initCausalGallery() {
    const sel = $("causalFtype");
    if (!sel || !sel.options.length) return false;
    if (sel.dataset.svGallery) return true;
    sel.dataset.svGallery = "1"; sel.setAttribute("data-sv-gallery", "1");
    const items = [...sel.options].map(o => ({ type: o.value, name: o.textContent }));
    const gal = faultGallery(items, sel.value, (t) => { sel.value = t; sel.dispatchEvent(new Event("change", { bubbles: true })); });
    sel.addEventListener("change", () => gal.set(sel.value));
    (sel.closest(".row") || sel).after(gal);
    return true;
  }
  function watchCausal() {
    if (!$("tab-causal")) return;
    let tries = 0;
    const tick = () => { if (!initCausalGallery() && ++tries < 40) setTimeout(tick, 500); };
    tick();
    document.addEventListener("pageshown", (ev) => { if (ev.detail && ev.detail.name === "causal") { tries = 0; setTimeout(tick, 100); } });
  }

  function init() {
    initDataPage(); initSimPage(); watchCausal();
    document.addEventListener("langchange", () => { if (CAT && $("structBox")) structPicker($("structBox")); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
