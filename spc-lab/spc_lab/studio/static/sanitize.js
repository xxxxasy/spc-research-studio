"use strict";
// 白名单清理 HTML / SVG：来自项目文件、浏览器本地存储、导入数据、AI 回复、知识卡片或服务器的文字，
// 只要要当作 HTML 或 SVG 放进页面，都先经过这里。做法：交给浏览器解析成一棵不会运行的文档树，
// 再只按白名单把允许的元素和属性一个个“新建”出来（不把原来的节点搬进页面，也不再把清理后的字符串交给 innerHTML）。
// 去掉：script、style（HTML 里的）、iframe / object / embed、foreignObject、表单控件、动画元素、
// 所有 on* 事件属性、javascript: / vbscript: / 外部链接、data: 链接（<img>/<image> 的 PNG/JPEG/GIF/WebP 图片数据除外）、
// 带 url()（指向本图内部 #id 的除外）、@import、expression() 或反斜杠转义的样式，以及 position: fixed / sticky / absolute、z-index。
// 链接一律加 target="_blank"。服务器端的 svgsafe.py 用同一套 SVG 白名单（测试核对两边一致）。
// 对外：SafeHTML.setHtml(node, html)、SafeHTML.setSvg(node, svgString)、SafeHTML.fragment(html)、
//       SafeHTML.svgString(svgString)（清理后的 SVG 文字，给报告 HTML、导出 PNG 用）、SafeHTML.html(html)（清理后的 HTML 文字）。
(function (root) {
  const NS = { html: "http://www.w3.org/1999/xhtml", svg: "http://www.w3.org/2000/svg", math: "http://www.w3.org/1998/Math/MathML" };
  const set = (s) => new Set(s.split(/\s+/).filter(Boolean));
  const HTML_TAGS = set(`a abbr article aside b bdi bdo blockquote br caption cite code col colgroup dd del details dfn div dl dt em
    figcaption figure footer h1 h2 h3 h4 h5 h6 header hr i img ins kbd li mark ol p pre q s samp section small span strong sub summary sup
    table tbody td tfoot th thead time tr u ul var wbr`);
  // SVG 元素名按小写比较（linearGradient → lineargradient）
  const SVG_TAGS = set(`svg g defs symbol use path rect circle ellipse line polyline polygon text tspan textpath title desc
    lineargradient radialgradient stop clippath mask pattern marker image a switch
    filter feblend fecolormatrix fecomponenttransfer fecomposite feflood fegaussianblur femerge femergenode feoffset fefunca fefuncb fefuncg fefuncr
    fedropshadow femorphology style`);
  const MATH_TAGS = set(`math mi mn mo ms mtext mspace mrow mfrac msqrt mroot msub msup msubsup munder mover munderover mtable mtr mtd
    mstyle mpadded mphantom menclose semantics`);
  // 整棵丢掉（连同里面的文字）
  const DROP = set(`script style iframe frame frameset object embed applet noscript template textarea select option optgroup button input
    form fieldset legend label datalist output meta link base title xmp noembed noframes plaintext audio video source track canvas portal
    foreignobject animate animatemotion animatetransform animatecolor set discard handler listener annotation-xml maction`);
  const GLOBAL_ATTRS = set(`class title lang dir role style tabindex hidden`);
  const HTML_ATTRS = set(`colspan rowspan scope headers abbr align valign width height alt open datetime start reversed type cite span`);
  const SVG_ATTRS = set(`id xmlns xmlns:xlink version baseprofile viewbox preserveaspectratio x y x1 x2 y1 y2 cx cy r rx ry fx fy fr d points
    width height transform pathlength fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-dasharray stroke-dashoffset
    stroke-linecap stroke-linejoin stroke-miterlimit opacity visibility display color clip-rule clip-path clippathunits mask maskunits
    maskcontentunits marker-start marker-mid marker-end markerwidth markerheight markerunits refx refy orient
    gradientunits gradienttransform spreadmethod offset stop-color stop-opacity patternunits patterncontentunits patterntransform
    font-family font-size font-weight font-style font-variant font-stretch letter-spacing word-spacing text-anchor dominant-baseline
    alignment-baseline baseline-shift text-decoration writing-mode direction unicode-bidi dx dy rotate textlength lengthadjust startoffset
    method spacing side vector-effect shape-rendering text-rendering image-rendering color-interpolation color-interpolation-filters
    paint-order pointer-events cursor overflow filter filterunits primitiveunits stddeviation in in2 result operator k1 k2 k3 k4 mode
    values type tablevalues slope intercept amplitude exponent flood-color flood-opacity lighting-color radius edgemode order
    href xlink:href xml:space requiredfeatures systemlanguage`);
  const MATH_ATTRS = set(`mathvariant mathsize mathcolor mathbackground displaystyle scriptlevel fence separator stretchy symmetric
    largeop movablelimits accent accentunder lspace rspace linethickness notation columnalign rowalign display xmlns width height depth`);
  const SAFE_IMG = /^data:image\/(png|jpe?g|gif|webp);base64,[a-z0-9+/=\s]*$/i;

  // url(...)：只认本图内部的 #id；本机页面地址 + #id（浏览器有时把计算样式写成完整地址）改回 #id；别的都不要
  function fixUrls(v) {
    let bad = false;
    const out = String(v).replace(/url\(\s*(['"]?)([^'")]*)\1\s*\)/gi, (m, q, u) => {
      u = u.trim();
      if (u.startsWith("#")) return `url(${u})`;
      const origin = root.location && root.location.origin;
      const i = u.indexOf("#");
      if (origin && origin !== "null" && i > 0 && u.slice(0, origin.length) === origin) return `url(${u.slice(i)})`;
      bad = true; return "";
    });
    if (bad || /url\s*\(/i.test(out.replace(/url\(#[^)]*\)/gi, ""))) return null;
    return out;
  }
  // 能盖住整个窗口、把点击引到别处的定位写法（透明的全屏链接、伪造的提示框）：整条样式不要。和服务器端 svgsafe.py 的 CSS_OVERLAY 相同
  const CSS_OVERLAY = /position\s*:\s*(fixed|sticky|absolute|-webkit-sticky)|z-index\s*:/i;
  function safeCss(v) {
    const s = String(v).replace(/\/\*[\s\S]*?\*\//g, "");
    if (/[\\<]|@import|expression\s*\(|javascript:|vbscript:|behavior\s*:|-moz-binding|image-set\s*\(|image\s*\(/i.test(s)) return null;
    if (CSS_OVERLAY.test(s)) return null;
    return fixUrls(s);
  }
  function safeUrl(v, tag, ns) {
    const u = String(v).replace(/[\u0000-\u0020\u007f-\u009f]/g, "");
    if (u.startsWith("#")) return u;
    if ((tag === "img" || tag === "image") && SAFE_IMG.test(String(v).trim())) return String(v).trim();
    if (tag === "a" && ns === NS.html && /^(https?:|mailto:)/i.test(u)) return u;
    return null;
  }
  function cleanAttr(name, value, tag, ns) {
    if (/^on/i.test(name) || /[^\w:.-]/.test(name)) return null;
    if (name === "style") return safeCss(value);
    if (name === "href" || name === "xlink:href" || name === "src") {
      if (name === "src" && !(ns === NS.html && tag === "img")) return null;
      return safeUrl(value, tag, ns);
    }
    if (/^(aria-[\w-]+|data-[\w.-]+)$/.test(name)) return /javascript:|vbscript:/i.test(value) ? null : String(value);
    const ok = GLOBAL_ATTRS.has(name) || (ns === NS.html && HTML_ATTRS.has(name)) || (ns === NS.svg && SVG_ATTRS.has(name)) ||
      (ns === NS.math && MATH_ATTRS.has(name));
    if (!ok) return null;
    if (/(^|[\s;,(])(javascript|vbscript|data):/i.test(value)) return null;
    return /url\s*\(/i.test(value) ? fixUrls(value) : String(value);
  }

  // 把解析树里的一个节点清理成“说明”：{t:"text", v} 或 {t:"el", ns, tag, attrs:[[k,v]], kids}；不认识的外层元素去掉、内容保留
  function walk(node, out, depth) {
    if (depth > 200) return;
    if (node.nodeType === 3) { out.push({ t: "text", v: node.nodeValue }); return; }
    if (node.nodeType !== 1) return;                 // 注释、处理指令等不要
    const ns = node.namespaceURI || NS.html;
    const local = String(node.localName || node.tagName || "");
    const tag = local.toLowerCase();
    if (DROP.has(tag) && !(tag === "style" && ns === NS.svg) && !(tag === "title" && ns === NS.svg)) return;
    const kids = [];
    (node.childNodes ? Array.from(node.childNodes) : []).forEach(c => walk(c, kids, depth + 1));
    const allowed = (ns === NS.html && HTML_TAGS.has(tag)) || (ns === NS.svg && SVG_TAGS.has(tag)) || (ns === NS.math && MATH_TAGS.has(tag));
    if (!allowed) { kids.forEach(k => out.push(k)); return; }
    if (ns === NS.svg && tag === "style") {             // SVG 里的样式表：只留纯文字，规则要安全
      const css = safeCss(kids.filter(k => k.t === "text").map(k => k.v).join(""));
      if (css !== null) out.push({ t: "el", ns, tag: local, attrs: [], kids: [{ t: "text", v: css }] });
      return;
    }
    const attrs = [];
    Array.from(node.attributes || []).forEach(a => {
      const name = String(a.name).toLowerCase();
      if (name === "id" && ns !== NS.svg) return;       // 页面上的元素靠 id 找：记录里的 HTML 不带 id，免得撞车
      const v = cleanAttr(name, a.value, tag, ns);
      if (v === null) return;
      attrs.push([name === "xlink:href" ? "href" : (ns === NS.svg ? a.name : name), v]);
    });
    // 链接一律在新窗口打开：桌面窗口里交给系统浏览器，不会把控制台窗口本身带到外站
    if (tag === "a" && ns === NS.html) attrs.push(["rel", "noopener noreferrer"], ["target", "_blank"]);
    out.push({ t: "el", ns, tag: local, attrs, kids });
  }

  function parse(str) {
    if (typeof root.DOMParser === "undefined") throw new Error("SafeHTML: 没有 DOMParser");
    const doc = new root.DOMParser().parseFromString("<!DOCTYPE html><html><body>" + String(str == null ? "" : str), "text/html");
    const body = doc.body || (doc.documentElement && doc.documentElement.querySelector && doc.documentElement.querySelector("body"));
    const out = [];
    (body ? Array.from(body.childNodes) : []).forEach(n => walk(n, out, 0));
    return out;
  }
  function build(spec, doc) {
    if (spec.t === "text") return doc.createTextNode(spec.v);
    const e = spec.ns === NS.html ? doc.createElement(spec.tag) : doc.createElementNS(spec.ns, spec.tag);
    spec.attrs.forEach(([k, v]) => { try { e.setAttribute(k, v); } catch (x) { /* 不合法的名字：不要 */ } });
    spec.kids.forEach(k => e.appendChild(build(k, doc)));
    return e;
  }
  const escText = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const escAttr = (s) => escText(s).replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const VOID = set("br hr img col wbr");
  function serialize(spec, top) {
    if (spec.t === "text") return escText(spec.v);
    let attrs = spec.attrs.slice();
    if (top && spec.ns === NS.svg && spec.tag === "svg" && !attrs.some(a => a[0] === "xmlns")) attrs.unshift(["xmlns", NS.svg]);
    if (spec.ns === NS.svg) attrs = attrs.filter(a => a[0] !== "xmlns:xlink");
    const a = attrs.map(([k, v]) => ` ${k}="${escAttr(v)}"`).join("");
    if (spec.ns === NS.html && VOID.has(spec.tag)) return `<${spec.tag}${a}>`;
    return `<${spec.tag}${a}>${spec.kids.map(k => serialize(k, false)).join("")}</${spec.tag}>`;
  }

  function fragment(str, doc) {
    doc = doc || root.document;
    const f = doc.createDocumentFragment();
    parse(str).forEach(s => f.appendChild(build(s, doc)));
    return f;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function setHtml(node, str) { clear(node); node.appendChild(fragment(str, node.ownerDocument || root.document)); return node; }
  // SVG：只取第一个 <svg> 根元素（前后夹带的别的东西都不要）
  function svgSpec(str) { return parse(str).find(s => s.t === "el" && s.ns === NS.svg && s.tag.toLowerCase() === "svg") || null; }
  // SVG 里的 id 和页面上已有元素的 id 重名时（项目文件里的图可以故意这样写，让 getElementById 先找到它），
  // 给这些 id 换个不重名的名字，并同步改图里引用它们的 url(#…)、href="#…" 和 <style> 里的 #…
  let ID_SEQ = 0;
  function collectIds(spec, out) {
    if (spec.t !== "el") return;
    spec.attrs.forEach(([k, v]) => { if (k.toLowerCase() === "id") out.push(v); });
    spec.kids.forEach(k => collectIds(k, out));
  }
  const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  function renameRefs(v, map) {
    let out = String(v).replace(/url\(\s*#([^)\s]+)\s*\)/g, (m, i) => map[i] ? `url(#${map[i]})` : m);
    Object.keys(map).forEach(i => { out = out.replace(new RegExp(`#${reEsc(i)}(?![\\w-])`, "g"), "#" + map[i]); });
    return out;
  }
  function renameIds(spec, map) {
    if (spec.t === "text") return { t: "text", v: renameRefs(spec.v, map) };
    const attrs = spec.attrs.map(([k, v]) => {
      if (k.toLowerCase() === "id") return [k, map[v] || v];
      if (k === "href" && String(v).startsWith("#")) return [k, map[String(v).slice(1)] ? "#" + map[String(v).slice(1)] : v];
      return [k, /url\(/i.test(v) ? renameRefs(v, map) : v];
    });
    return { ...spec, attrs, kids: spec.kids.map(k => spec.tag.toLowerCase() === "style" || k.t === "el" ? renameIds(k, map) : k) };
  }
  function avoidPageIds(spec, doc) {
    if (!doc || typeof doc.getElementById !== "function") return spec;
    const ids = []; collectIds(spec, ids);
    const map = {};
    ids.forEach(i => { if (doc.getElementById(i)) map[i] = `svg${++ID_SEQ}-${i}`; });
    return Object.keys(map).length ? renameIds(spec, map) : spec;
  }
  function setSvg(node, str) {
    clear(node);
    const doc = node.ownerDocument || root.document;
    const s = svgSpec(str);
    if (s) node.appendChild(build(avoidPageIds(s, doc), doc));
    return node;
  }
  function svgString(str) { const s = svgSpec(str); return s ? serialize(s, true) : ""; }
  function html(str) { return parse(str).map(s => serialize(s, true)).join(""); }

  root.SafeHTML = { setHtml, setSvg, fragment, svgString, html, _parse: parse };
})(typeof window !== "undefined" ? window : globalThis);
