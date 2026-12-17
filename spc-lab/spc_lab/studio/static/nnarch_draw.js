"use strict";
// nnarch_draw.js：把服务器排好的神经网络结构图（studio/nnarch_draw.py 的 layout）画成 SVG。
// 纯函数、不依赖页面（node 里也能 require 来测试）：
//   NNDraw.markup(L, opt)  → SVG 内部的标记字符串；opt = { live, sel, resFrom, resIndex(src, dst) → 序号, uid }
//   NNDraw.typeset(svg)    → 把带 data-mt 的 <text> 用 MathText 排成真正的上下标（导出的 SVG / PNG / PDF 里也是）
//   NNDraw.STYLES          → 三种画法 [值, 中文名]
// 三种画法：blocks3d 立体块、nodes 神经元、flat 扁平块。图里只有名字、维数和图例；说明文字放在图下方的 HTML 里。
(function (root) {
  const STYLES = [["blocks3d", "立体块"], ["nodes", "神经元"], ["flat", "扁平块"]];
  const SEL = "#1F6FEB";
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const n1 = (v) => (Math.round(v * 10) / 10).toString();
  function plainText(s) {
    if (root.MathText && typeof root.MathText.plain === "function") return root.MathText.plain(s);
    return String(s || "").replace(/\$([^$]*)\$/g, (m, t) => t.replace(/\\times/g, "×").replace(/\\([A-Za-z]+)/g, "$1").replace(/[_^{}]/g, ""));
  }
  // 一段文字：含 $...$ 时留给 typeset 排版（先放纯文字，没有 MathText 时也能看）
  function text(x, y, s, a = {}) {
    const attrs = Object.entries(a).map(([k, v]) => ` ${k}="${esc(v)}"`).join("");
    const mt = /\$/.test(s) ? ` data-mt="${esc(s)}"` : "";
    return `<text x="${n1(x)}" y="${n1(y)}"${attrs}${mt}>${esc(plainText(s))}</text>`;
  }
  function slab(x, y, w, h, ox, oy, c, extra = "") {
    const P = (pts) => pts.map(p => p.map(n1).join(",")).join(" ");
    const st = `stroke="${c.stroke}" stroke-width="0.7" stroke-linejoin="round"${extra}`;
    return `<polygon points="${P([[x, y], [x + ox, y + oy], [x + w + ox, y + oy], [x + w, y]])}" fill="${c.top}" ${st}/>`
      + `<polygon points="${P([[x + w, y], [x + w + ox, y + oy], [x + w + ox, y + h + oy], [x + w, y + h]])}" fill="${c.side}" ${st}/>`
      + `<rect x="${n1(x)}" y="${n1(y)}" width="${n1(w)}" height="${n1(h)}" fill="${c.fill}" ${st}/>`;
  }
  function plus(cx, cy, r, color, sw = 1.1) {
    const k = r * 0.58;
    return `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(r)}" fill="#ffffff" stroke="${color}" stroke-width="${sw}"/>`
      + `<path d="M${n1(cx - k)},${n1(cy)}H${n1(cx + k)}M${n1(cx)},${n1(cy - k)}V${n1(cy + k)}" stroke="${color}" stroke-width="${sw}" fill="none"/>`;
  }
  function neuron(cx, cy, r, b, dropped) {
    if (!dropped) return `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(r)}" fill="${b.fill}" stroke="${b.stroke}" stroke-width="0.8"/>`;
    const k = r * 0.55;
    return `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(r)}" fill="#ffffff" stroke="${b.stroke}" stroke-width="0.8" stroke-dasharray="1.6 1.3"/>`
      + `<path d="M${n1(cx - k)},${n1(cy - k)}L${n1(cx + k)},${n1(cy + k)}M${n1(cx - k)},${n1(cy + k)}L${n1(cx + k)},${n1(cy - k)}" stroke="${b.stroke}" stroke-width="0.8"/>`;
  }
  function block(b, L, opt) {
    const out = [];
    const live = !!opt.live, c = L.colors;
    out.push(`<g class="nn-blk" data-id="${esc(b.id)}"${live ? ' style="cursor:pointer"' : ""}>`);
    if (live) {
      const [hx, hy, hw, hh] = b.hit;
      const sel = opt.sel === b.id, src = opt.resFrom === b.id;
      out.push(`<rect x="${n1(hx)}" y="${n1(hy)}" width="${n1(hw)}" height="${n1(hh)}" rx="6" fill="${sel || src ? SEL : "#ffffff"}"`
        + ` fill-opacity="${sel || src ? 0.07 : 0}" stroke="${sel || src ? SEL : "none"}" stroke-width="1.4"${src ? ' stroke-dasharray="4 3"' : ""}/>`);
    }
    const dash = b.dashed ? ` stroke-dasharray="2.6 1.8"` : "";
    if (b.geo === "slab") {
      out.push(slab(b.x, b.y, b.w, b.h, b.ox, b.oy, b, dash));
    } else if (b.geo === "box") {
      out.push(`<rect x="${n1(b.x)}" y="${n1(b.y)}" width="${n1(b.w)}" height="${n1(b.h)}" rx="4" fill="${b.fill}" stroke="${b.stroke}" stroke-width="0.9"${dash}/>`);
      if (b.inner) out.push(text(b.x + b.w / 2, b.y + b.h / 2 + 4, b.inner, { "text-anchor": "middle", "font-size": 11, fill: c.ink }));
    } else if (b.geo === "stat") {
      out.push(`<rect x="${n1(b.x)}" y="${n1(b.y)}" width="${n1(b.w)}" height="${n1(b.h)}" rx="6" fill="#ffffff" stroke="${b.stroke}" stroke-width="1"/>`);
      out.push(text(b.x + b.w / 2, b.y + b.h / 2 + 4.5, b.inner, { "text-anchor": "middle", "font-size": 13, fill: c.ink }));
    } else if (b.geo === "column") {
      (b.neurons || []).forEach(([x, y, d]) => out.push(neuron(x, y, b.r, b, d)));
      if (b.dots) [-4.5, 0, 4.5].forEach(d => out.push(`<circle cx="${n1(b.dots[0])}" cy="${n1(b.dots[1] + d)}" r="1.25" fill="${c.muted}"/>`));   // ⋮（画成三个点，任何字体都一样）
      if (b.loop && b.neurons && b.neurons.length) {
        const [x, y] = b.neurons[b.neurons.length - 1], r = b.r;
        out.push(`<path d="M${n1(x + r * 0.75)},${n1(y + r * 0.7)}C${n1(x + 13)},${n1(y + 15)} ${n1(x - 13)},${n1(y + 15)} ${n1(x - r * 0.75)},${n1(y + r * 0.7)}"`
          + ` fill="none" stroke="${b.stroke}" stroke-width="0.9" marker-end="url(#${opt.uid}l)"/>`);
      }
    }
    (b.labels || []).forEach(([s, x, y, size, weight, color]) => out.push(text(x, y, s,
      { "text-anchor": "middle", "font-size": size, "font-weight": weight, fill: color })));
    if (live && b.kind === "layer") out.push(text(b.id_pos[0], b.id_pos[1], b.id, { "text-anchor": "middle", "font-size": 9, fill: c.muted }));
    if (live) out.push(`<title>${esc(plainText(b.explain || ""))}</title>`);
    out.push("</g>");
    return out.join("");
  }
  function legendSwatch(it, L) {
    const x = it.x, y = it.y - 4;
    if (it.type === "add") return plus(x + 6, y, 5.5, it.stroke, 1);
    if (it.type === "stat") return `<rect x="${n1(x)}" y="${n1(y - 5)}" width="13" height="10" rx="3" fill="#ffffff" stroke="${it.stroke}" stroke-width="0.9"/>`;
    if (L.style === "blocks3d") return slab(x + 1, y - 6, 6, 11, 5, -3.5, it, it.type === "dropout" ? ` stroke-dasharray="2 1.5"` : "");
    if (L.style === "nodes") return neuron(x + 6, y, 5, it, false).replace("/>", it.type === "dropout" ? ` stroke-dasharray="1.6 1.3"/>` : "/>");
    return `<rect x="${n1(x)}" y="${n1(y - 5)}" width="14" height="10" rx="2" fill="${it.fill}" stroke="${it.stroke}" stroke-width="0.9"${it.type === "dropout" ? ' stroke-dasharray="2 1.5"' : ""}/>`;
  }
  function markup(L, opt = {}) {
    const c = L.colors, uid = opt.uid || "nnd", live = !!opt.live;
    const out = [];
    const mk = (id, col, size = 6) => `<marker id="${id}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="${size}" markerHeight="${size}" orient="auto-start-reverse">`
      + `<path d="M0,0.8 L10,5 L0,9.2 z" fill="${col}"/></marker>`;
    out.push(`<defs>${mk(uid + "e", c.edge)}${mk(uid + "r", c.accent)}${mk(uid + "l", c.muted, 5)}</defs>`);
    out.push(`<rect x="0" y="0" width="${n1(L.width)}" height="${n1(L.height)}" fill="#ffffff"/>`);
    if (L.title) out.push(text(22, 38, L.title, { "font-size": 15, "font-weight": 700, fill: c.ink }));
    // 神经元之间的细连线：一条 path，文件小
    if (L.links && L.links.length) {
      out.push(`<path d="${L.links.map(([a, b, x, y]) => `M${n1(a)},${n1(b)}L${n1(x)},${n1(y)}`).join("")}" fill="none" stroke="${c.link}" stroke-width="0.55" stroke-opacity="0.85"/>`);
    }
    (L.edges || []).forEach(e => {
      if (e.kind === "res") {
        const ri = opt.resIndex ? opt.resIndex(e.src, e.dst) : -1;
        const on = live && opt.sel === "res:" + ri;
        out.push(`<g class="nn-res" data-res="${ri}"${live ? ' style="cursor:pointer"' : ""}>`);
        if (live) out.push(`<path d="${e.d}" fill="none" stroke="#ffffff" stroke-opacity="0" stroke-width="10"/>`);
        out.push(`<path d="${e.d}" fill="none" stroke="${on ? SEL : c.accent}" stroke-width="${on ? 2.4 : 1.3}" marker-end="url(#${uid}r)"/>`);
        if (e.branch) out.push(`<circle cx="${n1(e.points[0][0])}" cy="${n1(e.points[0][1])}" r="2.3" fill="${c.edge}"/>`);
        if (live) out.push(`<title>${esc(e.src + " → " + e.dst)}</title>`);
        out.push("</g>");
      } else {
        const col = e.kind === "res_tail" ? c.accent : c.edge;
        out.push(`<path d="${e.d}" fill="none" stroke="${col}" stroke-width="1.15" marker-end="url(#${uid}${e.kind === "res_tail" ? "r" : "e"})"/>`);
      }
    });
    (L.blocks || []).forEach(b => out.push(block(b, L, { ...opt, uid })));
    (L.adds || []).forEach(a => {
      const ri = opt.resIndex ? opt.resIndex(null, a.to) : -1;
      out.push(`<g class="nn-add" data-res="${ri}"${live ? ' style="cursor:pointer"' : ""}>${plus(a.cx, a.cy, a.r, c.accent)}</g>`);
    });
    (L.legend || []).forEach(it => {
      out.push(legendSwatch(it, L));
      out.push(text(it.x + 20, it.y, it.label, { "font-size": 10, fill: c.body }));
    });
    return out.join("");
  }
  function typeset(svg) {
    if (!svg || !svg.querySelectorAll) return svg;
    const MT = root.MathText;
    svg.querySelectorAll("text[data-mt]").forEach(t => {
      const s = t.getAttribute("data-mt");
      t.removeAttribute("data-mt");
      if (MT && typeof MT.svg === "function") MT.svg(t, s);
    });
    return svg;
  }
  const NNDraw = { markup, typeset, STYLES, plainText };
  root.NNDraw = NNDraw;
  if (typeof module !== "undefined" && module.exports) module.exports = NNDraw;
})(typeof window !== "undefined" ? window : globalThis);
