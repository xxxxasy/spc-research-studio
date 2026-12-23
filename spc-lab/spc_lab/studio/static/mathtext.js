"use strict";
// mathtext.js：界面里的数学符号排版（离线、无依赖）。
// 写法是 LaTeX 的一个常用子集，放在 $...$ 里：$x_t$、$a_{t-1}$、$\sigma^2$、$\bar{X}$、$\hat{\mu}_0$、$\lambda \le 1$。
//   MathText.html(s)        → 安全的 HTML 字符串（变量斜体、真正的上下标、希腊字母）；$ 外面的文字原样转义
//   MathText.render(node,s) → 把 s 排好放进 node（替换原内容）
//   MathText.svg(textEl,s)  → 在 SVG <text> 里用 <tspan> 画上下标（导出的 SVG/PNG/PDF 里也是真上下标）
//   MathText.plain(s)       → 纯文本（Unicode 上下标），给 title 提示、CSV、日志用
//   MathText.renderAll(root)→ 把 root 里带 data-math 属性的元素按其文字排版
// 不认识的命令原样显示（去掉反斜杠），不会报错。
(function (root) {
  const GREEK = {
    alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ", vartheta: "ϑ",
    iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ", tau: "τ", upsilon: "υ",
    phi: "φ", varphi: "φ", chi: "χ", psi: "ψ", omega: "ω",
    Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Phi: "Φ", Psi: "Ψ", Omega: "Ω",
  };
  const SYM = {
    le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠", approx: "≈", sim: "∼", times: "×", cdot: "·", pm: "±", mp: "∓",
    infty: "∞", sum: "∑", prod: "∏", int: "∫", partial: "∂", nabla: "∇", in: "∈", to: "→", rightarrow: "→", leftarrow: "←",
    mid: "∣", ldots: "…", cdots: "⋯", top: "⊤", prime: "′", lvert: "|", rvert: "|", Vert: "‖", lVert: "‖", rVert: "‖",
    max: "max", min: "min", log: "log", ln: "ln", exp: "exp", Pr: "Pr", E: "E", Var: "Var", Cov: "Cov", arg: "arg",
    quad: " ", qquad: "  ", ",": " ", ";": " ", " ": " ", "{": "{", "}": "}", "%": "%", "$": "$", "_": "_", "#": "#",
  };
  const UPRIGHT_FN = new Set(["max", "min", "log", "ln", "exp", "Pr", "E", "Var", "Cov", "arg"]);
  const ACCENT = { bar: "̄", hat: "̂", tilde: "̃", dot: "̇", ddot: "̈", vec: "⃗", overline: "̅" };
  const SUB = { 0: "₀", 1: "₁", 2: "₂", 3: "₃", 4: "₄", 5: "₅", 6: "₆", 7: "₇", 8: "₈", 9: "₉", "+": "₊", "-": "₋", "−": "₋", "=": "₌", "(": "₍", ")": "₎",
    a: "ₐ", e: "ₑ", h: "ₕ", i: "ᵢ", j: "ⱼ", k: "ₖ", l: "ₗ", m: "ₘ", n: "ₙ", o: "ₒ", p: "ₚ", r: "ᵣ", s: "ₛ", t: "ₜ", u: "ᵤ", v: "ᵥ", x: "ₓ" };
  const SUP = { 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹", "+": "⁺", "-": "⁻", "−": "⁻", "=": "⁼", "(": "⁽", ")": "⁾",
    n: "ⁿ", i: "ⁱ", T: "ᵀ", t: "ᵗ", k: "ᵏ", "*": "*", "′": "′" };

  // ---------------------------------------------------------------- 解析：$...$ 里的内容 → 节点树
  // 节点：{t:"var"|"num"|"op"|"fn"|"text", s} | {t:"sub"|"sup", base, arg} | {t:"acc", acc, arg} | {t:"grp", kids}
  function parse(src) {
    let i = 0;
    function group(stopAt) {
      const kids = [];
      while (i < src.length) {
        const c = src[i];
        if (stopAt && c === stopAt) { i++; break; }
        if (c === "_" || c === "^") {
          i++;
          const arg = atom();
          const base = kids.length ? kids.pop() : { t: "text", s: "" };
          // x_t^2：下标和上标叠在同一个底上
          if (base.t === "sub" && c === "^") kids.push({ t: "subsup", base: base.base, sub: base.arg, sup: arg });
          else if (base.t === "sup" && c === "_") kids.push({ t: "subsup", base: base.base, sub: arg, sup: base.arg });
          else kids.push({ t: c === "_" ? "sub" : "sup", base, arg });
          continue;
        }
        kids.push(atom());
      }
      return { t: "grp", kids };
    }
    function atom() {
      if (i >= src.length) return { t: "text", s: "" };
      const c = src[i];
      if (c === "{") { i++; return group("}"); }
      if (c === "\\") {
        i++;
        let name = "";
        if (/[A-Za-z]/.test(src[i] || "")) { while (i < src.length && /[A-Za-z]/.test(src[i])) name += src[i++]; }
        else name = src[i++] || "";
        if (name === "left" || name === "right" || name === "big" || name === "Big") return atom();
        if (name === "text" || name === "mathrm" || name === "operatorname") {
          const g = atom(); return { t: "text", s: flat(g) };
        }
        if (name === "mathbf" || name === "boldsymbol" || name === "bm") { const g = atom(); return { t: "bold", arg: g }; }
        if (name === "frac") { const a = atom(), b = atom(); return { t: "frac", a, b }; }
        if (name === "sqrt") { const a = atom(); return { t: "sqrt", arg: a }; }
        if (ACCENT[name]) return { t: "acc", acc: name, arg: atom() };
        if (GREEK[name]) return { t: /^[A-Z]/.test(name) ? "op" : "var", s: GREEK[name] };
        if (UPRIGHT_FN.has(name)) return { t: "fn", s: SYM[name] };
        if (SYM[name] !== undefined) return { t: "op", s: SYM[name] };
        return { t: "text", s: name };
      }
      i++;
      if (/[A-Za-z]/.test(c)) return { t: "var", s: c };
      if (/[0-9.]/.test(c)) { let s = c; while (i < src.length && /[0-9.]/.test(src[i])) s += src[i++]; return { t: "num", s }; }
      if (c === "-") return { t: "op", s: "−" };
      if (c === "*") return { t: "op", s: "∗" };
      if (c === "'") return { t: "op", s: "′" };
      if (c === " ") return { t: "text", s: "" };
      return { t: "op", s: c };
    }
    return group(null);
  }
  function flat(n) {
    if (!n) return "";
    if (n.t === "grp") return n.kids.map(flat).join("");
    if (n.s !== undefined) return n.s;
    return "";
  }

  // ---------------------------------------------------------------- 拆分 $...$
  function segments(s) {
    s = String(s == null ? "" : s);
    const out = [];
    let i = 0, buf = "";
    while (i < s.length) {
      const c = s[i];
      if (c === "\\" && s[i + 1] === "$") { buf += "$"; i += 2; continue; }
      if (c === "$") {
        const j = s.indexOf("$", i + 1);
        if (j > i) { if (buf) out.push({ text: buf }); buf = ""; out.push({ math: s.slice(i + 1, j) }); i = j + 1; continue; }
      }
      buf += c; i++;
    }
    if (buf) out.push({ text: buf });
    return out;
  }

  // ---------------------------------------------------------------- HTML
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function toHtml(n) {
    switch (n.t) {
      case "grp": return n.kids.map(toHtml).join("");
      case "var": return `<i>${esc(n.s)}</i>`;
      case "num": case "fn": case "text": return esc(n.s);
      case "op": return /^[=<>≤≥≠≈∼±×·→←∈]$/.test(n.s) ? `<span class="mt-rel">${esc(n.s)}</span>` : esc(n.s);
      case "bold": return `<b>${toHtml(n.arg)}</b>`;
      case "sub": return `${toHtml(n.base)}<sub>${toHtml(n.arg)}</sub>`;
      case "sup": return `${toHtml(n.base)}<sup>${toHtml(n.arg)}</sup>`;
      case "subsup": return `${toHtml(n.base)}<span class="mt-ss"><sup>${toHtml(n.sup)}</sup><sub>${toHtml(n.sub)}</sub></span>`;
      case "acc":
        if (n.acc === "bar" || n.acc === "overline") return `<span class="mt-bar">${toHtml(n.arg)}</span>`;
        if (n.acc === "hat" || n.acc === "tilde" || n.acc === "vec") return `<span class="mt-acc" data-acc="${ { hat: "^", tilde: "~", vec: "→" }[n.acc]}">${toHtml(n.arg)}</span>`;
        return toHtml(n.arg) + ACCENT[n.acc];
      case "frac": return `<span class="mt-frac"><span>${toHtml(n.a)}</span><span>${toHtml(n.b)}</span></span>`;
      case "sqrt": return `√<span class="mt-bar">${toHtml(n.arg)}</span>`;
      default: return "";
    }
  }
  function html(s) {
    return segments(s).map(seg => seg.math !== undefined ? `<span class="mt">${toHtml(parse(seg.math))}</span>` : esc(seg.text)).join("");
  }
  function render(node, s) { if (node) { node.innerHTML = html(s); } return node; }
  function renderAll(rootNode) {
    const r = rootNode || (typeof document !== "undefined" ? document : null);
    if (!r || !r.querySelectorAll) return;
    r.querySelectorAll("[data-math]").forEach(e => { const src = e.getAttribute("data-math") || e.textContent; render(e, src); });
  }

  // ---------------------------------------------------------------- 纯文本（Unicode）
  function toPlain(n, mode) {
    const map = (str) => {
      if (!mode) return str;
      const tbl = mode === "sub" ? SUB : SUP;
      let out = "";
      for (const ch of str) { if (tbl[ch] === undefined) return null; out += tbl[ch]; }
      return out;
    };
    switch (n.t) {
      case "grp": { const parts = n.kids.map(k => toPlain(k, mode)); return parts.some(p => p === null) ? null : parts.join(""); }
      case "var": case "num": case "fn": case "text": case "op": return map(n.s);
      case "bold": return toPlain(n.arg, mode);
      case "sub": case "sup": {
        const b = toPlain(n.base, mode); if (b === null) return null;
        const a = toPlain(n.arg, n.t);
        if (a !== null) return b + a;
        const raw = toPlain(n.arg, null);
        return mode ? null : `${b}${n.t === "sub" ? "_" : "^"}${raw.length > 1 ? "(" + raw + ")" : raw}`;
      }
      case "subsup": return toPlain({ t: "sup", base: { t: "sub", base: n.base, arg: n.sub }, arg: n.sup }, mode);
      case "acc": { const a = toPlain(n.arg, mode); if (a === null) return null; return [...a].length === 1 ? a + ACCENT[n.acc] : a; }
      case "frac": { const a = toPlain(n.a, null), b = toPlain(n.b, null); return mode ? null : `(${a})/(${b})`; }
      case "sqrt": { const a = toPlain(n.arg, null); return mode ? null : `√(${a})`; }
      default: return "";
    }
  }
  function plain(s) { return segments(s).map(seg => seg.math !== undefined ? (toPlain(parse(seg.math), null) || seg.math) : seg.text).join(""); }

  // ---------------------------------------------------------------- SVG（<tspan> 上下标，导出后仍然正确）
  const SVGNS = "http://www.w3.org/2000/svg";
  function svgSpans(n, out, level, shift) {
    const push = (s, style) => { if (s) out.push({ s, level, shift, style }); };
    switch (n.t) {
      case "grp": n.kids.forEach(k => svgSpans(k, out, level, shift)); break;
      case "var": push(n.s, "italic"); break;
      case "num": case "fn": case "text": case "op": push(n.s, ""); break;
      case "bold": { const st = out.length; svgSpans(n.arg, out, level, shift); for (let k = st; k < out.length; k++) out[k].style = (out[k].style + " bold").trim(); break; }
      case "sub": svgSpans(n.base, out, level, shift); svgSpans(n.arg, out, level + 1, shift + 0.28); break;
      case "sup": svgSpans(n.base, out, level, shift); svgSpans(n.arg, out, level + 1, shift - 0.42); break;
      case "subsup": svgSpans(n.base, out, level, shift); svgSpans(n.sub, out, level + 1, shift + 0.28); svgSpans(n.sup, out, level + 1, shift - 0.42); break;
      case "acc": {
        const a = toPlain(n.arg, null) || "";
        const italic = n.arg.t === "var" || (n.arg.t === "grp" && n.arg.kids.length === 1 && n.arg.kids[0].t === "var");
        push([...a].length === 1 ? a + ACCENT[n.acc] : a, italic ? "italic" : ""); break;
      }
      default: push(toPlain(n, null) || "", "");
    }
  }
  // textEl：已有的 <text>（字号取它的 font-size，默认 12）；s：可以含 $...$ 的字符串。返回 textEl。
  function svg(textEl, s) {
    if (!textEl) return textEl;
    while (textEl.firstChild) textEl.removeChild(textEl.firstChild);
    const doc = textEl.ownerDocument || (typeof document !== "undefined" ? document : null);
    const spans = [];
    segments(s).forEach(seg => {
      if (seg.math !== undefined) svgSpans(parse(seg.math), spans, 0, 0);
      else spans.push({ s: seg.text, level: 0, shift: 0, style: "" });
    });
    // 一段纯文字、没有上下标、没有斜体：直接放文字，最简单
    if (spans.every(p => p.level === 0 && !p.style)) { textEl.textContent = spans.map(p => p.s).join(""); return textEl; }
    let cur = 0;
    spans.forEach(p => {
      const t = doc.createElementNS(SVGNS, "tspan");
      t.textContent = p.s;
      if (p.style.includes("italic")) t.setAttribute("font-style", "italic");
      if (p.style.includes("bold")) t.setAttribute("font-weight", "bold");
      if (p.level > 0) t.setAttribute("font-size", (p.level === 1 ? 72 : 60) + "%");
      // 用 dy 移动基线（em 相对于这一段自己的字号，换算回父字号）；下一段再移回来
      const scale = p.level === 0 ? 1 : (p.level === 1 ? 0.72 : 0.6);
      const want = p.shift, d = (want - cur) / scale;
      if (Math.abs(d) > 1e-9) t.setAttribute("dy", d.toFixed(3) + "em");
      cur = want;
      textEl.append(t);
    });
    if (Math.abs(cur) > 1e-9) { const t = doc.createElementNS(SVGNS, "tspan"); t.setAttribute("dy", (-cur).toFixed(3) + "em"); t.textContent = "​"; textEl.append(t); }
    return textEl;
  }
  // 粗略宽度（em）：排版留空间用
  function widthEm(s) {
    const spans = [];
    segments(s).forEach(seg => { if (seg.math !== undefined) svgSpans(parse(seg.math), spans, 0, 0); else spans.push({ s: seg.text, level: 0 }); });
    let w = 0;
    spans.forEach(p => { for (const ch of p.s) w += (/[　-鿿＀-￯]/.test(ch) ? 1 : 0.56) * (p.level === 0 ? 1 : p.level === 1 ? 0.72 : 0.6); });
    return w;
  }
  const hasMath = (s) => segments(s).some(seg => seg.math !== undefined);

  const MathText = { html, render, renderAll, svg, plain, widthEm, hasMath, parse, segments };
  root.MathText = MathText;
  if (typeof module !== "undefined" && module.exports) module.exports = MathText;

  if (typeof document !== "undefined" && !document.getElementById("mtStyle")) {
    const st = document.createElement("style"); st.id = "mtStyle";
    st.textContent = ".mt{font-family:\"Latin Modern Math\",\"STIX Two Math\",\"Cambria Math\",\"Times New Roman\",serif;font-size:1.06em;white-space:nowrap}" +
      ".mt i{font-style:italic}.mt sub,.mt sup{font-size:.72em;line-height:0}.mt sub{vertical-align:-.25em}.mt sup{vertical-align:.45em}" +
      ".mt .mt-rel{padding:0 .22em}.mt-bar{text-decoration:overline;text-decoration-thickness:.06em;text-underline-offset:0}" +
      ".mt-acc{position:relative;display:inline-block}.mt-acc::after{content:attr(data-acc);position:absolute;left:0;right:0;top:-.62em;text-align:center;font-size:.8em;font-style:normal}" +
      ".mt-ss{display:inline-flex;flex-direction:column;vertical-align:-.3em;line-height:1;font-size:.72em}.mt-ss sub,.mt-ss sup{font-size:1em;vertical-align:0}" +
      ".mt-frac{display:inline-flex;flex-direction:column;vertical-align:middle;text-align:center;font-size:.9em;line-height:1.1}.mt-frac>span:first-child{border-bottom:1px solid currentColor;padding:0 .15em}";
    (document.head || document.documentElement).append(st);
  }
})(typeof window !== "undefined" ? window : globalThis);
