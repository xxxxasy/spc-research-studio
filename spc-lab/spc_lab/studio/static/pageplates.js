"use strict";
/* 文献知识库、研究笔记本、研究档案三页顶上的图版：把这些页自己存的内容（卡片、笔记、页面顺序）画成图。
   只数已有的记录，不另外算统计量，也不画没有的东西：没有记录时只写一句话。依赖 common.js、plates.js。 */
const PagePlates = (() => {
  const en = () => typeof LANG !== "undefined" && LANG === "en";
  const T = (zh, e) => (en() ? e : zh);
  const tv = s => (en() && typeof trEn === "function" ? trEn(String(s)) : String(s));
  const cut = (s, n) => { s = String(s); let w = 0, i = 0; for (; i < s.length; i++) { w += s.charCodeAt(i) > 255 ? 2 : 1; if (w > n) return s.slice(0, Math.max(1, i - 1)) + "…"; } return s; };
  const text = (svg, a, s) => { const t = svgEl("text", a); t.textContent = s; svg.append(t); return t; };
  const tip = (n, s) => { const t = svgEl("title"); t.textContent = s; n.append(t); return n; };
  // 能点的图形：鼠标、键盘都能用
  function press(n, label, go) {
    n.setAttribute("tabindex", "0"); n.setAttribute("role", "button"); n.setAttribute("aria-label", label); n.classList.add("ppbtn");
    n.addEventListener("click", e => { e.stopPropagation(); go(); });   // 不让整张图跟着放大 n.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); go(); } });
    return n;
  }
  const base = (w, h, label) => svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "group", "aria-label": label, "data-plate": "count", class: "ppsvg" });

  // 横条图：一行一类，条长是个数，右端写数
  function bars(items, label, width = 424, L = 158) {
    const rowH = 26, nc = Math.round((L - 10) / 6), R = 40, W = width, H = items.length * rowH + 8, svg = base(W, H, label), mx = Math.max(1, ...items.map(d => d.n));
    svg.append(svgEl("line", { x1: L, y1: 2, x2: L, y2: H - 4, stroke: "var(--fs-text)" }));
    items.forEach((d, i) => {
      const y = i * rowH + 4, g = svgEl("g"), w = (W - L - R) * d.n / mx;
      g.append(svgEl("rect", { x: 0, y: y - 1, width: W, height: rowH - 2, fill: "transparent" }));
      if (w > 0) g.append(svgEl("rect", { x: L, y: y + 3, width: Math.max(1.5, w).toFixed(1), height: rowH - 12, fill: i === 0 && !d.flat ? "var(--fs-c1)" : "var(--paper-muted)" }));
      const t = text(g, { x: L - 8, y: y + rowH / 2 + 1, "text-anchor": "end" }, cut(d.name, nc)); if (cut(d.name, nc) !== String(d.name)) tip(t, d.name);
      text(g, { x: L + w + 6, y: y + rowH / 2 + 1, class: "lbl" }, String(d.n));
      if (d.go) press(g, d.say || `${d.name} ${d.n}`, d.go);
      svg.append(g);
    });
    return svg;
  }
  // 点图：一个点是一篇文献，按年份排，同一年往上摞
  function years(cards, go) {
    const ys = cards.map(c => +c.year).filter(y => y > 1900), lo = Math.min(...ys), hi = Math.max(...ys), by = {};
    const W = 424, L = 16, Rr = 16, span = Math.max(1, hi - lo), step = (W - L - Rr) / span, r = Math.min(6, Math.max(2.4, step * .42));
    const cnt = {}; ys.forEach(y => { cnt[y] = (cnt[y] || 0) + 1; }); const top = Math.max(...Object.values(cnt)), H = Math.max(120, Math.min(260, top * (2 * r + 2) + 44)), dy = Math.min(2 * r + 2, (H - 44) / top);
    const svg = base(W, H, T("每篇文献的发表年份", "Publication year of each paper")), X = y => L + (y - lo) * step + (span === 1 && lo === hi ? (W - L - Rr) / 2 : 0);
    svg.append(svgEl("line", { x1: L - 8, y1: H - 26, x2: W - Rr + 8, y2: H - 26, stroke: "var(--fs-text)" }));
    const every = [1, 2, 5, 10, 20, 25, 50].find(k => span / k <= 7) || 50, marks = [];
    for (let y = Math.ceil(lo / every) * every; y <= hi; y += every) marks.push(y);
    if (!marks.length) marks.push(lo);
    marks.forEach(y => { svg.append(svgEl("line", { x1: X(y), y1: H - 26, x2: X(y), y2: H - 21, stroke: "var(--fs-text)" })); text(svg, { x: X(y), y: H - 8, "text-anchor": "middle" }, String(y)); });
    cards.filter(c => +c.year > 1900).forEach(c => {
      const k = by[c.year] = (by[c.year] || 0) + 1, p = svgEl("circle", { cx: X(+c.year).toFixed(1), cy: (H - 26 - r - 2 - (k - 1) * dy).toFixed(1), r, fill: c.builtin ? "var(--fs-c1)" : "var(--fs-c2)" });
      tip(p, `${c.year} · ${c.title || c.id}`); svg.append(press(p, `${c.year}, ${c.title || c.id}`, () => go(c)));
    });
    return svg;
  }
  // 日期点图：近 12 周每周记了几条，按类别摞色块
  function weeks(entries, kinds, now = new Date()) {
    const day = 864e5, d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()), mon = new Date(d0 - ((d0.getDay() + 6) % 7) * day), N = 12, start = new Date(mon - (N - 1) * 7 * day);
    const cells = Array.from({ length: N }, () => ({}));
    let total = 0;
    entries.forEach(e => { const t = new Date(String(e.created || "").replace(" ", "T")); const k = Math.floor((t - start) / (7 * day)); if (k >= 0 && k < N) { cells[k][e.kind] = (cells[k][e.kind] || 0) + 1; total++; } });
    const W = 424, H = 170, L = 26, B = 26, sum = c => Object.values(c).reduce((a, b) => a + b, 0), mx = Math.max(1, ...cells.map(sum)), svg = base(W, H, T("近 12 周每周的新记录", "New records per week, last 12 weeks"));
    const bw = (W - L) / N, Y = v => H - B - v * (H - B - 12) / mx, col = ["var(--fs-c1)", "var(--fs-c2)", "var(--fs-c3)", "var(--fs-c4)", "var(--border-strong)"];
    svg.append(svgEl("line", { x1: L, y1: H - B, x2: W, y2: H - B, stroke: "var(--fs-text)" }));
    text(svg, { x: L - 6, y: Y(mx) + 4, "text-anchor": "end" }, String(mx)); text(svg, { x: L - 6, y: H - B + 4, "text-anchor": "end" }, "0");
    cells.forEach((c, i) => {
      let y0 = 0; const at = new Date(+start + i * 7 * day), lab = `${at.getMonth() + 1}/${at.getDate()}`;
      kinds.forEach((k, j) => { const n = c[k.k] || 0; if (!n) return; const q = svgEl("rect", { x: (L + i * bw + 3).toFixed(1), y: Y(y0 + n).toFixed(1), width: (bw - 6).toFixed(1), height: (Y(y0) - Y(y0 + n)).toFixed(1), fill: col[j % col.length] }); tip(q, `${lab} · ${tv(k.t)} ${n}`); svg.append(q); y0 += n; });
      if (i % 3 === 0 || i === N - 1) text(svg, { x: L + i * bw + bw / 2, y: H - 8, "text-anchor": "middle" }, lab);
    });
    return { svg, total, legend: kinds.map((k, j) => ({ name: tv(k.t), c: col[j % col.length] })).filter((_, j) => entries.some(e => e.kind === kinds[j].k)) };
  }
  function show(id, before, head, figs, caption) {
    let box = $(id); if (!box) { box = el("div", { id, class: "ppbox", "data-noi18n": "1" }); before(box); }
    box.replaceChildren(el("div", { class: "concl", role: "heading", "aria-level": "2" }, head));
    if (figs.length) box.append(Plates.plate(figs, caption));
    return box;
  }
  const legend = items => { const p = el("div", { class: "legend" }); items.forEach(i => { const s = el("span", { class: "ppkey" }); s.append(el("i", { style: `background:${i.c}` }), document.createTextNode(i.name)); p.append(s); }); return p; };

  // ---------------------------------------------------------------- 文献知识库
  function knowledge(host, cards, act) {
    if (!host || typeof Plates === "undefined") return;
    const use = cards.filter(c => !c.excluded), before = b => host.prepend(b);
    if (!use.length) { show("kbPlate", before, T("知识库还是空的：上传论文，或新建一张卡片", "The knowledge base is empty: upload a paper or create a card"), []); return; }
    const by = new Map(); use.forEach(c => (c.charts || []).forEach((k, i) => { const o = by.get(k) || { key: k, name: (c.chart_labels || [])[i] || k, n: 0 }; o.n++; by.set(k, o); }));
    const top = [...by.values()].sort((a, b) => b.n - a.n), ys = use.map(c => +c.year).filter(y => y > 1900), lo = Math.min(...ys), hi = Math.max(...ys);
    const lead = top.length ? top.filter(t => t.n === top[0].n) : [];
    const nm = lead.slice(0, 2).map(t => tv(t.name));
    const head = T(`${use.length} 篇文献${ys.length ? `，${lo === hi ? lo : `${lo}–${hi}`} 年` : ""}${lead.length ? `；讲得最多的是 ${nm.join("、")}（${lead.length > 1 ? "各 " : ""}${top[0].n} 篇）` : ""}`,
      `${use.length} papers${ys.length ? `, ${lo === hi ? lo : `${lo}–${hi}`}` : ""}${lead.length ? `; most often on ${nm.join(" and ")} (${top[0].n}${lead.length > 1 ? " each" : ""})` : ""}`);
    const figs = [], capt = [];
    if (ys.length) { figs.push(figure(T("发表年份", "Publication year"), years(use, c => act.open(c.id)))); capt.push(T("一个点是一篇文献，黑色为内置，蓝色为你加入的；点一下打开它的卡片。", "each dot is one paper, black for built-in cards and blue for yours; click it to open the card.")); }
    if (top.length) { figs.push(figure(T("用到的控制图和方法", "Charts and methods used"), bars(top.slice(0, 8).map(t => ({ name: tv(t.name), n: t.n, go: () => act.filter(t.key), say: T(`只看${t.name}的 ${t.n} 篇`, `Show the ${t.n} papers on ${tv(t.name)}`) })), T("用到的控制图和方法", "Charts and methods used"))));
      capt.push(T(`数字是篇数，一篇可以算进几类${top.length > 8 ? `，只画最多的 8 类（共 ${top.length} 类）` : ""}；点一行只看这些卡片。`, `numbers are papers, one paper can count in several rows${top.length > 8 ? `; the 8 most frequent of ${top.length} are drawn` : ""}; click a row to list those cards.`)); }
    show("kbPlate", before, head, figs, capt.map((c, i) => (capt.length > 1 ? "ab"[i] + T("，", ", ") : "") + c).join(en() ? " " : ""));
  }

  // ---------------------------------------------------------------- 研究笔记本
  function notebook(host, S, kinds) {
    if (!host || typeof Plates === "undefined") return;
    const st = S.project.stages, done = st.filter(s => s.progress > 0).sort((a, b) => b.progress - a.progress), w = weeks(S.entries, kinds), n = S.entries.length, open = S.entries.filter(e => e.kind === "task" && !e.done).length;
    const head = n ? T(`${n} 条记录${w.total ? `，近 12 周 ${w.total} 条` : "，近 12 周没有新记录"}${open ? `；还有 ${open} 件待办` : ""}`, `${n} records${w.total ? `, ${w.total} in the last 12 weeks` : ", none in the last 12 weeks"}${open ? `; ${open} open to-dos` : ""}`)
      : done.length ? T(`走得最远的是${done[0].name}（${done[0].progress}%）；笔记本里还没有记录`, `Furthest along: ${tv(done[0].name)} (${done[0].progress}%); no records yet`)
      : T("笔记本还是空的：先写一份研究方案", "The notebook is empty: start with a study plan");
    const f = w.total ? [figure(T("近 12 周每周的新记录", "New records per week, last 12 weeks"), w.svg), figure(T("各类记录", "Records by kind"), bars(kinds.map(k => ({ name: tv(k.t), n: S.entries.filter(e => e.kind === k.k).length, flat: true })), T("各类记录", "Records by kind")))] : [];
    if (f.length) f[0].querySelector(".ftitle, svg").after(legend(w.legend));
    show("nbPlate", b => host.prepend(b), head, f, T("a，横轴是每周星期一的日期，高度是那一周新建的条数。b，到现在为止各类记录的总数。", "a, weeks start on Monday; the height is the number of records created that week. b, all records so far by kind."));
  }

  // ---------------------------------------------------------------- 研究档案
  function profile(host, data, nextPages, titles) {
    if (!host || typeof Plates === "undefined") return;
    const pt = p => tv((typeof PAGE_TITLES !== "undefined" && PAGE_TITLES[p]) || p), short = p => pt(p).split(/[·・]/).pop().trim();
    const seq = [...(data.sequences || [])].sort((a, b) => b.count - a.count), ks = ["params", "scenarios", "custom_stats", "style", "edits", "sequences"].filter(k => titles[k]);
    const kept = ks.filter(k => k !== "sequences").reduce((a, k) => a + (data[k] || []).length, 0);
    const head = seq.length && seq[0].count > 1 ? T(`你最常从“${short(seq[0].from)}”去“${short(seq[0].to)}”（${seq[0].count} 次）${kept ? `；档案里记着 ${kept} 条你的习惯` : "；还没有存过参数或场景"}`, `You most often go from “${short(seq[0].from)}” to “${short(seq[0].to)}” (${seq[0].count} times)${kept ? `; ${kept} of your settings are kept` : "; no parameters or scenarios saved yet"}`)
      : kept ? T(`档案里记着 ${kept} 条你的习惯`, `${kept} of your settings are kept`) : T("档案还是空的：先存一组常用参数", "The profile is empty: start by saving your usual parameters");
    const figs = [figure(T("档案里存了什么", "What the profile holds"), bars(ks.map(k => ({ name: tv(titles[k]), n: (data[k] || []).length, flat: true, go: () => { const s = $("pfSec-" + k); if (s) { if (s._pu) s._pu.open(); s.scrollIntoView({ behavior: "smooth", block: "start" }); } } })), T("档案里存了什么", "What the profile holds")))];
    if (seq.length) figs.push(figure(T("最常走的几步", "Your most frequent steps"), bars(seq.slice(0, ks.length).map(s => ({ name: `${short(s.from)} → ${short(s.to)}`, n: s.count, go: () => goPage(s.to) })), T("最常走的几步", "Your most frequent steps"), 424, 244)));
    show("pfPlate", b => host.prepend(b), head, figs, T(`${seq.length ? "a，" : ""}每一类存了几条；点一行跳到那一段。${seq.length ? "b，从一页去下一页的次数；点一行打开后一页。" : ""}`, `${seq.length ? "a, " : ""}entries kept in each section; click a row to jump there.${seq.length ? " b, how often you went from one page to the next; click a row to open the second page." : ""}`));
  }
  return { bars, years, weeks, knowledge, notebook, profile };
})();
if (typeof module !== "undefined") module.exports = { PagePlates };
