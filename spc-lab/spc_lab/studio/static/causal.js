"use strict";
// 因果模拟：写结构方程（静态 / 动态、线性 / 非线性）→ 交互式因果图（可拖动、可在图上改系数和滞后）
// → 实时预览各变量序列与相关矩阵 → 在根因变量注入故障并存为带真实标签的数据集。
// 只对外提供 causalInit()；其余名字都放在闭包里，避免和其他页面的全局变量冲突。
(function () {
  const STORE_KEY = "spcCausal.v1";
  const MAX_FAULTS = 10;                          // 一次最多注入的故障个数（engine/causal.py parse_faults）
  const R = 24;                                   // 节点半径
  const COL = { green: "#276650", bad: "#c0392b", orange: "#bd8351", gray: "#5f6b66", purple: "#8e5ba8",
                ink: "#1f2a24", muted: "#7b877e", line: "#dfe5e0", rootBg: "#fdecea", pathBg: "#fbf1e3" };
  const COL0 = { ...COL };
  // 跟着“图表样式”（figstyle.js）换颜色：控制限色 = 根因，故障起点色 = 传播路径，中心线色 = 普通节点
  function themeCol() {
    if (typeof FigStyle === "undefined") return;
    const th = FigStyle.theme(), dark = (FigStyle._internals.parseColor(th.plotBg) || [255, 255, 255]).reduce((a, b) => a + b, 0) < 300;
    Object.assign(COL, COL0, { green: th.center, bad: th.alarm || th.limit, orange: th.tau, gray: dark ? "#8b949e" : th.text, purple: th.palette[4],
      ink: th.textStrong, muted: th.text, rootBg: dark ? "#3d1f22" : COL0.rootBg, pathBg: dark ? "#3a2c14" : COL0.pathBg });
  }
  const S = {
    nodes: [], edges: [], model: null, pos: {}, templates: [], faultTypes: [],
    addEdge: false, edgeSrc: null, band: null, bandEl: null, sel: null, drag: null, fixedView: null, editorUi: null,
    inline: null,                                 // 边上系数的就地编辑框 { key, box, coef, lag, orig, done }
    seq: 0, pseq: 0, timer: null, ready: false, fseq: 0,
    ck: null,                                     // 画布交互（canvaskit.js）：缩放、小地图、框选、吸附网格、撤销
  };
  let svg = null;

  const CSS = `
.causal-grid { display:grid; grid-template-columns:350px minmax(0,1fr); gap:18px; align-items:start; }
@media (max-width:1000px) { .causal-grid { grid-template-columns:1fr; } }
.causal-text { font-family:Menlo,Consolas,"SFMono-Regular",monospace; font-size:12.5px; line-height:1.5; white-space:pre; }
.causal-tools { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin-bottom:6px; }
.causal-tools button.on { background:var(--green); color:var(--text-on-accent); border-color:var(--green); }
.causal-graph svg { touch-action:none; user-select:none; }
.causal-graph .cnode { cursor:grab; }
.causal-graph .cedge { cursor:pointer; }
.causal-editor { border:1px solid var(--line); background:var(--mint2); border-radius:0; padding:8px 10px; margin-top:6px;
  display:flex; gap:8px; flex-wrap:wrap; align-items:center; font-size:13px; }
.causal-editor input, .causal-editor select { width:auto; }
.causal-editor input[type=number] { width:86px; }
.causal-editor b { color:var(--dark); }
.causal-heat td { text-align:center; min-width:52px; }
.causal-heat th { text-align:center; }
.causal-order { font-size:13px; color:var(--accent-text); background:var(--mint); border-radius:0; padding:6px 9px; margin:6px 0; }
.causal-warn { color:var(--warn); font-size:13px; margin:4px 0; }
.causal-legend { display:flex; gap:14px; flex-wrap:wrap; font-size:12px; color:var(--muted); margin-top:2px; }
.causal-graph.edgemode svg, .causal-graph.edgemode .cnode { cursor:crosshair; }
.causal-graph .chandle { cursor:crosshair; }
.causal-graph .chandle:hover circle { fill:var(--green); }
.causal-tools input[type=number] { width:58px; margin:0; padding:2px 6px; }
.causal-tools label { margin:0; font-size:12px; color:var(--muted); }
#causalHint { flex-basis:100%; min-height:1.3em; }
#causalHint.causal-hint-err { color:var(--bad); }
.causal-graph .figure { position:relative; }
.causal-graph .clabel, .causal-graph.edgemode .clabel { cursor:pointer; }
.causal-graph .clabel:hover .clabel-bg { stroke-opacity:0.9; stroke-width:1.4; }
.causal-inline { position:absolute; z-index:5; transform:translate(-50%,-50%); display:flex; gap:4px; align-items:center;
  background:var(--surface); border:1px solid var(--green); border-radius:0; padding:3px 5px; box-shadow:var(--shadow-2);
  font-size:12px; white-space:nowrap; }
.causal-inline input { margin:0; padding:2px 5px; font-size:12.5px; }
.causal-inline input.ci-coef { width:74px; }
.causal-fault { border:1px solid var(--line); padding:4px 10px 8px; margin:10px 0 4px; }
.causal-fault legend { font-size:13px; font-weight:600; color:var(--dark); padding:0 4px; }
.causal-inline input.ci-lag { width:44px; }
.causal-inline input.ci-bad { border-color:var(--bad); background:var(--danger-bg); }
.causal-inline span { color:var(--muted); }
.causal-inline button { margin:0; padding:1px 6px; font-size:12px; }
.causal-legend i { display:inline-block; width:18px; height:0; border-top:2px solid; vertical-align:middle; margin-right:4px; }
`;

  // ---------------------------------------------------------------- 小工具
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const fnum = (v) => { const s = (+v).toFixed(3).replace(/\.?0+$/, ""); return s === "-0" ? "0" : s.replace("-", "−"); };
  const lagText = (k) => (k ? `(t−${k})` : "");
  const txt = (x, y, s, style, anchor = "middle") => {
    const t = svgEl("text", { x, y, "text-anchor": anchor, style }); t.textContent = s; return t;
  };
  const msg = (text, cls = "") => { const m = $("causalMsg"); m.className = "msg " + cls; m.textContent = text; };
  // 结果状态（resultstate.js）：方程改了还没解析、解析失败（例如同期方程有环）时，图、生成顺序和相关预览都标“旧结果”
  const RS = (fn) => { if (typeof ResultState !== "undefined") try { fn(ResultState); } catch (e) { console.error(e); } };
  const markFresh = () => RS(r => { r.begin("causal"); r.done("causal"); });
  const nodeByName = (nm) => S.nodes.find((n) => n.name === nm);
  const edgeKey = (e) => `${e.from}>${e.to}>${e.lag || 0}`;
  const edgeName = (e) => `${e.from} → ${e.to}${e.lag ? `（滞后 ${e.lag} 期）` : ""}`;

  function field(label, input, id) {
    const d = el("div"); d.append(el("label", { for: id }, label), input); return d;
  }

  // ---------------------------------------------------------------- 页面结构
  function build(box) {
    themeCol();
    if (!document.getElementById("causal-style")) {
      const st = el("style", { id: "causal-style" }); st.textContent = CSS; document.head.append(st);
    }
    box.innerHTML = "";
    const grid = el("div", { class: "causal-grid" });
    const left = el("section", { id: "causalLeft" }), right = el("section");

    // 左：模板、方程、样本量、故障
    const p1 = el("div", { class: "panel" });
    p1.append(el("h2", {}, "1. 模板与结构方程"));
    const tpl = el("select", { id: "causalTpl" });
    p1.append(field("模板", tpl, "causalTpl"), el("div", { id: "causalTplDesc", class: "why" }));
    const ta = el("textarea", { id: "causalText", class: "causal-text", rows: "10", spellcheck: "false" });
    p1.append(field("结构方程（每行一个；Ctrl+Enter 解析）", ta, "causalText"));
    const help = el("details");
    help.append(el("summary", { class: "small" }, "写法说明"));
    [
      "x2 = 0.8*x1 + e2：x1 → x2 的线性因果效应 0.8，e2 是 x2 自己的噪声（也可写 e 或 e_x2）。",
      "x3 = 0.5*x2[t-1] + 0.3*x3[t-1] + e3：[t-k] 表示滞后 k 期，含滞后项即为动态模型。",
      "可用函数：sin cos tanh exp log sqrt abs max min clip，常数 pi；乘方写 **。",
      "x2 ~ normal(0.5)、x2 ~ t(0.5, df=5)、x2 ~ uniform(0.5)：设定噪声分布与标准差（默认标准正态）。",
      "同期关系必须无环；反馈请用滞后项表示。最多 30 个变量、滞后 20 期。",
    ].forEach((s) => help.append(el("div", { class: "small" }, s)));
    p1.append(help, el("div", { id: "causalKind", style: "margin-top:var(--sp2)" }));
    const row1 = el("div", { class: "row" });
    row1.append(field("样本量 n", el("input", { id: "causalN", type: "number", min: "10", max: "100000", step: "100", value: "1000" }), "causalN"),
                field("随机种子", el("input", { id: "causalSeed", type: "number", min: "0", step: "1", value: "1" }), "causalSeed"),
                field("预热期", el("input", { id: "causalBurn", type: "number", min: "0", max: "5000", step: "50", value: "200",
                  title: "动态模型先丢掉这么多期再保留 n 期，消除初值影响；静态模型不需要预热" }), "causalBurn"));
    p1.append(row1);

    const p2 = el("div", { class: "panel" });
    p2.append(el("h2", {}, "2. 故障注入"));
    const root = el("select", { id: "causalRoot" });
    const ftype = el("select", { id: "causalFtype" });
    const row2 = el("div", { class: "row" });
    row2.append(field("根因变量", root, "causalRoot"), field("故障类型", ftype, "causalFtype"));
    const row3 = el("div", { class: "row" });
    row3.append(field("δ（噪声标准差的倍数）", el("input", { id: "causalDelta", type: "number", step: "0.25", value: "2" }), "causalDelta"),
                field("τ（第几个点开始；t 从 1 数，τ = 150 表示前 149 行无故障）", el("input", { id: "causalTau", type: "number", step: "10", min: "1", value: "150" }), "causalTau"));
    const row4 = el("div", { class: "row" });
    const perBox = field("周期", el("input", { id: "causalPeriod", type: "number", step: "10", min: "1", value: "50" }), "causalPeriod");
    perBox.id = "causalPeriodBox";
    const probBox = field("尖峰概率", el("input", { id: "causalProb", type: "number", step: "0.01", min: "0.001", max: "1", value: "0.05" }), "causalProb");
    probBox.id = "causalProbBox";
    row4.append(perBox, probBox);
    const mode = el("select", { id: "causalMode" });
    mode.append(el("option", { value: "propagate" }, "过程故障：加进根因的结构方程，沿因果图向下游传播"),
                el("option", { value: "sensor" }, "传感器故障：只改根因的观测值，不传播"));
    p2.append(row2, row3, row4, field("故障方式", mode, "causalMode"),
              el("p", { class: "small" }, "过程故障相当于 x_根因 = g(父变量) + e + f(t)：下游变量在 τ + 路径滞后之和 时刻开始受影响；方差放大把根因的噪声乘以 √(1+δ)。"));
    // 多个故障 / 多个根因：每个故障有自己的根因、类型、δ、τ 和方式，最多 MAX_FAULTS 个（与引擎 causal.parse_faults 一致）
    p2.append(el("div", { id: "causalMoreFaults" }),
              el("div", { class: "actions" }, el("button", { id: "causalAddFault", type: "button", class: "btn-small",
                title: "再注入一个故障：可以加在另一个根因变量上，也可以换类型、起点或大小；生成的数据集 root_cause 列会同时标出几个根因" }, "＋ 再加一个故障"),
                el("span", { id: "causalFaultCount", class: "small" }, "")));
    p2.append(field("数据集名称（可不填）", el("input", { id: "causalName", placeholder: "例如：链式 SEM，x2 均值偏移" }), "causalName"));
    const acts = el("div", { class: "actions" });
    acts.append(el("button", { id: "causalParse" }, "解析并画图"),
                el("button", { id: "causalSave", class: "primary", title: "按当前方程、故障、样本量和种子生成完整数据集，存到“数据”页（含故障标签列）" }, "生成数据集"));
    p2.append(acts, el("div", { id: "causalMsg", class: "msg" }));
    left.append(p1, p2);

    // 右：因果图 + 预览
    const p3 = el("div", { class: "panel" });
    p3.append(el("h2", {}, "因果图（可拖动节点；点边上的系数数字直接修改，点节点改噪声）"));
    const tools = el("div", { class: "causal-tools" });
    tools.append(el("button", { id: "causalAddVar", class: "btn-small", title: "添加一个只含噪声的变量，并自动进入连边模式" }, "＋ 变量"),
                 el("button", { id: "causalAddEdge", class: "btn-small", "aria-pressed": "false",
                   title: "连边模式：点起点变量，箭头跟着鼠标走，再点终点变量（也可以按住拖到终点后松开）；Esc 取消" }, "＋ 因果边"),
                 el("label", { for: "causalEdgeLag", title: "新连的边滞后几期：0 = 同期效应；1 期以上 = 滞后效应（这时也可以连回自己，表示自反馈）" }, "新边滞后"),
                 el("input", { id: "causalEdgeLag", type: "number", min: "0", max: "20", step: "1", value: "0" }),
                 el("button", { id: "causalRelayout", class: "btn-small" }, "重新排列"),
                 el("span", { id: "causalHint", class: "small", role: "status" }, ""));
    p3.append(tools);
    const leg = el("div", { class: "causal-legend" });
    [["实线：同期效应", COL.gray, "solid"], ["虚线：滞后效应", COL.gray, "dashed"], ["紫色：非线性", COL.purple, "solid"],
     ["描红的节点：根因", COL.bad, "solid"], ["橙色：故障传播", COL.orange, "solid"]].forEach(([t, c, s]) => {
      const sp = el("span"); const i = el("i"); i.style.borderTopColor = c; i.style.borderTopStyle = s; sp.append(i, document.createTextNode(t)); leg.append(sp);
    });
    svg = svgEl("svg", { viewBox: "0 0 760 300", role: "img" });
    const g = el("div", { id: "causalGraph", class: "causal-graph" });
    g.append(figure("因果图", svg));
    p3.append(leg, g, el("div", { id: "causalEditor", class: "causal-editor hidden" }));
    const p4 = el("div", { class: "panel" });
    p4.append(el("h2", {}, "实时预览"), el("div", { id: "causalWarn" }), el("div", { id: "causalOrder" }),
              el("div", { id: "causalPreview" }));
    right.append(p3, p4);
    grid.append(left, right);
    box.append(grid);
  }

  // ---------------------------------------------------------------- 表单
  function syncFault() {
    const t = $("causalFtype").value;
    $("causalPeriodBox").classList.toggle("hidden", !(t === "drift" || t === "cyclic"));
    $("causalPeriodBox").querySelector("label").textContent = t === "drift" ? "漂移周期（δ 每过这么多期增加一倍）" : "周期";
    $("causalProbBox").classList.toggle("hidden", t !== "spike");
    $("causalDelta").previousSibling.textContent = t === "variance_scale" ? "δ（噪声方差变为 1+δ 倍）" : "δ（噪声标准差的倍数）";
  }
  // strict（生成数据集时）：空着的必填框报“请填写 xx”并贴到框旁；预览时空框读成 undefined（后端用默认值），不再当成 0
  // 一个故障的设置；sfx = "" 是第 1 个故障，其余是“再加一个故障”的编号。没选根因时返回 null（strict 且不是第 1 个时报错）
  function readOne(sfx, strict, k) {
    const root = $("causalRoot" + sfx).value;
    if (!root) {
      if (strict && k > 1) {
        const e = new Error(zhEn(`故障 ${k} 还没有选根因变量：选一个，或点“删掉这个故障”`, `Fault ${k} has no root-cause variable: choose one, or press “Remove this fault”`));
        e.field = "causalRoot" + sfx; throw e;
      }
      return null;
    }
    const n = (id) => (strict ? numReq(id + sfx) : numIn(id + sfx, undefined));
    return { root, type: $("causalFtype" + sfx).value, delta: n("causalDelta"), tau: n("causalTau"),
             period: n("causalPeriod"), prob: n("causalProb"), mode: $("causalMode" + sfx).value };
  }
  const extraSfx = () => [...document.querySelectorAll("#causalMoreFaults [data-fault]")].map((b) => b.dataset.fault);
  // 只有 1 个故障时返回一个对象（与以前相同），几个故障时返回列表；都没选根因时返回 null
  function readFault(strict) {
    const main = readOne("", strict, 1);
    const extra = extraSfx().map((sfx, i) => readOne(sfx, strict, i + 2)).filter(Boolean);
    if (!extra.length) return main;
    if (!main && strict) {
      const e = new Error(zhEn("故障 1 还没有选根因变量：加了几个故障时，每个故障都要选根因", "Fault 1 has no root-cause variable: with several faults, each one needs a root cause"));
      e.field = "causalRoot"; throw e;
    }
    const all = main ? [main, ...extra] : extra;
    return all.length === 1 ? all[0] : all;
  }
  const faultList = (f) => (f ? (Array.isArray(f) ? f : [f]) : []);
  function fillRootSel(sel, none) {
    const keep = sel.value;
    sel.innerHTML = "";
    sel.append(el("option", { value: "" }, none));
    S.nodes.forEach((n) => sel.append(el("option", { value: n.name }, n.name)));
    if (S.nodes.some((n) => n.name === keep)) sel.value = keep;
  }
  function fillRoots() {
    fillRootSel($("causalRoot"), "（不注入故障）");
    extraSfx().forEach((sfx) => fillRootSel($("causalRoot" + sfx), "（请选根因变量）"));
  }
  // 再加一个故障：复制第 1 个故障的表单（类型、方式的选项相同），每个框有自己的编号
  function syncOne(sfx) {
    const t = $("causalFtype" + sfx).value;
    $("causalPeriod" + sfx).closest("div").classList.toggle("hidden", !(t === "drift" || t === "cyclic"));
    $("causalProb" + sfx).closest("div").classList.toggle("hidden", t !== "spike");
  }
  function faultCount() {
    const k = 1 + extraSfx().length, btn = $("causalAddFault");
    btn.disabled = k >= MAX_FAULTS;
    $("causalFaultCount").textContent = k > 1 ? zhEn(`共 ${k} 个故障（最多 ${MAX_FAULTS} 个）`, `${k} faults (at most ${MAX_FAULTS})`) : "";
    extraSfx().forEach((sfx, i) => { const lg = $("causalFaultBox" + sfx).querySelector("legend"); lg.textContent = zhEn(`故障 ${i + 2}`, `Fault ${i + 2}`); });
  }
  function addFault(f) {
    if (1 + extraSfx().length >= MAX_FAULTS) return null;
    const sfx = "_" + (++S.fseq);
    const box = el("fieldset", { id: "causalFaultBox" + sfx, "data-fault": sfx, class: "causal-fault" });
    box.append(el("legend", {}, ""));
    const root = el("select", { id: "causalRoot" + sfx });
    const ftype = el("select", { id: "causalFtype" + sfx });
    S.faultTypes.forEach((x) => ftype.append(el("option", { value: x.key }, x.name)));
    const mode = el("select", { id: "causalMode" + sfx });
    mode.append(el("option", { value: "propagate" }, "过程故障：加进根因的结构方程，沿因果图向下游传播"),
                el("option", { value: "sensor" }, "传感器故障：只改根因的观测值，不传播"));
    const r1 = el("div", { class: "row" }), r2 = el("div", { class: "row" }), r3 = el("div", { class: "row" });
    r1.append(field("根因变量", root, "causalRoot" + sfx), field("故障类型", ftype, "causalFtype" + sfx));
    r2.append(field("δ（噪声标准差的倍数）", el("input", { id: "causalDelta" + sfx, type: "number", step: "0.25", value: "2" }), "causalDelta" + sfx),
              field("τ（第几个点开始）", el("input", { id: "causalTau" + sfx, type: "number", step: "10", min: "1", value: $("causalTau").value || "150" }), "causalTau" + sfx));
    r3.append(field("周期", el("input", { id: "causalPeriod" + sfx, type: "number", step: "10", min: "1", value: "50" }), "causalPeriod" + sfx),
              field("尖峰概率", el("input", { id: "causalProb" + sfx, type: "number", step: "0.01", min: "0.001", max: "1", value: "0.05" }), "causalProb" + sfx));
    const del = el("button", { type: "button", class: "btn-small", id: "causalDelFault" + sfx }, "删掉这个故障");
    box.append(r1, r2, r3, field("故障方式", mode, "causalMode" + sfx), el("div", { class: "actions" }, del));
    $("causalMoreFaults").append(box);
    fillRootSel(root, "（请选根因变量）");
    if (f) {
      if (S.nodes.some((n) => n.name === f.root)) root.value = f.root;
      if (f.type) ftype.value = f.type;
      if (f.delta !== undefined) $("causalDelta" + sfx).value = f.delta;
      if (f.tau) $("causalTau" + sfx).value = f.tau;
      if (f.period) $("causalPeriod" + sfx).value = f.period;
      if (f.prob) $("causalProb" + sfx).value = f.prob;
      mode.value = f.mode || "propagate";
    } else {
      const used = new Set(faultList(readFault()).map((x) => x.root));    // 默认选一个还没当根因的变量
      const free = S.nodes.find((n) => !used.has(n.name)); if (free) root.value = free.name;
    }
    [root, ftype, mode].forEach((x) => x.addEventListener("change", () => { syncOne(sfx); draw(); preview(); }));
    ["causalDelta", "causalTau", "causalPeriod", "causalProb"].forEach((id) => $(id + sfx).addEventListener("input", () => preview()));
    del.onclick = () => { box.remove(); faultCount(); draw(); preview(); $("causalAddFault").focus(); };
    syncOne(sfx);
    faultCount();
    return sfx;
  }
  function clearExtraFaults() { $("causalMoreFaults").innerHTML = ""; faultCount(); }
  function setFault(f0) {
    clearExtraFaults();
    const fl = faultList(f0), f = fl[0];
    fl.slice(1).forEach((x) => addFault(x));
    if (!f) { $("causalRoot").value = ""; return; }
    if (S.nodes.some((n) => n.name === f.root)) $("causalRoot").value = f.root;
    if (f.type) $("causalFtype").value = f.type;
    if (f.delta !== undefined) $("causalDelta").value = f.delta;
    if (f.tau) $("causalTau").value = f.tau;
    if (f.period) $("causalPeriod").value = f.period;
    if (f.prob) $("causalProb").value = f.prob;
    $("causalMode").value = f.mode || "propagate";
    syncFault();
  }
  function save() { try { localStorage.setItem(STORE_KEY, JSON.stringify({ text: $("causalText").value, pos: S.pos })); } catch (e) { /* 存不下就算了 */ } }

  // ---------------------------------------------------------------- 模型状态
  function applyModel(r) {
    S.model = r;
    S.nodes = clone(r.nodes);
    S.edges = clone(r.edges);
    const names = new Set(S.nodes.map((n) => n.name));
    Object.keys(S.pos).forEach((k) => { if (!names.has(k)) delete S.pos[k]; });
    S.nodes.forEach((n) => { if (!S.pos[n.name]) S.pos[n.name] = { ...r.layout[n.name] }; });
    if (S.sel && S.sel.kind === "node" && !names.has(S.sel.name)) S.sel = null;
    if (S.sel && S.sel.kind === "edge") S.sel = null;
    fillRoots();
    const k = $("causalKind"); k.innerHTML = "";
    k.append(el("span", { class: "tag" + (r.kind === "dynamic" ? " blue" : "") }, r.kind === "dynamic" ? `动态 SEM（最大滞后 ${r.max_lag} 期）` : "静态 SEM"),
             document.createTextNode(" "),
             el("span", { class: "tag " + (r.linear ? "gray" : "purple") }, r.linear ? "全部线性" : "含非线性项"),
             document.createTextNode(" "),
             el("span", { class: "small" }, `${S.nodes.length} 个变量，${S.edges.length} 条因果边`));
    S.fixedView = null;
    $("causalEditor").classList.add("hidden");
    draw();
    save();
    S.textDirty = false;
    markFresh();
  }

  async function parseText() {
    const btn = $("causalParse");
    try {
      btn.disabled = true; msg("正在解析……");
      const r = await post("/api/causal/parse", { text: $("causalText").value });
      applyModel(r);
      msg(`已解析：${r.variables.length} 个变量。`);
      preview(true);
    } catch (e) { msg(e.message, "err"); RS(r => r.failed("causal")); }
    btn.disabled = false;
  }

  // 图被编辑后：由图重新生成方程文本；失败时退回编辑前的状态
  async function commitGraph(snapshot, after, onFail) {
    const seq = ++S.seq;
    try {
      const r = await post("/api/causal/from_graph", { nodes: S.nodes, edges: S.edges });
      if (seq !== S.seq) return;
      $("causalText").value = r.text;
      applyModel(r);
      msg("已按图更新方程。");
      if (typeof after === "function") after(r);
      preview();
    } catch (e) {
      if (seq !== S.seq) return;
      if (snapshot) { S.nodes = snapshot.nodes; S.edges = snapshot.edges; if (S.ck) S.ck.discard(); draw(); }
      msg(e.message, "err");
      if (typeof onFail === "function") onFail(e);
    }
  }
  const snap = () => { ckRecord(); return { nodes: clone(S.nodes), edges: clone(S.edges) }; };

  // ---------------------------------------------------------------- 故障传播（前端即时计算，与后端标签同一规则）
  // 几个故障时：每个根因各自沿图传播（传感器故障不传播），取最早受影响的滞后
  function propagation() {
    const fl = faultList(readFault());
    if (!fl.length) return null;
    const best = {};
    fl.forEach((f) => {
      const one = { [f.root]: 0 };
      if (f.mode !== "sensor") {
        let changed = true;
        while (changed) {
          changed = false;
          S.edges.forEach((e) => {
            if (one[e.from] === undefined) return;
            const d = one[e.from] + (e.lag || 0);
            if (one[e.to] === undefined || d < one[e.to]) { one[e.to] = d; changed = true; }
          });
        }
      }
      Object.entries(one).forEach(([v, d]) => { if (best[v] === undefined || d < best[v]) best[v] = d; });
    });
    return { root: fl[0].root, roots: new Set(fl.map((f) => f.root)), onset: best,
             mode: fl.every((f) => f.mode === "sensor") ? "sensor" : "propagate" };
  }

  // ---------------------------------------------------------------- 画因果图
  function viewBox() {
    const ps = Object.values(S.pos);
    if (!ps.length) return [0, 0, 760, 300];
    const xs = ps.map((p) => p.x), ys = ps.map((p) => p.y);
    const x0 = Math.min(0, Math.min(...xs) - 70), y0 = Math.min(0, Math.min(...ys) - 80);
    const x1 = Math.max(760, Math.max(...xs) + 80), y1 = Math.max(260, Math.max(...ys) + 70);
    return [x0, y0, x1 - x0, y1 - y0];
  }
  function edgeGeom(e, idxSame) {
    const a = S.pos[e.from], b = S.pos[e.to];
    if (!a || !b) return null;
    if (e.from === e.to) {                                     // 自反馈：节点上方的环
      const h = 46 + 16 * idxSame;
      const d = `M${a.x - 10},${a.y - R + 2} C${a.x - 34 - 6 * idxSame},${a.y - R - h} ${a.x + 34 + 6 * idxSame},${a.y - R - h} ${a.x + 10},${a.y - R + 2}`;
      return { d, lx: a.x, ly: a.y - R - h * 0.78 };
    }
    const dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy) || 1, ux = dx / L, uy = dy / L;
    const hasReverse = S.edges.some((o) => o.from === e.to && o.to === e.from && (o.lag || 0) === 0);
    const curved = (e.lag || 0) > 0 || (hasReverse && e.from > e.to) || idxSame > 0;
    if (!curved) {
      const sx = a.x + ux * R, sy = a.y + uy * R, ex = b.x - ux * (R + 2), ey = b.y - uy * (R + 2);
      return { d: `M${sx},${sy} L${ex},${ey}`, lx: (sx + ex) / 2, ly: (sy + ey) / 2 };
    }
    const off = 30 + 18 * idxSame;
    const cx = (a.x + b.x) / 2 - uy * off, cy = (a.y + b.y) / 2 + ux * off;
    const d1 = Math.hypot(cx - a.x, cy - a.y) || 1, d2 = Math.hypot(b.x - cx, b.y - cy) || 1;
    const sx = a.x + (cx - a.x) / d1 * R, sy = a.y + (cy - a.y) / d1 * R;
    const ex = b.x - (b.x - cx) / d2 * (R + 2), ey = b.y - (b.y - cy) / d2 * (R + 2);
    return { d: `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`, lx: 0.25 * sx + 0.5 * cx + 0.25 * ex, ly: 0.25 * sy + 0.5 * cy + 0.25 * ey };
  }

  function draw() {
    if (!svg) return;
    themeCol();
    const vb = S.fixedView || viewBox();
    svg.setAttribute("viewBox", vb.join(" "));
    svg.innerHTML = "";
    const defs = svgEl("defs");
    [["can", COL.gray], ["cah", COL.orange], ["cap", COL.purple], ["cas", COL.green]].forEach(([id, c]) => {
      const m = svgEl("marker", { id, viewBox: "0 0 10 10", refX: "9", refY: "5", markerUnits: "userSpaceOnUse", markerWidth: "9", markerHeight: "9", orient: "auto" });
      m.append(svgEl("path", { d: "M0,0 L10,5 L0,10 z", fill: c })); defs.append(m);
    });
    svg.append(defs);
    const bg = svgEl("rect", { x: vb[0], y: vb[1], width: vb[2], height: vb[3], fill: "#ffffff", "data-ck-bg": "1" });
    bg.addEventListener("pointerdown", () => {
      if (S.band) { cancelBand("已取消这条边。"); return; }    // 拖出箭头后点空白处：取消
      S.sel = null; S.edgeSrc = null; hideEditor(); draw();
    });
    svg.append(bg);
    const prop = propagation();
    const onPath = (e) => prop && prop.mode !== "sensor" && prop.onset[e.from] !== undefined && prop.onset[e.to] !== undefined &&
      prop.onset[e.from] + (e.lag || 0) === prop.onset[e.to] && !prop.roots.has(e.to);
    const labels = [];
    const seen = {};
    S.edges.forEach((e, i) => {
      const key = e.from + "→" + e.to, idxSame = seen[key] || 0; seen[key] = idxSame + 1;
      const geo = edgeGeom(e, idxSame);
      if (!geo) return;
      const hl = onPath(e), selected = S.sel && S.sel.kind === "edge" && S.sel.idx === i;
      const c = hl ? COL.orange : e.nonlinear ? COL.purple : COL.gray;
      const marker = hl ? "cah" : e.nonlinear ? "cap" : "can";
      const g = svgEl("g", { class: "cedge" });
      g.append(svgEl("path", { d: geo.d, fill: "none", stroke: c, "stroke-width": selected ? 3 : hl ? 2.4 : 1.5,
        "stroke-dasharray": (e.lag || 0) > 0 ? "6 4" : "none", "marker-end": `url(#${marker})` }));
      const hit = svgEl("path", { d: geo.d, fill: "none", stroke: "#000", "stroke-opacity": 0, "stroke-width": 12 });
      g.append(hit);
      g.addEventListener("pointerdown", (ev) => { ev.stopPropagation(); if (S.addEdge || S.band) return; S.sel = { kind: "edge", idx: i }; showEdgeEditor(i); draw(); });
      svg.append(g);
      const lab = (e.nonlinear ? (e.coef != null ? fnum(e.coef) + " + 非线性" : "非线性") : fnum(e.coef)) + (e.lag ? " " + lagText(e.lag) : "");
      labels.push([geo.lx, geo.ly, lab, c, i]);
    });
    S.labelPos = {};
    labels.forEach(([x, y, s, c, i]) => {                       // 边上的文字最后画，盖在线上；点一下就地改系数
      const e = S.edges[i];
      const w = [...s].reduce((t, ch) => t + (ch.charCodeAt(0) > 0x2e80 ? 11 : 6.4), 0) + 8;
      const g = svgEl("g", { class: "cedge clabel", "data-edge": edgeKey(e) });
      g.append(svgEl("rect", { x: x - w / 2 - 8, y: y - 13, width: w + 16, height: 26, fill: "#ffffff", "fill-opacity": 0 }));   // 加大点击范围
      g.append(svgEl("rect", { class: "clabel-bg", x: x - w / 2, y: y - 9, width: w, height: 17, rx: 3, fill: "#ffffff", "fill-opacity": 0.92,
        stroke: c, "stroke-opacity": e.nonlinear ? 0 : 0.35, "stroke-width": 1 }));
      g.append(txt(x, y + 4, s, `font-size:11px;fill:${c}`));
      const tt = svgEl("title"); tt.textContent = e.nonlinear ? "非线性关系：点击查看" : "点击修改系数"; g.append(tt);
      S.labelPos[edgeKey(e)] = { x, y };
      // 系数标签优先于连边模式：连边模式下、甚至已经选了起点时也能点
      g.addEventListener("pointerdown", (ev) => { ev.stopPropagation(); ev.preventDefault(); labelClick(i); });
      g.addEventListener("dblclick", (ev) => { ev.stopPropagation(); ev.preventDefault(); labelClick(i); });
      svg.append(g);
    });
    S.nodes.forEach((n) => {
      const p = S.pos[n.name]; if (!p) return;
      const isRoot = prop && prop.roots.has(n.name), inPath = prop && prop.onset[n.name] !== undefined && !isRoot;
      const selected = (S.sel && S.sel.kind === "node" && S.sel.name === n.name) || S.edgeSrc === n.name;
      const g = svgEl("g", { class: "cnode", "data-node": n.name });
      g.append(svgEl("circle", { cx: p.x, cy: p.y, r: R, fill: isRoot ? COL.rootBg : inPath ? COL.pathBg : "#ffffff",
        stroke: isRoot ? COL.bad : inPath ? COL.orange : COL.green, "stroke-width": selected ? 3 : 1.6,
        "stroke-dasharray": S.edgeSrc === n.name ? "4 3" : "none" }));
      const nm = n.name.length > 7 ? n.name.slice(0, 6) + "…" : n.name;
      g.append(txt(p.x, p.y + 4, nm, `font-size:12.5px;font-weight:600;fill:${COL.ink}`));
      if (n.extra) g.append(txt(p.x, p.y + R + 13, "含非线性项", `font-size:10px;fill:${COL.purple}`));
      if (isRoot) g.append(txt(p.x, p.y - R - 6, prop.mode === "sensor" ? "传感器故障 τ" : "根因 τ", `font-size:10.5px;font-weight:600;fill:${COL.bad}`));
      else if (inPath) g.append(txt(p.x + R + 4, p.y - R + 4, prop.onset[n.name] ? `τ+${prop.onset[n.name]}` : "τ", `font-size:10.5px;font-weight:600;fill:${COL.orange}`, "start"));
      const title = svgEl("title"); title.textContent = `${n.name} = ${(S.model && S.model.equations[n.name]) || ""}`; g.append(title);
      g.addEventListener("pointerdown", (ev) => nodeDown(ev, n.name));
      // 节点右侧的小圆点：按住拖到另一个变量上松开，直接添加因果边（不用先进连边模式）
      const h = svgEl("g", { class: "chandle", "data-handle": n.name });
      h.append(svgEl("circle", { cx: p.x + R, cy: p.y, r: 5.5, fill: "#ffffff", stroke: COL.green, "stroke-width": 1.4 }));
      const ht = svgEl("title"); ht.textContent = `从 ${n.name} 拖出一条因果边：按住拖到终点变量上松开`; h.append(ht);
      h.addEventListener("pointerdown", (ev) => handleDown(ev, n.name));
      g.append(h);
      svg.append(g);
    });
    S.bandEl = null;
    if (S.band) {                                                // 正在连边：从起点拉出的箭头，跟着鼠标走
      const l = svgEl("line", { class: "cband", stroke: COL.green, "stroke-width": 2, "stroke-dasharray": "6 4",
        "marker-end": "url(#cas)", "pointer-events": "none" });
      svg.append(l); S.bandEl = l; updateBand();
    }
    if (S.ck) S.ck.apply();                         // 缩放后的视野、点阵、多选高亮、小地图
    if (S.inline) placeInline();
  }

  // ---------------------------------------------------------------- 连边：橡皮筋箭头
  const EDGE_HINT = "连边模式：点起点变量，箭头会跟着鼠标走，再点终点变量（也可以按住拖到终点松开）。点空白处或按 Esc 取消；再按 Esc 或点“＋ 因果边”退出。";
  function hitNode(p) {
    let best = null, bd = Infinity;
    S.nodes.forEach((n) => {
      const q = S.pos[n.name]; if (!q) return;
      const d = Math.hypot(q.x - p.x, q.y - p.y);
      if (d <= R + 6 && d < bd) { best = n.name; bd = d; }
    });
    return best;
  }
  function updateBand() {
    const b = S.band, l = S.bandEl; if (!b || !l) return;
    const a = S.pos[b.from]; if (!a) return;
    let ex = b.x, ey = b.y;
    const t = hitNode(b);
    if (t && t !== b.from) {                                     // 指到终点上：箭头吸附到终点边缘
      const q = S.pos[t], dx = q.x - a.x, dy = q.y - a.y, L = Math.hypot(dx, dy) || 1;
      ex = q.x - dx / L * (R + 2); ey = q.y - dy / L * (R + 2);
    }
    const dx = ex - a.x, dy = ey - a.y, L = Math.hypot(dx, dy);
    const sx = L > R ? a.x + dx / L * R : a.x, sy = L > R ? a.y + dy / L * R : a.y;
    l.setAttribute("x1", sx.toFixed(1)); l.setAttribute("y1", sy.toFixed(1));
    l.setAttribute("x2", ex.toFixed(1)); l.setAttribute("y2", ey.toFixed(1));
  }
  function setEdgeMode(on, note) {
    S.addEdge = !!on; S.edgeSrc = null; S.band = null;
    const b = $("causalAddEdge");
    b.classList.toggle("on", S.addEdge); b.setAttribute("aria-pressed", S.addEdge ? "true" : "false");
    const g = $("causalGraph"); if (g) g.classList.toggle("edgemode", S.addEdge);
    hint(note !== undefined ? note : (S.addEdge ? EDGE_HINT : ""));
    draw();
  }
  function startBand(name, p, pressed, viaHandle) {
    const a = S.pos[name]; if (!a) return;
    const x = p ? p.x : a.x, y = p ? p.y : a.y;
    S.sel = null; hideEditor();
    S.edgeSrc = name;
    S.band = { from: name, x, y, sx: x, sy: y, pressed: !!pressed, dragged: false, viaHandle: !!viaHandle };
    hint(`起点：${name}。移到终点变量上点一下（或按住拖过去松开）；点空白处或按 Esc 取消。`);
    draw();
  }
  function cancelBand(text) {
    if (!S.band) return false;
    S.band = null; S.edgeSrc = null;
    hint(text || (S.addEdge ? "已取消。" + EDGE_HINT : "已取消。"));
    draw();
    return true;
  }
  function edgeLag() {
    const i = $("causalEdgeLag"); const k = Math.round(+(i ? i.value : 0));
    return Number.isFinite(k) ? Math.max(0, Math.min(20, k)) : 0;
  }
  // 建一条 from → to 的边：拒绝同期自环和重复的边；建好后打开编辑框改系数
  function finishEdge(from, to) {
    const lag = edgeLag();
    if (from === to && lag < 1) {
      hint(`不能从 ${from} 连回它自己：同期自环会形成循环。要表示自反馈，先把“新边滞后”设为 1 期以上再连。`, true);
      draw(); return false;
    }
    const i = S.edges.findIndex((e) => e.from === from && e.to === to && (e.lag || 0) === lag);
    if (i >= 0) {
      hint(`${from} → ${to}${lag ? `（滞后 ${lag} 期）` : ""} 已经存在，可以直接在下面修改系数。`, true);
      S.sel = { kind: "edge", idx: i }; showEdgeEditor(i); draw(); return false;
    }
    const sn = snap();
    S.edges.push({ from, to, lag, coef: 0.5, nonlinear: false });
    hint(`已添加 ${from} → ${to}${lag ? `（滞后 ${lag} 期）` : ""}，系数 0.5，可在下面修改。` +
      (S.addEdge ? "继续点起点变量连下一条，Esc 退出。" : ""));
    draw();
    commitGraph(sn, () => {
      const j = S.edges.findIndex((e) => e.from === from && e.to === to && (e.lag || 0) === lag);
      if (j >= 0) { S.sel = { kind: "edge", idx: j }; showEdgeEditor(j); draw(); }
    });
    return true;
  }
  function capture(ev) { try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* 旧浏览器 */ } }
  function handleDown(ev, name) {
    ev.stopPropagation(); ev.preventDefault();
    if (S.band && !S.band.pressed) { const from = S.band.from; S.band = null; S.edgeSrc = null; finishEdge(from, name); return; }
    startBand(name, svgPoint(ev), true, true);
    capture(ev);
  }

  // ---------------------------------------------------------------- 拖动与点击
  function svgPoint(ev) {
    const pt = svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
    const m = svg.getScreenCTM(); return m ? pt.matrixTransform(m.inverse()) : { x: 0, y: 0 };
  }
  function nodeDown(ev, name) {
    ev.stopPropagation(); ev.preventDefault();
    const p = svgPoint(ev);
    if (S.band) {                                   // 箭头已经拉出来了：这一下点的就是终点
      if (S.band.pressed) return;
      const from = S.band.from; S.band = null; S.edgeSrc = null;
      finishEdge(from, name);
      return;
    }
    if (S.addEdge) { startBand(name, p, true, false); capture(ev); return; }
    S.drag = { name, sx: p.x, sy: p.y, ox: S.pos[name].x, oy: S.pos[name].y, moved: false };
    S.fixedView = viewBox();
    try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* 旧浏览器 */ }
  }
  function pointerMove(ev) {
    if (S.band) {
      const p = svgPoint(ev), b = S.band;
      b.x = p.x; b.y = p.y;
      if (b.pressed && !b.dragged && Math.hypot(p.x - b.sx, p.y - b.sy) > 6) b.dragged = true;
      updateBand();
      return;
    }
    if (!S.drag) return;
    const p = svgPoint(ev), d = S.drag;
    if (!d.moved && Math.hypot(p.x - d.sx, p.y - d.sy) < 3) return;
    if (!d.moved) ckRecord();
    d.moved = true;
    const g = (v) => Math.round(S.ck ? S.ck.snap(v, ev) : v);       // 吸附网格（按住 Alt 不吸附）
    S.pos[d.name] = { x: g(d.ox + p.x - d.sx), y: g(d.oy + p.y - d.sy) };
    draw();
  }
  function pointerUp(ev) {
    if (S.band && S.band.pressed) {
      const b = S.band; b.pressed = false;
      if (b.dragged) {                              // 按住拖过去松开：松开处是哪个变量就连到哪个
        const p = ev && ev.clientX !== undefined ? svgPoint(ev) : { x: b.x, y: b.y };
        const t = hitNode(p);
        if (t === b.from && edgeLag() < 1) { b.dragged = false; updateBand(); return; }   // 只在起点上晃了晃：继续等终点
        S.band = null; S.edgeSrc = null;
        if (t) finishEdge(b.from, t);
        else { hint("松开的地方没有变量，已取消。" + (S.addEdge ? "继续点起点变量连边，Esc 退出。" : "")); draw(); }
      } else if (b.viaHandle && !S.addEdge) {      // 只点了一下小圆点：进入连边模式，箭头从这个变量出发
        setEdgeMode(true); startBand(b.from, { x: b.x, y: b.y }, false, false);
      }
      return;                                       // 否则：点了一下起点，箭头跟着鼠标，等着点终点
    }
    const d = S.drag; if (!d) return;
    S.drag = null; S.fixedView = null;
    if (d.moved) { draw(); save(); return; }
    nodeClick(d.name);
  }
  function nodeClick(name) {
    S.sel = { kind: "node", name }; showNodeEditor(name); draw();
  }
  const hint = (s, err) => { const h = $("causalHint"); h.textContent = s; h.classList.toggle("causal-hint-err", !!err); };

  // ---------------------------------------------------------------- 图上的小编辑框
  function hideEditor() { $("causalEditor").classList.add("hidden"); }
  function editorOpened(box) {                     // 编辑框右侧的 ×；Esc 也能关（common.js）
    if (typeof closeButton === "function") box.append(cornerClose(box, closeButton(() => { hideEditor(); S.sel = null; draw(); })));
    if (S.editorUi) S.editorUi.touch();
  }
  function showEdgeEditor(i) {
    const e = S.edges[i], box = $("causalEditor"); box.innerHTML = ""; box.classList.remove("hidden");
    box.append(el("b", {}, `${e.from} → ${e.to}`));
    if (e.nonlinear) {
      const n = nodeByName(e.to);
      const ex = (n && n.extra) || "";
      box.append(el("span", {}, e.coef != null
        ? `非线性关系（线性部分系数 ${fnum(e.coef)}，${e.to} 的非线性部分：${ex}）。请在左侧方程文本里修改后点“解析并画图”。`
        : `非线性关系（${e.to} 的非线性部分：${ex}）。请在左侧方程文本里修改后点“解析并画图”。`));
      editorOpened(box);
      return;
    }
    const coef = el("input", { type: "number", step: "0.05", value: e.coef });
    const lag = el("input", { type: "number", step: "1", min: e.from === e.to ? "1" : "0", max: "20", value: e.lag || 0 });
    const ok = el("button", { class: "btn-small primary" }, "应用"), del = el("button", { class: "btn-small" }, "删除这条边");
    box.append(el("span", {}, "系数"), coef, el("span", {}, "滞后（期）"), lag, ok, del);
    const apply = () => {
      // 空框不当成 0；滞后不四舍五入（1.5 不悄悄变成 2），不是整数就说
      if (String(coef.value).trim() === "" || String(lag.value).trim() === "") { msg("请填写系数和滞后", "err"); return; }
      const c = Number(coef.value), k = Number(lag.value);
      if (!Number.isFinite(c) || !Number.isFinite(k)) { msg("系数和滞后须为数字", "err"); return; }
      if (!Number.isInteger(k)) { msg("滞后须为整数", "err"); return; }
      const bad = edgeEditError(i, c, k);
      if (bad) { msg(bad, "err"); return; }
      setEdge(i, c, k);
    };
    ok.onclick = apply;
    [coef, lag].forEach((x) => x.addEventListener("keydown", (ev) => { if (ev.key === "Enter") apply(); }));
    del.onclick = () => deleteEdge(i);
    editorOpened(box);
    coef.focus(); coef.select();
  }
  // 改边 / 删边：下方编辑框和边上的就地编辑框共用
  function edgeEditError(i, c, k) {
    const e = S.edges[i];
    if (!e) return "这条边已经不存在了";
    if (!Number.isFinite(c)) return "系数须为数字";
    if (Math.abs(c) > 1e6) return "系数的绝对值不能超过 1e6";
    if (c === 0) return "系数为 0 就没有这条因果边了；要去掉它请点“删除”";
    if (!Number.isInteger(k) || k < 0 || k > 20) return "滞后须为 0–20 之间的整数";
    if (e.from === e.to && k < 1) return `${e.from} 连回自己时滞后至少 1 期（同期自环会形成循环）`;
    if (S.edges.some((o, j) => j !== i && o.from === e.from && o.to === e.to && (o.lag || 0) === k))
      return `${e.from} → ${e.to}${k ? `（滞后 ${k} 期）` : ""} 已经存在`;
    return "";
  }
  // 系数或滞后改动后的提示：后端的平稳性检查（谱半径）有警告时一并显示
  function stabilityNote(r) {
    const w = ((r && r.warnings) || []).filter((x) => /平稳|发散/.test(x));
    return w.length ? "注意：" + w.join("；") : "";
  }
  function setEdge(i, c, k, after, onFail) {
    const sn = snap(); S.edges[i] = { ...S.edges[i], coef: c, lag: k }; commitGraph(sn, after, onFail);
  }
  function deleteEdge(i, after) {
    const sn = snap(); S.edges.splice(i, 1); S.sel = null; hideEditor(); closeInline(); commitGraph(sn, after);
  }

  // ---------------------------------------------------------------- 边上的系数：点一下就地修改
  function labelClick(i) {
    const e = S.edges[i]; if (!e) return;
    if (S.band) { S.band = null; S.edgeSrc = null; }          // 已选了起点：先放下这次连边，再改系数
    if (e.nonlinear) { closeInline(); S.sel = { kind: "edge", idx: i }; showEdgeEditor(i); draw(); return; }
    openInline(i);
  }
  function inlineIndex() {
    const t = S.inline; return t ? S.edges.findIndex((e) => edgeKey(e) === t.key) : -1;
  }
  function parseCoef(v) {
    const s = String(v === undefined || v === null ? "" : v).trim().replace(/[−–]/g, "-").replace(/，|,/g, ".");
    return /^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(s) ? Number(s) : NaN;
  }
  function openInline(i) {
    const e = S.edges[i], key = edgeKey(e);
    if (S.inline && S.inline.key === key && !S.inline.done) {   // 已经开着（例如双击）：选中数字即可
      S.inline.coef.focus(); S.inline.coef.select(); return;
    }
    if (S.inline) saveInline(true);                            // 正在改另一条边：先按当前输入保存（无效则放弃）
    hideEditor();
    const host = svg.parentNode || $("causalGraph");
    const box = el("div", { id: "causalInline", class: "causal-inline", role: "group", "aria-label": `修改 ${e.from} → ${e.to} 的系数` });
    const coef = el("input", { type: "number", class: "ci-coef", step: "0.1", value: String(e.coef), title: "点击修改系数：Enter 保存，Esc 取消，↑↓ 每次 ±0.1", "aria-label": "系数" });
    const lag = el("input", { type: "number", class: "ci-lag", step: "1", min: e.from === e.to ? "1" : "0", max: "20", value: String(e.lag || 0), title: "滞后几期（0 = 同期）", "aria-label": "滞后（期）" });
    const del = el("button", { type: "button", class: "btn-small", title: "删除这条边" }, "删除");
    box.append(coef, el("span", {}, "滞后"), lag, del);
    S.inline = { key, box, coef, lag, orig: { coef: e.coef, lag: e.lag || 0 }, done: false };
    host.append(box);
    // 按钮按下时不让输入框失去焦点，免得“失焦即保存”抢在“删除”前面
    ["pointerdown", "mousedown"].forEach((t) => del.addEventListener(t, (ev) => { ev.preventDefault(); ev.stopPropagation(); }));
    del.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const j = inlineIndex(); if (j < 0) { closeInline(); return; }
      const name = edgeName(S.edges[j]);
      deleteEdge(j, () => hint(`已删除 ${name}。`));
    });
    box.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    box.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); ev.stopPropagation(); saveInline(false); }
      else if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); cancelInline(); }
    });
    coef.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowUp" && ev.key !== "ArrowDown") return;
      ev.preventDefault();
      let v = parseCoef(coef.value); if (!Number.isFinite(v)) v = S.inline ? S.inline.orig.coef : 0;
      v += (ev.key === "ArrowUp" ? 1 : -1) * (ev.shiftKey ? 1 : 0.1);
      coef.value = String(Math.round(v * 1000) / 1000);
      coef.classList.remove("ci-bad");
    });
    coef.addEventListener("input", () => coef.classList.remove("ci-bad"));
    box.addEventListener("focusout", (ev) => {                 // 焦点离开整个小框：保存
      const t = S.inline; if (!t || t.box !== box || t.done) return;
      if (ev.relatedTarget && box.contains(ev.relatedTarget)) return;
      setTimeout(() => {
        if (S.inline !== t || t.done) return;
        if (document.activeElement && box.contains(document.activeElement)) return;
        saveInline(true);
      }, 0);
    });
    S.sel = { kind: "edge", idx: i };
    hint(`${edgeName(e)} 的系数：输入新值后按 Enter 保存（↑↓ 每次 ±0.1），Esc 取消。`);
    draw();
    const focus = () => { if (S.inline && S.inline.box === box && !S.inline.done) { coef.focus(); coef.select(); } };
    focus(); setTimeout(focus, 0);                              // 等浏览器处理完这次按下再聚焦，免得焦点被抢走
  }
  function placeInline() {
    const t = S.inline; if (!t || t.done) return;
    const i = inlineIndex();
    if (i < 0) { closeInline(); return; }
    const p = (S.labelPos || {})[t.key]; if (!p) return;
    let left = null, top = null;
    try {                                                       // SVG 坐标 → 相对于图框的像素位置
      const host = t.box.parentNode, m = svg.getScreenCTM();
      if (m && host && typeof host.getBoundingClientRect === "function" && typeof m.a === "number") {
        const pt = svg.createSVGPoint(); pt.x = p.x; pt.y = p.y;
        const q = pt.matrixTransform(m), hr = host.getBoundingClientRect();
        left = q.x - hr.left; top = q.y - hr.top;
      }
    } catch (e) { left = null; }
    if (left === null) {                                        // 退路：按 viewBox 比例放
      const vb = (svg.getAttribute("viewBox") || "0 0 760 300").split(/\s+/).map(Number);
      t.box.style.left = ((p.x - vb[0]) / vb[2] * 100).toFixed(2) + "%";
      t.box.style.top = ((p.y - vb[1]) / vb[3] * 100).toFixed(2) + "%";
      return;
    }
    t.box.style.left = left.toFixed(1) + "px"; t.box.style.top = top.toFixed(1) + "px";
  }
  function closeInline() {
    const t = S.inline; if (!t) return;
    t.done = true; S.inline = null;
    t.box.remove();
  }
  function cancelInline() {
    if (!S.inline) return;
    closeInline(); S.sel = null;
    hint(S.addEdge ? "已取消修改。" + EDGE_HINT : "已取消修改。");
    draw();
  }
  // quiet = true：失焦或改点别的边时保存；输入无效就放弃修改，不留下打不开的错误状态
  function saveInline(quiet) {
    const t = S.inline; if (!t || t.done) return false;
    const i = inlineIndex();
    if (i < 0) { closeInline(); return false; }
    const e = S.edges[i];
    const c = parseCoef(t.coef.value), k = Math.round(Number(String(t.lag.value).trim() === "" ? NaN : t.lag.value));
    const bad = !Number.isFinite(c) ? "系数须为数字" : !Number.isFinite(k) ? "滞后须为 0–20 之间的整数" : edgeEditError(i, c, k);
    if (bad) {
      if (quiet) { closeInline(); S.sel = null; hint(`${bad}，${edgeName(e)} 未修改。`, true); draw(); return false; }
      t.coef.classList.add("ci-bad"); hint(bad + "。改好后按 Enter，Esc 取消。", true);
      t.coef.focus(); t.coef.select();
      return false;
    }
    closeInline(); S.sel = null;
    if (c === t.orig.coef && k === t.orig.lag) { hint(S.addEdge ? EDGE_HINT : ""); draw(); return true; }
    const name = `${e.from} → ${e.to}`;
    const lagNote = k !== t.orig.lag ? `，滞后 ${k} 期` : "";
    hint(`正在把 ${name} 的系数改为 ${fnum(c)}${lagNote}……`);
    setEdge(i, c, k, (r) => {
      const warn = stabilityNote(r);
      hint(`已把 ${name} 的系数改为 ${fnum(c)}${lagNote}。` + (warn ? " " + warn : ""), !!warn);
    }, (err) => hint(`没能修改 ${name}：${err.message}`, true));
    draw();
    return true;
  }

  function showNodeEditor(name) {
    const n = nodeByName(name), box = $("causalEditor"); box.innerHTML = ""; box.classList.remove("hidden");
    box.append(el("b", {}, name));
    const sd = el("input", { type: "number", step: "0.1", min: "0", value: n.noise_sd });
    const dist = el("select");
    [["normal", "正态"], ["t", "t 分布"], ["uniform", "均匀"]].forEach(([v, t]) => dist.append(el("option", { value: v }, t)));
    dist.value = n.noise || "normal";
    const df = el("input", { type: "number", step: "1", min: "2.1", value: n.df || 5, title: "t 分布自由度" });
    const dfL = el("span", {}, "自由度");
    const syncDf = () => [df, dfL].forEach((x) => x.classList.toggle("hidden", dist.value !== "t"));
    dist.onchange = syncDf; syncDf();
    const ok = el("button", { class: "btn-small primary" }, "应用"), del = el("button", { class: "btn-small" }, "删除这个变量");
    box.append(el("span", {}, "噪声标准差"), sd, el("span", {}, "分布"), dist, dfL, df, ok, del);
    if (n.extra) box.append(el("span", { class: "small" }, `非线性部分：${n.extra}`));
    editorOpened(box);
    ok.onclick = () => {
      if (String(sd.value).trim() === "") { msg("请填写噪声标准差", "err"); return; }
      const dfv = String(df.value).trim() === "" ? n.df : Number(df.value);
      const sn = snap(); Object.assign(n, { noise_sd: Number(sd.value), noise: dist.value, df: dfv }); commitGraph(sn);
    };
    del.onclick = () => deleteNodes([name]);
  }
  // 删除变量（节点编辑框的“删除这个变量”，以及选中后按 Delete / 框选多个后按 Delete）
  function deleteNodes(names) {
    names = names.filter((nm) => nodeByName(nm));
    if (!names.length) return;
    const gone = new Set(names);
    const uses = (extra, nm) => new RegExp(`(^|[^\\w])${nm.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}([^\\w]|$)`, "u").test(extra);
    const users = S.nodes.filter((o) => !gone.has(o.name) && o.extra && names.some((nm) => uses(o.extra, nm))).map((o) => o.name);
    if (users.length) { msg(`「${names.join("、")}」出现在 ${users.join("、")} 的非线性项里，请先在方程文本里删掉这些项`, "err"); return; }
    if (S.nodes.length - gone.size < 1) { msg("至少保留一个变量", "err"); return; }
    const sn = snap();
    S.nodes = S.nodes.filter((o) => !gone.has(o.name));
    S.edges = S.edges.filter((e) => !gone.has(e.from) && !gone.has(e.to));
    names.forEach((nm) => { delete S.pos[nm]; });
    S.sel = null; hideEditor(); closeInline(); commitGraph(sn);
  }
  function addVariable() {
    const used = new Set(S.nodes.map((n) => n.name));
    let k = S.nodes.length + 1; while (used.has("x" + k)) k++;
    const name = "x" + k, ps = Object.values(S.pos);
    const x = ps.length ? Math.max(...ps.map((p) => p.x)) + 150 : 90, y = ps.length ? Math.min(...ps.map((p) => p.y)) : 70;
    const sn = snap();
    S.nodes.push({ name, noise_sd: 1, noise: "normal", df: 5, noise_coef: 1, const: 0, extra: "" });
    S.pos[name] = { x: x > 1400 ? 90 : x, y: x > 1400 ? y + 260 : y };
    // 加完变量直接进入连边模式：接下来点起点、再点终点就能连上
    setEdgeMode(true, `已添加变量 ${name}（只含噪声）。现在是连边模式：点起点变量，箭头跟着鼠标走，再点终点变量；Esc 退出。`);
    commitGraph(sn);
  }

  // ---------------------------------------------------------------- 实时预览
  function preview(now) {
    clearTimeout(S.timer);
    S.timer = setTimeout(runPreview, now ? 0 : 400);
  }
  async function runPreview() {
    if (!S.model) return;
    const seq = ++S.pseq;
    // 预览长度：空着用 300；填了就按填的值，只限制在 10–2000 之内，并在预览里写明（不再把 0 悄悄换成 300）
    const nRaw = numIn("causalN", 300), nIn = Number.isFinite(nRaw) ? Math.round(nRaw) : 300;
    let n = Math.max(10, Math.min(2000, nIn));
    let fault = readFault(), note = n !== nIn ? `预览长度限制在 10–2000 点，这里用 ${n} 点。` : "";
    if (fault) {
      const fl = faultList(fault), keep = fl.filter((f) => !(f.tau > 1900));
      if (keep.length < fl.length) note = fl.length > 1 ? zhEn(`有 ${fl.length - keep.length} 个故障的 τ 超出预览长度（最多 2000 点），预览中不注入它们；生成数据集时照常注入。`,
        `${fl.length - keep.length} fault(s) start beyond the preview length (at most 2000 points) and are left out of the preview; the dataset still gets them.`)
        : "τ 超出预览长度（最多 2000 点），预览中不注入故障；生成数据集时照常注入。";
      const tmax = Math.max(0, ...keep.map((f) => +f.tau || 0));
      if (tmax > n - 10) n = Math.min(2000, tmax + 100);
      fault = keep.length ? (keep.length === 1 ? keep[0] : keep) : null;
    }
    try {
      const r = await post("/api/causal/preview", { text: $("causalText").value, n, seed: numIn("causalSeed", undefined),
        burn_in: numIn("causalBurn", undefined), fault });
      if (seq !== S.pseq) return;
      renderPreview(r, note);
    } catch (e) {
      if (seq !== S.pseq) return;
      RS(r => r.failed("causal"));
      $("causalWarn").innerHTML = "";
      $("causalWarn").append(el("div", { class: "msg err" }, e.message));
    }
  }

  function seriesFigure(r) {
    const names = Object.keys(r.series), k = names.length, ncol = k > 3 ? 2 : 1;
    const W = 760, PW = W / ncol, PH = 86, rows = Math.ceil(k / ncol);
    const s = svgEl("svg", { viewBox: `0 0 ${W} ${rows * PH + 4}`, role: "img" });
    const lab = r.labels || {}, onset = lab.onset || {}, roots = new Set(lab.roots || []), tau = lab.tau;
    names.forEach((nm, i) => {
      const ys = r.series[nm], n = ys.length;
      const x0 = (i % ncol) * PW, y0 = Math.floor(i / ncol) * PH;
      const L = x0 + 40, Rr = x0 + PW - 8, T = y0 + 20, B = y0 + PH - 12;
      let lo = Math.min(...ys), hi = Math.max(...ys); if (hi === lo) { hi += 1; lo -= 1; }
      const X = (t) => L + (Rr - L) * (n === 1 ? 0 : t / (n - 1)), Y = (v) => T + (B - T) * (1 - (v - lo) / (hi - lo));
      s.append(svgEl("rect", { x: L, y: T, width: Rr - L, height: B - T, fill: "#ffffff", stroke: COL.line }));
      const on = onset[nm], isRoot = roots.has(nm), hit = on !== undefined && on <= n;
      if (hit) s.append(svgEl("rect", { x: X(on - 1), y: T, width: Rr - X(on - 1), height: B - T, fill: COL.orange, "fill-opacity": 0.1 }));
      if (tau && tau <= n) s.append(svgEl("line", { x1: X(tau - 1), x2: X(tau - 1), y1: T, y2: B, stroke: COL.orange, "stroke-dasharray": "4 3" }));
      const cut = hit ? on - 1 : n;
      const path = (a, b) => ys.slice(a, b).map((v, j) => `${j ? "L" : "M"}${X(a + j).toFixed(1)},${Y(v).toFixed(1)}`).join("");
      if (cut > 0) s.append(svgEl("path", { d: path(0, Math.min(n, cut + 1)), fill: "none", stroke: color(i), "stroke-width": 1.1 }));
      if (hit) s.append(svgEl("path", { d: path(cut, n), fill: "none", stroke: isRoot ? COL.bad : COL.orange, "stroke-width": 1.3 }));
      let status = "";
      if (isRoot) status = lab.mode === "sensor" ? "  · 根因（传感器故障）" : "  · 根因";
      else if (hit) status = `  · 受影响，自 t=${on} 起`;
      s.append(txt(L, y0 + 13, nm + status, `font-size:11.5px;font-weight:600;fill:${isRoot ? COL.bad : hit ? "#8a5a1f" : COL.ink}`, "start"));
      s.append(txt(L - 4, T + 8, hi.toFixed(2), `font-size:9.5px;fill:${COL.muted}`, "end"));
      s.append(txt(L - 4, B, lo.toFixed(2), `font-size:9.5px;fill:${COL.muted}`, "end"));
    });
    return s;
  }

  function corrTable(c) {
    const t = el("table", { class: "causal-heat" }), hr = el("tr");
    hr.append(el("th", {}, ""));
    c.names.forEach((nm) => hr.append(el("th", {}, nm)));
    t.append(hr);
    c.matrix.forEach((row, i) => {
      const tr = el("tr"); tr.append(el("th", { class: "left" }, c.names[i]));
      row.forEach((v) => {
        const td = el("td", {}, v === null ? "—" : v.toFixed(2));
        if (v !== null && typeof FigStyle !== "undefined") {   // 发散色图：负相关蓝、正相关红、0 为白
          td.style.background = FigStyle.diverging(v);
          if (Math.abs(v) > 0.6) td.style.color = "var(--text-on-dark)";
        } else if (v !== null) td.style.background = `color-mix(in srgb, var(${v >= 0 ? "--accent" : "--danger"}) ${(Math.abs(v) * 70).toFixed(1)}%, transparent)`;
        if (v !== null && typeof FigStyle === "undefined" && Math.abs(v) > 0.55) td.style.color = "var(--text-on-dark)";
        tr.append(td);
      });
      t.append(tr);
    });
    return t;
  }

  function renderPreview(r, note) {
    const w = $("causalWarn"); w.innerHTML = "";
    [...(r.warnings || []), ...(note ? [note] : [])].forEach((s) => w.append(el("div", { class: "causal-warn" }, "⚠ " + s)));
    const o = $("causalOrder"); o.innerHTML = "";
    const m = r.model || S.model;
    if (m) {
      o.append(el("div", { class: "causal-order" },
        `生成顺序：${m.order.join(" → ")}。` + (m.kind === "dynamic"
          ? `动态模型逐期计算：每一期按此顺序依次代入方程（滞后项取前几期的值），先预热 ${+$("causalBurn").value} 期再保留。`
          : "静态模型按此顺序依次代入方程，各期相互独立。")));
    }
    const lab = r.labels || {};
    if (lab.roots && lab.roots.length) {
      const parts = Object.entries(lab.onset).map(([v, t]) => `${v}（t=${t}）`);
      const many = (lab.faults || []).length > 1;
      const head = many ? zhEn(`故障标签：${lab.faults.length} 个故障，根因 ${lab.faults.map((f) => `${f.root}（τ=${f.tau}）`).join("、")}`,
                               `Fault labels: ${lab.faults.length} faults, root causes ${lab.faults.map((f) => `${f.root} (τ=${f.tau})`).join(", ")}`)
        : `故障标签：根因 ${lab.roots.join("、")}，τ=${lab.tau}`;
      o.append(el("div", { class: "small" }, head + `；受影响变量及开始时刻：${parts.join("、") || "无"}。`
        + (lab.mode === "sensor" && !many ? "传感器故障不进入方程，因此不向下游传播。" : "")
        + (lab.roots.length > 1 ? zhEn("几个根因同时存在的时刻，root_cause 列写成逗号分隔的几个变量（例如 x1,x3）。", " Where several root causes are present at once, the root_cause column lists them separated by commas (e.g. x1,x3).") : "")));
    }
    const box = $("causalPreview"); box.innerHTML = "";
    box.append(figure(`各变量时间序列（预览 ${r.n} 点，种子 ${r.seed}）`, seriesFigure(r)));
    box.append(el("h2", { style: "margin-top:var(--sp3)" }, "相关系数矩阵（预览样本）"));
    const sc = el("div", { class: "scroll" }); sc.append(corrTable(r.corr)); box.append(sc);
    box.append(el("p", { class: "small" }, "相关来自因果结构：链式和分叉中变量相关，汇合结构中两个原因彼此不相关。预览只用较短样本，数字有抽样波动。"));
    if (!S.textDirty) markFresh();   // 方程改了还没重新解析时，预览虽然更新了，图仍是旧的，继续标旧
  }

  // ---------------------------------------------------------------- 生成数据集
  async function saveDataset() {
    const btn = $("causalSave"), m = $("causalMsg");
    busy(btn, m, "正在生成数据集……");
    try {
      const r = await post("/api/causal/simulate", { text: $("causalText").value, n: numReq("causalN"),
        seed: numReq("causalSeed"), burn_in: numReq("causalBurn"), fault: readFault(true), name: $("causalName").value });
      if (typeof setDatasets === "function") setDatasets(r.datasets);
      btn.disabled = false;
      msg(`已存为数据集「${r.dataset.name}」（${r.dataset.rows} 行）。除各变量外还有标签列：fault（0/1）、fault_type、root_cause、affected；`
        + "方程、故障和种子记在数据集说明里，可精确重现。" + (r.warnings && r.warnings.length ? " 注意：" + r.warnings.join("；") : ""));
    } catch (e) { fail(btn, m, e); }
  }

  // ---------------------------------------------------------------- 模板
  function applyTemplate(key) {
    const t = S.templates.find((x) => x.key === key); if (!t) return;
    $("causalTplDesc").textContent = pickLang(t, "description");
    $("causalText").value = t.text;
    S.pos = {};
    S.pendingFault = t.fault;
    return parseText().then(() => { setFault(S.pendingFault); S.pendingFault = null; draw(); preview(true); });
  }

  async function loadTemplates() {
    let r;
    try { r = await post("/api/causal/templates", {}); } catch (e) { r = await getJSON("/api/causal/templates"); }
    S.templates = r.templates || []; S.faultTypes = r.fault_types || [];
    const sel = $("causalTpl"); sel.innerHTML = "";
    sel.append(el("option", { value: "" }, "（自己写方程）"));
    S.templates.forEach((t) => sel.append(el("option", { value: t.key }, `${t.name} · ${t.kind === "dynamic" ? "动态" : "静态"}`)));
    const ft = $("causalFtype"); ft.innerHTML = "";
    S.faultTypes.forEach((f) => ft.append(el("option", { value: f.key }, f.name)));
    syncFault();
    extraSfx().forEach((sfx) => { const sel = $("causalFtype" + sfx), keep = sel.value; sel.innerHTML = "";
      S.faultTypes.forEach((f) => sel.append(el("option", { value: f.key }, f.name))); if (keep) sel.value = keep; syncOne(sfx); });
  }

  // ---------------------------------------------------------------- 画布交互（canvaskit.js，没加载时跳过）
  // 缩放按钮、小地图、点阵、框选多个变量一起拖动 / 删除、拖动吸附网格、⌘/Ctrl+Z 撤销（按“方程文本 + 节点位置”的快照）
  function ckRecord() { if (S.ck) S.ck.record(); }
  function ckRestore(st) {
    closeInline(); S.sel = null; S.edgeSrc = null; S.band = null; hideEditor();
    const same = st.text === $("causalText").value;
    S.pos = clone(st.pos || {});
    $("causalText").value = st.text;
    if (same) { draw(); save(); hint("已撤销。"); return; }
    parseText().then(() => hint("已撤销。"));
  }
  function attachCanvasKit() {
    const CK = window.CanvasKit;
    if (!CK || typeof CK.attach !== "function" || !svg || !svg.parentNode) return;
    S.ck = CK.attach(svg.parentNode, {
      svg: () => svg,
      attr: "data-node",
      noDrag: "[data-handle]",
      nodes: () => S.nodes.filter((n) => S.pos[n.name]).map((n) => ({ id: n.name, x: S.pos[n.name].x - R, y: S.pos[n.name].y - R, w: 2 * R, h: 2 * R })),
      canSelect: () => !S.band && !S.addEdge,
      moveStart: () => { ckRecord(); S.fixedView = viewBox(); },
      move: (map) => { Object.keys(map).forEach((k) => { S.pos[k] = { x: Math.round(map[k].x + R), y: Math.round(map[k].y + R) }; }); draw(); },
      moveEnd: () => { S.fixedView = null; draw(); save(); },
      select: (ids) => { closeInline(); if (ids.length === 1) nodeClick(ids[0]); else { S.sel = null; hideEditor(); draw(); } },
      current: () => (S.sel && S.sel.kind === "node" && !S.inline ? [S.sel.name] : []),
      remove: (ids) => deleteNodes(ids),
      snapshot: () => ({ text: $("causalText").value, pos: clone(S.pos) }),
      restore: ckRestore,
      active: () => { const tab = $("tab-causal"); return !tab || !tab.classList.contains("hidden"); },
      scope: () => $("tab-causal") || $("causalBox"),
    });
  }

  // ---------------------------------------------------------------- 入口
  async function causalInit() {
    const box = $("causalBox");
    if (!box || S.ready) return;
    S.ready = true;
    build(box);
    attachCanvasKit();
    svg.addEventListener("pointermove", pointerMove);
    svg.addEventListener("pointerup", pointerUp);
    svg.addEventListener("pointercancel", pointerUp);
    $("causalParse").onclick = parseText;
    $("causalSave").onclick = saveDataset;
    $("causalText").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); parseText(); } });
    $("causalText").addEventListener("input", () => { $("causalTpl").value = ""; S.textDirty = true; });
    $("causalTpl").onchange = () => applyTemplate($("causalTpl").value);
    $("causalAddVar").onclick = addVariable;
    $("causalAddFault").onclick = () => { const sfx = addFault(); if (sfx) { draw(); preview(); $("causalRoot" + sfx).focus(); } };
    $("causalAddEdge").onclick = () => setEdgeMode(!S.addEdge);
    if (typeof makeClosable === "function")
      S.editorUi = makeClosable($("causalEditor"), { button: false, isOpen: () => !$("causalEditor").classList.contains("hidden") && !S.band,
                                                    onClose: () => { hideEditor(); S.sel = null; draw(); } });
    // Esc：先取消正在拉的箭头，再退出连边模式（其他浮层开着时由它们先处理）
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape" || ev.defaultPrevented) return;
      const tab = $("tab-causal"); if (tab && tab.classList.contains("hidden")) return;
      if (S.inline) { ev.preventDefault(); cancelInline(); return; }
      if (S.band) { ev.preventDefault(); cancelBand(); return; }
      if (S.addEdge) { ev.preventDefault(); setEdgeMode(false, "已退出连边模式。"); }
    });
    document.addEventListener("figstylechange", () => { if ($("causalRoot")) draw(); });
    document.addEventListener("langchange", () => { if ($("causalAddFault")) faultCount(); });   // 切深浅色时表单可能还没建好
    $("causalRelayout").onclick = () => { if (!S.model) return; ckRecord(); S.pos = {}; S.nodes.forEach((n) => { S.pos[n.name] = { ...(S.model.layout[n.name] || { x: 90, y: 70 }) }; }); draw(); save(); };
    ["causalRoot", "causalFtype", "causalMode"].forEach((id) => $(id).addEventListener("change", () => { syncFault(); draw(); preview(); }));
    ["causalDelta", "causalTau", "causalPeriod", "causalProb", "causalN", "causalSeed", "causalBurn"].forEach((id) =>
      $(id).addEventListener("input", () => preview()));
    try {
      await loadTemplates();
    } catch (e) { msg(e.message, "err"); return; }
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(STORE_KEY) || "null"); } catch (e) { saved = null; }
    if (saved && saved.text && saved.text.trim()) {
      $("causalText").value = saved.text; S.pos = saved.pos || {};
      $("causalTpl").value = (S.templates.find((t) => t.text === saved.text) || {}).key || "";
      const t = S.templates.find((x) => x.key === $("causalTpl").value);
      $("causalTplDesc").textContent = t ? pickLang(t, "description") : "";
      await parseText();
      if (t) { setFault(t.fault); draw(); preview(true); }
    } else if (S.templates.length) {
      $("causalTpl").value = S.templates[0].key;
      await applyTemplate(S.templates[0].key);
    }
    S.initDone = true;                            // 模板载入完（AI 操作页面要等它，免得模板的故障设置盖掉刚填的值）
  }

  // AI 操作页面（pagedrive_model.js）用：读当前因果图；按改好的图更新方程（和在图上编辑一样走 /api/causal/from_graph）；
  // 立即预览（不等输入框改动后的 0.4 秒）。不改页面自己的行为。
  async function driveCommit(nodes, edges) {
    const sn = snap();
    S.nodes = clone(nodes); S.edges = clone(edges);
    S.sel = null; hideEditor(); closeInline();
    let err = null;
    await commitGraph(sn, null, (e) => { err = e; });
    if (err) throw err;
  }
  window.causalDrive = {
    ready: () => !!S.initDone,
    graph: () => clone({ nodes: S.nodes, edges: S.edges }),
    commit: driveCommit,
    preview: () => { clearTimeout(S.timer); return runPreview(); },
  };

  window.causalInit = causalInit;
})();
