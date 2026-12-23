"""给 node 用的极简 HTML 解析器 + 文档对象，只够测试 sanitize.js 和用它渲染的代码。

浏览器里 sanitize.js 用的是浏览器自己的 DOMParser；这里模拟它的关键行为：
标签与属性（带引号、不带引号、用 / 隔开）、实体解码、注释、<script>/<style> 等的原始文字、
<svg>/<math> 里的命名空间、foreignObject 里回到 HTML。测试用它检查“白名单清理后还剩什么”。
"""

MINI_DOM = r"""
const NSH = "http://www.w3.org/1999/xhtml", NSS = "http://www.w3.org/2000/svg", NSM = "http://www.w3.org/1998/Math/MathML";
class MNode {
  constructor() { this.childNodes = []; this.parentNode = null; }
  get firstChild() { return this.childNodes[0] || null; }
  appendChild(n) {
    if (n.nodeType === 11) { [...n.childNodes].forEach(c => this.appendChild(c)); return n; }
    if (n.parentNode) n.parentNode.removeChild(n);
    n.parentNode = this; this.childNodes.push(n); return n;
  }
  append(...ns) { ns.forEach(n => this.appendChild(typeof n === "string" ? new MText(n) : n)); }
  removeChild(n) { const i = this.childNodes.indexOf(n); if (i >= 0) this.childNodes.splice(i, 1); n.parentNode = null; return n; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  replaceWith(n) { const p = this.parentNode; const i = p.childNodes.indexOf(this); n.remove(); p.childNodes.splice(i, 1, n); n.parentNode = p; this.parentNode = null; }
  before(n) { const p = this.parentNode; const i = p.childNodes.indexOf(this); n.remove(); p.childNodes.splice(i, 0, n); n.parentNode = p; }
  get textContent() { return this.nodeType === 3 ? this.nodeValue : this.childNodes.map(c => c.textContent).join(""); }
  set textContent(t) { this.childNodes = []; if (t) this.appendChild(new MText(String(t))); }
  get ownerDocument() { return mdoc; }
}
class MText extends MNode { constructor(t) { super(); this.nodeType = 3; this.nodeValue = t; } }
class MComment extends MNode { constructor(t) { super(); this.nodeType = 8; this.nodeValue = t; } }
class MFrag extends MNode { constructor() { super(); this.nodeType = 11; } }
class MEl extends MNode {
  constructor(ns, name) { super(); this.nodeType = 1; this.namespaceURI = ns; this.localName = name; this.tagName = ns === NSH ? name.toUpperCase() : name; this._a = []; }
  get attributes() { return this._a.map(([name, value]) => ({ name, value })); }
  setAttribute(k, v) { if (!/^[a-zA-Z_:][\w:.-]*$/.test(k)) throw new Error("InvalidCharacterError"); const a = this._a.find(x => x[0] === k); if (a) a[1] = String(v); else this._a.push([k, String(v)]); }
  getAttribute(k) { const a = this._a.find(x => x[0] === k); return a ? a[1] : null; }
  hasAttribute(k) { return !!this._a.find(x => x[0] === k); }
  removeAttribute(k) { this._a = this._a.filter(x => x[0] !== k); }
  get dataset() { const d = {}; this._a.forEach(([k, v]) => { if (k.startsWith("data-")) d[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = v; }); return d; }
  get classList() { const el = this; const cls = () => (el.getAttribute("class") || "").split(/\s+/).filter(Boolean);
    return { contains: c => cls().includes(c), add: (...c) => el.setAttribute("class", [...new Set([...cls(), ...c])].join(" ")), remove: (...c) => el.setAttribute("class", cls().filter(x => !c.includes(x)).join(" ")), toggle() {} }; }
  matches(sel) { return sel.split(",").some(s => { s = s.trim(); if (s[0] === ".") return this.classList.contains(s.slice(1)); return this.localName.toLowerCase() === s.toLowerCase(); }); }
  closest(sel) { let n = this; while (n && n.nodeType === 1) { if (n.matches(sel)) return n; n = n.parentNode; } return null; }
  querySelectorAll(sel) { const out = []; const walk = n => n.childNodes.forEach(c => { if (c.nodeType === 1) { if (c.matches(sel)) out.push(c); walk(c); } }); walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  set innerHTML(h) { throw new Error("测试环境里不允许 innerHTML：" + String(h).slice(0, 60)); }
}
const ENT = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'", nbsp: "\u00a0", colon: ":", Tab: "\t", NewLine: "\n" };
const decode = (s) => s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);?/gi, (m, e) => e[0] === "#" ? String.fromCodePoint(e[1].toLowerCase() === "x" ? parseInt(e.slice(2), 16) : +e.slice(1)) : (e in ENT ? ENT[e] : m));
const VOIDS = new Set("area base br col embed hr img input link meta source track wbr".split(" "));
const RAW = new Set("script style textarea title xmp noembed noframes iframe noscript plaintext".split(" "));
const SVG_CASE = { lineargradient: "linearGradient", radialgradient: "radialGradient", clippath: "clipPath", foreignobject: "foreignObject", textpath: "textPath", fegaussianblur: "feGaussianBlur", animatemotion: "animateMotion", animatetransform: "animateTransform" };
const SVG_ATTR_CASE = { viewbox: "viewBox", preserveaspectratio: "preserveAspectRatio", markerwidth: "markerWidth", markerheight: "markerHeight", refx: "refX", refy: "refY", attributename: "attributeName", gradientunits: "gradientUnits" };
function parseHTML(src) {
  const body = new MEl(NSH, "body"); const stack = [body]; let i = 0;
  const top = () => stack[stack.length - 1];
  const nsFor = (name) => { const p = top(); if (name === "svg") return NSS; if (name === "math") return NSM;
    if (p.namespaceURI === NSS && p.localName !== "foreignObject") return NSS; if (p.namespaceURI === NSM) return NSM; return NSH; };
  while (i < src.length) {
    if (src.startsWith("<!--", i)) { const j = src.indexOf("-->", i + 4); top().appendChild(new MComment(src.slice(i + 4, j < 0 ? src.length : j))); i = j < 0 ? src.length : j + 3; continue; }
    if (src.startsWith("<!", i) || src.startsWith("<?", i)) { const j = src.indexOf(">", i); i = j < 0 ? src.length : j + 1; continue; }
    const mEnd = /^<\/([a-zA-Z][^\s/>]*)[^>]*>/.exec(src.slice(i));
    if (mEnd) { const n = mEnd[1].toLowerCase(); for (let k = stack.length - 1; k > 0; k--) if (stack[k].localName.toLowerCase() === n) { stack.length = k; break; } i += mEnd[0].length; continue; }
    const mStart = /^<([a-zA-Z][^\s/>]*)/.exec(src.slice(i));
    if (mStart) {
      let name = mStart[1].toLowerCase(); i += mStart[0].length;
      if (["html", "head", "body"].includes(name)) { const j = src.indexOf(">", i); i = j + 1; continue; }
      const ns = nsFor(name); if (ns === NSS && SVG_CASE[name]) name = SVG_CASE[name];
      const e = new MEl(ns, name); let selfClose = false;
      while (i < src.length) {
        while (/[\s/]/.test(src[i])) { if (src[i] === "/" && src[i + 1] === ">") { selfClose = true; } i++; }
        if (src[i] === ">") { i++; break; }
        const ma = /^([^\s/>=]+)/.exec(src.slice(i)); if (!ma) { i++; continue; }
        let an = ma[1].toLowerCase(); i += ma[1].length; let av = "";
        while (/\s/.test(src[i])) i++;
        if (src[i] === "=") { i++; while (/\s/.test(src[i])) i++;
          if (src[i] === '"' || src[i] === "'") { const q = src[i]; const j = src.indexOf(q, i + 1); av = src.slice(i + 1, j); i = j + 1; }
          else { const mv = /^[^\s>]*/.exec(src.slice(i)); av = mv[0]; i += av.length; } }
        if (ns === NSS && SVG_ATTR_CASE[an]) an = SVG_ATTR_CASE[an];
        if (!e.hasAttribute(an)) e._a.push([an, decode(av)]);
      }
      top().appendChild(e);
      if (ns === NSH && RAW.has(name)) { const re = new RegExp("</" + name + "\\s*>", "i"); const rest = src.slice(i); const m = re.exec(rest);
        const txt = m ? rest.slice(0, m.index) : rest; if (txt) e.appendChild(new MText(txt)); i += m ? m.index + m[0].length : rest.length; continue; }
      if (!(ns === NSH && VOIDS.has(name)) && !(selfClose && ns !== NSH)) stack.push(e);
      continue;
    }
    const j = src.indexOf("<", i + 1); const t = src.slice(i, j < 0 ? src.length : j);
    top().appendChild(new MText(decode(t))); i = j < 0 ? src.length : j;
  }
  return body;
}
class DOMParser { parseFromString(s, type) { return { body: parseHTML(String(s)) }; } }
const mdoc = {
  createElement: (t) => new MEl(NSH, t), createElementNS: (ns, t) => new MEl(ns, t),
  createTextNode: (t) => new MText(t), createDocumentFragment: () => new MFrag(),
};
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
function outer(n) {
  if (n.nodeType === 3) return esc(n.nodeValue);
  if (n.nodeType !== 1 && n.nodeType !== 11) return "";
  const inner = n.childNodes.map(outer).join("");
  if (n.nodeType === 11) return inner;
  return `<${n.localName}${n._a.map(([k, v]) => ` ${k}="${esc(v)}"`).join("")}>${inner}</${n.localName}>`;
}
globalThis.DOMParser = DOMParser; globalThis.document = mdoc; globalThis.location = { origin: "http://127.0.0.1:8765" };
"""
