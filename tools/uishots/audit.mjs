// 在页面里跑的版面检查，返回 [{issue, detail}]。只看当前看得见的页面。
export const AUDIT = `(() => {
  const out = [], push = (issue, detail) => { if (out.length < 60) out.push({ issue, detail: String(detail).slice(0, 220) }); };
  const vw = innerWidth, de = document.documentElement;
  const vis = e => { if (e.checkVisibility && !e.checkVisibility()) return false; const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.display !== "none" && +s.opacity > .05; };
  const scr = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p); if ((/auto|scroll|hidden/.test(o.overflowX) && p.scrollWidth > p.clientWidth + 1) || (/auto|scroll|hidden/.test(o.overflowY) && p.scrollHeight > p.clientHeight + 1)) return true; } return false; };
  const nm = e => e.tagName.toLowerCase() + (e.id ? "#" + e.id : "") + "." + String(e.className.baseVal ?? e.className).split(/\\s+/).slice(0, 2).join(".") + " “" + (e.textContent || "").trim().slice(0, 40) + "”";
  if (de.scrollWidth > vw + 1) push("page-overflow-x", de.scrollWidth + " > " + vw);
  const tab = document.querySelector("section.tab:not(.hidden)");
  const roots = [document.querySelector(".sidebar"), document.querySelector(".topbar"), tab, ...document.querySelectorAll('[role="dialog"], .dock')].filter(e => e && vis(e));
  roots.forEach(root => {
    root.querySelectorAll("button, a, label, h1, h2, h3, h4, td, th, span, b, p, li, select, input").forEach(e => {
      if (!vis(e) || e.closest("svg")) return;
      const s = getComputedStyle(e);
      // 文字被截断：没有省略号却溢出，或者省略号截断但没有悬停全文
      if (e.children.length === 0 && (e.textContent || "").trim() && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0 && s.overflowX !== "visible" && !e.closest(".scroll, .tablewrap, pre, textarea")) push(s.textOverflow === "ellipsis" ? "ellipsis" : "clipped-text", nm(e));
      if ((e.tagName === "BUTTON") && e.scrollWidth > e.clientWidth + 2 && s.textOverflow !== "ellipsis") push("button-overflow", nm(e));
      const r = e.getBoundingClientRect();
      if (r.right > vw + 1 && !scr(e)) push("off-right", nm(e) + " right=" + Math.round(r.right));
      if (e.children.length === 0 && (e.textContent || "").trim() && parseFloat(s.fontSize) < 11) push("tiny-text", nm(e) + " " + s.fontSize);
    });
    // 控件互相重叠
    const ctl = [...root.querySelectorAll("button, select, input:not([type=hidden]), a[href]")].filter(e => vis(e) && !e.closest("svg, .uxauto"));
    for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < Math.min(ctl.length, i + 25); j++) {
      const a = ctl[i], b = ctl[j]; if (a.contains(b) || b.contains(a)) continue;
      const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
      const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
      if (w > 3 && h > 3 && !(scr(a) && !b.closest('[role=dialog]'))) push("overlap", nm(a) + " × " + nm(b));
    }
  });
  if (tab) {
    // 图里的文字互相压住 / 伸出图外
    [...tab.querySelectorAll("svg[role=img]")].filter(vis).slice(0, 14).forEach((svg, k) => {
      const box = svg.getBoundingClientRect(), ts = [...svg.querySelectorAll("text")].filter(t => (t.textContent || "").trim() && vis(t)).slice(0, 160).map(t => [t, t.getBoundingClientRect()]);
      let n = 0;
      ts.forEach(([t, r]) => { if (r.left < box.left - 2 || r.right > box.right + 2 || r.top < box.top - 3 || r.bottom > box.bottom + 3) { if (n++ < 4) push("svg-text-out", "图" + (k + 1) + " “" + t.textContent.slice(0, 30) + "”"); } });
      n = 0;
      for (let i = 0; i < ts.length; i++) for (let j = i + 1; j < ts.length; j++) { const p = ts[i][1], q = ts[j][1];
        const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
        if (w > 3 && h > 4 && n++ < 4) push("svg-text-overlap", "图" + (k + 1) + " “" + ts[i][0].textContent.slice(0, 24) + "” × “" + ts[j][0].textContent.slice(0, 24) + "”"); }
      if (n === 0 && ts.length && ts.some(([t]) => /NaN|undefined/.test(t.textContent))) push("svg-nan", "图" + (k + 1));
    });
    const f = [...tab.querySelectorAll(".figure svg, .plate svg")].filter(vis)[0];
    if (f) { const r = f.getBoundingClientRect(), y = r.top + scrollY; push("info-first-figure", "第一张图上沿 " + Math.round(y) + "，下沿 " + Math.round(y + r.height) + "（窗口高 " + innerHeight + "）"); }
    if (/undefined|\\[object|NaN(?![a-z])/.test(tab.innerText)) push("bad-text", (tab.innerText.match(/.{0,30}(undefined|\\[object|NaN).{0,30}/) || [""])[0]);
  }
  return out;
})()`;
