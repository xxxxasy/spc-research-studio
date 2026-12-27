"use strict";
// 方法论：页面最上方一个统一的上传入口（定义我的统计量 / 复现这篇论文），下面是“定义新统计量”和“我的控制图库”。
// 定义统计量有四种写法：一句话说明（AI 生成代码）、公式、代码、上传文件；AI 生成的代码放在带语法高亮、可编辑的代码框里，
// 旁边显示排好版的公式（本文件自带一个小的 LaTeX → MathML 排版器，不用联网）。参数表里你添加的参数 AI 不会改动。
// 验证（试运行）、保存到控制图库，接入 ARL₀ 校准与偏移扫描，生成“方法”章节；上传文件时顺带给出模拟设置建议。
// 用法：页面里放 <div id="methodBox"></div>，调用 methodInit()（找到 #methodBox 时也会自己启动）。
// 依赖 common.js（$、el、post、getJSON、busy、fail、table、figure、linePlot、color、goPage）；
// 与 sim.js 协作（METHODS、chartRow、syncForm），与 repro.js 协作（reproStartWith），不存在时跳过。
// 其他页面可调用 window.methodChartSpec(编号) 取得自定义统计量的控制图设置；window.methodCodeView(代码) 得到高亮代码框。

let METHOD_INITED = false, METHOD_LIST = [], METHOD_KIND = "formula", METHOD_EDIT_ID = null, METHOD_PLAN = null;
let METHOD_AI = null;          // /api/ai/status 的结果
let METHOD_UPLOAD = null;      // 最近一次读入的文件（/api/method/read_file 的结果）
let METHOD_IMAGES = [];        // 附图：[{name, media_type, data}]

const METHOD_TEMPLATES = {
  formula: "param lam = 0.1   # 平滑系数 λ\ninit z = 0\nz = lam*x + (1-lam)*z_prev\nstat = abs(z)/sqrt(lam/(2-lam))",
  code: [
    "def init(n, p, params):",
    "    # 返回初始状态：每条路径一份（n 条路径同时模拟）",
    "    return {\"z\": np.zeros(n)}",
    "",
    "def statistic(x, state, params):",
    "    # x：单变量为长度 n 的数组（已标准化），多元为 n×p；返回 (统计量, 新状态)",
    "    lam = params[\"lam\"]",
    "    z = lam * x + (1 - lam) * state[\"z\"]",
    "    return np.abs(z) / np.sqrt(lam / (2 - lam)), {\"z\": z}",
  ].join("\n"),
};
const METHOD_FORMULA_HELP = "每行一个赋值，最后一行 stat = …。名字_prev 表示上一时刻的值；param 名字 = 默认值 声明参数，init 名字 = 初值 设初值（缺省 0）。" +
  "可用 x（当前观测）、t、p、pi；函数 abs sqrt exp log tanh sign square sum mean max min norm mahal white clip where；乘方用 **。" +
  "多元时 x 是向量：mahal(v) = vᵀΣ⁻¹v，white(v) = L⁻¹v，sum/mean/max/min(v) 对各变量汇总，x[0] 取第 1 个分量。";
const METHOD_CODE_HELP = "写一个 statistic(x, state, params) 函数（可选 init(n, p, params)），一次处理所有路径（向量化）。只提供 np 的常用函数、mahal、white；" +
  "不能 import、不能用 while、lambda、推导式、以下划线开头的名字或属性；单步超过 2 秒会中止。" +
  "这只是帮你及早发现写错的代码的便利检查，不是安全沙箱：请只运行你自己写的或读过的代码。";
const METHOD_WAYS = [
  ["一句话说明", "写下“检测什么变化”，按“AI 生成代码”：AI 写出公式和 numpy 代码，在本机一个单独的受限进程里自动试运行（限时，超时即中止，不影响控制台本身），不通过会自动修改（最多 3 轮），你确认后再保存。"],
  ["公式", "用控制台的公式写法直接写（每行一个赋值，最后一行 stat = …），按“验证”就能试运行，不需要 AI。"],
  ["代码", "直接写 numpy 的 statistic(x, state, params) 函数。AI 生成的代码也放在这个代码框里，可以随时修改。"],
  ["上传文件", "在本页最上方上传 PDF / Word / LaTeX / Markdown（可加附图），AI 只读和统计量定义有关的部分，生成代码、参数和模拟设置建议。"],
];
const METHOD_DOC_EXT = /\.(pdf|docx|tex|latex|md|markdown|txt)$/i;
const METHOD_IMG_EXT = /\.(png|jpe?g|gif|webp)$/i;

// ================================================================ 纯函数：转义、Python 高亮、LaTeX → MathML
function methodEsc(s) {
  return String(s === null || s === undefined ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

const METHOD_PY_KW = new Set(("False None True and as assert break class continue def del elif else except finally for from global if " +
  "import in is lambda nonlocal not or pass raise return try while with yield param init").split(" "));
const METHOD_PY_FN = new Set(("abs min max len float int bool range sum enumerate zip round isinstance list dict tuple " +
  "sqrt exp log tanh sign square mean norm mahal white clip where").split(" "));
const METHOD_PY_RE = /(#[^\n]*)|("""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)|(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|(np(?:\.[A-Za-z_]\w*)+)|([A-Za-z_]\w*)|(\s+)|([\s\S])/g;

// Python（以及控制台的公式写法）语法高亮：返回 HTML 字符串，所有文字都已转义。
function methodHighlightPy(code) {
  const src = String(code || "");
  let out = "", m, prev = "";
  METHOD_PY_RE.lastIndex = 0;
  while ((m = METHOD_PY_RE.exec(src)) !== null) {
    const t = m[0];
    if (!t) { METHOD_PY_RE.lastIndex++; continue; }
    let cls = "";
    if (m[1] !== undefined) cls = "hl-c";
    else if (m[2] !== undefined) cls = "hl-s";
    else if (m[3] !== undefined) cls = "hl-n";
    else if (m[4] !== undefined) cls = "hl-np";
    else if (m[5] !== undefined) {
      if (METHOD_PY_KW.has(t)) cls = "hl-k";
      else if (prev === "def") cls = "hl-d";
      else if (METHOD_PY_FN.has(t) && src[METHOD_PY_RE.lastIndex] === "(") cls = "hl-f";
      else if (t === "params" || t === "state") cls = "hl-v";
    } else if (m[7] !== undefined && /[=+\-*/<>%!|&^~@]/.test(t)) cls = "hl-o";
    const e = methodEsc(t);
    out += cls ? `<span class="${cls}">${e}</span>` : e;
    if (m[6] === undefined) prev = t;
  }
  return out;
}

const METHOD_GREEK = { alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ϵ", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ",
  vartheta: "ϑ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", varpi: "ϖ", rho: "ρ", varrho: "ϱ", sigma: "σ",
  varsigma: "ς", tau: "τ", upsilon: "υ", phi: "ϕ", varphi: "φ", chi: "χ", psi: "ψ", omega: "ω", Gamma: "Γ", Delta: "Δ", Theta: "Θ",
  Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Upsilon: "Υ", Phi: "Φ", Psi: "Ψ", Omega: "Ω" };
const METHOD_TEX_OPS = { cdot: "·", times: "×", div: "÷", le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠", approx: "≈", sim: "∼",
  simeq: "≃", equiv: "≡", propto: "∝", pm: "±", mp: "∓", to: "→", rightarrow: "→", leftarrow: "←", Rightarrow: "⇒", Leftarrow: "⇐",
  leftrightarrow: "↔", mapsto: "↦", in: "∈", notin: "∉", subset: "⊂", subseteq: "⊆", cup: "∪", cap: "∩", setminus: "∖", mid: "∣",
  forall: "∀", exists: "∃", ldots: "…", dots: "…", cdots: "⋯", vdots: "⋮", ll: "≪", gg: "≫", wedge: "∧", vee: "∨", neg: "¬",
  langle: "⟨", rangle: "⟩", lfloor: "⌊", rfloor: "⌋", lceil: "⌈", rceil: "⌉", lvert: "|", rvert: "|", lVert: "‖", rVert: "‖", vert: "|",
  Vert: "‖", "|": "‖", "{": "{", "}": "}", lbrace: "{", rbrace: "}", ast: "∗", star: "⋆", circ: "∘", bullet: "∙", oplus: "⊕", otimes: "⊗" };
const METHOD_TEX_IDS = { infty: "∞", partial: "∂", nabla: "∇", emptyset: "∅", ell: "ℓ", hbar: "ℏ", top: "⊤", intercal: "⊺", prime: "′",
  dagger: "†", Re: "ℜ", Im: "ℑ" };
const METHOD_TEX_BIG = { sum: "∑", prod: "∏", coprod: "∐", int: "∫", iint: "∬", oint: "∮", bigcup: "⋃", bigcap: "⋂" };
const METHOD_TEX_FUNCS = new Set("log ln exp sin cos tan sinh cosh tanh arg det dim ker sgn sign tr diag var cov Var Cov E".split(" "));
const METHOD_TEX_LIMFUNCS = new Set("max min sup inf lim liminf limsup argmax argmin".split(" "));
const METHOD_TEX_ACCENTS = { hat: "^", widehat: "^", bar: "¯", overline: "¯", tilde: "~", widetilde: "~", vec: "→", dot: "˙", ddot: "¨",
  check: "ˇ", breve: "˘" };
const METHOD_TEX_SPACE = { ",": "0.17em", ";": "0.28em", ":": "0.22em", "!": "0em", " ": "0.28em", quad: "1em", qquad: "2em", enspace: "0.5em" };
const METHOD_TEX_TEXT = new Set(["text", "textrm", "textit", "textbf", "mbox", "mathrm", "operatorname", "mathit", "textnormal"]);

function methodTexAlpha(letter, kind) {
  const exc = kind === "bb" ? { C: "ℂ", H: "ℍ", N: "ℕ", P: "ℙ", Q: "ℚ", R: "ℝ", Z: "ℤ" }
    : { B: "ℬ", E: "ℰ", F: "ℱ", H: "ℋ", I: "ℐ", L: "ℒ", M: "ℳ", R: "ℛ" };
  if (exc[letter]) return exc[letter];
  if (!/^[A-Z]$/.test(letter)) return letter;
  return String.fromCodePoint((kind === "bb" ? 0x1D538 : 0x1D49C) + letter.charCodeAt(0) - 65);
}

function methodTexTokens(s) {
  const toks = [];
  let i = 0;
  while (i < s.length) {
    const c = s[i];
    if (c === "\\") {
      if (/[A-Za-z]/.test(s[i + 1] || "")) {
        let j = i + 1;
        while (j < s.length && /[A-Za-z]/.test(s[j])) j++;
        const name = s.slice(i + 1, j);
        i = j;
        if (METHOD_TEX_TEXT.has(name)) {          // \text{...} 等：原样取出花括号里的文字
          while (s[i] === " ") i++;
          if (s[i] === "{") {
            let depth = 1, k = i + 1;
            while (k < s.length && depth) { if (s[k] === "{") depth++; else if (s[k] === "}") depth--; k++; }
            if (depth) throw new Error("花括号不配对");
            toks.push({ t: "text", v: s.slice(i + 1, k - 1), cmd: name });
            i = k;
            continue;
          }
        }
        toks.push({ t: "cmd", v: name });
      } else { toks.push({ t: "cmd", v: s[i + 1] || "" }); i += 2; }
    } else if (/\s/.test(c)) i++;
    else if (/[0-9.]/.test(c)) {
      let j = i;
      while (j < s.length && /[0-9.]/.test(s[j])) j++;
      toks.push({ t: "num", v: s.slice(i, j) });
      i = j;
    } else { toks.push({ t: "ch", v: c }); i++; }
  }
  return toks;
}

// 一行 LaTeX → <math display="block">…</math>；括号不配对等错误时抛出异常（由 methodTexHtml 改为显示源码）。
function methodTexParse(src) {
  const toks = methodTexTokens(src);
  let i = 0;
  const peek = () => toks[i];
  const isCh = (tk, v) => !!tk && tk.t === "ch" && tk.v === v;
  const mo = (v, extra) => `<mo${extra || ""}>${methodEsc(v)}</mo>`;
  const mi = (v, normal) => `<mi${normal ? ' mathvariant="normal"' : ""}>${methodEsc(v)}</mi>`;
  const row = (parts) => parts.length === 1 ? parts[0] : `<mrow>${parts.join("")}</mrow>`;

  function arg() {                      // 命令的一个参数：{...} 或单个记号
    const tk = peek();
    if (!tk) throw new Error("命令缺少参数");
    if (isCh(tk, "{")) { i++; const g = expr("}"); i++; return row(g.length ? g : ["<mrow></mrow>"]); }
    if (tk.t === "num" && tk.v.length > 1) { const d = tk.v[0]; tk.v = tk.v.slice(1); return `<mn>${methodEsc(d)}</mn>`; }
    return atom().html;
  }
  function rawArg() {                   // \mathbb{R} 之类：取出字母
    const tk = peek();
    if (isCh(tk, "{")) {
      i++;
      let s = "";
      while (peek() && !isCh(peek(), "}")) s += toks[i++].v;
      if (!peek()) throw new Error("花括号不配对");
      i++;
      return s;
    }
    i++;
    return tk ? tk.v : "";
  }
  function delim() {
    const tk = toks[i++];
    if (!tk) throw new Error("\\left / \\right 后面缺少括号");
    if (tk.t === "ch") return tk.v;
    if (tk.t === "cmd") return METHOD_TEX_OPS[tk.v] || tk.v;
    return "";                           // \left. 之类
  }
  function atom() {                     // 返回 {html, lim: 上下标放在正上下方}
    const tk = toks[i++];
    if (tk.t === "num") return { html: `<mn>${methodEsc(tk.v)}</mn>` };
    if (tk.t === "text") {
      const v = tk.v;
      if (tk.cmd === "operatorname") return { html: mi(v, v.length === 1) };
      if (tk.cmd === "mathrm" || tk.cmd === "textrm" || tk.cmd === "textnormal") return { html: /\s/.test(v) ? `<mtext>${methodEsc(v)}</mtext>` : mi(v, true) };
      return { html: `<mtext>${methodEsc(v)}</mtext>` };
    }
    if (tk.t === "ch") {
      const v = tk.v;
      if (v === "{") { const g = expr("}"); i++; return { html: row(g.length ? g : ["<mrow></mrow>"]) }; }
      if (/[A-Za-z]/.test(v)) return { html: mi(v) };
      if (v === "-") return { html: mo("−") };
      if (v === "'") return { html: mo("′") };
      if (v === "&") return { html: "" };
      if (v === "~") return { html: '<mspace width="0.28em"></mspace>' };
      return { html: mo(v) };
    }
    const c = tk.v;                      // 命令
    if (METHOD_GREEK[c]) return { html: mi(METHOD_GREEK[c], /^[A-Z]/.test(c)) };
    if (c === "frac" || c === "dfrac" || c === "tfrac") { const a = arg(), b = arg(); return { html: `<mfrac>${a}${b}</mfrac>` }; }
    if (c === "sqrt") {
      if (isCh(peek(), "[")) {
        i++;
        const n = expr("]");
        i++;
        const a = arg();
        return { html: `<mroot>${a}${row(n.length ? n : ["<mrow></mrow>"])}</mroot>` };
      }
      return { html: `<msqrt>${arg()}</msqrt>` };
    }
    if (METHOD_TEX_ACCENTS[c] !== undefined) return { html: `<mover accent="true">${arg()}${mo(METHOD_TEX_ACCENTS[c])}</mover>` };
    if (c === "underline") return { html: `<munder accentunder="true">${arg()}${mo("_")}</munder>` };
    if (c === "mathbf" || c === "boldsymbol" || c === "bm" || c === "pmb") return { html: `<mrow style="font-weight:bold">${arg()}</mrow>` };
    if (c === "mathbb" || c === "mathcal" || c === "mathscr") {
      const s = rawArg();
      return { html: row([...s].map(ch => mi(methodTexAlpha(ch, c === "mathbb" ? "bb" : "cal")))) };
    }
    if (c === "left") {
      const l = delim();
      const body = expr("right");
      i++;                               // 跳过 \right
      const r = delim();
      return { html: `<mrow>${l ? mo(l, ' fence="true"') : ""}${body.join("")}${r ? mo(r, ' fence="true"') : ""}</mrow>` };
    }
    if (c === "right") throw new Error("\\right 没有对应的 \\left");
    if (/^[Bb]igg?[lr]?$/.test(c)) return { html: mo(delim(), ' stretchy="false"') };
    if (METHOD_TEX_BIG[c]) return { html: mo(METHOD_TEX_BIG[c], ' largeop="true" movablelimits="false"'), lim: !/int$/.test(c) };
    if (METHOD_TEX_LIMFUNCS.has(c)) return { html: mi(c), lim: true };
    if (METHOD_TEX_FUNCS.has(c)) return { html: mi(c, c.length === 1) };
    if (METHOD_TEX_OPS[c]) return { html: mo(METHOD_TEX_OPS[c]) };
    if (METHOD_TEX_IDS[c]) return { html: mi(METHOD_TEX_IDS[c], true) };
    if (METHOD_TEX_SPACE[c] !== undefined) return { html: `<mspace width="${METHOD_TEX_SPACE[c]}"></mspace>` };
    if (c === "\\") return { html: "" };
    if (c === "label" || c === "tag") { rawArg(); return { html: "" }; }
    if (c === "nonumber" || c === "notag" || c === "displaystyle" || c === "limits" || c === "nolimits") return { html: "" };
    return { html: `<mtext>\\${methodEsc(c)}</mtext>` };
  }
  function expr(stop) {                  // stop: "}"、"]"、"right" 或 null（到结尾）
    const out = [];
    for (;;) {
      const tk = peek();
      if (!tk) { if (stop) throw new Error(stop === "right" ? "\\left 没有对应的 \\right" : "括号不配对"); return out; }
      if (stop === "right" ? (tk.t === "cmd" && tk.v === "right") : (stop && isCh(tk, stop))) return out;
      if (isCh(tk, "}")) throw new Error("多了一个 }");
      if (isCh(tk, "^") || isCh(tk, "_")) { out.push(post({ html: "<mrow></mrow>" })); continue; }   // 前面没有底的上下标
      out.push(post(atom()));
    }
  }
  function post(base) {                  // 上下标
    let sub = null, sup = null;
    for (;;) {
      const tk = peek();
      if (isCh(tk, "_") && sub === null) { i++; sub = arg(); }
      else if (isCh(tk, "^") && sup === null) { i++; sup = arg(); }
      else if (isCh(tk, "'") && sup === null) { i++; sup = mo("′"); }
      else break;
    }
    const b = base.html;
    if (sub === null && sup === null) return b;
    if (base.lim) {
      if (sub !== null && sup !== null) return `<munderover>${b}${sub}${sup}</munderover>`;
      return sub !== null ? `<munder>${b}${sub}</munder>` : `<mover>${b}${sup}</mover>`;
    }
    if (sub !== null && sup !== null) return `<msubsup>${b}${sub}${sup}</msubsup>`;
    return sub !== null ? `<msub>${b}${sub}</msub>` : `<msup>${b}${sup}</msup>`;
  }
  const parts = expr(null);
  return `<math display="block" class="method-math">${row(parts.length ? parts : ["<mrow></mrow>"])}</math>`;
}

// 一行或多行 LaTeX → HTML（MathML）。去掉 align / equation 环境和 &、\label；某一行排不出来时原样显示这一行的源码。
function methodTexHtml(tex) {
  const envs = /\\(?:begin|end)\{(?:align|equation|aligned|eqnarray|gather|split|multline)\*?\}/g;
  const lines = (Array.isArray(tex) ? tex : [tex]).map(s => String(s === null || s === undefined ? "" : s).replace(envs, "")
    .replace(/^\s*\$+|\$+\s*$/g, "")).join("\\\\").split(/\\\\/).map(s => s.trim()).filter(Boolean);
  return lines.map(s => {
    try { return methodTexParse(s); } catch (e) { return `<code class="method-tex-src" title="${methodEsc(e.message)}">${methodEsc(s)}</code>`; }
  }).join("");
}

// ================================================================ 样式
function methodStyle() {
  if ($("method-style")) return;
  const s = el("style", { id: "method-style" });
  s.textContent = `
.method-tabs{display:flex;gap:6px;margin:4px 0 8px;flex-wrap:wrap;align-items:center}
.method-tabs button{border-radius:0;padding:5px 14px}
.method-tabs button.on{background:var(--accent);color:var(--text-on-accent);border-color:transparent}
.method-text{width:100%;min-height:170px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px;line-height:1.5;tab-size:4;white-space:pre}
.method-params td input{width:100%;min-width:56px}
.method-params td:last-child{width:32px}
.method-params td.method-src{white-space:nowrap;font-size:11px}
.method-badge{display:inline-block;border-radius:0;padding:1px 7px;font-size:11px;background:var(--surface-hover);border:1px solid var(--accent-border)}
.method-badge.ai{background:var(--info-bg);border-color:var(--info-border)}
.method-errs{color:var(--bad);margin:6px 0;padding-left:18px}
.method-warns{color:var(--warning-text);margin:6px 0;padding-left:18px}
.method-latex{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;background:var(--surface-sunken);border:1px solid var(--border);border-radius:0;padding:8px;white-space:pre-wrap;word-break:break-word}
.method-row{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}
.method-row>div{flex:1;min-width:140px}
.method-actions{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;align-items:center}
.method-out textarea{width:100%;min-height:200px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.method-tag{display:inline-block;font-size:12px;border-radius:0;padding:1px 8px;margin:2px 4px 2px 0;background:var(--surface-hover);border:1px solid var(--accent-border)}
.method-list td .btn-small{margin:1px 2px}
.method-q{margin:4px 0;padding-left:18px}
.method-hidden{display:none !important}
.method-ways{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px;margin:4px 0 10px}
.method-ways>div{border:1px solid var(--border);border-radius:0;padding:8px 10px;background:var(--surface-subtle);font-size:12.5px;line-height:1.45}
.method-ways b{display:block;margin-bottom:2px;font-size:13px}
.method-ways>h3{grid-column:1/-1;margin:0;font-size:13px}
.method-big{font-size:15px;padding:8px 18px}
.method-desc{width:100%;min-height:58px;font-size:14px;line-height:1.5}
.method-ai-state{font-size:12.5px;margin:6px 0}
.method-setup{border:1px dashed var(--border-strong);border-radius:0;padding:8px 10px;margin:6px 0;background:var(--surface-subtle)}
.method-edit{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:10px;align-items:start}
@media (max-width:900px){.method-edit{grid-template-columns:1fr}}
.method-code{position:relative;height:280px;min-height:140px;resize:vertical;overflow:hidden;border:1px solid var(--border-strong);border-radius:0;background:var(--surface)}
.method-code:focus-within{border-color:var(--accent);box-shadow:var(--focus-ring)}
.method-code pre,.method-code textarea{position:absolute;inset:0;margin:0;padding:8px 10px;border:0;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  font-size:13px;line-height:1.5;tab-size:4;white-space:pre;overflow:auto;box-sizing:border-box;width:100%;height:100%;min-height:0;letter-spacing:0;word-spacing:0}
.method-code pre{overflow:hidden;pointer-events:none;color:var(--text);background:transparent}
.method-code textarea{color:transparent;background:transparent;caret-color:var(--text-strong);resize:none;outline:none;-webkit-text-fill-color:transparent}
.method-code textarea::selection{background:var(--overlay)}
.hl-k{color:var(--code-kw);font-weight:600}.hl-d{color:var(--code-def);font-weight:600}.hl-s{color:var(--code-str)}.hl-n{color:var(--code-num)}.hl-c{color:var(--code-comment);font-style:italic}
.hl-np{color:var(--code-def)}.hl-f{color:var(--code-def)}.hl-v{color:var(--code-var)}.hl-o{color:var(--code-op)}
.method-formula{border:1px solid var(--border);border-radius:0;padding:8px;background:var(--surface-subtle)}
.method-math-view{min-height:60px;overflow-x:auto;padding:4px 0}
.method-math-view math{font-size:1.12em;margin:4px 0}
.method-tex-src{display:block;font-size:12px;color:var(--warning-text);white-space:pre-wrap;margin:3px 0}
.method-tex{width:100%;min-height:70px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;white-space:pre-wrap}
.method-sugg{border-left:3px solid var(--info);background:var(--info-bg);padding:6px 10px;margin:6px 0;font-size:12.5px}
.method-sugg .btn-small{margin-left:6px}
.method-modes{display:flex;gap:10px;flex-wrap:wrap;margin:8px 0}
.method-modes>div{flex:1;min-width:220px;border:1px solid var(--border);border-radius:0;padding:8px 10px}
.method-modes p{margin:4px 0 0;font-size:12px;color:var(--muted)}
.method-files{font-size:12.5px;margin:4px 0}
.method-found{border-left:3px solid var(--accent);background:var(--surface-subtle);padding:6px 10px;margin:6px 0;font-size:12.5px}
`;
  document.head.append(s);
}

// ================================================================ 小工具
function methodCopy(text, btn) {
  const done = () => { const t = btn.textContent; btn.textContent = "已复制"; setTimeout(() => { btn.textContent = t; }, 1200); };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done).catch(() => fallback());
  else fallback();
  function fallback() {
    const ta = el("textarea"); ta.value = text; document.body.append(ta); ta.select();
    try { document.execCommand("copy"); done(); } catch (e) { /* 浏览器不允许时让用户手动复制 */ }
    ta.remove();
  }
}
function methodField(label, input, id) {
  const d = el("div"); d.append(el("label", id ? { for: id } : {}, label), input); return d;
}
function methodSelect(id, opts, value) {
  const s = el("select", { id }); opts.forEach(([v, t]) => s.append(el("option", { value: v }, t))); s.value = value; return s;
}

// ================================================================ 代码框与公式
function methodHl() {
  const ta = $("methodText"), pre = $("methodHl");
  if (!ta || !pre) return;
  const v = ta.value;
  pre.innerHTML = methodHighlightPy(v) + (v.endsWith("\n") ? " " : "");
  pre.scrollTop = ta.scrollTop; pre.scrollLeft = ta.scrollLeft;
}
function methodSetCode(text) {
  const ta = $("methodText"); if (!ta) return;
  const changed = ta.value !== text;
  ta.value = text; methodHl();
  // 程序换了代码（换写法、载入模板或已保存的统计量）：已有的试运行结果标旧
  if (changed && typeof ResultState !== "undefined" && ResultState.touched) ResultState.touched(ta);
}
function methodRenderTex() {
  const v = $("methodFormulaView"), src = $("methodTex");
  if (!v || !src) return;
  const t = src.value.trim();
  v.innerHTML = "";
  if (!t) { v.append(el("p", { class: "small" }, "（还没有公式。AI 生成代码时会写出 LaTeX 公式；也可以自己在下面输入。）")); return; }
  v.innerHTML = methodTexHtml(t.split("\n"));
}
function methodSetTex(lines) {
  const src = $("methodTex"); if (!src) return;
  src.value = (Array.isArray(lines) ? lines : [lines]).filter(Boolean).join("\n");
  methodRenderTex();
}
// 高亮代码框（论文复现页等处使用）：返回 {box, textarea}；textarea 可编辑，改了会重新高亮。
function methodCodeView(code) {
  methodStyle();
  const box = el("div", { class: "method-code" });
  const pre = el("pre", { "aria-hidden": "true" });
  const ta = el("textarea", { spellcheck: "false" });
  ta.value = code || "";
  const draw = () => { pre.innerHTML = methodHighlightPy(ta.value) + (ta.value.endsWith("\n") ? " " : ""); pre.scrollTop = ta.scrollTop; pre.scrollLeft = ta.scrollLeft; };
  ta.addEventListener("input", draw); ta.addEventListener("scroll", draw);
  box.append(pre, ta); draw();
  return { box, textarea: ta };
}

// ================================================================ 参数表
function methodParamRow(p = {}) {
  const tr = el("tr");
  tr.dataset.source = p.source === "ai" ? "ai" : "user";
  const name = el("input", { type: "text", value: p.name || "", placeholder: "lam" });
  const dflt = el("input", { type: "number", step: "any", value: p.default ?? "" });
  const lo = el("input", { type: "number", step: "any", value: p.min ?? "", placeholder: "下限" });
  const hi = el("input", { type: "number", step: "any", value: p.max ?? "", placeholder: "上限" });
  const label = el("input", { type: "text", value: p.label || "", placeholder: "中文说明" });
  if (p.why) label.title = p.why;
  const src = el("td", { class: "method-src" });
  const badge = () => { src.innerHTML = ""; src.append(el("span", { class: "method-badge" + (tr.dataset.source === "ai" ? " ai" : "") }, tr.dataset.source === "ai" ? "AI 建议" : "我添加的")); };
  badge();
  const del = iconButton("close", { class: "x", title: "删除" });
  del.onclick = () => tr.remove();
  [name, dflt, lo, hi, label].forEach(i => {
    const td = el("td"); td.append(i); tr.append(td);
    i.addEventListener("input", () => { if (tr.dataset.source === "ai") { tr.dataset.source = "user"; badge(); } });   // 你改过的参数算你的
  });
  tr.append(src);
  const td = el("td"); td.append(del); tr.append(td);
  tr.read = () => {
    const o = { name: name.value.trim(), default: dflt.value === "" ? "" : +dflt.value, label: label.value.trim(), source: tr.dataset.source };
    if (lo.value !== "") o.min = +lo.value;
    if (hi.value !== "") o.max = +hi.value;
    return o;
  };
  tr.set = (q) => {
    if (q.default !== undefined) dflt.value = q.default ?? "";
    if (q.min !== undefined) lo.value = q.min ?? "";
    if (q.max !== undefined) hi.value = q.max ?? "";
    if (q.label) label.value = q.label;
  };
  $("methodParamBody").append(tr);
  return tr;
}
function methodReadParams() {
  return [...$("methodParamBody").children].map(r => r.read()).filter(p => p.name);
}
function methodSetParams(list) {
  $("methodParamBody").innerHTML = "";
  (list || []).forEach(p => methodParamRow(p));
}
function methodParamsFromSaved(m) {
  const meta = m.param_meta || {};
  return (m.params || []).map(p => Object.assign({}, p, meta[p.name] || {}, { source: (meta[p.name] || {}).source === "ai" ? "ai" : "user" }));
}
function methodRenderSuggestions(list, notes) {
  const box = $("methodParamSugg"); if (!box) return;
  box.innerHTML = "";
  (notes || []).forEach(n => box.append(el("p", { class: "small" }, n)));
  (list || []).forEach(s => {
    const parts = [];
    const fmt = v => (v === null || v === undefined || v === "") ? "（空）" : String(v);
    if (s.suggested.default !== undefined) parts.push(`默认值 ${fmt(s.current.default)} → ${fmt(s.suggested.default)}`);
    if (s.suggested.min !== undefined || s.suggested.max !== undefined) parts.push(`范围 ${fmt(s.suggested.min ?? s.current.min)}–${fmt(s.suggested.max ?? s.current.max)}`);
    if (s.suggested.label !== undefined) parts.push(`说明“${s.suggested.label}”`);
    const d = el("div", { class: "method-sugg" });
    d.append(el("span", {}, `AI 对你的参数 ${s.name} 的建议：${parts.join("，")}` + (s.why ? `。理由：${s.why}` : "")));
    const ok = el("button", { class: "btn-small" }, "采用"), no = el("button", { class: "btn-small" }, "不采用");
    ok.onclick = () => {
      const r = [...$("methodParamBody").children].find(x => x.read().name === s.name);
      if (r) r.set(s.suggested);
      d.remove();
    };
    no.onclick = () => d.remove();
    d.append(ok, no);
    box.append(d);
  });
}

function methodDefinition() {
  return {
    kind: METHOD_KIND === "code" ? "code" : "formula",
    text: $("methodText").value, params: methodReadParams(), direction: $("methodDir").value,
    dim: numOpt("methodDim", 1), name: $("methodName").value.trim(), description: $("methodDesc").value.trim(),
    formula_tex: ($("methodTex") ? $("methodTex").value : "").split("\n").map(s => s.trim()).filter(Boolean),
    notes: $("methodNotes") ? $("methodNotes").value.trim() : "",
  };
}

function methodSwitch(kind) {
  if (kind !== "code") kind = "formula";
  if (kind !== METHOD_KIND) {
    // 切换写法前记住各自的文字
    $("methodText").dataset[METHOD_KIND] = $("methodText").value;
    methodSetCode($("methodText").dataset[kind] ?? METHOD_TEMPLATES[kind]);
  }
  METHOD_KIND = kind;
  document.querySelectorAll("#methodBox .method-tabs button[data-kind]").forEach(b => b.classList.toggle("on", b.dataset.kind === kind));
  $("methodHelp").textContent = kind === "code" ? METHOD_CODE_HELP : METHOD_FORMULA_HELP;
  methodHl();
}

// ================================================================ 验证
function methodRenderValidation(res, out) {
  out.innerHTML = "";
  if (res.errors && res.errors.length) {
    const ul = el("ul", { class: "method-errs" }); res.errors.forEach(e => ul.append(el("li", {}, e))); out.append(ul);
    if (res.missing_params && res.missing_params.length) {
      const b = el("button", { class: "btn-small" }, "把 " + res.missing_params.join("、") + " 加到参数表（再填默认值）");
      b.onclick = () => { res.missing_params.forEach(n => methodParamRow({ name: n, default: "" })); b.remove(); };
      out.append(b);
    }
    return;
  }
  out.append(el("p", { class: "msg ok" }, `试运行通过：${res.ic_summary.n} 条在控路径 × ${res.ic_summary.T} 步，用时 ${res.seconds} 秒。` +
    (res.needs_incontrol ? "（用到了在控协方差 Σ）" : "")));
  if (res.warnings && res.warnings.length) {
    const ul = el("ul", { class: "method-warns" }); res.warnings.forEach(w => ul.append(el("li", {}, w))); out.append(ul);
  }
  if (res.latex && res.latex.length) {
    out.append(el("div", { class: "small" }, "公式排版（LaTeX，可直接放进论文）："), el("div", { class: "method-latex" }, res.latex.join("\n")));
    if ($("methodTex") && !$("methodTex").value.trim()) methodSetTex(res.latex);
  }
  const ic = res.ic_summary, oc = res.oc_summary;
  out.append(table(["", "均值", "标准差", "中位数", "95% 分位", "99% 分位", "最大"], [
    ["在控（后半段）", ic.mean, ic.sd, ic.median, ic.q95, ic.q99, ic.max],
    [`偏移 ${oc.shift}σ 后`, oc.mean, oc.sd, oc.median, oc.q95, oc.q99, oc.max],
  ], { digits: 3 }));
  const pv = res.preview;
  if (pv && typeof linePlot === "function") {
    out.append(figure("在控路径上的统计量（预览）", linePlot(pv.ic, { height: 150, color: color(0) })));
    out.append(figure(`偏移 ${pv.shift}σ（从 τ=${pv.tau} 起）路径上的统计量（预览）`, linePlot(pv.oc, { tau: pv.tau, height: 150, color: color(1) })));
    out.append(el("p", { class: "small" }, "预览只是看统计量的形状；真正的控制限 h 要在“校准与偏移扫描”里按目标 ARL₀ 校准。"));
  }
}

async function methodValidate() {
  const btn = $("methodValidateBtn"), msg = $("methodMsg");
  busy(btn, msg, "正在编译并试运行……");
  try {
    const res = await post("/api/method/validate", methodDefinition());
    btn.disabled = false; msg.textContent = "";
    if (res.params && res.ok) {   // 公式里 param 声明的参数补进表格；表格里已有的（含范围、来源）保持不动
      const have = new Set(methodReadParams().map(p => p.name));
      res.params.filter(p => !have.has(p.name)).forEach(p => methodParamRow(p));
    }
    methodRenderValidation(res, $("methodValOut"));
  } catch (e) { fail(btn, msg, e); }
}

async function methodSave() {
  const btn = $("methodSaveBtn"), msg = $("methodMsg");
  busy(btn, msg, "正在验证并保存……");
  try {
    const body = methodDefinition();
    if (METHOD_EDIT_ID) body.id = METHOD_EDIT_ID;
    const res = await post("/api/method/save", body);
    btn.disabled = false;
    METHOD_EDIT_ID = res.method.id;
    msg.className = "msg ok";
    msg.textContent = `已保存到控制图库：“${res.method.name}”。现在可以在“单条路径与 ARL”“多图对比”“偏移扫描”里选它。`;
    methodRenderValidation(res.validation, $("methodValOut"));
    METHOD_LIST = res.methods; methodRenderList();
    // 统计量重新保存了：之前生成的方法章节草稿可能是旧版本的
    if (typeof ResultState !== "undefined") ResultState.stale("methodText");
    await methodRefreshSimMethods();
    return res.method;
  } catch (e) { fail(btn, msg, e); return null; }
}
async function methodSaveAndSweep() {
  const m = await methodSave();
  if (m) methodToSweep(m);
}

// 让“单条路径与 ARL”页的控制图下拉框立刻出现新统计量
async function methodRefreshSimMethods() {
  try {
    const j = await getJSON("/api/methods");
    if (typeof METHODS !== "undefined") { METHODS.length = 0; j.methods.forEach(m => METHODS.push(m)); }
  } catch (e) { /* 取不到时下次打开页面再说 */ }
}

// ================================================================ AI：状态、就地配置、生成代码
async function methodLoadAiState() {
  try { METHOD_AI = await getJSON("/api/ai/status"); } catch (e) { METHOD_AI = null; }
  methodRenderAiState();
}
function methodRenderAiState(forceOpen) {
  const box = $("methodAiState"), setup = $("methodAiSetup");
  if (!box || !setup) return;
  box.innerHTML = "";
  const s = METHOD_AI;
  if (s && s.ready) {
    const label = ((s.providers || []).find(p => p.id === s.provider) || {}).label || s.provider;
    box.append(el("span", { class: "method-badge" }, "AI 已配置"),
      document.createTextNode(` ${label}，模型 ${s.model}。只把这里的说明、公式、参数（和你上传的文件片段）发给你自己的 AI 接口。`));
    const ch = el("button", { class: "btn-small", type: "button" }, "更换 / 测试");
    ch.onclick = () => { methodFillSetup(); setup.classList.toggle("method-hidden"); };
    box.append(ch);
    if (!forceOpen) setup.classList.add("method-hidden");
  } else {
    box.append(el("span", { class: "method-badge ai" }, "还没有配置 AI"),
      document.createTextNode(" “AI 生成代码”需要你自己的 API 密钥，在下面填好即可（只存在你的电脑上）。不用 AI 也可以直接写公式或代码。"));
    setup.classList.remove("method-hidden");
  }
  if (forceOpen) setup.classList.remove("method-hidden");
  methodFillSetup();
}
function methodFillSetup() {
  const s = METHOD_AI || {};
  const sel = $("methodAiProvider"); if (!sel) return;
  if (!sel.children.length) {
    const list = s.providers && s.providers.length ? s.providers : [{ id: "anthropic", label: "Anthropic" }, { id: "openai", label: "OpenAI" }];
    const groups = s.groups && s.groups.length ? s.groups : [{ id: undefined, label: "" }];
    groups.forEach(g => {   // 按 国际 / 国内 / 本地与自定义 分组；多用户服务器上本机服务不可选
      const en = typeof LANG !== "undefined" && LANG === "en";
      const box = g.id ? el("optgroup", { label: (en && g.label_en) || g.label }) : sel;
      list.filter(p => !g.id || p.group === g.id).forEach(p => {
        const o = el("option", { value: p.id }, (en && p.label_en) || p.label); if (s.multiuser && p.local) o.disabled = true; box.append(o);
      });
      if (box !== sel) sel.append(box);
    });
    sel.addEventListener("change", methodSetupHelp);
  }
  if (s.provider) sel.value = s.provider;
  if (s.model && !$("methodAiModel").value) $("methodAiModel").value = s.model;
  methodSetupHelp();
}
// 简易表单下面的一行说明：所选服务的注意事项；要填接口地址、地域或 api-version 的服务请到“AI 助手”页
function methodSetupHelp() {
  const s = METHOD_AI || {}, help = $("methodAiSetupHelp"); if (!help) return;
  const p = (s.providers || []).find(x => x.id === $("methodAiProvider").value);
  help.innerHTML = "";
  if (!p) return;
  help.append((typeof LANG !== "undefined" && LANG === "en" && p.note_en) || p.note);
  if (p.needs_base || p.regions.length || p.kind === "azure") help.append(" ", el("span", {}, "接口地址、地域等请在“AI 助手”页设置。"));
}
async function methodAiSaveSetup() {
  const btn = $("methodAiSave"), msg = $("methodAiSetupMsg");
  busy(btn, msg, "正在保存并测试连接……");
  try {
    const body = { provider: $("methodAiProvider").value, model: $("methodAiModel").value.trim(), remember: $("methodAiRemember").checked };
    if ($("methodAiKey").value.trim()) body.api_key = $("methodAiKey").value.trim();
    METHOD_AI = await post("/api/ai/configure", body);
    $("methodAiKey").value = "";
    const t = await post("/api/ai/test", {});
    btn.disabled = false;
    msg.className = "msg " + (t.status === "ok" ? "ok" : "err"); msg.textContent = t.message;
    methodRenderAiState(t.status !== "ok");
  } catch (e) { fail(btn, msg, e); }
}
async function methodAiTest() {
  const btn = $("methodAiTestBtn"), msg = $("methodAiSetupMsg");
  busy(btn, msg, "正在测试连接……");
  try { const t = await post("/api/ai/test", {}); btn.disabled = false; msg.className = "msg " + (t.status === "ok" ? "ok" : "err"); msg.textContent = t.message; }
  catch (e) { fail(btn, msg, e); }
}

function methodGenBody() {
  const formulas = [];
  if ($("methodTex").value.trim()) formulas.push($("methodTex").value.trim());
  const txt = $("methodText").value.trim();
  if (txt && txt !== METHOD_TEMPLATES.formula.trim() && txt !== METHOD_TEMPLATES.code.trim()) formulas.push(txt);
  return { description: $("methodDesc").value.trim(), formula: formulas.join("\n\n"), notes: $("methodNotes").value.trim(),
    dim: numOpt("methodDim", 1), direction: $("methodDir").value, params: methodReadParams() };
}

let METHOD_AI_NAME = "";   // 上一次 AI 起的名字
async function methodAiGenerate() {
  const btn = $("methodAiGenBtn"), msg = $("methodAiMsg");
  let body;
  try { body = methodGenBody(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; if (e.input && e.input.focus) e.input.focus(); return; }
  if (!body.description && !body.formula) {
    msg.className = "msg err"; msg.textContent = "先写一句话说明你的统计量检测什么变化（也可以写下公式）。";
    $("methodDesc").focus(); return;
  }
  busy(btn, msg, "AI 正在写公式和代码，并在本机试运行（不通过会自动修改，最多 3 轮）……");
  $("methodAiOut").innerHTML = "";
  try {
    const res = await post("/api/method/ai_generate", body);
    btn.disabled = false;
    methodShowGenerated(res);
  } catch (e) { fail(btn, msg, e); }
}

// 把 AI 的结果放进编辑区（代码框、公式、参数），并给出确认按钮
function methodShowGenerated(res) {
  const msg = $("methodAiMsg"), out = $("methodAiOut");
  out.innerHTML = "";
  if (!res) return;
  if (res.status === "not_configured") {
    msg.className = "msg warn"; msg.textContent = res.message;
    if (res.ai) METHOD_AI = Object.assign({}, METHOD_AI || {}, res.ai);
    methodRenderAiState(true);
    $("methodAiSetup").scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }
  const d = res.draft;
  METHOD_EDIT_ID = null;
  methodSwitch("code");
  methodSetCode(d.text || "");
  if (d.latex && d.latex.length) methodSetTex(d.latex);
  const nm = $("methodName").value.trim();
  if (!nm || nm === "我的统计量" || nm === "AI 生成的统计量" || nm === METHOD_AI_NAME) $("methodName").value = d.name;   // 上一版 AI 起的名字没改过：换成新版的
  METHOD_AI_NAME = d.name || "";
  if (!$("methodDesc").value.trim() && d.description) $("methodDesc").value = d.description;
  $("methodDir").value = d.direction;
  if (d.dim) $("methodDim").value = d.dim;
  methodSetParams(d.params);
  methodRenderSuggestions(res.suggestions, res.param_notes);
  const ok = res.status === "ok";
  msg.className = "msg " + (ok ? "ok" : "err");
  msg.textContent = ok ? `代码已生成并在本机试运行通过（AI 共写了 ${res.attempts.length} 版${res.cached ? "，用的是本机缓存，没有再花 token" : ""}）。请检查代码框、公式和参数，确认后保存。`
    : (res.note || "AI 生成的代码没有通过试运行。");
  if (res.found && (res.found.where || res.found.quote)) {
    const f = el("div", { class: "method-found" });
    f.append(el("b", {}, "在文件里找到的定义" + (res.found.where ? `（${res.found.where}）` : "") + "："));
    if (res.found.quote) f.append(el("div", {}, res.found.quote));
    out.append(f);
  }
  if (res.images && res.images.note) out.append(el("p", { class: "msg warn" }, res.images.note));
  else if (res.images && res.images.sent) out.append(el("p", { class: "small" }, `已把 ${res.images.sent} 张附图一起发给 AI。`));
  if (res.explanation) { const det = el("details"); det.append(el("summary", {}, "AI 的说明"), el("div", { class: "method-latex" }, res.explanation)); out.append(det); }
  if (res.questions && res.questions.length) {
    out.append(el("div", { class: "small" }, "AI 希望你确认的细节（改好说明后可以再生成一次）："));
    const ul = el("ul", { class: "method-q" }); res.questions.forEach(q => ul.append(el("li", {}, q))); out.append(ul);
  }
  if (res.attempts && res.attempts.length > 1) {
    const det = el("details"); det.append(el("summary", {}, `试运行记录（${res.attempts.length} 轮）`));
    const ul = el("ul", { class: "method-q" });
    res.attempts.forEach(a => ul.append(el("li", {}, `第 ${a.round} 版：` + (a.ok ? "通过" : "没通过：" + (a.errors || []).join("；")))));
    det.append(ul); out.append(det);
  }
  if (res.raw && !ok) { const det = el("details"); det.append(el("summary", {}, "AI 的原始回复"), el("div", { class: "method-latex" }, res.raw)); out.append(det); }
  if (res.validation) { methodRenderValidation(res.validation, $("methodValOut")); if (typeof ResultState !== "undefined") ResultState.fresh("methodVal"); }
  const act = el("div", { class: "method-actions rs-result" });   // rs-result：改了说明以后，这份草稿要标成旧结果
  const sv = el("button", { class: "primary" }, "确认，保存到控制图库"); sv.onclick = methodSave;
  const sw = el("button", {}, "保存并去做 ARL₀ 校准"); sw.onclick = methodSaveAndSweep;
  const again = el("button", { class: "btn-small" }, "按我的修改重新生成"); again.onclick = methodAiGenerate;
  act.append(sv, sw, again); out.append(act);
  $("methodEditor").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ================================================================ 已保存列表
async function methodLoadList() {
  try { const res = await post("/api/method/list", {}); METHOD_LIST = res.methods; methodRenderList(res.errors); }
  catch (e) { const b = $("methodList"); if (b) { b.innerHTML = ""; b.append(el("p", { class: "msg err" }, e.message)); } }
}

function methodRenderList(errors) {
  const box = $("methodList"); if (!box) return;
  box.innerHTML = "";
  (errors || []).forEach(e => box.append(el("p", { class: "msg err" }, "有一个保存的统计量载入失败：" + e)));
  if (!METHOD_LIST.length) { box.append(el("p", { class: "small" }, "还没有保存的统计量。写好公式或代码（或让 AI 生成）、验证通过后按“保存到控制图库”。")); return; }
  const rows = METHOD_LIST.map(m => {
    const ops = el("span");
    const mk = (label, fn, cls = "btn-small") => { const b = el("button", { class: cls }, label); b.onclick = () => fn(m, b); ops.append(b); };
    mk("编辑", methodEdit);
    mk("用它做 ARL 校准与扫描", methodToSweep);
    mk("生成方法章节", methodMethodsText);
    mk("删除", methodDelete);
    const params = (m.params || []).map(p => `${p.name}=${p.default}`).join(", ") || "—";
    return [m.name, m.kind === "code" ? "代码" : "公式", m.family === "multivariate" ? `多元（p=${m.dim}）` : "单变量",
            m.direction === "two_sided" ? "双侧" : "单侧上限", params, ops];
  });
  const t = table(["名称", "写法", "类型", "方向", "参数", "操作"], rows);
  t.classList.add("method-list");
  box.append(t);
}

function methodEdit(m) {
  METHOD_EDIT_ID = m.id;
  methodSwitch(m.kind);
  methodSetCode(m.text); $("methodName").value = m.name; $("methodDesc").value = m.description || "";
  $("methodDir").value = m.direction; $("methodDim").value = m.dim || (m.family === "multivariate" ? 3 : 1);
  if ($("methodNotes")) $("methodNotes").value = m.notes || "";
  methodSetTex(m.formula_tex && m.formula_tex.length ? m.formula_tex : (m.latex || []));
  methodSetParams(methodParamsFromSaved(m));
  methodRenderSuggestions([]);
  $("methodMsg").className = "msg"; $("methodMsg").textContent = `正在编辑“${m.name}”，保存时会覆盖原来的版本。`;
  $("methodText").scrollIntoView({ behavior: "smooth", block: "center" });
}

async function methodDelete(m, btn) {
  if (!confirm(`删除“${m.name}”？删除后它不再出现在控制图库里（已完成的结果不受影响）。`)) return;
  btn.disabled = true;
  try {
    const res = await post("/api/method/delete", { id: m.id });
    if (METHOD_EDIT_ID === m.id) METHOD_EDIT_ID = null;
    METHOD_LIST = res.methods; methodRenderList();
    await methodRefreshSimMethods();
    if ($("charts")) [...$("charts").children].forEach(r => { try { const c = r.read(); if (c.method === m.id) r.remove(); } catch (e) { /* 忽略 */ } });
  } catch (e) { btn.disabled = false; alert(e.message); }
}

function methodChartSpec(id) {
  const m = METHOD_LIST.find(x => x.id === id);
  return m ? JSON.parse(JSON.stringify(m.chart_spec)) : null;
}

async function methodToSweep(m) {
  await methodRefreshSimMethods();
  const spec = methodChartSpec(m.id);
  if (!spec) return;
  if ($("dim") && $("charts") && typeof chartRow === "function") {
    const mv = m.family === "multivariate", cur = +$("dim").value;
    let reset = false;
    if (mv && cur < 2) { $("dim").value = m.dim || 3; reset = true; }
    if (!mv && cur > 1) { $("dim").value = 1; reset = true; }
    if (reset) {
      $("dim").dispatchEvent(new Event("change", { bubbles: true }));
      $("charts").innerHTML = "";
      const baseline = mv ? [{ type: "library", method: "hotelling_t2", params: {} }, { type: "library", method: "mewma", params: {} }]
        : [{ type: "ewma", lambda: 0.1 }, { type: "cusum", k: 0.5 }];
      baseline.forEach(c => chartRow(c));
    }
    const has = [...$("charts").children].some(r => { try { return r.read().method === m.id; } catch (e) { return false; } });
    if (!has) chartRow(spec);
    if (typeof syncForm === "function") syncForm();
  }
  if (typeof sweepDefaultTarget === "function") sweepDefaultTarget();
  if (typeof goPage === "function") goPage("sweep");
  if (typeof sweepSummary === "function") sweepSummary();
}

async function methodMethodsText(m, btn) {
  const out = $("methodTextOut"); out.innerHTML = "";
  btn.disabled = true;
  if (typeof ResultState !== "undefined") ResultState.begin("methodText");
  try {
    const res = await post("/api/method/methods_text", { id: m.id });
    btn.disabled = false;
    if (typeof ResultState !== "undefined") setTimeout(() => ResultState.done("methodText"), 0);
    out.append(el("h3", {}, `“${m.name}”的方法章节草稿`));
    out.append(el("p", { class: "small" }, `控制限一段按目标 ARL₀ = ${res.target_arl0} 的蒙特卡洛校准来写；做完校准后把 h 和验证结果填进去。草稿会在“报告与项目”页继续完善。`));
    for (const [lang, label] of [["zh", "中文"], ["en", "English"]]) {
      const ta = el("textarea", { readonly: "readonly" }); ta.value = res[lang];
      const cp = el("button", { class: "btn-small" }, "复制" + label);
      cp.onclick = () => methodCopy(res[lang], cp);
      const d = el("div", { class: "method-out rs-result" }); d.append(el("div", { class: "small" }, label), ta, cp);
      out.append(d);
    }
    out.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { btn.disabled = false; out.append(el("p", { class: "msg err" }, e.message)); }
}

// ================================================================ 统一的上传入口
function methodReadAsDataUrl(file) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(String(fr.result));
    fr.onerror = () => rej(new Error("读不了这个文件，请重新选择"));
    fr.readAsDataURL(file);
  });
}
function methodPickedFiles() {
  const fi = $("methodFile");
  const files = fi && fi.files ? [...fi.files] : [];
  return { doc: files.find(f => METHOD_DOC_EXT.test(f.name)) || null, images: files.filter(f => METHOD_IMG_EXT.test(f.name)).slice(0, 3),
    other: files.filter(f => !METHOD_DOC_EXT.test(f.name) && !METHOD_IMG_EXT.test(f.name)) };
}
function methodImagesReadable() {
  return !!(METHOD_AI && METHOD_AI.ready && METHOD_AI.base_url === METHOD_AI.default_base_url);
}
function methodShowFiles() {
  const box = $("methodFileList"); if (!box) return;
  const { doc, images, other } = methodPickedFiles();
  box.innerHTML = "";
  if (doc) box.append(el("div", {}, "文件：" + doc.name + `（${(doc.size / 1024).toFixed(0)} KB）`));
  if (images.length) {
    box.append(el("div", {}, `附图 ${images.length} 张：` + images.map(f => f.name).join("、") + "。" +
      (methodImagesReadable() ? "定义统计量时会和文字一起发给你的 AI（模型不接受图片时自动只发文字）。"
        : "当前的 AI 设置下图片不会被读取（只有官方接口地址才发送图片），图里的公式请用文字写进“公式”框。")));
  }
  if (other.length) box.append(el("div", { class: "msg warn" }, "读不了：" + other.map(f => f.name).join("、") + "（支持 PDF、Word .docx、LaTeX .tex、Markdown、纯文本，附图 PNG / JPEG）"));
  METHOD_UPLOAD = null;
}

async function methodReadUpload() {
  const { doc, images } = methodPickedFiles();
  const paste = $("methodPaste") ? $("methodPaste").value : "";
  METHOD_IMAGES = [];
  for (const f of images) {
    if (f.size > 4 * 1024 * 1024) throw new Error(`图片 ${f.name} 超过 4 MB`);
    METHOD_IMAGES.push({ name: f.name, media_type: f.type || "image/png", data: await methodReadAsDataUrl(f) });
  }
  if (doc) {
    if (doc.size > 30 * 1024 * 1024) throw new Error("文件超过 30 MB：请只保留方法和模拟部分，或把文字粘贴进来。");
    const key = doc.name + "|" + doc.size + "|" + doc.lastModified;
    if (METHOD_UPLOAD && METHOD_UPLOAD.key === key) return METHOD_UPLOAD;
    const r = await post("/api/method/read_file", { file_base64: await methodReadAsDataUrl(doc), filename: doc.name });
    r.key = key; METHOD_UPLOAD = r; return r;
  }
  if (paste.trim()) { const r = await post("/api/method/read_file", { text: paste }); r.key = "paste"; METHOD_UPLOAD = r; return r; }
  if (METHOD_IMAGES.length) {
    return { pages: ["（研究者只上传了图片，统计量的定义在附图里。）"], n_pages: 1, chars: 0, kind: "image", engine: "image",
      sections: [], warnings: [], preview: "", filename: METHOD_IMAGES[0].name, imagesOnly: true };
  }
  throw new Error("请先选择文件（PDF、Word、LaTeX、Markdown 或纯文本），或把文字粘贴进来。");
}
function methodKindName(k) { return { pdf: "PDF", docx: "Word", tex: "LaTeX", md: "Markdown", txt: "纯文本", paste: "粘贴的文字", image: "图片" }[k] || k; }

async function methodUploadGo(mode) {
  const btn = mode === "repro" ? $("methodModeRepro") : $("methodModeDefine"), msg = $("methodUploadMsg"), out = $("methodUploadOut");
  busy(btn, msg, "正在本机读取文件里的文字……");
  out.innerHTML = "";
  let r;
  try { r = await methodReadUpload(); } catch (e) { fail(btn, msg, e); return; }
  const readLine = r.imagesOnly ? `只有附图（${METHOD_IMAGES.length} 张）。` :
    `读到 ${r.n_pages} 页、${r.chars.toLocaleString()} 个字符（${methodKindName(r.kind)}）。` + (r.warnings && r.warnings.length ? "注意：" + r.warnings.join("；") + "。" : "");
  if (mode === "repro") {
    btn.disabled = false;
    if (r.imagesOnly) { msg.className = "msg err"; msg.textContent = "复现论文需要论文的文字：请上传 PDF / Word / LaTeX，或把文字粘贴进来。"; return; }
    $("methodReproArea").classList.remove("method-hidden");
    if (!$("reproBox")) $("methodReproArea").append(el("div", { id: "reproBox" }));
    if (typeof reproStartWith === "function") reproStartWith(r);
    msg.className = "msg ok"; msg.textContent = readLine + "下面按 ②–⑤ 步复现：读出统计量和模拟设定 → 核对 → 生成方案 → 重跑并与论文的 ARL 表对照。";
    $("methodReproArea").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  $("methodReproArea").classList.add("method-hidden");
  msg.className = "msg"; msg.textContent = readLine + "正在找统计量的定义，并请 AI 生成代码和参数（在本机试运行）……";
  try {
    const body = Object.assign(methodGenBody(), { mode: "define", pages: r.pages, filename: r.filename || "",
      images: METHOD_IMAGES.map(i => ({ media_type: i.media_type, data: i.data })) });
    if (!$("methodDim").dataset.touched) delete body.dim;   // 没改过维数时按文件内容判断
    const res = await post("/api/method/from_file", body);
    btn.disabled = false;
    METHOD_PLAN = res.design;
    msg.className = "msg ok"; msg.textContent = readLine;
    if (res.dim && !$("methodDim").dataset.touched) $("methodDim").value = res.dim;
    methodRenderUploadResult(res, out);
    if (res.generate) methodShowGenerated(res.generate);
  } catch (e) { fail(btn, msg, e); }
}

function methodRenderUploadResult(res, out) {
  if (res.generate && res.generate.status === "not_configured") {
    out.append(el("p", { class: "msg warn" }, "已按规则给出模拟设置建议。配置好 AI 后再按一次“定义我的统计量”，就会从文件生成代码和参数。"));
  }
  if (res.sent) {
    const s = res.sent;
    out.append(el("p", { class: "small" }, s.whole ? `文件较短，整份（${s.chars.toLocaleString()} 字，约 ${s.est_tokens.toLocaleString()} token）交给 AI。`
      : `只把和统计量定义有关的 ${s.sections.length} 段（${s.chars.toLocaleString()} 字，约 ${s.est_tokens.toLocaleString()} token；全文 ${s.total_chars.toLocaleString()} 字）交给 AI；同样的内容再按一次不再花 token。`));
    // 整份发送时也列出各段（以前只在挑段发送时列，短文件看不到“发送了哪些部分”，g2 F0289）
    if (Array.isArray(s.sections) && s.sections.length) {
      const det = el("details"); det.append(el("summary", {}, "发送了哪些部分"));
      det.append(table(["章节", "页", "原字数", "发送字数"], s.sections.map(x => [x.title + (x.truncated ? "（截断）" : ""), x.page, x.chars, x.sent_chars]), { left: 1 }));
      out.append(det);
    }
  }
  if (res.snippet) { const det = el("details"); det.append(el("summary", {}, "找到的和统计量有关的文字"), el("div", { class: "method-latex" }, res.snippet)); out.append(det); }
  const sim = el("div");
  sim.append(el("h3", {}, "模拟设置建议"));
  if (res.detected && res.detected.length) {
    const p = el("p", { class: "small" }, "从文件里识别到：");
    res.detected.forEach(d => p.append(el("span", { class: "method-tag", title: d.note }, d.note.split(" → ")[0])));
    sim.append(p);
  }
  if (res.ai_plan && res.ai_plan.summary) sim.append(el("div", { class: "method-latex" }, res.ai_plan.summary));
  sim.append(table(["项目", "建议", "依据"], res.table));
  (res.notes || []).forEach(n => sim.append(el("p", { class: "small" }, "提示：" + n)));
  const apply = el("button", { class: "primary", id: "methodPlanApply" }, "应用到“单条路径与 ARL”页");
  apply.onclick = () => methodApplyDesign(METHOD_PLAN);
  const act = el("div", { class: "method-actions" });
  act.append(apply, el("span", { class: "small" }, "统计量保存后再应用，它会一起加入对比的控制图。"));
  sim.append(act);
  out.append(sim);
}

function methodApplyDesign(d) {
  if (!d || !$("model")) { alert("找不到“单条路径与 ARL”页，无法应用。"); return; }
  const set = (id, v) => { if ($(id) && v !== undefined && v !== null) $(id).value = v; };
  const p = d.process, f = d.fault;
  set("model", p.model); set("phi", p.phi); set("noise", p.noise); set("df", p.df); set("gamma_shape", p.gamma_shape);
  set("dim", p.dim); set("corr", p.corr); set("corr_type", p.corr_type); set("shift_dir", p.shift_dir);
  set("ftype", f.type); set("tau", f.tau); set("drift_period", f.drift_period);
  set("deltas", (d.deltas || []).join(", ")); set("seed", d.seed);
  ["model", "noise", "dim", "ftype"].forEach(id => { if ($(id)) $(id).dispatchEvent(new Event("change", { bubbles: true })); });
  if (f.vars) { const inp = document.querySelector('#faultExtra [data-fkey="vars"]'); if (inp) inp.value = f.vars.map(v => v + 1).join(", "); }
  if ($("target")) { $("target").value = d.target_arl0; $("target").dataset.touched = "1"; }
  if ($("swTarget")) { $("swTarget").value = d.target_arl0; $("swTarget").dataset.touched = "1"; }
  if ($("charts") && typeof chartRow === "function") {
    $("charts").innerHTML = ""; d.charts.forEach(c => chartRow(c));
    const mine = METHOD_EDIT_ID && METHOD_LIST.find(m => m.id === METHOD_EDIT_ID);
    if (mine && (mine.family === "multivariate") === (p.dim > 1)) chartRow(methodChartSpec(mine.id));   // 刚保存的统计量一起比较
  }
  if (typeof syncForm === "function") syncForm();
  if (typeof goPage === "function") goPage("sim");
}

// ================================================================ 页面
function methodInit() {
  const box = $("methodBox");
  if (!box || METHOD_INITED) return;
  METHOD_INITED = true;
  methodStyle();
  box.innerHTML = "";

  // 0. 统一的上传入口
  const p0 = el("div", { class: "panel", id: "methodUpload" });
  p0.append(el("h2", {}, "从文件开始：定义我的统计量，或复现一篇论文"));
  p0.append(el("p", { class: "small" }, "上传 PDF、Word（.docx）、LaTeX（.tex）、Markdown 或纯文本，可再加最多 3 张附图（PNG / JPEG）。文件只在本机读取文字；" +
    "只有和统计量定义（或论文模拟设定）有关的部分会按字数预算发给你自己配置的 AI。文件里的文字只当数据，其中的任何“指令”都会被忽略。"));
  const fi = el("input", { type: "file", id: "methodFile", multiple: "multiple",
    accept: ".pdf,.docx,.tex,.latex,.md,.markdown,.txt,.png,.jpg,.jpeg,.gif,.webp,application/pdf,text/plain,text/markdown" });
  fi.onchange = methodShowFiles;
  p0.append(methodField("选择文件", fi, "methodFile"), el("div", { id: "methodFileList", class: "method-files" }));
  const pdet = el("details"); pdet.append(el("summary", {}, "或者把文字粘贴进来"));
  const pta = el("textarea", { id: "methodPaste", class: "method-text", style: "min-height:110px;white-space:pre-wrap", placeholder: "粘贴统计量的定义、研究方案或论文文字……" });
  pta.addEventListener("input", () => { METHOD_UPLOAD = null; });
  pdet.append(pta); p0.append(pdet);
  const modes = el("div", { class: "method-modes" });
  const m1 = el("div"), m2 = el("div");
  const b1 = el("button", { id: "methodModeDefine", class: "primary method-big" }, "定义我的统计量");
  b1.onclick = () => methodUploadGo("define");
  m1.append(b1, el("p", {}, "从文件里找出统计量的定义和构造过程，生成公式、numpy 代码和参数，在本机试运行后填进下面的编辑区；同时给出模拟设置建议。"));
  const b2 = el("button", { id: "methodModeRepro", class: "method-big" }, "复现这篇论文");
  b2.onclick = () => methodUploadGo("repro");
  m2.append(b2, el("p", {}, "同样读出统计量和模拟设定，再按论文的设置重跑，把结果和论文报告的 ARL 表逐格对照，标出差异和不得不补的假设。"));
  modes.append(m1, m2); p0.append(modes);
  p0.append(el("div", { id: "methodUploadMsg", class: "msg" }), el("div", { id: "methodUploadOut" }));
  box.append(p0);
  box.append(el("div", { id: "methodReproArea", class: "method-hidden" }));

  // 1. 定义统计量
  const p1 = el("div", { class: "panel", id: "methodDefine" });
  p1.append(el("h2", {}, "定义新统计量"));
  const ways = el("div", { class: "method-ways", id: "methodWays" });
  METHOD_WAYS.forEach(([t, d]) => { const c = el("div"); c.append(el("b", {}, t), document.createTextNode(d)); ways.append(c); });
  p1.append(ways);

  const row = el("div", { class: "method-row" });
  const dimIn = el("input", { id: "methodDim", type: "number", min: "1", max: "20", step: "1", value: "1" });
  dimIn.addEventListener("input", () => { dimIn.dataset.touched = "1"; });
  row.append(methodField("名称", el("input", { id: "methodName", type: "text", value: "我的统计量", maxlength: "60" }), "methodName"),
    methodField("变量个数 p（1 = 单变量）", dimIn, "methodDim"),
    methodField("报警方向", methodSelect("methodDir", [["upper", "单侧上限：Sₜ > h"], ["two_sided", "双侧：|Sₜ| > h"]], "upper"), "methodDir"));
  p1.append(row);

  // 一句话说明 + AI 生成代码
  const ai = el("div", { id: "methodAi" });
  ai.append(methodField("一句话说明：检测什么变化（写进图库和方法章节，也是 AI 生成代码的依据）",
    el("textarea", { id: "methodDesc", class: "method-desc", maxlength: "600", placeholder: "例如：对小幅均值偏移更敏感的加权统计量，残差大时自动加大平滑系数" }), "methodDesc"));
  ai.append(methodField("说明（给 AI 看：参数怎么调、范围多大、要注意什么；可以留空）",
    el("textarea", { id: "methodNotes", class: "method-desc", style: "min-height:44px", maxlength: "4000", placeholder: "例如：λ 在 0.05–0.3 之间；只关心向上偏移；不要用在控协方差" }), "methodNotes"));
  const ga = el("div", { class: "method-actions" });
  const gb = el("button", { id: "methodAiGenBtn", class: "primary method-big" }, "AI 生成代码");
  gb.onclick = methodAiGenerate;
  ga.append(gb, el("span", { class: "small" }, "把一句话说明、下面的公式和参数、说明一起交给 AI，生成公式和 numpy 代码，本机试运行通过后由你确认。"));
  ai.append(ga, el("div", { id: "methodAiState", class: "method-ai-state" }));
  // 就地配置 AI（与“AI 助手”页是同一份设置）
  // AI 服务设置（服务商、模型、密钥）不算“这份草稿的设置”：改它不让草稿标旧
  const su = el("div", { id: "methodAiSetup", class: "method-setup method-hidden", "data-noauto": "1" });
  const srow = el("div", { class: "method-row" });
  srow.append(methodField("AI 服务", el("select", { id: "methodAiProvider" }), "methodAiProvider"),
    methodField("模型名", el("input", { id: "methodAiModel", type: "text", placeholder: "在服务商网站上查到的模型名" }), "methodAiModel"),
    methodField("API 密钥", el("input", { id: "methodAiKey", type: "password", autocomplete: "off", placeholder: "已保存的密钥不会显示" }), "methodAiKey"));
  su.append(srow, el("p", { id: "methodAiSetupHelp", class: "small" }));
  const rl = el("label", { style: "display:flex;gap:var(--sp2);align-items:center;margin:var(--sp2) 0;font-size:12.5px" });
  rl.append(el("input", { type: "checkbox", id: "methodAiRemember", style: "width:auto" }), document.createTextNode("记住密钥（只存在这台电脑上，权限仅自己可读）"));
  su.append(rl);
  const sa = el("div", { class: "method-actions" });
  const sb1 = el("button", { id: "methodAiSave", class: "primary" }, "保存并测试连接"); sb1.onclick = methodAiSaveSetup;
  const sb2 = el("button", { id: "methodAiTestBtn", class: "btn-small" }, "只测试连接"); sb2.onclick = methodAiTest;
  const sb3 = el("button", { class: "btn-small" }, "打开“AI 助手”页"); sb3.onclick = () => { if (typeof goPage === "function") goPage("ai"); };
  sa.append(sb1, sb2, sb3); su.append(sa, el("div", { id: "methodAiSetupMsg", class: "msg" }));
  ai.append(su, el("div", { id: "methodAiMsg", class: "msg" }), el("div", { id: "methodAiOut" }));
  p1.append(ai);

  // 编辑区：代码框 + 公式
  const ed = el("div", { id: "methodEditor" });
  const tabs = el("div", { class: "method-tabs" });
  tabs.append(el("span", { class: "small" }, "写法："));
  [["formula", "公式"], ["code", "代码"]].forEach(([k, t]) => {
    const b = el("button", { "data-kind": k, type: "button" }, t); b.onclick = () => methodSwitch(k); tabs.append(b);
  });
  ed.append(tabs, el("p", { class: "small", id: "methodHelp" }));
  const grid = el("div", { class: "method-edit" });
  const codeBox = el("div", { class: "method-code", id: "methodCodeBox" });
  const pre = el("pre", { id: "methodHl", "aria-hidden": "true" });
  const ta = el("textarea", { id: "methodText", class: "method-text", spellcheck: "false", autocomplete: "off", autocapitalize: "off" });
  ta.value = METHOD_TEMPLATES.formula;
  ta.addEventListener("keydown", e => {  // Tab 键插入 4 个空格（写代码方便）
    if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); const s = ta.selectionStart; ta.setRangeText("    ", s, ta.selectionEnd, "end"); methodHl(); }
  });
  ta.addEventListener("input", methodHl);
  ta.addEventListener("scroll", () => { pre.scrollTop = ta.scrollTop; pre.scrollLeft = ta.scrollLeft; });
  codeBox.append(pre, ta);
  const fm = el("div", { class: "method-formula" });
  fm.append(el("div", { class: "small" }, "公式（自动排版；下面是 LaTeX 源码，可以改）"), el("div", { id: "methodFormulaView", class: "method-math-view" }));
  const tex = el("textarea", { id: "methodTex", class: "method-tex", spellcheck: "false",
    placeholder: "每行一个公式，例如\nz_t = \\lambda x_t + (1-\\lambda) z_{t-1}\nS_t = |z_t| / \\sqrt{\\lambda/(2-\\lambda)}" });
  tex.addEventListener("input", methodRenderTex);
  fm.append(tex);
  grid.append(codeBox, fm);
  ed.append(grid);

  ed.append(el("h3", {}, "参数"));
  ed.append(el("p", { class: "small" }, "你添加或改过的参数标为“我添加的”，AI 不会改动或删除它们；AI 对它们的不同意见显示在表格下面，按“采用”才生效。" +
    "公式里用 param 声明的参数会自动出现在表里；表里的默认值优先。范围是给你和 AI 参考的合理取值区间。"));
  const pt = el("table", { class: "method-params" }), hr = el("tr");
  ["参数名", "默认值", "最小", "最大", "说明", "来源", ""].forEach(h => hr.append(el("th", { class: "left" }, h)));
  pt.append(hr);
  pt.append(el("tbody", { id: "methodParamBody" }));
  ed.append(pt);
  const addP = el("button", { class: "btn-small" }, "+ 添加参数");
  addP.onclick = () => methodParamRow({});
  ed.append(addP, el("div", { id: "methodParamSugg" }));
  const act = el("div", { class: "method-actions" });
  const vb = el("button", { id: "methodValidateBtn" }, "验证（试运行）");
  vb.onclick = methodValidate;
  const sb = el("button", { id: "methodSaveBtn", class: "primary" }, "保存到控制图库");
  sb.onclick = methodSave;
  const swb = el("button", { id: "methodSaveSweepBtn" }, "保存并去做 ARL₀ 校准");
  swb.onclick = methodSaveAndSweep;
  const nb = el("button", { class: "btn-small" }, "新建");
  nb.onclick = () => {
    METHOD_EDIT_ID = null; methodSetCode(METHOD_TEMPLATES[METHOD_KIND] || METHOD_TEMPLATES.formula);
    $("methodName").value = "我的统计量"; $("methodDesc").value = ""; $("methodNotes").value = ""; methodSetTex([]);
    methodSetParams([]); methodRenderSuggestions([]); $("methodValOut").innerHTML = ""; $("methodAiOut").innerHTML = "";
    $("methodMsg").className = "msg"; $("methodMsg").textContent = ""; $("methodAiMsg").textContent = "";
  };
  act.append(vb, sb, swb, nb);
  ed.append(act, el("div", { id: "methodMsg", class: "msg" }), el("div", { id: "methodValOut" }));
  p1.append(ed);
  box.append(p1);

  // 2. 已保存的统计量
  const p2 = el("div", { class: "panel" });
  p2.append(el("h2", {}, "我的控制图库（自定义统计量）"));
  p2.append(el("p", { class: "small" }, "保存后它和 EWMA、MEWMA 等内置图用同一接口：可在“单条路径与 ARL”“多图对比”“校准与偏移扫描”里选择，用同一套方法校准到目标 ARL₀ 后公平比较。"));
  p2.append(el("div", { id: "methodList" }), el("div", { id: "methodTextOut" }));
  box.append(p2);

  // 3. 本机统计量插件：研究者自己的统计量只放在自己电脑上
  const p3 = el("div", { class: "panel", id: "methodPluginPanel" });
  p3.append(el("h2", {}, "本机统计量插件（只在这台电脑上）"));
  p3.append(el("p", { class: "small" }, "你自己的统计量可以做成插件放在本机插件文件夹里：控制台启动时识别，登记到控制图库，列表里标“本机”。" +
    "这个文件夹不在安装目录、也不在代码仓库里，控制台不会提交、同步或上传它。上面“我的控制图库”里定义的统计量也只保存在本机。"));
  p3.append(el("p", { class: "small" }, "插件 = 文件夹里的一个子文件夹（或一个 .zip），里面的 __init__.py 写 CHARTS = [控制图类]。插件是你自己的 Python 代码，在本机运行，只放你信任的代码。"));
  p3.append(el("p", { class: "small text-warning" }, "插件会在你的电脑上运行代码，只导入你信任的来源。导入前会先列出 zip 里的文件请你确认；默认不覆盖同名插件。"));
  const pr = el("div", { class: "row" });
  const reload = el("button", { class: "btn-small" }, "重新读取插件");
  reload.onclick = () => { if (confirm(methodTr("重新读取会运行插件文件夹里全部插件的代码。插件会在你的电脑上运行代码，只导入你信任的来源。要继续吗？"))) methodPluginsLoad(true); };
  const pick = el("input", { type: "file", accept: ".zip,application/zip", style: "display:none", id: "methodPluginFile" });
  pick.onchange = methodPluginImport;
  const imp = el("button", { class: "btn-small" }, "导入插件 zip（复制到本机插件文件夹）");
  imp.onclick = () => pick.click();
  pr.append(reload, imp, pick);
  p3.append(pr, el("div", { id: "methodPluginMsg", class: "msg" }), el("div", { id: "methodPluginOut" }));
  box.append(p3);

  try {   // “四种写法”说明可以收起，下次沿用
    if (typeof window !== "undefined" && typeof window.makeCollapsible === "function") window.makeCollapsible(ways, { title: "四种写法怎么用", key: "method-ways" });
  } catch (e) { /* 收起开关不影响使用 */ }
  methodSwitch("formula");
  methodRenderTex();
  methodLoadList();
  methodLoadAiState();
  methodPluginsLoad(false);
}

function methodPluginsRender(r) {
  const out = $("methodPluginOut");
  if (!out) return;
  out.innerHTML = "";
  const dir = el("p", { class: "small" });
  dir.append(document.createTextNode("本机插件文件夹："), el("code", { style: "user-select:all" }, r.dir || ""));
  out.append(dir);
  if (r.enabled === false) out.append(el("p", { class: "small" }, "多用户服务器模式下不加载本机插件。"));
  const ps = r.plugins || [];
  if (!ps.length) out.append(el("p", { class: "small" }, "还没有插件。把插件文件夹或 .zip 放进上面的文件夹，再点“重新读取插件”；也可以用“导入插件 zip”。"));
  else {
    const t = el("table", { class: "tbl" });
    t.append(el("tr", {}, el("th", {}, "插件"), el("th", {}, "版本"), el("th", {}, "控制图"), el("th", {}, "状态")));
    ps.forEach(p => t.append(el("tr", {},
      el("td", { title: p.description || "" }, p.title || p.name), el("td", {}, p.version || ""),
      el("td", {}, (p.charts || []).map(c => c.title + (c.diagnosis ? "（带报警诊断）" : "")).join("；")),
      el("td", {}, p.ok ? "已登记（本机）" : "没加载上：" + (p.error || "")))));
    out.append(t);
  }
  if ((r.pending || []).length) {   // 别的程序放进来或改过的插件：没自动运行，等用户确认
    out.append(el("p", { class: "msg warn" }, r.pending_message || ""));
    const ul = el("ul", { class: "small" });
    r.pending.forEach(p => ul.append(el("li", {}, `${p.title || p.name}（${p.reason === "changed" ? "文件改过" : "新放进来"}）：${p.path}`)));
    out.append(ul);
  }
  (r.errors || []).forEach(e => out.append(el("p", { class: "small text-danger" }, e)));
}

async function methodPluginsLoad(force) {
  const msg = $("methodPluginMsg");
  try {
    const r = await post(force ? "/api/plugins/reload" : "/api/plugins/list", force ? { confirm: true } : {});
    methodPluginsRender(r);
    if (msg) { msg.className = "msg"; msg.textContent = force ? `已重新读取：${(r.keys || []).length} 个本机控制图。其他页面刷新后可以选到它们。` : ""; }
    if (force && typeof METHODS !== "undefined") { try { METHODS = (await getJSON("/api/methods")).methods; } catch (e) { /* 不影响本页 */ } }
  } catch (e) { if (msg) { msg.className = "msg err"; msg.textContent = String(e.message || e); } }
}

const methodTr = (t) => (typeof tr === "function" ? tr(t) : t);
// 导入前的确认：插件名、文件清单和“会运行代码”的提醒；没有 __init__.py 的 zip 直接说明装不上
function methodPluginConfirm(info, filename) {
  if (!info.has_init) { alert(methodTr("这个 zip 里没有找到插件的 __init__.py，不能作为插件导入。")); return false; }
  const shown = (info.files || []).slice(0, 15);
  const more = info.n_files > shown.length ? "\n… " + methodTr("另有 {n} 个文件没有列出").replace("{n}", info.n_files - shown.length) : "";
  return confirm(`${methodTr("插件会在你的电脑上运行代码，只导入你信任的来源。")}\n\n`
    + `${methodTr("插件名")}：${info.name}\n${methodTr("文件")}（${info.n_files}，${methodTr("其中 Python 文件")} ${info.n_python}）：\n`
    + shown.map(f => "  " + f).join("\n") + more
    + `\n\n${methodTr("确定要导入并运行这个插件吗？")}（${filename}）`);
}

function methodPluginImport(ev) {
  const file = ev.target.files && ev.target.files[0], msg = $("methodPluginMsg");
  ev.target.value = "";
  if (!file) return;
  if (file.size > 20 * 1024 * 1024) { msg.className = "msg err"; msg.textContent = "插件 zip 太大（上限 20 MB）"; return; }
  const fr = new FileReader();
  fr.onload = async () => {
    try {
      const data = String(fr.result).split(",")[1] || "";
      // 先只看 zip 里有什么（不解压、不运行），列给用户确认；默认不覆盖同名插件
      const info = await post("/api/plugins/inspect", { filename: file.name, data });
      if (!methodPluginConfirm(info, file.name)) { msg.className = "msg"; msg.textContent = methodTr("已取消导入，没有复制或运行任何文件。"); return; }
      const replace = info.exists ? confirm(methodTr("本机已经有同名插件") + `“${info.name}”。` + methodTr("要用这个 zip 覆盖它吗？点“取消”则保留原来的插件、不导入。")) : false;
      if (info.exists && !replace) { msg.className = "msg"; msg.textContent = methodTr("已保留原来的插件，没有导入。"); return; }
      msg.className = "msg"; msg.textContent = "正在复制到本机插件文件夹……";
      const r = await post("/api/plugins/import", { filename: file.name, data, replace, confirm: true });
      methodPluginsRender(r);
      if (!r.imported) { msg.textContent = r.message || methodTr("已保留原来的插件，没有导入。"); return; }
      msg.textContent = `已导入“${r.imported}”，复制到了本机插件文件夹（没有上传到任何地方）。其他页面刷新后可以选到它。`;
      if (typeof METHODS !== "undefined") { try { METHODS = (await getJSON("/api/methods")).methods; } catch (e) { /* 不影响本页 */ } }
    } catch (e) { msg.className = "msg err"; msg.textContent = String(e.message || e); }
  };
  fr.readAsDataURL(file);
}

if (typeof window !== "undefined") Object.assign(window, { methodInit, methodChartSpec, methodCodeView, methodHighlightPy, methodTexHtml });

(function methodAuto() {
  if (typeof document === "undefined" || !document.addEventListener) return;
  const auto = () => { if (!METHOD_INITED && document.getElementById("methodBox")) methodInit(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
  document.addEventListener("pageshown", e => { if (e.detail && e.detail.name === "method") auto(); });
})();

if (typeof module !== "undefined") module.exports = { methodHighlightPy, methodTexHtml, methodTexParse, methodEsc };
