"use strict";
// 数据中心的数据预览增强（参考 Positron 的 Data Explorer）：
//  - 每列一个小卡片：类型、缺失率、均值 / 标准差（文字列：不同取值个数）和一个小直方图（文字列：最常见取值的条形）；
//    概况在服务器上按整列计算（/api/data/profile），不只看前几行。
//  - 预览表：点列名临时排序（升序 → 降序 → 取消），上方的筛选条（列、运算符、值）只影响预览，不改数据集；
//    排序和筛选在服务器上对整份数据做（/api/data/explore），表里显示前 200 行。
// 依赖 common.js（$、el、post）和 data.js（preview、previewId）。不改 data.js：在这里把全局的 preview 包一层。

const DPX = (() => {
  const en = () => typeof LANG !== "undefined" && LANG === "en";
  // 界面文字：中文 → 英文（同时登记进 I18N_DICT，切换语言时自动替换）
  const S = {
    strip: ["各列概况", "Column overview"],
    stripNote: ["按整列计算；点卡片可按这一列筛选。", "Computed over the full column; click a card to filter on that column."],
    num: ["数值", "Numeric"], text: ["文字", "Text"],
    oldTable: ["列概况（详细表）", "Column summary (detailed table)"],
    explore: ["数据预览", "Data preview"],
    col: ["列", "Column"], op: ["条件", "Condition"], val: ["值", "Value"],
    add: ["筛选", "Filter"], clear: ["清除筛选和排序", "Clear filters and sort"],
    only: ["筛选和排序只影响这里的预览，不改数据集。", "Filters and sorting only affect this preview; the dataset is unchanged."],
    sortTip: ["点列名排序：升序 → 降序 → 取消", "Click a column name to sort: ascending → descending → off"],
    rowNo: ["行号", "Row"],
    missing: ["缺失", "missing"], notMissing: ["非缺失", "not missing"],
    eq: ["等于", "equals"], ne: ["不等于", "not equal"], contains: ["包含", "contains"],
    loading: ["正在读取……", "Loading…"],
    valPh: ["数字或文字", "number or text"],
  };
  // 只补词典里还没有的词条，不改别处已有的译法
  if (typeof I18N_DICT !== "undefined") Object.values(S).forEach(([zh, e]) => { if (!(zh in I18N_DICT)) I18N_DICT[zh] = e; });
  const T = (k) => (en() ? S[k][1] : S[k][0]);
  const TT = (zh, e) => (en() ? e : zh);
  const NUM_OPS = [["=", "="], ["!=", "≠"], [">", ">"], [">=", "≥"], ["<", "<"], ["<=", "≤"], ["missing", "missing"], ["present", "notMissing"]];
  const TEXT_OPS = [["=", "eq"], ["!=", "ne"], ["contains", "contains"], ["missing", "missing"], ["present", "notMissing"]];
  const OP_SHOW = { "=": "=", "!=": "≠", ">": ">", ">=": "≥", "<": "<", "<=": "≤" };

  let st = { id: null, profile: null, sort: null, filters: [], root: null };

  function nf(v, d = 4) {
    if (v === null || v === undefined || v === "") return "—";
    if (typeof v !== "number") return String(v);
    if (!isFinite(v)) return "—";
    if (Number.isInteger(v) && Math.abs(v) < 1e9) return String(v);
    const a = Math.abs(v);
    if (a !== 0 && (a < 1e-3 || a >= 1e6)) return v.toExponential(2);
    return String(+v.toPrecision(d));
  }
  const pct = (r) => (r <= 0 ? "0%" : r < 0.001 ? "<0.1%" : (r * 100).toFixed(r < 0.1 ? 1 : 0) + "%");

  // 小直方图（数值列）或条形（文字列 / 取值很少的数值列）
  function sparkSvg(p) {
    const W = 104, H = 30, NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("width", W); svg.setAttribute("height", H);
    svg.setAttribute("class", "dpx-spark"); svg.setAttribute("role", "img");
    let bars = [];
    if (p.hist) {
      const c = p.hist.counts, k = c.length, w = (p.hist.hi - p.hist.lo) / k;
      bars = c.map((n, i) => ({ n, tip: `${nf(p.hist.lo + i * w)} – ${nf(p.hist.lo + (i + 1) * w)}: ${n}` }));
    } else if (p.bars) {
      bars = p.bars.map(([v, n]) => ({ n, tip: `${v}: ${n}`, cat: true }));
      if (p.other) bars.push({ n: p.other, tip: `${TT("其他", "other")}: ${p.other}`, cat: true, other: true });
    }
    const max = Math.max(1, ...bars.map(b => b.n));
    const gap = bars.length && bars[0].cat ? 2 : 1, bw = bars.length ? (W - gap * (bars.length - 1)) / bars.length : W;
    bars.forEach((b, i) => {
      const h = b.n ? Math.max(1.5, (H - 2) * b.n / max) : 0;
      const r = document.createElementNS(NS, "rect");
      r.setAttribute("x", (i * (bw + gap)).toFixed(2)); r.setAttribute("y", (H - h).toFixed(2));
      r.setAttribute("width", Math.max(0.8, bw).toFixed(2)); r.setAttribute("height", h.toFixed(2));
      r.setAttribute("class", b.other ? "dpx-bar other" : b.cat ? "dpx-bar cat" : "dpx-bar");
      const t = document.createElementNS(NS, "title"); t.textContent = b.tip; r.append(t);
      svg.append(r);
    });
    const base = document.createElementNS(NS, "line");
    base.setAttribute("x1", 0); base.setAttribute("x2", W); base.setAttribute("y1", H - 0.5); base.setAttribute("y2", H - 0.5);
    base.setAttribute("class", "dpx-base"); svg.append(base);
    return svg;
  }

  function card(p) {
    const c = el("button", { type: "button", class: "dpx-card" + (p.missing ? " has-miss" : ""),
                             title: TT(`按“${p.name}”筛选`, `Filter on “${p.name}”`) });
    const head = el("div", { class: "dpx-chead" });
    head.append(el("span", { class: "dpx-cname", "data-noi18n": "1" }, p.name),
                el("span", { class: "dpx-type " + (p.kind === "number" ? "num" : "txt") }, p.kind === "number" ? T("num") : T("text")));
    const s1 = el("div", { class: "dpx-line" + (p.missing ? " miss" : "") }, `${T("missing")} ${pct(p.missing_rate)}` + (p.missing ? ` (${p.missing})` : ""));
    let s2;
    if (p.kind === "number") s2 = el("div", { class: "dpx-line" }, p.n ? `x̄ ${nf(p.mean)} · s ${nf(p.sd)}` : "—");
    else s2 = el("div", { class: "dpx-line" }, TT(`${p.distinct} 种取值`, `${p.distinct} distinct`));
    const s3 = p.kind === "number" && p.n ? el("div", { class: "dpx-line dim" }, `${nf(p.min)} … ${nf(p.max)}` + (p.distinct != null ? TT(` · ${p.distinct} 种`, ` · ${p.distinct} distinct`) : "")) : null;
    c.append(head, sparkSvg(p), s1, s2); if (s3) c.append(s3);
    c.onclick = () => {
      const sel = st.root && st.root.querySelector(".dpx-fcol");
      if (!sel) return;
      sel.value = p.name; sel.dispatchEvent(new Event("change", { bubbles: true }));
      const v = st.root.querySelector(".dpx-fval"); if (v && !v.disabled) v.focus();
    };
    return c;
  }

  function stripBox(profile) {
    const box = el("div", { class: "dpx-stripbox" });
    const h = el("div", { class: "dpx-striphead" });
    h.append(el("h2", {}, T("strip")), el("span", { class: "small" }, T("stripNote")));
    const strip = el("div", { class: "dpx-strip" });
    profile.columns.forEach(p => strip.append(card(p)));
    box.append(h, strip);
    return box;
  }

  // ------------------------------------------------------------ 筛选条和可排序的预览表
  function colKind(name) {
    const p = st.profile && st.profile.columns.find(c => c.name === name);
    return p ? p.kind : "number";
  }
  function opOptions(sel, kind) {
    const cur = sel.value; sel.innerHTML = "";
    (kind === "number" ? NUM_OPS : TEXT_OPS).forEach(([v, k]) => sel.append(el("option", { value: v }, S[k] ? T(k) : k)));
    if ([...sel.options].some(o => o.value === cur)) sel.value = cur;
  }
  function filterBar() {
    const bar = el("div", { class: "dpx-fbar" });
    const col = el("select", { class: "dpx-fcol", "aria-label": T("col"), "data-noi18n": "1" });
    (st.profile ? st.profile.columns : []).forEach(p => col.append(el("option", { value: p.name }, p.name)));
    const op = el("select", { class: "dpx-fop", "aria-label": T("op") });
    const val = el("input", { class: "dpx-fval", type: "text", placeholder: T("valPh"), "aria-label": T("val") });
    const add = el("button", { type: "button", class: "btn-small primary" }, T("add"));
    const sync = () => { opOptions(op, colKind(col.value)); val.disabled = ["missing", "present"].includes(op.value); };
    col.onchange = sync; op.onchange = () => { val.disabled = ["missing", "present"].includes(op.value); };
    sync();
    const go = () => {
      const f = { column: col.value, op: op.value, value: val.value.trim() };
      if (!f.column) return;
      if (!["missing", "present"].includes(f.op) && f.value === "") { val.focus(); return; }
      st.filters.push(f); val.value = ""; load();
    };
    add.onclick = go;
    val.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
    bar.append(col, op, val, add);
    return bar;
  }
  function chips() {
    const box = el("div", { class: "dpx-chips" });
    st.filters.forEach((f, i) => {
      const opTxt = OP_SHOW[f.op] || T({ contains: "contains", missing: "missing", present: "notMissing" }[f.op] || "eq");
      const chip = el("span", { class: "dpx-chip" });
      chip.append(el("span", { "data-noi18n": "1" }, f.column), document.createTextNode(` ${opTxt} `),
                  el("span", { "data-noi18n": "1" }, ["missing", "present"].includes(f.op) ? "" : f.value));
      const x = iconButton("close", { class: "dpx-x", "aria-label": TT("删掉这个条件", "Remove this condition") });
      x.onclick = () => { st.filters.splice(i, 1); load(); };
      chip.append(x); box.append(chip);
    });
    if (st.filters.length || st.sort) {
      const c = el("button", { type: "button", class: "btn-small linkish" }, T("clear"));
      c.onclick = () => { st.filters = []; st.sort = null; load(); };
      box.append(c);
    }
    return box;
  }
  function gridTable(r) {
    const t = el("table", { class: "dpx-table" }), hr = el("tr");
    hr.append(el("th", { class: "left dpx-rowno" }, T("rowNo")));
    r.columns.forEach((name) => {
      const on = st.sort && st.sort.column === name;
      const th = el("th", { class: "dpx-sortable" + (on ? " on" : ""), title: T("sortTip"), tabindex: "0",
                            "aria-sort": on ? (st.sort.desc ? "descending" : "ascending") : "none" });
      th.append(el("span", { "data-noi18n": "1" }, name), el("span", { class: "dpx-arrow" }, on ? (st.sort.desc ? " ▼" : " ▲") : " ↕"));
      const click = () => {
        if (!on) st.sort = { column: name, desc: false };
        else if (!st.sort.desc) st.sort = { column: name, desc: true };
        else st.sort = null;
        load();
      };
      th.onclick = click;
      th.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); click(); } };
      hr.append(th);
    });
    t.append(hr);
    r.rows.forEach((row, k) => {
      const tr = el("tr");
      tr.append(el("td", { class: "left dpx-rowno" }, String(r.index[k])));
      row.forEach((v) => tr.append(el("td", { class: v === null || v === "" ? "dpx-na" : "" }, v === null || v === "" ? "—" : (typeof v === "number" ? nf(v, 6) : String(v)))));
      t.append(tr);
    });
    return t;
  }

  let seq = 0;
  // 预览的数据集已经不在列表里了（被删除，例如在“问 AI”里确认删除）：不再向服务器要它的数据（g1-24）
  const gone = (id) => typeof DATASETS !== "undefined" && Array.isArray(DATASETS) && !DATASETS.some(d => d.id === id);
  async function load() {
    const root = st.root; if (!root) return;
    if (gone(st.id)) { st.root = null; return; }
    const my = ++seq;
    const msg = root.querySelector(".dpx-status"), holder = root.querySelector(".dpx-tablebox");
    root.querySelector(".dpx-chips").replaceWith(chips());
    msg.className = "msg dpx-status"; msg.textContent = T("loading");
    try {
      const r = await post("/api/data/explore", { dataset: st.id, filters: st.filters, sort: st.sort, limit: 200 });
      if (my !== seq || !root.isConnected) return;
      holder.innerHTML = ""; holder.append(gridTable(r));
      const shown = r.rows.length;
      msg.textContent = (st.filters.length
        ? TT(`${r.total} / ${r.all} 行符合条件`, `${r.total} of ${r.all} rows match`)
        : TT(`共 ${r.all} 行`, `${r.all} rows`))
        + (shown < r.total ? TT(`，显示前 ${shown} 行`, `, showing the first ${shown}`) : "")
        + TT("。", ". ") + T("only");
    } catch (e) {
      if (my !== seq) return;
      msg.className = "msg err dpx-status"; msg.textContent = e.message;
      if (st.filters.length) st.filters.pop();
    }
  }

  function explorerBox() {
    const box = el("div", { class: "dpx-explore" });
    box.append(el("h2", {}, T("explore")), filterBar(), el("div", { class: "dpx-chips" }),
               el("div", { class: "msg dpx-status" }), el("div", { class: "scroll dpx-tablebox" }));
    return box;
  }

  async function enhance(id) {
    const out = $("dsPreview");
    if (!out || (typeof previewId !== "undefined" && previewId !== id)) return;
    // data.js 的顺序：……“列概况”标题、概况表（.scroll）、缺失提示、“前 N 行”标题、数据表（.scroll，最后一个）
    const rowScroll = out.lastElementChild;
    if (!rowScroll || !rowScroll.classList.contains("scroll")) return;   // 出错时 data.js 只放了一行提示
    const rowHead = rowScroll.previousElementSibling;
    let sumScroll = rowHead ? rowHead.previousElementSibling : null;
    while (sumScroll && !(sumScroll.classList.contains("scroll") && sumScroll.parentNode === out)) sumScroll = sumScroll.previousElementSibling;
    if (gone(id)) return;
    const profile = await post("/api/data/profile", { dataset: id });
    if ((typeof previewId !== "undefined" && previewId !== id) || gone(id)) return;
    st = { id, profile, sort: null, filters: [], root: null };
    // 原来的“列概况”表收进可展开的小节；“前 N 行”换成可排序、可筛选的预览
    const sumHead = sumScroll ? sumScroll.previousElementSibling : null;
    const strip = stripBox(profile);
    if (sumScroll) {
      const det = el("details", { class: "dpx-old" });
      det.append(el("summary", {}, T("oldTable")));
      (sumHead && sumHead.tagName === "H2" ? sumHead : sumScroll).before(strip);
      strip.after(det);
      if (sumHead && sumHead.tagName === "H2") sumHead.remove();
      det.append(sumScroll);
    } else rowScroll.before(strip);
    const exp = explorerBox();
    if (rowHead && rowHead.tagName === "H2") rowHead.remove();
    rowScroll.replaceWith(exp);
    st.root = exp;
    await load();
  }

  document.addEventListener("langchange", () => {
    const out = $("dsPreview");
    if (!st.root || !st.root.isConnected || !out || gone(st.id)) return;
    const old = out.querySelector(".dpx-stripbox"); if (old) old.replaceWith(stripBox(st.profile));
    const keep = { filters: st.filters, sort: st.sort };
    const exp = explorerBox(); st.root.replaceWith(exp); st.root = exp; Object.assign(st, keep);
    const d = out.querySelector(".dpx-old > summary"); if (d) d.textContent = T("oldTable");
    load();
  });

  return { enhance, sparkSvg, nf, state: () => st };
})();

// 在 data.js 的 preview（全局函数）之后补上概况条和预览表；data.js 里的按钮调用的是全局名字，所以换掉就生效
if (typeof preview === "function" && !preview.dpxWrapped) {
  const dpxOrigPreview = preview;
  // eslint-disable-next-line no-global-assign
  preview = async function (id) {
    const r = await dpxOrigPreview.apply(this, arguments);
    try { await DPX.enhance(id); } catch (e) { console.error("datapreview", e); }
    return r;
  };
  preview.dpxWrapped = true;
}
