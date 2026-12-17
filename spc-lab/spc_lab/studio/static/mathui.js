"use strict";
// mathui.js：把 mathtext.js 接到界面上（在 i18n.js、mathtext.js 之后、common.js 之前加载）。
//   mathHtml(s)          → 先按当前语言翻译（tr），再把 $...$ 排成真正的上下标，返回安全的 HTML
//   mathInto(node, s)    → 同上，直接放进 node；有公式时 node.dataset.plain 记下 Unicode 纯文本，
//                          node.dataset.tex 记下翻译后的源文（报告导出 Word 时写成 Word 公式）
//   mathPlain(s)         → 翻译后的 Unicode 纯文本（title 提示、<option>、CSV 用）
//   mathRenderAll(root)  → 静态 HTML 里带 data-math="源文" 的元素按当前语言排版；切换中英文时自动重排。
// title 提示和 <option> 放不了 HTML：直接写 Unicode（X̄、σ̂、R̄/d₂），或在脚本里用 mathPlain。
// 静态元素写法：<label data-noi18n data-math="控制限宽度 $L$（$\sigma_z$ 的倍数）">控制限宽度 L（σ 的倍数）</label>
// data-noi18n 让 i18n.js 不去逐个文字节点翻译排好的内容；翻译由这里按 data-math 源文整句查表完成，
// 所以 I18N_DICT 的键要写成带 $...$ 的源文。
(function () {
  const T = (s) => { s = s == null ? "" : String(s); return typeof tr === "function" ? tr(s) : s; };
  const has = () => typeof MathText !== "undefined";
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function mathHtml(s) { const t = T(s); return has() ? MathText.html(t) : esc(t); }
  function mathPlain(s) { const t = T(s); return has() ? MathText.plain(t) : t; }
  // opts.live（默认 true）：记下源文（data-math）并让 i18n 跳过，切换语言时自动按新语言重排；
  // 文字本身已经分好中英文（如智能解读）、由调用方自己重画时传 { live: false }。
  function mathInto(node, s, opts = {}) {
    if (!node) return node;
    const t = T(s);
    if (has() && MathText.hasMath(t)) {
      MathText.render(node, t); node.dataset.plain = MathText.plain(t); node.dataset.tex = t;
      if (opts.live !== false) {
        if (!node.hasAttribute("data-noi18n")) node.setAttribute("data-mathlive", "");   // 记住 data-noi18n 是这里加的
        node.setAttribute("data-math", String(s)); node.setAttribute("data-noi18n", "");
      }
    } else {
      // 没有公式：照旧放原文，翻译交给 i18n.js（它记得中文原文，来回切换都对）
      node.textContent = s == null ? "" : String(s);
      if (node.dataset) { delete node.dataset.plain; delete node.dataset.tex; }
      node.removeAttribute("data-math");
      if (node.hasAttribute("data-mathlive")) { node.removeAttribute("data-noi18n"); node.removeAttribute("data-mathlive"); }
    }
    return node;
  }
  function mathRenderAll(root) {
    const r = root || document;
    if (!r || !r.querySelectorAll) return;
    r.querySelectorAll("[data-math]").forEach(e => {
      let src = e.getAttribute("data-math");
      if (!src) { src = e.textContent; e.setAttribute("data-math", src); }
      const t = T(src);
      if (has() && MathText.hasMath(t)) { MathText.render(e, t); e.dataset.plain = MathText.plain(t); }
      else e.textContent = t;
      e.setAttribute("data-noi18n", "");
    });
  }
  window.mathHtml = mathHtml; window.mathPlain = mathPlain; window.mathInto = mathInto; window.mathRenderAll = mathRenderAll;
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => mathRenderAll());
    else mathRenderAll();
    document.addEventListener("langchange", () => mathRenderAll());
  }
})();
